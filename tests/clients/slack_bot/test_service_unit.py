from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from clients.slack_bot.deploy import install_units as installer

ROOT = Path(__file__).resolve().parents[3]
DEPLOY = ROOT / "src" / "clients" / "slack_bot" / "deploy"
OPENCODE_SCRIPT = DEPLOY / "opencode-service.sh"
GH_SCRIPT = DEPLOY / "gh-with-credentials.sh"
RUNBOOK = ROOT / "docs" / "runbooks" / "slack-bot.md"


def write_config(
    tmp_path: Path,
    *,
    user: str = "alice",
    repo_path: str | None = None,
) -> Path:
    path = tmp_path / "service.toml"
    repo = repo_path or f"/srv/{user}/markets"
    path.write_text(
        "[service]\n"
        f'user = "{user}"\n'
        f'group = "{user}"\n'
        f'home = "/home/{user}"\n'
        f'repo_path = "{repo}"\n'
        f'opencode_bin = "/opt/{user}/opencode"\n'
        'credential_dir = "/etc/markets-bot"\n'
    )
    return path


def test_systemd_templates_and_runbook_contract() -> None:
    markets_template = (DEPLOY / "markets-bot.service.in").read_text()
    assert "User={{user}}" in markets_template
    assert "WorkingDirectory={{repo_path}}" in markets_template
    assert (
        "LoadCredentialEncrypted=github-token:{{credential_dir}}/github-token.cred"
        in markets_template
    )
    assert "Restart=on-failure" in markets_template
    assert "WantedBy=multi-user.target" in markets_template

    opencode_template = (DEPLOY / "opencode.service.in").read_text()
    assert "User={{user}}" in opencode_template
    assert "Environment=OPENCODE_BIN={{opencode_bin}}" in opencode_template
    assert (
        "LoadCredentialEncrypted=opencode-password:{{credential_dir}}/opencode-password.cred"
        in opencode_template
    )
    assert "Restart=on-failure" in opencode_template

    runbook = RUNBOOK.read_text()
    for expected in (
        "service.example.toml",
        "install_units.py",
        "systemd-creds encrypt",
        "sudo systemctl enable --now opencode.service markets-bot.service",
        "journalctl -u markets-bot.service",
        "sudo systemctl restart markets-bot.service",
        "git pull --ff-only origin develop",
        "/etc/markets-bot",
    ):
        assert expected in runbook
    assert "\u2014" not in runbook
    for text in (
        markets_template,
        opencode_template,
        (DEPLOY / "service.example.toml").read_text(),
        (DEPLOY / "opencode-service.sh").read_text(),
        (DEPLOY / "gh-with-credentials.sh").read_text(),
        runbook,
    ):
        assert "boxmine" not in text.lower()
        assert "/home/foo" not in text


def test_service_config_rendering_and_install(tmp_path: Path) -> None:
    config_path = write_config(tmp_path, user="alice")
    config = installer.load_config(config_path)

    units = installer.render_units(config)
    markets = units["markets-bot.service"]
    assert "User=alice" in markets
    assert "Group=alice" in markets
    assert "WorkingDirectory=/srv/alice/markets" in markets
    assert "Environment=HOME=/home/alice" in markets
    assert (
        "LoadCredentialEncrypted=slack-bot-token:/etc/markets-bot/slack-bot-token.cred"
        in markets
    )
    assert "{{" not in markets

    opencode = units["opencode.service"]
    assert "Environment=OPENCODE_BIN=/opt/alice/opencode" in opencode
    assert (
        "ExecStart=/srv/alice/markets/src/clients/slack_bot/deploy/opencode-service.sh"
        in opencode
    )
    assert "{{" not in opencode

    repo = tmp_path / "repo"
    wrapper = (
        repo / "src" / "clients" / "slack_bot" / "deploy" / "gh-with-credentials.sh"
    )
    wrapper.parent.mkdir(parents=True, exist_ok=True)
    wrapper.write_text("#!/bin/sh\n")
    config_path = write_config(tmp_path, user="alice", repo_path=str(repo))
    unit_dir = tmp_path / "systemd"
    bin_dir = tmp_path / "bin"
    unit_dir.mkdir()
    (unit_dir / "markets-bot.service").symlink_to(wrapper)
    assert (
        installer.main(
            [
                "--config",
                str(config_path),
                "--unit-dir",
                str(unit_dir),
                "--bin-dir",
                str(bin_dir),
            ]
        )
        == 0
    )
    assert (unit_dir / "markets-bot.service").is_file()
    assert not (unit_dir / "markets-bot.service").is_symlink()
    assert (unit_dir / "opencode.service").is_file()
    assert (bin_dir / "gh").is_symlink()
    assert (bin_dir / "gh").resolve() == wrapper.resolve()


def test_service_config_validation_errors(tmp_path: Path) -> None:
    path = tmp_path / "service.toml"
    path.write_text('[service]\nuser = "alice"\n')
    with pytest.raises(installer.ConfigError, match="group"):
        installer.load_config(path)

    path.write_text(
        "[service]\n"
        'user = "alice"\n'
        'group = "alice"\n'
        'home = "relative/home"\n'
        'repo_path = "/srv/alice/markets"\n'
        'opencode_bin = "/opt/opencode"\n'
        'credential_dir = "/etc/markets-bot"\n'
    )
    with pytest.raises(installer.ConfigError, match="home"):
        installer.load_config(path)

    path.write_text(
        "[service]\n"
        'user = "alice"\n'
        'group = "alice"\n'
        'home = "/home/alice"\n'
        'repo_path = "/srv/alice/markets"\n'
        'opencode_bin = "/opt/opencode"\n'
        'credential_dir = "/etc/markets-bot"\n'
    )
    with pytest.raises(installer.ConfigError, match="Missing gh wrapper"):
        installer.install_units(
            installer.load_config(path),
            unit_dir=tmp_path / "units",
            bin_dir=tmp_path / "bin",
        )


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
