from __future__ import annotations

import pytest

from clients.slack_bot.cli import main


def test_cli_help(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["--help"])
    assert exc.value.code == 0
    out = capsys.readouterr().out
    assert "markets-bot" in out
    assert "serve" in out
