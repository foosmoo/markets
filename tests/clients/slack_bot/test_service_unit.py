from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEPLOY = ROOT / "src" / "clients" / "slack_bot" / "deploy"
UNIT = DEPLOY / "markets-bot.service"
OPENCODE_UNIT = DEPLOY / "opencode.service"
OPENCODE_SCRIPT = DEPLOY / "opencode-service.sh"
GH_SCRIPT = DEPLOY / "gh-with-credentials.sh"
RUNBOOK = ROOT / "docs" / "runbooks" / "slack-bot.md"


def test_systemd_unit_and_runbook_contract() -> None:
    unit = UNIT.read_text()
    assert "User=foo" in unit
    assert "WorkingDirectory=/home/foo/devel/markets" in unit
    assert "ExecStart=/home/foo/devel/markets/.venv/bin/markets-bot serve" in unit
    assert "After=network-online.target opencode.service" in unit
    assert (
        "LoadCredentialEncrypted=slack-bot-token:/etc/markets-bot/slack-bot-token.cred"
        in unit
    )
    assert (
        "LoadCredentialEncrypted=slack-app-token:/etc/markets-bot/slack-app-token.cred"
        in unit
    )
    assert (
        "LoadCredentialEncrypted=github-token:/etc/markets-bot/github-token.cred"
        in unit
    )
    assert "Restart=on-failure" in unit
    assert "RestartSec=5" in unit
    assert "WantedBy=multi-user.target" in unit

    opencode = OPENCODE_UNIT.read_text()
    assert "User=foo" in opencode
    assert (
        "LoadCredentialEncrypted=github-token:/etc/markets-bot/github-token.cred"
        in opencode
    )
    assert (
        "LoadCredentialEncrypted=opencode-password:/etc/markets-bot/opencode-password.cred"
        in opencode
    )
    assert f"ExecStart={OPENCODE_SCRIPT}" in opencode
    assert "Restart=on-failure" in opencode
    assert "WantedBy=multi-user.target" in opencode

    runbook = RUNBOOK.read_text()
    for expected in (
        "systemd-creds encrypt",
        "sudo systemctl enable --now opencode.service markets-bot.service",
        "journalctl -u markets-bot.service",
        "sudo systemctl restart markets-bot.service",
        "make install",
        "git pull --ff-only origin develop",
        "/etc/markets-bot",
    ):
        assert expected in runbook
    assert "\u2014" not in runbook


def test_opencode_service_script_exports_credentials(tmp_path: Path) -> None:
    credentials = tmp_path / "credentials"
    credentials.mkdir()
    (credentials / "github-token").write_text("gh-test-token")
    (credentials / "opencode-password").write_text("opencode-pass")
    fake = tmp_path / "opencode"
    fake.write_text(
        '#!/bin/sh\nprintf "%s|%s|%s\\n" "$GH_TOKEN" "$OPENCODE_SERVER_PASSWORD" "$*"\n'
    )
    fake.chmod(0o755)
    env = {
        **os.environ,
        "CREDENTIALS_DIRECTORY": str(credentials),
        "OPENCODE_BIN": str(fake),
    }

    result = subprocess.run(
        [str(OPENCODE_SCRIPT)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip() == "gh-test-token|opencode-pass|serve --service"
    assert os.access(OPENCODE_SCRIPT, os.X_OK)


def test_gh_wrapper_reads_credential_when_env_missing(tmp_path: Path) -> None:
    credential = tmp_path / "github-token"
    credential.write_text("gh-wrapper-token")
    fake_gh = tmp_path / "gh"
    fake_gh.write_text('#!/bin/sh\nprintf "%s|%s\\n" "${GH_TOKEN:-}" "$*"\n')
    fake_gh.chmod(0o755)
    env = {
        **os.environ,
        "GH_TOKEN": "",
        "MARKETS_GH_CREDENTIAL_FILE": str(credential),
        "MARKETS_REAL_GH": str(fake_gh),
    }

    result = subprocess.run(
        [str(GH_SCRIPT), "auth", "status"],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.strip() == "gh-wrapper-token|auth status"
    assert os.access(GH_SCRIPT, os.X_OK)
