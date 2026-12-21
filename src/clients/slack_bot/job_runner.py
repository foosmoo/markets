"""Local FIFO build job runner and Slack bridges."""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from clients.slack_bot.cleanup import (
    CLEANUP_INTERVAL,
    CleanupResult,
    WorktreeCleaner,
)
from clients.slack_bot.commands import Reply
from clients.slack_bot.formatting import escape_mrkdwn
from clients.slack_bot.github import GitHubError, Issue
from clients.slack_bot.harness import (
    HarnessError,
    HarnessHandle,
    HarnessNotFound,
    HarnessRequest,
    HarnessStatus,
    PendingForm,
    PendingPermission,
)
from clients.slack_bot.job_store import (
    ACTIVE_STATES,
    FINAL_STATES,
    Job,
    JobStore,
    StoreError,
    WAITING_STATES,
)
from clients.slack_bot.worktree import branch_name

ACTION_CONFIRM_BUILD = "markets_confirm_build"
ACTION_CANCEL_BUILD = "markets_cancel_build"
ACTION_PERMISSION_DECISION = "markets_permission_decision"
CONFIRMATION_TTL = timedelta(minutes=10)


@dataclass(frozen=True)
class PendingConfirmation:
    confirmation_id: str
    issue_number: int
    issue_title: str
    channel_id: str
    requester_id: str
    expires_at: datetime


@dataclass
class _FormProgress:
    form: PendingForm
    fields: list[dict[str, Any]]
    index: int = 0
    answers: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        if self.answers is None:
            self.answers = {}


def _confirmation_blocks(
    issue: Issue, confirmation_id: str
) -> tuple[dict[str, Any], ...]:
    labels = ", ".join(issue.labels) if issue.labels else "none"
    summary = (
        f"*Build issue #{issue.number}: {escape_mrkdwn(issue.title)}*\n"
        f"Labels: {escape_mrkdwn(labels)}\n"
        f"<{escape_mrkdwn(issue.html_url)}|View issue>"
    )
    return (
        {"type": "section", "text": {"type": "mrkdwn", "text": summary}},
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Confirm build"},
                    "style": "primary",
                    "action_id": ACTION_CONFIRM_BUILD,
                    "value": confirmation_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Cancel"},
                    "style": "danger",
                    "action_id": ACTION_CANCEL_BUILD,
                    "value": confirmation_id,
                },
            ],
        },
    )


def _permission_blocks(
    job_id: int, permission: PendingPermission
) -> tuple[dict[str, Any], ...]:
    resources = ", ".join(permission.resources) if permission.resources else "none"
    summary = (
        f"*Permission requested for job #{job_id}*\n"
        f"Action: {escape_mrkdwn(permission.action)}\n"
        f"Resources: {escape_mrkdwn(resources)}"
    )
    elements = []
    for label, decision, style in (
        ("Allow once", "once", "primary"),
        ("Allow always", "always", None),
        ("Deny", "reject", "danger"),
    ):
        element: dict[str, Any] = {
            "type": "button",
            "text": {"type": "plain_text", "text": label},
            "action_id": ACTION_PERMISSION_DECISION,
            "value": json.dumps(
                {
                    "job_id": job_id,
                    "request_id": permission.id,
                    "decision": decision,
                },
                sort_keys=True,
            ),
        }
        if style:
            element["style"] = style
        elements.append(element)
    return (
        {"type": "section", "text": {"type": "mrkdwn", "text": summary}},
        {"type": "actions", "elements": elements},
    )


def _visible_fields(form: PendingForm) -> list[dict[str, Any]]:
    return [field for field in form.fields if not field.get("hidden")]


