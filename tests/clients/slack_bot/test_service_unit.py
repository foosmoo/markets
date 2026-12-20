from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
UNIT = ROOT / "src" / "clients" / "slack_bot" / "deploy" / "markets-bot.service"
RUNBOOK = ROOT / "docs" / "runbooks" / "slack-bot.md"


def test_systemd_unit_and_runbook_contract() -> None:
    unit = UNIT.read_text()
    assert "WorkingDirectory=%h/devel/markets" in unit
    assert "ExecStart=%h/devel/markets/.venv/bin/markets-bot serve" in unit
    assert "Restart=on-failure" in unit
    assert "RestartSec=5" in unit
    assert "WantedBy=default.target" in unit
    assert "Environment=DBUS_SESSION_BUS_ADDRESS=unix:path=%t/bus" in unit

    runbook = RUNBOOK.read_text()
    for expected in (
        "loginctl enable-linger",
        "systemctl --user enable --now markets-bot.service",
        "journalctl --user -u markets-bot.service",
        "systemctl --user restart markets-bot.service",
        "make install",
        "git pull --ff-only origin develop",
        "Linger=yes",
    ):
        assert expected in runbook
    assert "\u2014" not in runbook
