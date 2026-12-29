"""Authentication and local credential-store commands for the Paradex CLI."""

from __future__ import annotations

import argparse
from dataclasses import replace
import getpass
import sys
from pathlib import Path
from typing import Any

from paradex.credentials import (
    KEYRING_SERVICE,
    SIGNER_RECOVERY_REMINDER,
    Credential,
    CredentialError,
    clear_all,
    clear_credential,
    clear_main_signer,
    credential_file_warning,
    credential_store_status,
    file_mode,
    load_credential,
    mask_private_key,
    migrate_store,
    parse_env_file,
    save_credential,
    save_subkey_credential,
)
from paradex.formatting import Context, Output, _api
from paradex.subkeys import derive_public_key


def _cli() -> Any:
    from paradex import cli

    return cli


def _load_credential(ctx: Context) -> Credential:
    warning = credential_file_warning(ctx.credentials_path)
    if warning:
        print(f"warning: {warning}", file=sys.stderr)
    return replace(
        load_credential(ctx.credentials_path, ctx.env), auth_mode=ctx.auth_mode
    )


def cmd_auth_set(ctx: Context, args: argparse.Namespace) -> Output:
    private_key = args.private_key
    if not private_key:
        try:
            private_key = getpass.getpass("L2 private key (input hidden): ")
        except EOFError as exc:
            raise CredentialError(
                "no private key provided and stdin is not interactive"
            ) from exc
    if not private_key.strip():
        raise CredentialError("no private key provided")

    is_subkey = bool(getattr(args, "subkey", False))
    active_subkey_pub: str | None = None
    saved_l1_address: str | None = None
    if is_subkey:
        subkey_pub = derive_public_key(private_key)
        save_subkey_credential(
            ctx.credentials_path,
            ctx.env,
            public_key=subkey_pub,
            private_key=private_key,
            activate=True,
            l2_address=args.address,
            l1_address=getattr(args, "l1_address", None),
            force=args.force,
        )
        credential = load_credential(ctx.credentials_path, ctx.env)
        saved_l1_address = credential.l1_address
        active_subkey_pub = subkey_pub
    else:
        subkey_pub = None
        credential = Credential(
            l2_address=args.address,
            l2_private_key=private_key,
            l1_address=getattr(args, "l1_address", None),
        )
        save_credential(ctx.credentials_path, ctx.env, credential, force=args.force)
        post_status = credential_store_status(ctx.credentials_path, ctx.env)
        saved_l1_address = credential.l1_address or post_status["l1_address"]
        active_subkey_pub = post_status["subkey_public_key"]

    verified = False
    account: str | None = None
    if args.check:
        try:
            client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
            summary = _api(client).fetch_account_summary()
            verified = True
            account = summary.account
        except Exception as exc:  # noqa: BLE001 - surface the API error verbatim
            raise CredentialError(
                f"saved to {ctx.credentials_path}, but the auth check failed: {exc}"
            ) from exc

    key_type = "subkey" if is_subkey else "main"
    lines = [
        f"Saved {ctx.env} {key_type} credentials to {ctx.credentials_path}",
        f"  l2_address:     {credential.l2_address}",
        f"  key_type:       {key_type}" + (f" ({subkey_pub})" if subkey_pub else ""),
        f"  l2_private_key: {mask_private_key(credential.l2_private_key)}",
        f"  secret_storage: keyring ({KEYRING_SERVICE})",
    ]
    if not is_subkey and active_subkey_pub:
        lines.append(
            f"  active_key:     subkey ({active_subkey_pub}) (preserved for trading)"
        )
    if saved_l1_address:
        lines.append(f"  l1_address:     {saved_l1_address}")
    if args.check:
        lines.append(f"  auth check:     OK (account {account})")

    data: dict[str, Any] = {
        "environment": ctx.env,
        "credentials_path": str(ctx.credentials_path),
        "l2_address": credential.l2_address,
        "l1_address": saved_l1_address,
        "key_type": key_type,
        "subkey_public_key": subkey_pub,
        "secret_storage": "keyring",
        "verified": verified,
        "account": account,
    }
    if not is_subkey and active_subkey_pub:
        data["active_subkey_public_key"] = active_subkey_pub

    return Output(
        data=data,
        message="\n".join(lines),
    )