def _form_question_text(
    form: PendingForm,
    fields: list[dict[str, Any]],
    index: int,
) -> str:
    field = fields[index]
    title = str(field.get("title") or field.get("key") or f"Question {index + 1}")
    lines = [
        f"*{escape_mrkdwn(form.title)}*",
        f"Question {index + 1} of {len(fields)}: {escape_mrkdwn(title)}",
    ]
    description = field.get("description")
    if description:
        lines.append(escape_mrkdwn(str(description)))
    options = field.get("options")
    if isinstance(options, list) and options:
        lines.append("Options:")
        for option in options:
            if isinstance(option, dict):
                value = option.get("value", option.get("label", ""))
                label = option.get("label", value)
                lines.append(
                    f"- {escape_mrkdwn(str(label))} ({escape_mrkdwn(str(value))})"
                )
    lines.append("Reply in this thread with your answer.")
    return "\n".join(lines)


def _parse_field_value(field: dict[str, Any], text: str) -> tuple[bool, Any, str]:
    value = text.strip()
    required = bool(field.get("required"))
    if not value:
        if field.get("type") == "boolean":
            pass
        elif required:
            return False, None, "answer is required"
        else:
            return True, None, ""

    field_type = str(field.get("type") or "string")
    if field_type == "string":
        options = field.get("options")
        if isinstance(options, list) and options:
            for option in options:
                if not isinstance(option, dict):
                    continue
                option_value = str(option.get("value", ""))
                option_label = str(option.get("label", option_value))
                if value.lower() in (option_value.lower(), option_label.lower()):
                    return True, option_value, ""
            if not field.get("custom"):
                return False, None, "choose one of the listed options"
        return True, value, ""
    if field_type == "integer":
        try:
            parsed = int(value)
        except ValueError:
            return False, None, "must be an integer"
        if (
            "minimum" in field
            and isinstance(field["minimum"], int)
            and parsed < field["minimum"]
        ):
            return False, None, f"must be at least {field['minimum']}"
        if (
            "maximum" in field
            and isinstance(field["maximum"], int)
            and parsed > field["maximum"]
        ):
            return False, None, f"must be at most {field['maximum']}"
        return True, parsed, ""
    if field_type == "number":
        try:
            parsed = float(value)
        except ValueError:
            return False, None, "must be a number"
        if (
            "minimum" in field
            and isinstance(field["minimum"], (int, float))
            and parsed < field["minimum"]
        ):
            return False, None, f"must be at least {field['minimum']}"
        if (
            "maximum" in field
            and isinstance(field["maximum"], (int, float))
            and parsed > field["maximum"]
        ):
            return False, None, f"must be at most {field['maximum']}"
        return True, parsed, ""
    if field_type == "boolean":
        lowered = value.lower()
        if lowered in ("true", "yes", "y", "1"):
            return True, True, ""
        if lowered in ("false", "no", "n", "0"):
            return True, False, ""
        if not value and not required:
            return True, None, ""
        return False, None, "must be true or false"
    if field_type == "multiselect":
        options = field.get("options") or []
        allowed: dict[str, str] = {}
        for option in options:
            if isinstance(option, dict):
                option_value = str(option.get("value", ""))
                option_label = str(option.get("label", option_value))
                allowed[option_value.lower()] = option_value
                allowed[option_label.lower()] = option_value
        parts = [part.strip() for part in value.split(",") if part.strip()]
        selected: list[str] = []
        for part in parts:
            if part.lower() not in allowed:
                return False, None, f"unknown option {part}"
            selected.append(allowed[part.lower()])
        min_items = field.get("minItems")
        max_items = field.get("maxItems")
        if isinstance(min_items, int) and len(selected) < min_items:
            return False, None, f"select at least {min_items} options"
        if isinstance(max_items, int) and len(selected) > max_items:
            return False, None, f"select at most {max_items} options"
        return True, selected, ""
    return True, value, ""


