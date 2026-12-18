"""Console entry point for the Slack bot."""

from __future__ import annotations

import argparse
import sys

from clients.slack_bot.app import serve
from clients.slack_bot.config import ConfigError
from clients.slack_bot.harness import HarnessError
from clients.slack_bot.secrets import SecretsError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="markets-bot",
        description="Read-only Slack status bot for the markets repo.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("serve", help="Run the Slack Socket Mode bot")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "serve":
        try:
            serve()
        except (ConfigError, SecretsError, HarnessError) as exc:
            print(f"markets-bot: {exc}", file=sys.stderr)
            return 1
    return 0
