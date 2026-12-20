"""Read-only health checks for the Slack bot."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Mapping

from clients.slack_bot.commands import Reply
from clients.slack_bot.formatting import escape_mrkdwn
from clients.slack_bot.harness import HarnessError
from clients.slack_bot.job_store import ACTIVE_STATES
from clients.slack_bot.secrets import CREDENTIAL_ACCOUNTS

DEFAULT_WORKER_STALE_SECONDS = 30


@dataclass(frozen=True)
class HealthComponent:
    name: str
    ok: bool
    detail: str


@dataclass(frozen=True)
class HealthReport:
    components: tuple[HealthComponent, ...]

    @property
    def ok(self) -> bool:
        return all(component.ok for component in self.components)

    def render(self) -> str:
        state = "ok" if self.ok else "degraded"
        lines = [f"*Markets bot health: {state}*"]
        for component in self.components:
            status = "ok" if component.ok else "unavailable"
            detail = escape_mrkdwn(component.detail)
            lines.append(f"- {component.name}: {status} ({detail})")
        return "\n".join(lines)


class WorkerMonitor:
    def __init__(
        self,
        *,
        stale_after: timedelta = timedelta(seconds=DEFAULT_WORKER_STALE_SECONDS),
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.stale_after = stale_after
        self.now = now or (lambda: datetime.now(timezone.utc))
        self._last_tick: datetime | None = None
        self._last_failure: str | None = None

    def started(self) -> None:
        self._last_tick = self.now()
        self._last_failure = None

    def tick(self) -> None:
        self._last_tick = self.now()
        self._last_failure = None

    def failure(self, exc: BaseException) -> None:
        self._last_tick = self.now()
        self._last_failure = type(exc).__name__

    def check(self) -> HealthComponent:
        if self._last_tick is None:
            return HealthComponent("Worker", False, "not started")
        age = (self.now() - self._last_tick).total_seconds()
        if age > self.stale_after.total_seconds():
            return HealthComponent("Worker", False, f"no tick for {int(age)}s")
        if self._last_failure is not None:
            return HealthComponent(
                "Worker",
                False,
                f"last tick failed ({self._last_failure})",
            )
        return HealthComponent("Worker", True, f"last tick {max(0, int(age))}s ago")


class HealthChecker:
    def __init__(
        self,
        config,
        store,
        *,
        opencode_probe: Callable[[], str | None],
        worker: WorkerMonitor,
        credentials_probe: Callable[[], Mapping[str, bool]],
    ) -> None:
        self.config = config
        self.store = store
        self.opencode_probe = opencode_probe
        self.worker = worker
        self.credentials_probe = credentials_probe

    def check(self) -> Reply:
        components = (
            HealthComponent("Bot", True, f"repo {self.config.repo}"),
            self._worker(),
            self._store(),
            self._opencode(),
            self._credentials(),
        )
        report = HealthReport(components)
        return Reply(report.render(), "ephemeral")

    def _worker(self) -> HealthComponent:
        try:
            return self.worker.check()
        except Exception as exc:
            return HealthComponent("Worker", False, type(exc).__name__)

    def _store(self) -> HealthComponent:
        try:
            counts = self.store.state_counts()
        except Exception as exc:
            return HealthComponent("Job store", False, type(exc).__name__)
        queued = int(counts.get("queued", 0))
        active = sum(int(counts.get(state, 0)) for state in ACTIVE_STATES)
        return HealthComponent("Job store", True, f"queued {queued}, active {active}")

    def _opencode(self) -> HealthComponent:
        try:
            version = self.opencode_probe()
        except HarnessError as exc:
            return HealthComponent("OpenCode", False, str(exc))
        except Exception as exc:
            return HealthComponent("OpenCode", False, type(exc).__name__)
        if version:
            return HealthComponent("OpenCode", True, f"version {version}")
        return HealthComponent("OpenCode", True, "reachable")

    def _credentials(self) -> HealthComponent:
        try:
            presence = self.credentials_probe()
        except Exception as exc:
            return HealthComponent("Credentials", False, type(exc).__name__)
        missing = [
            account
            for account in CREDENTIAL_ACCOUNTS
            if not bool(presence.get(account, False))
        ]
        if missing:
            return HealthComponent(
                "Credentials",
                False,
                f"missing {', '.join(missing)}",
            )
        present_count = len(CREDENTIAL_ACCOUNTS)
        return HealthComponent(
            "Credentials",
            True,
            f"{present_count} of {present_count} present",
        )