def cmd_auth_status(ctx: Context, args: argparse.Namespace) -> Output:
    status_info = credential_store_status(ctx.credentials_path, ctx.env)
    raw_credential = status_info["credential"]
    if args.check and raw_credential is None:
        raw_credential = load_credential(ctx.credentials_path, ctx.env)
    credential = (
        replace(raw_credential, auth_mode=ctx.auth_mode)
        if raw_credential is not None
        else None
    )
    l2_address = credential.l2_address if credential else status_info["l2_address"]
    l1_address = credential.l1_address if credential else status_info["l1_address"]
    masked_key = (
        mask_private_key(credential.l2_private_key)
        if credential is not None
        else "(not in keyring)"
    )
    key_type = status_info["key_type"]
    subkey_pub = status_info["subkey_public_key"]
    stored_subkeys = status_info["stored_subkeys"]
    main_key_stored = status_info["main_key_stored"]
    warning = credential_file_warning(ctx.credentials_path)
    mode = file_mode(ctx.credentials_path)

    key_type_line = f"{key_type} ({subkey_pub})" if subkey_pub else key_type
    lines = [
        f"credentials:    {ctx.credentials_path}",
        f"environment:    {ctx.env}",
        f"l2_address:     {l2_address}",
        f"l1_address:     {l1_address or '(not set)'}",
        f"key_type:       {key_type_line}",
        f"token_usage:    {ctx.auth_mode}",
        f"main_key:       {'stored in keyring' if main_key_stored else 'not in keyring'}",
        f"l2_private_key: {masked_key}",
        f"secret_storage: keyring ({KEYRING_SERVICE})",
        f"file_mode:      {mode}",
    ]
    if stored_subkeys:
        lines.append(f"stored_subkeys: {', '.join(stored_subkeys)}")
    if warning:
        lines.append(f"warning:        {warning}")

    verified: bool | None = None
    account: str | None = None
    check_error: str | None = None
    if args.check:
        try:
            client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
            summary = _api(client).fetch_account_summary()
            verified = True
            account = summary.account
            lines.append(
                f"auth check:     OK (account {account}, token_usage {ctx.auth_mode})"
            )
        except Exception as exc:  # noqa: BLE001 - report the failure in the status block
            verified = False
            check_error = str(exc)
            lines.append(f"auth check:     FAILED ({check_error})")

    return Output(
        data={
            "environment": ctx.env,
            "credentials_path": str(ctx.credentials_path),
            "l2_address": l2_address,
            "l1_address": l1_address,
            "key_type": key_type,
            "subkey_public_key": subkey_pub,
            "token_usage": ctx.auth_mode,
            "main_key_stored": main_key_stored,
            "stored_subkeys": stored_subkeys,
            "l2_private_key": masked_key,
            "secret_storage": "keyring",
            "file_mode": mode,
            "insecure": warning is not None,
            "verified": verified,
            "account": account,
            "check_error": check_error,
        },
        message="\n".join(lines),
        exit_code=0 if verified is not False else 1,
    )


