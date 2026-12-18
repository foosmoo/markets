"""``python -m clients.slack_bot`` entry point."""

from __future__ import annotations

from clients.slack_bot.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