def build_prompt(repo: str, issue: Issue, branch: str) -> str:
    labels = ", ".join(issue.labels) if issue.labels else "none"
    body = issue.body or "(no body)"
    return (
        f"You are working in an isolated worktree for GitHub issue #{issue.number} "
        f"in {repo}.\n\n"
        f"Issue title: {issue.title}\n"
        f"Labels: {labels}\n"
        f"Issue URL: {issue.html_url}\n\n"
        f"Issue body:\n{body}\n\n"
        "Follow the build-feature skill in .agents/skills/build-feature/SKILL.md. "
        "Clarify scope and acceptance criteria first. If scope or acceptance criteria "
        "are missing or unclear, do not edit files; ask the user questions through a "
        "form. Do not guess.\n"
        f"Work on branch {branch}. Target develop for the pull request. Run the tests. "
        "Never merge. Open a pull request whose body references issue "
        f"#{issue.number} and report the PR URL."
    )


def format_job_status(job: Job) -> str:
    lines = [
        f"*Job #{job.id} - issue #{job.issue_number}*",
        f"State: {job.state}",
        f"Branch: {escape_mrkdwn(job.branch)}",
        f"Created: {_time_text(job.created_at)}",
    ]
    if job.started_at:
        lines.append(f"Started: {_time_text(job.started_at)}")
    if job.finished_at:
        lines.append(f"Finished: {_time_text(job.finished_at)}")
    if job.pr_url:
        lines.append(f"PR: {escape_mrkdwn(job.pr_url)}")
    if job.error:
        lines.append(f"Error: {escape_mrkdwn(job.error)}")
    return "\n".join(lines)


