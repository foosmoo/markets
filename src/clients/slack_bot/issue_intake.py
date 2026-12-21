"""Slack issue intake with confirmation, lazy thread anchors and deduplication."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable

from clients.slack_bot.commands import Reply
from clients.slack_bot.formatting import escape_mrkdwn
from clients.slack_bot.github import GitHubError, Issue
from clients.slack_bot.issue_store import IssueRequest, IssueStore
from clients.slack_bot.messaging import SlackError

ACTION_ISSUE_CONFIRM = "markets_issue_confirm"
ACTION_ISSUE_CANCEL = "markets_issue_cancel"
CONFIRMATION_TTL = timedelta(minutes=10)
MAX_TITLE_LENGTH = 256
MAX_BODY_LENGTH = 65000
USAGE = "Usage: /markets new-issue <title> [| <body>]"


def _parse_payload(payload: str) -> tuple[str, str] | None:
    if "|" in payload:
        title_part, body_part = payload.split("|", 1)
        title = title_part.strip()
        body = body_part.strip()
    else:
        title = payload.strip()
        body = ""
    if not title or len(title) > MAX_TITLE_LENGTH:
        return None
    if len(body) > MAX_BODY_LENGTH:
        return None
    return title, body


def _marker(request_id: str) -> str:
    return f"<!-- markets-bot-slack: {request_id} -->"


def _issue_body(body: str, permalink: str, request_id: str) -> str:
    parts = []
    if body:
        parts.append(body)
    parts.append(f"Slack thread: {permalink}")
    parts.append(_marker(request_id))
    return "\n\n".join(parts)


def _confirmation_blocks(request_id: str) -> tuple[dict, ...]:
    return (
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": "Confirm creating this GitHub issue."},
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Create issue"},
                    "style": "primary",
                    "action_id": ACTION_ISSUE_CONFIRM,
                    "value": request_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "Cancel"},
                    "style": "danger",
                    "action_id": ACTION_ISSUE_CANCEL,
                    "value": request_id,
                },
            ],
        },
    )


class IssueIntakeService:
    def __init__(
        self,
        config,
        store: IssueStore,
        github,
        messenger,
        *,
        now: Callable[[], datetime] | None = None,
        confirmation_ttl: timedelta = CONFIRMATION_TTL,
    ) -> None:
        self.config = config
        self.store = store
        self.github = github
        self.messenger = messenger
        self.now = now or (lambda: datetime.now(timezone.utc))
        self.confirmation_ttl = confirmation_ttl

    def _authorized(self, channel_id: str, user_id: str) -> bool:
        return channel_id in self.config.channel_ids and user_id in self.config.user_ids

    def _confirmation_reply(self, request: IssueRequest) -> Reply:
        preview = (
            request.body
            if request.body
            else "(no free-form body; Slack link and marker will be added)"
        )
        if len(preview) > 500:
            preview = preview[:497] + "..."
        text = (
            f"*Create issue: {escape_mrkdwn(request.title)}*\n"
            f"Body: {escape_mrkdwn(preview)}"
        )
        return Reply(
            text,
            "ephemeral",
            blocks=_confirmation_blocks(request.request_id),
        )

    def request_creation(
        self,
        payload: str,
        *,
        channel_id: str,
        user_id: str,
        trigger_id: str = "",
    ) -> Reply:
        if not self._authorized(channel_id, user_id):
            return Reply(
                "Not authorized to use this command in this channel.", "ephemeral"
            )
        parsed = _parse_payload(payload)
        if parsed is None:
            return Reply(USAGE, "ephemeral")
        title, body = parsed
        source_key = trigger_id.strip() or None
        if source_key:
            existing = self.store.find_by_source_key(source_key)
            if existing is not None:
                if existing.state == "done":
                    return Reply(
                        f"Issue #{existing.issue_number} already created: {existing.issue_url}",
                        "ephemeral",
                    )
                if existing.state == "cancelled":
                    return Reply("Issue request cancelled or expired.", "ephemeral")
                if existing.state == "sending":
                    return Reply("Issue creation is already in progress.", "ephemeral")
                return self._confirmation_reply(existing)
        request_id = uuid.uuid4().hex
        created = self.store.create_request(
            request_id=request_id,
            repo=self.config.repo,
            source_key=source_key,
            channel_id=channel_id,
            user_id=user_id,
            title=title,
            body=body,
            expires_at=self.now() + self.confirmation_ttl,
        )
        return self._confirmation_reply(created)

    def handle_action(
        self,
        action_id: str,
        request_id: str,
        *,
        channel_id: str,
        user_id: str,
    ) -> Reply:
        if not self._authorized(channel_id, user_id):
            return Reply(
                "Not authorized to use this command in this channel.", "ephemeral"
            )
        if action_id not in (ACTION_ISSUE_CONFIRM, ACTION_ISSUE_CANCEL):
            return Reply("Unknown action.", "ephemeral")
        request = self.store.get(request_id)
        if request is None:
            return Reply("Issue request not found.", "ephemeral")
        if request.channel_id != channel_id or request.user_id != user_id:
            verb = "confirm" if action_id == ACTION_ISSUE_CONFIRM else "cancel"
            return Reply(
                f"Only the requester can {verb} this issue request in this channel.",
                "ephemeral",
            )
        if action_id == ACTION_ISSUE_CANCEL:
            return self._cancel(request)
        return self._confirm(request)

    def _cancel(self, request: IssueRequest) -> Reply:
        if request.state == "done":
            return Reply(
                f"Issue #{request.issue_number} already created: {request.issue_url}",
                "ephemeral",
            )
        if request.state != "cancelled":
            self.store.mark_cancelled(request.request_id)
        return Reply("Issue request cancelled.", "ephemeral")

    def _confirm(self, request: IssueRequest) -> Reply:
        if request.state == "done":
            return Reply(
                f"Issue #{request.issue_number} already created: {request.issue_url}",
                "ephemeral",
            )
        if request.state == "cancelled":
            return Reply("Issue request cancelled or expired.", "ephemeral")
        if request.state in ("pending", "failed") and self.now() > request.expires_at:
            self.store.mark_cancelled(request.request_id)
            return Reply("Issue request expired.", "ephemeral")
        previous_state = request.state
        if previous_state == "sending":
            self.store.mark_sending(
                request.request_id,
                allowed_states=("sending",),
            )
        elif not self.store.mark_sending(
            request.request_id,
            allowed_states=("pending", "failed"),
        ):
            current = self.store.get(request.request_id)
            if current is not None and current.state == "done":
                return Reply(
                    f"Issue #{current.issue_number} already created: {current.issue_url}",
                    "ephemeral",
                )
            return Reply("Issue creation is already in progress.", "ephemeral")

        try:
            anchor_ts, anchor_permalink = self._ensure_anchor(request)
        except SlackError:
            error = "Could not post the Slack thread anchor."
            self.store.mark_failed(request.request_id, error)
            return Reply(error, "ephemeral")

        marker = _marker(request.request_id)
        if previous_state in ("failed", "sending"):
            try:
                existing = self.github.find_issue_by_marker(marker)
            except GitHubError as exc:
                self.store.mark_failed(request.request_id, str(exc))
                return Reply(f"Could not check issue state: {exc}", "ephemeral")
            if existing is not None:
                return self._complete(request, existing, anchor_ts)

        body = _issue_body(request.body, anchor_permalink, request.request_id)
        try:
            issue = self.github.create_issue(request.title, body)
        except GitHubError as exc:
            self.store.mark_failed(request.request_id, str(exc))
            return Reply(f"Could not create issue: {exc}", "ephemeral")
        return self._complete(request, issue, anchor_ts)

    def _ensure_anchor(self, request: IssueRequest) -> tuple[str, str]:
        current = self.store.get(request.request_id) or request
        if current.anchor_ts and current.anchor_permalink:
            return current.anchor_ts, current.anchor_permalink
        if current.anchor_ts:
            permalink = self.messenger.permalink(request.channel_id, current.anchor_ts)
            self.store.update_anchor(
                request.request_id,
                anchor_ts=current.anchor_ts,
                anchor_permalink=permalink,
            )
            return current.anchor_ts, permalink
        ts = self.messenger.post(
            request.channel_id,
            f"Creating issue: {escape_mrkdwn(request.title)}",
        )
        self.store.update_anchor(request.request_id, anchor_ts=ts)
        permalink = self.messenger.permalink(request.channel_id, ts)
        self.store.update_anchor(
            request.request_id,
            anchor_ts=ts,
            anchor_permalink=permalink,
        )
        return ts, permalink

    def _complete(self, request: IssueRequest, issue: Issue, anchor_ts: str) -> Reply:
        self.store.complete_request(
            request.request_id,
            repo=request.repo,
            issue_number=issue.number,
            issue_url=issue.html_url,
            channel_id=request.channel_id,
            thread_ts=anchor_ts,
            user_id=request.user_id,
        )
        try:
            self.messenger.update(
                request.channel_id,
                anchor_ts,
                f"Issue #{issue.number} created: {issue.html_url}",
            )
        except SlackError:
            pass
        return Reply(
            f"Issue #{issue.number} created: {issue.html_url}",
            "ephemeral",
        )
