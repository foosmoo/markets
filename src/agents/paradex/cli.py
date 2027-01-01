"""CLI entry point for ``paradex-agent``."""

from __future__ import annotations

import argparse
import getpass
import json
import sys
from pathlib import Path
from typing import Any, Sequence

from agents.paradex import config as cfg
from agents.paradex import gate as gate_mod
from agents.paradex import session
from agents.paradex import tools as tools_mod
from paradex.credentials import (
    DEFAULT_AUTH_MODE,
    CredentialError,
    default_credentials_path,
)
from paradex.funds import FundError


def _prompt_secret(prompt: str) -> str:
    try:
        if not sys.stdin.isatty():
            return sys.stdin.readline().strip()
        return getpass.getpass(prompt)
    except EOFError as exc:
        raise cfg.AgentConfigError(
            "no API key provided and stdin is not interactive"
        ) from exc


def _add_global_options(
    parser: argparse.ArgumentParser, *, in_subcommand: bool = False
) -> None:
    suppress = argparse.SUPPRESS
    parser.add_argument(
        "--env",
        choices=cfg.VALID_ENVS,
        default=suppress if in_subcommand else None,
        help="Paradex environment (testnet, mainnet, nightly; default: testnet)",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=suppress if in_subcommand else None,
        help="path to paradex-agent config.toml",
    )
    parser.add_argument(
        "--credentials",
        type=Path,
        default=suppress if in_subcommand else None,
        help="path to Paradex credentials.json",
    )
    parser.add_argument(
        "--provider",
        choices=cfg.VALID_PROVIDERS,
        default=suppress if in_subcommand else None,
        help="override LLM provider",
    )
    parser.add_argument(
        "--model",
        default=suppress if in_subcommand else None,
        help="override LLM model identifier",
    )
    parser.add_argument(
        "--base-url",
        default=suppress if in_subcommand else None,
        help="override OpenAI-compatible base URL",
    )
    parser.add_argument(
        "--plan-only",
        action="store_true",
        default=suppress if in_subcommand else False,
        help="stop after read and plan tools without prompting or executing writes",
    )
    parser.add_argument(
        "--allow-mainnet",
        action="store_true",
        default=suppress if in_subcommand else False,
        help="allow mutating actions on Paradex mainnet after confirmation",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--interactive",
        action="store_const",
        const="interactive",
        dest="auth_mode",
        default=suppress if in_subcommand else None,
        help="use Paradex interactive auth mode",
    )
    mode.add_argument(
        "--pro",
        action="store_const",
        const="pro",
        dest="auth_mode",
        default=suppress if in_subcommand else None,
        help="use Paradex pro auth mode",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        dest="as_json",
        default=suppress if in_subcommand else False,
        help="emit machine-readable JSON output",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=suppress if in_subcommand else 30.0,
        help="HTTP timeout in seconds (default: 30)",
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="paradex-agent",
        description="Guarded CLI agent for Paradex workflows (limit-only, OS keyring).",
    )
    _add_global_options(parser)
    sub = parser.add_subparsers(dest="command", required=True)

    auth = sub.add_parser("auth", help="manage LLM provider config and OS keyring keys")
    _add_global_options(auth, in_subcommand=True)
    auth_sub = auth.add_subparsers(dest="auth_command", required=True)

    auth_set = auth_sub.add_parser(
        "set", help="save non-secret config and store API key in OS keyring"
    )
    _add_global_options(auth_set, in_subcommand=True)
    auth_set.add_argument("--no-key", action="store_true", help="skip API key prompt")

    auth_status = auth_sub.add_parser(
        "status", help="show provider config and keyring key status (masked)"
    )
    _add_global_options(auth_status, in_subcommand=True)
    auth_status.add_argument(
        "--check",
        action="store_true",
        help="verify model construction and key presence",
    )

    auth_clear = auth_sub.add_parser(
        "clear", help="remove stored LLM API key from OS keyring"
    )
    _add_global_options(auth_clear, in_subcommand=True)

    ask = sub.add_parser("ask", help="run a single natural-language prompt")
    _add_global_options(ask, in_subcommand=True)
    ask.add_argument("prompt", nargs="+", help="prompt text")

    chat = sub.add_parser("chat", help="start an interactive multi-turn REPL")
    _add_global_options(chat, in_subcommand=True)

    return parser


def _resolve_config(args: argparse.Namespace) -> tuple[Path, cfg.AgentConfig]:
    path = args.config or cfg.default_config_path()
    base = cfg.load_config(path)
    merged = cfg.AgentConfig(
        provider=args.provider or base.provider,
        model=args.model or base.model,
        base_url=args.base_url if args.base_url is not None else base.base_url,
        default_env=args.env or base.default_env,
        require_api_key=base.require_api_key,
    ).validate()
    return path, merged


def _emit(payload: dict[str, Any], message: str, *, as_json: bool) -> None:
    if as_json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(message)