def cmd_auth_import(ctx: Context, args: argparse.Namespace) -> Output:
    """Move credentials out of a dotenv file into the store."""
    source = Path(args.source).expanduser()
    fields = parse_env_file(source)

    # A file may hold only some fields (e.g. a mainnet .env with just the L1
    # address), so merge with whatever is already stored for this environment.
    try:
        existing = load_credential(ctx.credentials_path, ctx.env)
    except CredentialError:
        existing = None

    def field(name: str) -> str | None:
        value = fields.get(name)
        if value:
            return value
        return getattr(existing, name) if existing else None

    missing = [name for name in ("l2_address", "l2_private_key") if not field(name)]
    if missing:
        raise CredentialError(
            f"{source}: missing {', '.join(missing)} and no stored {ctx.env} credential to merge with. "
            f"Store one first with `paradex --env {ctx.env} auth set --address 0x...`"
        )

    credential = Credential(
        l2_address=field("l2_address"),
        l2_private_key=field("l2_private_key"),
        l1_address=field("l1_address"),
    )
    save_credential(ctx.credentials_path, ctx.env, credential, force=args.force)

    lines = [
        f"Imported into {ctx.credentials_path} for {ctx.env}",
        f"  from:           {source}",
        f"  fields found:   {', '.join(sorted(fields))}",
        f"  l2_address:     {credential.l2_address}",
        f"  l1_address:     {credential.l1_address or '(not set)'}",
        f"  l2_private_key: {mask_private_key(credential.l2_private_key)}",
        f"  secret_storage: keyring ({KEYRING_SERVICE})",
    ]
    source_mode = file_mode(source)
    if source_mode and source_mode != "-rw-------":
        lines.append(
            f"  warning:        {source} has mode {source_mode} and holds a key; "
            "the import has succeeded, so chmod 600 it or delete it"
        )
    return Output(
        data={
            "environment": ctx.env,
            "credentials_path": str(ctx.credentials_path),
            "source": str(source),
            "fields": sorted(fields),
            "l2_address": credential.l2_address,
            "l1_address": credential.l1_address,
            "secret_storage": "keyring",
        },
        message="\n".join(lines),
    )


def cmd_auth_clear(ctx: Context, args: argparse.Namespace) -> Output:
    target = args.clear_target
    if target == "signer":
        report = clear_main_signer(
            ctx.credentials_path,
            ctx.env,
            force=bool(getattr(args, "force", False)),
        )
        if report["cleared"]:
            message = (
                f"Cleared {ctx.env} main signer ({report['l2_address']}) from OS keyring "
                f"({KEYRING_SERVICE})\n{SIGNER_RECOVERY_REMINDER}"
            )
        else:
            message = (
                f"{ctx.env} main signer ({report['l2_address']}) is already absent "
                f"from OS keyring ({KEYRING_SERVICE})"
            )
        return Output(
            data={
                "credentials_path": str(ctx.credentials_path),
                "target": "signer",
                **report,
            },
            message=message,
        )

    if target == "all":
        removed = clear_all(ctx.credentials_path)
        message = (
            f"Deleted {ctx.credentials_path}"
            if removed
            else f"No credential file at {ctx.credentials_path}"
        )
        return Output(
            data={
                "credentials_path": str(ctx.credentials_path),
                "target": "all",
                "cleared": removed,
                "all": True,
            },
            message=message,
        )

    if target == "env":
        deleted = clear_credential(ctx.credentials_path, ctx.env)
        message = (
            f"Deleted {ctx.credentials_path} (no environments left)"
            if deleted
            else f"Removed {ctx.env} credentials from {ctx.credentials_path}"
        )
        return Output(
            data={
                "credentials_path": str(ctx.credentials_path),
                "target": "env",
                "environment": ctx.env,
                "cleared": True,
                "all": False,
            },
            message=message,
        )

    raise ValueError(f"unknown clear target {target!r}; expected signer, env, or all")


def cmd_auth_migrate(ctx: Context, args: argparse.Namespace) -> Output:
    report = migrate_store(ctx.credentials_path, dry_run=args.dry_run)
    status = report["status"]
    path = ctx.credentials_path

    if status == "absent":
        return Output(
            data=report, message=f"No credential file at {path}; nothing to migrate"
        )
    if status == "current":
        return Output(
            data=report,
            message=f"{path} is already in the current format; nothing to migrate",
        )

    details: list[str] = []
    if report["changes"]:
        details.append(
            ", ".join(
                f"{change['from']} -> {change['to']}" for change in report["changes"]
            )
        )
    migrated = report.get("migrated_keys") or []
    if migrated:
        details.append(f"keys to OS keyring ({', '.join(migrated)})")
    summary = "; ".join(details) or "bumped format version"
    if status == "would-migrate":
        return Output(
            data=report,
            message=f"Would rewrite {path}: {summary} (dry run; nothing written)",
        )
    return Output(data=report, message=f"Rewrote {path}: {summary}")


__all__ = [
    "_load_credential",
    "cmd_auth_clear",
    "cmd_auth_import",
    "cmd_auth_migrate",
    "cmd_auth_set",
    "cmd_auth_status",
]
