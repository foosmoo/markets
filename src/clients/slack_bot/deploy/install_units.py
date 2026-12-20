#!/usr/bin/env python3
"""Render and install the Slack bot systemd units from a small local config."""

from __future__ import annotations

import argparse
import os
import re
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

REQUIRED_FIELDS = (
    "user",
    "group",
    "home",
    "repo_path",
    "opencode_bin",
    "credential_dir",
)
PATH_FIELDS = ("home", "repo_path", "opencode_bin", "credential_dir")
PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+)\s*\}\}")
TEMPLATES = {
    "markets-bot.service": "markets-bot.service.in",
    "opencode.service": "opencode.service.in",
}


class ConfigError(Exception):
    """Raised when the service config is missing or invalid."""


@dataclass(frozen=True)
class ServiceConfig:
    user: str
    group: str
    home: str
    repo_path: str
    opencode_bin: str
    credential_dir: str

    def values(self) -> dict[str, str]:
        return {
            "user": self.user,
            "group": self.group,
            "home": self.home,
            "repo_path": self.repo_path,
            "opencode_bin": self.opencode_bin,
            "credential_dir": self.credential_dir,
        }


def load_config(path: Path) -> ServiceConfig:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ConfigError(f"Cannot read service config {path}: {exc}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"Invalid TOML in {path}: {exc}") from exc
    service = data.get("service")
    if not isinstance(service, dict):
        raise ConfigError(f"{path}: missing [service] table")
    values: dict[str, str] = {}
    source = str(path)
    for field in REQUIRED_FIELDS:
        value = service.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"{source}: service.{field} must be a non-empty string")
        value = value.strip()
        if field in PATH_FIELDS:
            if not Path(value).is_absolute():
                raise ConfigError(f"{source}: service.{field} must be an absolute path")
            value = value.rstrip("/") or "/"
        values[field] = value
    return ServiceConfig(**values)


def render_template(text: str, values: dict[str, str]) -> str:
    def replace(match: re.Match[str]) -> str:
        key = match.group(1)
        if key not in values:
            raise ConfigError(f"Unknown template placeholder: {key}")
        return values[key]

    rendered = PLACEHOLDER.sub(replace, text)
    if "{{" in rendered or "}}" in rendered:
        raise ConfigError("Unresolved template placeholder")
    return rendered


def render_units(
    config: ServiceConfig, template_dir: Path | None = None
) -> dict[str, str]:
    directory = template_dir or Path(__file__).parent
    rendered: dict[str, str] = {}
    for unit_name, template_name in TEMPLATES.items():
        template = (directory / template_name).read_text(encoding="utf-8")
        rendered[unit_name] = render_template(template, config.values())
    return rendered


def install_units(
    config: ServiceConfig,
    *,
    unit_dir: Path,
    bin_dir: Path,
    install_gh_wrapper: bool = True,
) -> list[Path]:
    units = render_units(config)
    unit_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, content in units.items():
        path = unit_dir / name
        if path.is_symlink():
            path.unlink()
        path.write_text(content, encoding="utf-8")
        path.chmod(0o644)
        written.append(path)
    if install_gh_wrapper:
        target = (
            Path(config.repo_path)
            / "src"
            / "clients"
            / "slack_bot"
            / "deploy"
            / "gh-with-credentials.sh"
        )
        if not target.is_file():
            raise ConfigError(f"Missing gh wrapper script: {target}")
        bin_dir.mkdir(parents=True, exist_ok=True)
        link = bin_dir / "gh"
        if link.exists() and not link.is_symlink():
            raise ConfigError(f"Refusing to replace non-symlink gh file: {link}")
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(target)
        written.append(link)
    return written


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Render and install systemd units from a service config.",
    )
    parser.add_argument(
        "--config",
        default="~/.config/markets-bot/service.toml",
        help="service TOML config path",
    )
    parser.add_argument(
        "--unit-dir",
        default="/etc/systemd/system",
        help="output directory for rendered unit files",
    )
    parser.add_argument(
        "--bin-dir",
        default="/usr/local/bin",
        help="directory for the gh wrapper symlink",
    )
    parser.add_argument(
        "--no-gh-wrapper",
        action="store_true",
        help="do not install the /usr/local/bin/gh symlink",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="validate and print target paths without writing files",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config_path = Path(os.path.expanduser(args.config))
        config = load_config(config_path)
        unit_dir = Path(args.unit_dir)
        bin_dir = Path(args.bin_dir)
        if args.dry_run:
            units = render_units(config)
            for name in units:
                print(unit_dir / name)
            if not args.no_gh_wrapper:
                print(bin_dir / "gh")
            return 0
        written = install_units(
            config,
            unit_dir=unit_dir,
            bin_dir=bin_dir,
            install_gh_wrapper=not args.no_gh_wrapper,
        )
    except ConfigError as exc:
        print(f"install_units: {exc}", file=sys.stderr)
        return 1
    for path in written:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