def _time_text(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


class JobRunner:
    def __init__(
        self,
        config,
        store: JobStore,
        github,
        harness,
        messenger,
        worktree,
        now=None,
    ) -> None:
        self.config = config
        self.store = store
        self.github = github
        self.harness = harness
        self.messenger = messenger
        self.worktree = worktree
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.logger = logging.getLogger("clients.slack_bot")
        self._pending_confirmations: dict[str, PendingConfirmation] = {}
        self._form_state: dict[int, _FormProgress] = {}
        self._active_form_id: dict[int, str] = {}
        self._active_permission_id: dict[int, str] = {}
        self._last_cleanup_at: datetime | None = None

    def _authorized(self, channel_id: str, user_id: str) -> bool:
        return channel_id in self.config.channel_ids and user_id in self.config.user_ids

    def request_build(
        self, issue_number: int, *, channel_id: str, user_id: str
    ) -> Reply:
        if not self._authorized(channel_id, user_id):
            return Reply(
                "Not authorized to use this command in this channel.", "ephemeral"
            )
        try:
            issue = self.github.get_issue(issue_number)
        except GitHubError as exc:
            return Reply(str(exc), "ephemeral")
        problem = self._issue_problem(issue)
        if problem:
            return Reply(problem, "ephemeral")

        confirmation_id = uuid.uuid4().hex
        self._pending_confirmations[confirmation_id] = PendingConfirmation(
            confirmation_id=confirmation_id,
            issue_number=issue.number,
            issue_title=issue.title,
            channel_id=channel_id,
            requester_id=user_id,
            expires_at=self.now() + CONFIRMATION_TTL,
        )
        labels = ", ".join(issue.labels) if issue.labels else "none"
        text = (
            f"*Build issue #{issue.number}: {escape_mrkdwn(issue.title)}*\n"
            f"Labels: {escape_mrkdwn(labels)}"
        )
        return Reply(
            text,
            "ephemeral",
            blocks=_confirmation_blocks(issue, confirmation_id),
        )

    def _issue_problem(self, issue: Issue) -> str:
        if issue.is_pull_request:
            return f"Issue #{issue.number} is a pull request, not an issue."
        if issue.state != "open":
            return f"Issue #{issue.number} is not open."
        if "ready" not in {label.lower() for label in issue.labels}:
            return f"Issue #{issue.number} is missing the ready label."
        return ""

    def confirm_build(
        self, confirmation_id: str, *, channel_id: str, user_id: str
    ) -> Reply:
        pending = self._pending_confirmations.get(confirmation_id)
        if pending is None:
            return Reply("Build request expired or not found.", "ephemeral")
        if pending.channel_id != channel_id or pending.requester_id != user_id:
            return Reply(
                "Only the requester can confirm this build in this channel.",
                "ephemeral",
            )
        if self.now() > pending.expires_at:
            self._pending_confirmations.pop(confirmation_id, None)
            return Reply("Build request expired.", "ephemeral")
        self._pending_confirmations.pop(confirmation_id, None)

        job = self.store.create_job(
            repo=self.config.repo,
            issue_number=pending.issue_number,
            requester_id=user_id,
            channel_id=channel_id,
            branch=branch_name(pending.issue_number, pending.issue_title),
            base_ref="develop",
        )
        root_text = (
            f"Job #{job.id} queued for issue #{pending.issue_number}: "
            f"{escape_mrkdwn(pending.issue_title)}"
        )
        try:
            ts = self.messenger.post(channel_id, root_text)
        except Exception as exc:
            self.store.mark_failed(job.id, f"Could not post Slack message: {exc}")
            return Reply("Could not post the job message in Slack.", "ephemeral")
        self.store.set_thread_ts(job.id, ts)
        self.logger.info(
            "Queued job #%s for issue #%s on branch %s",
            job.id,
            pending.issue_number,
            job.branch,
        )
        return Reply(
            f"Job #{job.id} queued for issue #{pending.issue_number}.", "ephemeral"
        )

    def cancel_build_confirmation(
        self, confirmation_id: str, *, channel_id: str, user_id: str
    ) -> Reply:
        pending = self._pending_confirmations.get(confirmation_id)
        if pending is None:
            return Reply("Build request expired or not found.", "ephemeral")
        if pending.channel_id != channel_id or pending.requester_id != user_id:
            return Reply(
                "Only the requester can cancel this build request.", "ephemeral"
            )
        self._pending_confirmations.pop(confirmation_id, None)
        return Reply("Build request cancelled.", "ephemeral")

    def cancel_job(self, job_id: int, *, channel_id: str, user_id: str) -> Reply:
        if not self._authorized(channel_id, user_id):
            return Reply(
                "Not authorized to use this command in this channel.", "ephemeral"
            )
        try:
            job = self.store.get_job(job_id)
        except StoreError:
            return Reply(f"Job #{job_id} not found.", "ephemeral")
        if job.state == "queued":
            self.store.mark_cancelled(job.id, error="Cancelled before start.")
            self._post_thread(job, f"Job #{job.id} cancelled before start.")
            self.logger.info("Cancelled queued job #%s", job.id)
            return Reply(f"Job #{job.id} cancelled.", "ephemeral")
        if job.state in ACTIVE_STATES:
            handle = self._handle_for(job.id)
            if handle is not None:
                try:
                    self.harness.cancel(handle)
                except HarnessError as exc:
                    return Reply(f"Could not cancel job #{job.id}: {exc}", "ephemeral")
            self.store.mark_cancelled(job.id, error="Cancelled by requester.")
            self._clear_pending(job.id)
            self._post_thread(job, f"Job #{job.id} cancelled.")
            self.logger.info("Cancelled active job #%s", job.id)
            return Reply(f"Job #{job.id} cancelled.", "ephemeral")
        return Reply(f"Job #{job.id} is already {job.state}.", "ephemeral")

    def job_status(self, job_id: int | None = None) -> Reply:
        if job_id is not None:
            try:
                job = self.store.get_job(job_id)
            except StoreError:
                return Reply(f"Job #{job_id} not found.", "ephemeral")
            return Reply(format_job_status(job), "in_channel")

        active = self.store.get_active_job()
        jobs = self.store.list_jobs()
        queued = [job for job in jobs if job.state == "queued"]
        recent = [job for job in self.store.list_recent(5) if job.state in FINAL_STATES]
        if not active and not queued and not recent:
            return Reply("No jobs.", "in_channel")
        lines = ["*Markets bot jobs*"]
        if active is not None:
            lines.append(
                f"Active: Job #{active.id} issue #{active.issue_number} "
                f"{active.state} branch `{escape_mrkdwn(active.branch)}`"
            )
        if queued:
            lines.append(
                "Queued: "
                + ", ".join(
                    f"Job #{job.id} issue #{job.issue_number}" for job in queued
                )
            )
        if recent:
            lines.append(
                "Recent: " + ", ".join(f"Job #{job.id} {job.state}" for job in recent)
            )
        return Reply("\n".join(lines), "in_channel")

    def handle_action(
        self,
        action_id: str,
        value: str,
        *,
        channel_id: str,
        user_id: str,
    ) -> Reply:
        if action_id == ACTION_CONFIRM_BUILD:
            return self.confirm_build(value, channel_id=channel_id, user_id=user_id)
        if action_id == ACTION_CANCEL_BUILD:
            return self.cancel_build_confirmation(
                value, channel_id=channel_id, user_id=user_id
            )
        if action_id == ACTION_PERMISSION_DECISION:
            try:
                payload = json.loads(value)
                job_id = int(payload.get("job_id"))
                request_id = str(payload.get("request_id") or "")
                decision = str(payload.get("decision") or "")
            except ValueError, TypeError:
                return Reply("Invalid permission action.", "ephemeral")
            return self._handle_permission_decision(
                job_id,
                request_id,
                decision,
                channel_id=channel_id,
                user_id=user_id,
            )
        return Reply("Unknown action.", "ephemeral")

    def _handle_permission_decision(
        self,
        job_id: int,
        request_id: str,
        decision: str,
        *,
        channel_id: str,
        user_id: str,
    ) -> Reply:
        if not self._authorized(channel_id, user_id):
            return Reply(
                "Not authorized to use this command in this channel.", "ephemeral"
            )
        if decision not in ("once", "always", "reject"):
            return Reply("Invalid permission decision.", "ephemeral")
        try:
            job = self.store.get_job(job_id)
        except StoreError:
            return Reply(f"Job #{job_id} not found.", "ephemeral")
        if job.requester_id != user_id:
            return Reply(
                "Only the requester can answer this permission request.", "ephemeral"
            )
        if job.state != "waiting_permission":
            return Reply(f"Job #{job_id} is not waiting for permission.", "ephemeral")
        if self._active_permission_id.get(job.id) != request_id:
            return Reply("Permission request is no longer pending.", "ephemeral")
        handle = self._handle_for(job.id)
        if handle is None:
            self._orphan(job, "Harness session reference missing.")
            return Reply(f"Job #{job.id} lost its harness session.", "ephemeral")
        try:
            self.harness.reply_permission(handle, request_id, decision)
        except HarnessError as exc:
            self._fail(job, f"Could not deliver permission decision: {exc}")
            return Reply(f"Could not deliver permission decision: {exc}", "ephemeral")
        self.store.mark_resumed(job.id)
        self._active_permission_id.pop(job.id, None)
        self.logger.info(
            "Job #%s permission %s decision: %s",
            job.id,
            request_id,
            decision,
        )
        return Reply("Permission decision sent.", "ephemeral")

    def handle_thread_reply(
        self,
        channel_id: str,
        thread_ts: str,
        user_id: str,
        text: str,
    ) -> None:
        if not self._authorized(channel_id, user_id):
            return
        job = self.store.find_job_by_thread(channel_id, thread_ts)
        if job is None or job.state != "waiting_input":
            return
        if job.requester_id != user_id:
            return
        handle = self._handle_for(job.id)
        if handle is None:
            self._orphan(job, "Harness session reference missing.")
            return
        progress = self._form_state.get(job.id)
        if progress is None:
            try:
                status = self.harness.status(handle)
            except HarnessError as exc:
                self._post_thread(
                    job, f"Could not read pending question: {escape_mrkdwn(str(exc))}"
                )
                return
            if status.state != "waiting_input" or status.form is None:
                return
            fields = _visible_fields(status.form)
            progress = _FormProgress(form=status.form, fields=fields)
            self._form_state[job.id] = progress
            self._active_form_id[job.id] = status.form.id
        if not progress.fields:
            self._deliver_answer(job, handle, progress.form.id, {})
            return
        field = progress.fields[progress.index]
        valid, value, reason = _parse_field_value(field, text)
        if not valid:
            self._post_thread(job, f"Invalid answer: {escape_mrkdwn(reason)}")
            self.logger.info("Rejected invalid answer for job #%s: %s", job.id, reason)
            return
        key = str(field.get("key") or f"field_{progress.index + 1}")
        if value is not None:
            progress.answers[key] = value
        progress.index += 1
        if progress.index < len(progress.fields):
            next_text = _form_question_text(
                progress.form, progress.fields, progress.index
            )
            self._post_thread(job, next_text)
            return
        self._deliver_answer(job, handle, progress.form.id, dict(progress.answers))

    def _deliver_answer(
        self,
        job: Job,
        handle: HarnessHandle,
        form_id: str,
        answer: dict[str, Any],
    ) -> None:
        try:
            self.harness.answer_form(handle, form_id, answer)
        except HarnessError as exc:
            self._fail(job, f"Could not deliver answer: {exc}")
            return
        self.store.mark_resumed(job.id)
        self._form_state.pop(job.id, None)
        self._active_form_id.pop(job.id, None)
        self.logger.info("Job #%s answer delivered to harness", job.id)

    def _post_thread(
        self,
        job: Job,
        text: str,
        *,
        blocks: tuple[dict[str, Any], ...] | list[dict[str, Any]] | None = None,
    ) -> None:
        try:
            self.messenger.post(
                job.channel_id,
                text,
                thread_ts=job.thread_ts,
                blocks=blocks,
            )
        except Exception:
            self.logger.exception("Failed to post Slack update for job #%s", job.id)

    def _handle_for(self, job_id: int) -> HarnessHandle | None:
        record = self.store.get_harness(job_id)
        if record is None or not record.external_ref:
            return None
        return HarnessHandle(
            external_ref=record.external_ref,
            metadata=dict(record.metadata),
        )

    def _clear_pending(self, job_id: int) -> None:
        self._form_state.pop(job_id, None)
        self._active_form_id.pop(job_id, None)
        self._active_permission_id.pop(job_id, None)

    def _fail(self, job: Job, error: str) -> None:
        self.store.mark_failed(job.id, error)
        self._clear_pending(job.id)
        self.logger.info("Job #%s failed: %s", job.id, error)
        self._post_thread(job, f"Job #{job.id} failed: {escape_mrkdwn(error)}")

    def _orphan(self, job: Job, error: str) -> None:
        self.store.mark_orphaned(job.id, error)
        self._clear_pending(job.id)
        self.logger.info("Job #%s orphaned: %s", job.id, error)
        self._post_thread(job, f"Job #{job.id} orphaned: {escape_mrkdwn(error)}")

    def _finish_success(self, job: Job) -> None:
        try:
            pr_url = self.github.find_open_pr_for_branch(job.branch)
        except GitHubError as exc:
            self._fail(job, f"Could not check pull request: {exc}")
            return
        if not pr_url:
            self._fail(job, f"No pull request found for branch {job.branch}.")
            return
        done = self.store.mark_succeeded(job.id, pr_url)
        self._clear_pending(job.id)
        self.logger.info("Job #%s succeeded: %s", done.id, pr_url)
        self._post_thread(
            done,
            f"Job #{done.id} succeeded: <{escape_mrkdwn(pr_url)}|{escape_mrkdwn(pr_url)}>",
        )
        if done.worktree_path:
            try:
                self.worktree.remove(Path(done.worktree_path))
            except Exception:
                self.logger.exception("Failed to remove worktree for job #%s", done.id)

    def _ensure_waiting(self, job: Job, state: str) -> Job:
        if job.state == state:
            return job
        if job.state in WAITING_STATES:
            job = self.store.mark_resumed(job.id)
        if job.state == "running":
            return self.store.mark_waiting(job.id, state)
        return job

    def _handle_status(self, job: Job, status: HarnessStatus) -> None:
        if status.state == "waiting_permission":
            if status.permission is None:
                self._fail(
                    job, "Harness reported a permission request without details."
                )
                return
            current = self._ensure_waiting(job, "waiting_permission")
            if self._active_permission_id.get(current.id) != status.permission.id:
                self._active_permission_id[current.id] = status.permission.id
                self.logger.info(
                    "Job #%s waiting for permission: %s resources=%s",
                    current.id,
                    status.permission.action,
                    ", ".join(status.permission.resources),
                )
                self._post_thread(
                    current,
                    f"Permission requested for job #{current.id}: "
                    f"{escape_mrkdwn(status.permission.action)}",
                    blocks=_permission_blocks(current.id, status.permission),
                )
            return
        if status.state == "waiting_input":
            if status.form is None:
                self._fail(job, "Harness reported a question without form details.")
                return
            current = self._ensure_waiting(job, "waiting_input")
            if self._active_form_id.get(current.id) != status.form.id:
                fields = _visible_fields(status.form)
                self._form_state[current.id] = _FormProgress(
                    form=status.form, fields=fields
                )
                self._active_form_id[current.id] = status.form.id
                self.logger.info(
                    "Job #%s waiting for input: %s", current.id, status.form.title
                )
                if fields:
                    self._post_thread(
                        current,
                        _form_question_text(status.form, fields, 0),
                    )
            return
        if status.state == "running":
            if job.state in WAITING_STATES:
                self.store.mark_resumed(job.id)
            return
        if status.state == "succeeded":
            self._finish_success(job)
            return
        if status.state == "failed":
            self._fail(job, status.message or "Harness session failed.")
            return
        if status.state == "cancelled":
            self.store.mark_cancelled(job.id, error="Harness session cancelled.")
            self._clear_pending(job.id)
            self.logger.info("Job #%s cancelled by harness", job.id)
            self._post_thread(job, f"Job #{job.id} cancelled.")
            return
        self._orphan(job, "Harness session is unknown or missing.")

    def cleanup_worktrees(self, now: datetime | None = None) -> Reply:
        current = now or self.now()
        self._last_cleanup_at = current
        try:
            result = self._cleanup_worktrees(current)
        except Exception:
            self.logger.exception("Worktree cleanup failed")
            return Reply("Worktree cleanup failed.", "ephemeral")
        return Reply(result.render(), "ephemeral")

    def _cleanup_worktrees(self, now: datetime) -> CleanupResult:
        cleaner = WorktreeCleaner(
            self.store,
            self.worktree,
            retention_days=self.config.worktree_retention_days,
            harness=self.harness,
        )
        result = cleaner.cleanup(now)
        for issue in result.failed:
            self.logger.warning(
                "Could not remove worktree for job #%s: %s",
                issue.job_id,
                issue.reason,
            )
        if result.removed or result.failed:
            self.logger.info(
                "Worktree cleanup removed %s, skipped %s, failed %s",
                result.removed,
                tuple(issue.job_id for issue in result.skipped),
                tuple(issue.job_id for issue in result.failed),
            )
        return result

    def _maybe_cleanup(self, now: datetime) -> None:
        if (
            self._last_cleanup_at is not None
            and now - self._last_cleanup_at < CLEANUP_INTERVAL
        ):
            return
        self._last_cleanup_at = now
        try:
            self._cleanup_worktrees(now)
        except Exception:
            self.logger.exception("Worktree cleanup sweep failed")

    def tick(self, now: datetime | None = None) -> None:
        current = now or self.now()
        self._maybe_cleanup(current)
        active = self.store.get_active_job()
        if active is not None:
            self._tick_active(active, current)
            return
        queued = self.store.get_next_queued()
        if queued is not None:
            self._start_job(queued, current)

    def _tick_active(self, job: Job, now: datetime) -> None:
        if job.timeout_at is not None and now >= job.timeout_at:
            handle = self._handle_for(job.id)
            if handle is not None:
                try:
                    self.harness.cancel(handle)
                except HarnessError:
                    pass
            error = f"Job timed out after {self.config.job_timeout_minutes} minutes."
            self.store.mark_failed(job.id, error)
            self._clear_pending(job.id)
            self._post_thread(job, f"Job #{job.id} failed: {escape_mrkdwn(error)}")
            return

        last = job.heartbeat_at or job.started_at or job.created_at
        if now - last >= timedelta(minutes=self.config.heartbeat_minutes):
            self.logger.info("Job #%s is still active (%s)", job.id, job.state)
            self._post_thread(job, f"Job #{job.id} is still active ({job.state}).")
            self.store.set_heartbeat(job.id)

        handle = self._handle_for(job.id)
        if handle is None:
            self._orphan(job, "Harness session reference missing.")
            return
        try:
            status = self.harness.status(handle)
        except HarnessNotFound:
            self._orphan(job, "Harness session missing.")
            return
        except HarnessError:
            self.logger.warning("Harness status unavailable for job #%s", job.id)
            return
        self._handle_status(job, status)

    def _start_job(self, job: Job, now: datetime) -> None:
        job = self.store.start_job(
            job.id, timeout_minutes=self.config.job_timeout_minutes
        )
        self.logger.info(
            "Starting job #%s for issue #%s on branch %s",
            job.id,
            job.issue_number,
            job.branch,
        )
        try:
            issue = self.github.get_issue(job.issue_number)
        except GitHubError as exc:
            self._fail(job, f"Could not read issue #{job.issue_number}: {exc}")
            return
        problem = self._issue_problem(issue)
        if problem:
            self._fail(job, problem)
            return
        try:
            worktree_path = self.worktree.create(
                job_id=job.id,
                branch=job.branch,
                base_ref=job.base_ref,
            )
        except Exception as exc:
            self._fail(job, f"Could not create worktree: {exc}")
            return
        job = self.store.set_worktree(job.id, str(worktree_path))
        self.logger.info("Job #%s worktree ready at %s", job.id, worktree_path)
        self._post_thread(
            job,
            f"Job #{job.id} started on branch `{escape_mrkdwn(job.branch)}`.",
        )
        prompt = build_prompt(self.config.repo, issue, job.branch)
        try:
            handle = self.harness.start(
                HarnessRequest(
                    job_id=job.id,
                    repo=self.config.repo,
                    issue_number=issue.number,
                    issue_title=issue.title,
                    prompt=prompt,
                    worktree=worktree_path,
                )
            )
        except HarnessError as exc:
            self._fail(job, f"Could not start harness: {exc}")
            return
        self.store.set_harness(
            job.id,
            adapter=getattr(self.harness, "name", "unknown"),
            external_ref=handle.external_ref,
            metadata=handle.metadata,
        )
        self.logger.info(
            "Job #%s harness running (ref %s)", job.id, handle.external_ref
        )
        self._post_thread(job, f"Harness running for job #{job.id}.")

    def recover(self) -> None:
        active = self.store.get_active_job()
        if active is None:
            return
        handle = self._handle_for(active.id)
        if handle is None:
            self._orphan(active, "Harness session reference missing after restart.")
            return
        try:
            status = self.harness.status(handle)
        except HarnessNotFound:
            self._orphan(active, "Harness session missing after restart.")
            return
        except HarnessError:
            self.logger.warning(
                "Harness unavailable while recovering job #%s", active.id
            )
            return
        if status.state == "running":
            self.logger.info("Reattached to running job #%s", active.id)
            self._post_thread(active, f"Job #{active.id} reattached as running.")
            return
        if status.state == "unknown":
            self._orphan(active, "Harness session is unknown or missing after restart.")
            return
        self._handle_status(active, status)
