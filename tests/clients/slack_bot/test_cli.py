from __future__ import annotations

import pytest

from clients.slack_bot.cli import main
from clients.slack_bot.config import ConfigError
from clients.slack_bot.harness import HarnessError
from clients.slack_bot.secrets import SecretsError


def test_cli_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "markets-bot" in out
    assert "serve" in out


def test_cli_serve_harness_error_is_clean(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    message = "Cannot read OpenCode service file /tmp/service.json."

    def fail() -> None:
        raise HarnessError(message)

    monkeypatch.setattr("clients.slack_bot.cli.serve", fail)

    assert main(["serve"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"markets-bot: {message}\n"
    assert "Traceback" not in captured.err


@pytest.mark.parametrize(
    "error",
    [ConfigError("Cannot read config file"), SecretsError("Missing token")],
)
def test_cli_serve_existing_errors_stay_clean(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    error: Exception,
) -> None:
    def fail() -> None:
        raise error

    monkeypatch.setattr("clients.slack_bot.cli.serve", fail)

    assert main(["serve"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err == f"markets-bot: {error}\n"
    assert "Traceback" not in captured.err