def _cmd_auth(args: argparse.Namespace) -> int:
    path, agent_cfg = _resolve_config(args)
    if args.auth_command == "set":
        require_key = not bool(args.no_key)
        saved_cfg = cfg.AgentConfig(
            provider=agent_cfg.provider,
            model=agent_cfg.model,
            base_url=agent_cfg.base_url,
            default_env=agent_cfg.default_env,
            require_api_key=require_key,
        )
        secret: str | None = None
        if require_key:
            secret = _prompt_secret(
                f"Enter API key for {saved_cfg.provider} (stored in OS keyring {cfg.KEYRING_SERVICE}): "
            )
            cfg.save_api_key(saved_cfg.provider, secret)
        cfg.save_config(path, saved_cfg)
        masked = "****" if require_key else "(not set)"
        payload = {
            "config_path": str(path),
            "provider": saved_cfg.provider,
            "model": saved_cfg.model,
            "base_url": saved_cfg.base_url,
            "api_key_stored": require_key,
            "api_key_masked": masked,
        }
        _emit(
            payload,
            f"saved config to {path} (provider={saved_cfg.provider}, model={saved_cfg.model}, api_key={masked})",
            as_json=args.as_json,
        )
        return 0

    if args.auth_command == "clear":
        removed = cfg.clear_api_key(agent_cfg.provider)
        if removed:
            removed_flag = True
            message = f"removed key for {agent_cfg.provider}"
        else:
            removed_flag = False
            message = f"no stored key for {agent_cfg.provider}"
        payload = {"provider": agent_cfg.provider, "removed": removed_flag}
        _emit(payload, message, as_json=args.as_json)
        return 0

    # auth status
    key_val = cfg.load_api_key(
        agent_cfg.provider, required=bool(args.check and agent_cfg.require_api_key)
    )
    if key_val:
        key_status = "****"
        key_stored = True
    else:
        key_status = "(not set)"
        key_stored = False
    if agent_cfg.require_api_key:
        require_key = True
    else:
        require_key = False
    payload = {
        "config_path": str(path),
        "provider": agent_cfg.provider,
        "model": agent_cfg.model,
        "base_url": agent_cfg.base_url,
        "default_env": agent_cfg.default_env,
        "require_api_key": require_key,
        "keyring_service": cfg.KEYRING_SERVICE,
        "api_key_stored": key_stored,
        "api_key_masked": key_status,
    }
    if args.check:
        cfg.build_pydantic_model(agent_cfg, api_key=key_val)
    msg = "\n".join(
        [
            f"config          {path}",
            f"provider        {agent_cfg.provider}",
            f"model           {agent_cfg.model}",
            f"base_url        {agent_cfg.base_url or '(default)'}",
            f"default_env     {agent_cfg.default_env}",
            f"keyring         {cfg.KEYRING_SERVICE}",
            f"api_key         {key_status}",
        ]
    )
    _emit(payload, msg, as_json=args.as_json)
    return 0


def _normalise_argv(argv: Sequence[str]) -> list[str]:
    known = {"auth", "ask", "chat", "-h", "--help"}
    tokens = list(argv)
    if not tokens:
        return tokens
    idx = 0
    while idx < len(tokens):
        tok = tokens[idx]
        if tok in known:
            return tokens
        if tok in (
            "--env",
            "--config",
            "--credentials",
            "--provider",
            "--model",
            "--base-url",
            "--timeout",
        ):
            idx += 2
            continue
        if tok.startswith("--"):
            idx += 1
            continue
        # Shorthand: `paradex-agent "what is BTC funding?"` routes to `ask`.
        return [*tokens[:idx], "ask", *tokens[idx:]]
    return tokens


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    parser = build_parser()
    args = parser.parse_args(_normalise_argv(raw_argv))

    try:
        if args.command == "auth":
            return _cmd_auth(args)

        _, agent_cfg = _resolve_config(args)
        api_key = cfg.load_api_key(
            agent_cfg.provider, required=agent_cfg.require_api_key
        )
        model = cfg.build_pydantic_model(agent_cfg, api_key=api_key)
        env = args.env or agent_cfg.default_env
        creds_path = args.credentials or default_credentials_path()
        auth_mode = args.auth_mode or DEFAULT_AUTH_MODE
        secrets = (api_key,) if api_key else ()
        is_tty = bool(sys.stdin.isatty() and not args.as_json)

        def _make_deps() -> tools_mod.AgentDeps:
            return tools_mod.AgentDeps(
                env=env,
                credentials_path=creds_path,
                auth_mode=auth_mode,
                timeout=args.timeout,
                gate=gate_mod.TurnGateState(
                    env=env,
                    plan_only=bool(args.plan_only),
                    allow_mainnet=bool(args.allow_mainnet),
                ),
                is_tty=is_tty,
                prompt_fn=input if is_tty else None,
                secrets=secrets,
            )

        if args.command == "chat":
            return session.run_chat_repl(model=model, deps_factory=_make_deps)

        prompt_text = " ".join(args.prompt).strip()
        result = session.run_turn(prompt_text, model=model, deps=_make_deps())
        _emit(result.to_dict(), result.message, as_json=args.as_json)
        return result.exit_code
    except (
        cfg.AgentConfigError,
        gate_mod.GateError,
        CredentialError,
        FundError,
        ValueError,
    ) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


__all__ = ["build_parser", "main"]
