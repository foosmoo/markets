"""CLI subcommands and parsers for Paradex trading subkey lifecycle management."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from typing import Any, Callable

import httpx

from paradex.client import key_kind
from paradex.cmd_auth import _load_credential
from paradex.credentials import (
    KEYRING_SERVICE,
    SIGNER_RECOVERY_REMINDER,
    Credential,
    CredentialError,
    canonical_hex,
    credential_file_warning,
    keyring_available,
    load_main_credential,
    mask_private_key,
    remove_subkey_credential,
    save_subkey_credential,
    use_subkey,
)
from paradex.formatting import (
    Context,
    Output,
    _api,
    fmt_ts,
    format_key_values,
    format_table,
)
from paradex.subkeys import (
    build_create_subkey_payload,
    generate_subkey_pair,
    validate_cidrs,
)


AUTH_KEY_KINDS: tuple[str, ...] = ("all", "subkey", "jwt", "api_key")
SUBKEY_AUDIT_FIELDS: tuple[str, ...] = (
    "account_id",
    "allowed_cidrs",
    "created_at",
    "id",
    "name",
    "public_key",
    "revoked_at",
    "state",
    "updated_at",
)
TOKEN_AUDIT_FIELDS: tuple[str, ...] = (
    "allowed_cidrs",
    "created_at",
    "expiry_at",
    "kind",
    "last_updated_at",
    "lookup_id",
    "name",
    "revoked_at",
    "token_id",
)


def _cli() -> Any:
    from paradex import cli

    return cli


def _now_ms() -> int:
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def _ts_to_ms(value: Any) -> int | None:
    if value in (None, "", 0, "0"):
        return None
    try:
        raw = int(value)
    except TypeError, ValueError:
        return None
    if raw <= 0:
        return None
    if raw >= 10**15:
        return raw // 1_000_000
    if raw >= 10**11:
        return raw
    return raw * 1_000


def _fmt_subkey_ts(value: Any) -> str:
    ms = _ts_to_ms(value)
    if ms is None:
        return "-" if value in (None, "", 0, "0") else str(value)
    return fmt_ts(ms)


def _safe_canonical_pk(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return canonical_hex(value, "public_key")
    except CredentialError:
        return value.strip().lower()


def _load_main_client(ctx: Context) -> tuple[Credential, Any]:
    import sys

    warning = credential_file_warning(ctx.credentials_path)
    if warning:
        print(f"warning: {warning}", file=sys.stderr)
    main_cred = load_main_credential(ctx.credentials_path, ctx.env)
    client = _cli().make_authenticated_client(ctx.env, main_cred, ctx.timeout)
    if key_kind(client, main_cred) == "subkey":
        raise CredentialError(
            "stored main credential resolves as a subkey; store the account's "
            "main L2 key with `paradex auth set` to manage subkeys"
        )
    return main_cred, client


def cmd_auth_subkey_list(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    params = {"with_revoked": "true"} if getattr(args, "with_revoked", False) else None
    response = _api(client).fetch_subkeys(params)
    results = list(response.get("results") or [])

    local_active = credential.subkey_public_key
    annotated: list[dict[str, Any]] = []
    rows: list[tuple[Any, ...]] = []
    for item in results:
        row_data = dict(item)
        pk_norm = _safe_canonical_pk(row_data.get("public_key"))
        is_active_local = bool(local_active and pk_norm == local_active)
        row_data["active_local"] = is_active_local
        annotated.append(row_data)

        cidrs = row_data.get("allowed_cidrs") or []
        cidrs_display = ", ".join(cidrs) if cidrs else "-"
        rows.append(
            (
                row_data.get("name", "-"),
                row_data.get("public_key", "-"),
                row_data.get("state", "-"),
                "yes" if is_active_local else "-",
                cidrs_display,
                _fmt_subkey_ts(row_data.get("created_at")),
            )
        )

    return Output(
        data={
            "environment": ctx.env,
            "subkey_public_key": local_active,
            "results": annotated,
        },
        headers=("NAME", "PUBLIC KEY", "STATE", "ACTIVE", "ALLOWED CIDRS", "CREATED"),
        rows=tuple(rows),
    )


def cmd_auth_subkey_show(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    canonical_pk = canonical_hex(args.public_key, "public_key")
    detail = dict(_api(client).fetch_subkey(canonical_pk) or {})

    local_active = credential.subkey_public_key
    pk_norm = _safe_canonical_pk(detail.get("public_key")) or canonical_pk
    is_active_local = bool(local_active and pk_norm == local_active)
    detail["active_local"] = is_active_local

    cidrs = detail.get("allowed_cidrs") or []
    message = format_key_values(
        [
            ("environment", ctx.env),
            ("name", detail.get("name", "-")),
            ("public_key", detail.get("public_key", canonical_pk)),
            ("state", detail.get("state", "-")),
            ("active_local", "yes" if is_active_local else "no"),
            ("allowed_cidrs", ", ".join(cidrs) if cidrs else "(unrestricted)"),
            ("created", _fmt_subkey_ts(detail.get("created_at"))),
            ("revoked", _fmt_subkey_ts(detail.get("revoked_at"))),
        ]
    )
    return Output(data=detail, message=message)


def cmd_auth_subkey_create(ctx: Context, args: argparse.Namespace) -> Output:
    preserve_signer = bool(getattr(args, "preserve_signer", False))
    no_use = bool(getattr(args, "no_use", False))
    activate = not no_use
    scrub_main = not preserve_signer
    if scrub_main and not activate:
        raise CredentialError(
            "cannot scrub the main signer without activating the subkey; "
            "pass --preserve-signer with --no-use"
        )
    if not keyring_available():
        raise CredentialError(
            "no OS keyring backend is available; enable Secret Service / GNOME Keyring "
            "or macOS Keychain (private keys are never stored in plaintext)"
        )

    allowed_cidrs = validate_cidrs(getattr(args, "cidr", None) or ())
    main_cred, client = _load_main_client(ctx)

    private_key, public_key = generate_subkey_pair()
    payload = build_create_subkey_payload(
        name=args.name,
        public_key=public_key,
        account_address=main_cred.l2_address,
        main_private_key=main_cred.l2_private_key,
        allowed_cidrs=allowed_cidrs,
    )
    _api(client).create_subkey(payload)

    canonical_pub = save_subkey_credential(
        ctx.credentials_path,
        ctx.env,
        public_key=public_key,
        private_key=private_key,
        activate=activate,
        scrub_main=scrub_main,
    )

    masked = mask_private_key(private_key)
    cidrs_out = payload.get("allowed_cidrs") or []
    data = {
        "environment": ctx.env,
        "l2_address": main_cred.l2_address,
        "name": payload["name"],
        "public_key": canonical_pub,
        "masked_private_key": masked,
        "state": payload["state"],
        "allowed_cidrs": cidrs_out,
        "active": activate,
        "main_key_scrubbed": scrub_main,
        "secret_storage": "keyring",
    }
    lines = [
        f"Registered {ctx.env} subkey and stored private key in OS keyring ({KEYRING_SERVICE})",
        f"  name:              {payload['name']}",
        f"  public_key:        {canonical_pub}",
        f"  private_key:       {masked}",
        f"  allowed_cidrs:     {', '.join(cidrs_out) if cidrs_out else '(unrestricted)'}",
        f"  active:            {'yes' if activate else 'no (activate with `auth subkey use --public-key ...`)'}",
        f"  main_key_scrubbed: {'yes' if scrub_main else 'no'}",
    ]
    if scrub_main:
        lines.append(SIGNER_RECOVERY_REMINDER)
    return Output(data=data, message="\n".join(lines))


def cmd_auth_subkey_rename(ctx: Context, args: argparse.Namespace) -> Output:
    clean_name = args.name.strip()
    if not clean_name:
        raise ValueError("subkey name must not be empty")
    canonical_pk = canonical_hex(args.public_key, "public_key")
    _, client = _load_main_client(ctx)
    updated = dict(_api(client).update_subkey(canonical_pk, {"name": clean_name}) or {})
    updated.setdefault("public_key", canonical_pk)
    updated.setdefault("name", clean_name)
    message = format_key_values(
        [
            ("environment", ctx.env),
            ("public_key", updated["public_key"]),
            ("name", updated["name"]),
            ("state", updated.get("state", "-")),
        ]
    )
    return Output(data=updated, message=message)


def cmd_auth_subkey_cidrs(ctx: Context, args: argparse.Namespace) -> Output:
    clear = bool(getattr(args, "clear", False))
    raw_cidrs = getattr(args, "cidr", None) or []
    if not clear and not raw_cidrs:
        raise ValueError("pass --cidr ... or --clear")
    cidrs: list[str] = [] if clear else validate_cidrs(raw_cidrs)
    canonical_pk = canonical_hex(args.public_key, "public_key")
    _, client = _load_main_client(ctx)
    updated = dict(_api(client).update_subkey_allowed_cidrs(canonical_pk, cidrs) or {})
    updated.setdefault("public_key", canonical_pk)
    updated.setdefault("allowed_cidrs", cidrs)
    rendered_cidrs = ", ".join(updated.get("allowed_cidrs") or []) or "(unrestricted)"
    message = format_key_values(
        [
            ("environment", ctx.env),
            ("public_key", updated["public_key"]),
            ("allowed_cidrs", rendered_cidrs),
        ]
    )
    return Output(data=updated, message=message)


def cmd_auth_subkey_revoke(ctx: Context, args: argparse.Namespace) -> Output:
    canonical_pk = canonical_hex(args.public_key, "public_key")
    _, client = _load_main_client(ctx)
    _api(client).revoke_subkey(canonical_pk)
    removal = remove_subkey_credential(ctx.credentials_path, ctx.env, canonical_pk)
    data = {"environment": ctx.env, "revoked": True, **removal}
    lines = [
        f"Revoked subkey {canonical_pk} on {ctx.env}",
        f"  removed_from_keyring: {'yes' if removal['removed_from_keyring'] else 'no'}",
    ]
    if removal["was_active"]:
        lines.append("  active_key:           switched back to main signer metadata")
    return Output(data=data, message="\n".join(lines))


def cmd_auth_subkey_use(ctx: Context, args: argparse.Namespace) -> Output:
    active = use_subkey(
        ctx.credentials_path,
        ctx.env,
        public_key=getattr(args, "public_key", None),
        use_main=bool(getattr(args, "main", False)),
    )
    key_type = "subkey" if active.is_subkey else "main"
    data = {
        "environment": ctx.env,
        "l2_address": active.l2_address,
        "key_type": key_type,
        "subkey_public_key": active.subkey_public_key,
    }
    label = f"subkey ({active.subkey_public_key})" if active.is_subkey else "main"
    return Output(
        data=data,
        message=f"Active {ctx.env} signing key in {ctx.credentials_path}: {label}",
    )


def _token_status(item: dict[str, Any], now_ms: int) -> str:
    revoked_ms = _ts_to_ms(item.get("revoked_at"))
    if revoked_ms is not None and revoked_ms > 0:
        return "revoked"
    expiry_ms = _ts_to_ms(item.get("expiry_at"))
    if expiry_ms is not None and expiry_ms <= now_ms:
        return "expired"
    return "active"


def _subkey_is_revoked(item: dict[str, Any]) -> bool:
    revoked_ms = _ts_to_ms(item.get("revoked_at"))
    if revoked_ms is not None and revoked_ms > 0:
        return True
    return str(item.get("state") or "").strip().lower() == "revoked"


def cmd_auth_keys(ctx: Context, args: argparse.Namespace) -> Output:
    credential = _load_credential(ctx)
    client = _cli().make_authenticated_client(ctx.env, credential, ctx.timeout)
    api = _api(client)
    kind = getattr(args, "kind", "all") or "all"
    with_revoked = bool(getattr(args, "with_revoked", False))
    local_active = credential.subkey_public_key
    now_ms = _now_ms()

    errors: dict[str, str] = {}
    subkeys_out: list[dict[str, Any]] | None = None
    tokens_out: list[dict[str, Any]] | None = None

    lines = [
        f"environment    {ctx.env}   (kind={kind}, with_revoked={'yes' if with_revoked else 'no'})"
    ]

    if kind in ("all", "subkey"):
        lines.append("")
        lines.append("Subkeys:")
        try:
            subkey_params = {"with_revoked": "true"} if with_revoked else None
            raw_subkeys = list(
                (api.fetch_subkeys(subkey_params) or {}).get("results") or []
            )
            projected_subkeys: list[dict[str, Any]] = []
            subkey_rows: list[tuple[Any, ...]] = []
            for item in raw_subkeys:
                if not with_revoked and _subkey_is_revoked(item):
                    continue
                entry = {k: item[k] for k in SUBKEY_AUDIT_FIELDS if k in item}
                pk_norm = _safe_canonical_pk(entry.get("public_key"))
                is_active_local = bool(local_active and pk_norm == local_active)
                entry["active_local"] = is_active_local
                projected_subkeys.append(entry)
                cidrs = entry.get("allowed_cidrs") or []
                subkey_rows.append(
                    (
                        entry.get("name", "-"),
                        entry.get("public_key", "-"),
                        entry.get("state", "-"),
                        "yes" if is_active_local else "-",
                        ", ".join(cidrs) if cidrs else "-",
                        _fmt_subkey_ts(entry.get("created_at")),
                        _fmt_subkey_ts(entry.get("revoked_at")),
                    )
                )
            subkeys_out = projected_subkeys
            if subkey_rows:
                lines.append(
                    format_table(
                        (
                            "NAME",
                            "PUBLIC KEY",
                            "STATE",
                            "ACTIVE",
                            "ALLOWED CIDRS",
                            "CREATED",
                            "REVOKED",
                        ),
                        subkey_rows,
                    )
                )
            else:
                lines.append("  (none)")
        except (CredentialError, ValueError, httpx.HTTPError, OSError) as exc:
            errors["subkeys"] = str(exc)
            lines.append(f"  ERROR: {exc}")

    if kind in ("all", "jwt", "api_key"):
        lines.append("")
        lines.append("API Tokens / JWTs:")
        try:
            token_params = {"kind": kind} if kind in ("jwt", "api_key") else None
            raw_tokens = list(
                (api.fetch_tokens(token_params) or {}).get("results") or []
            )
            projected_tokens: list[dict[str, Any]] = []
            token_rows: list[tuple[Any, ...]] = []
            for item in raw_tokens:
                status = _token_status(item, now_ms)
                if not with_revoked and status != "active":
                    continue
                entry = {k: item[k] for k in TOKEN_AUDIT_FIELDS if k in item}
                entry["status"] = status
                projected_tokens.append(entry)
                cidrs = entry.get("allowed_cidrs") or []
                identifier = entry.get("lookup_id") or entry.get("token_id") or "-"
                token_rows.append(
                    (
                        entry.get("name", "-"),
                        entry.get("kind", "-"),
                        identifier,
                        status,
                        ", ".join(cidrs) if cidrs else "-",
                        _fmt_subkey_ts(entry.get("created_at")),
                        _fmt_subkey_ts(entry.get("expiry_at")),
                        _fmt_subkey_ts(entry.get("revoked_at")),
                    )
                )
            tokens_out = projected_tokens
            if token_rows:
                lines.append(
                    format_table(
                        (
                            "NAME",
                            "KIND",
                            "ID",
                            "STATUS",
                            "ALLOWED CIDRS",
                            "CREATED",
                            "EXPIRES",
                            "REVOKED",
                        ),
                        token_rows,
                    )
                )
            else:
                lines.append("  (none)")
        except (CredentialError, ValueError, httpx.HTTPError, OSError) as exc:
            errors["tokens"] = str(exc)
            lines.append(f"  ERROR: {exc}")

    return Output(
        data={
            "environment": ctx.env,
            "kind": kind,
            "with_revoked": with_revoked,
            "subkey_public_key": local_active,
            "subkeys": subkeys_out,
            "tokens": tokens_out,
            "errors": errors,
        },
        message="\n".join(lines),
        exit_code=1 if errors else 0,
    )


def register_subkey_parsers(
    auth_sub: argparse._SubParsersAction,
    *,
    add_write_arguments: Callable[[argparse.ArgumentParser], None],
) -> None:
    """Register `auth subkey ...` and `auth keys` subcommands onto the auth parser."""
    auth_keys = auth_sub.add_parser(
        "keys",
        help="audit registered subkeys and REST API tokens / JWTs (metadata only)",
    )
    auth_keys.add_argument(
        "--kind",
        choices=AUTH_KEY_KINDS,
        default="all",
        help="credential kind to audit (default: %(default)s)",
    )
    auth_keys.add_argument(
        "--with-revoked",
        action="store_true",
        help="include revoked subkeys and revoked or expired API tokens",
    )
    auth_keys.set_defaults(func=cmd_auth_keys)

    subkey = auth_sub.add_parser(
        "subkey", help="manage trade-scoped Paradex subkeys (keyring-backed)"
    )
    subkey_sub = subkey.add_subparsers(dest="subkey_command", required=True)

    subkey_list = subkey_sub.add_parser("list", help="list registered subkeys")
    subkey_list.add_argument(
        "--with-revoked",
        action="store_true",
        help="include revoked subkeys",
    )
    subkey_list.set_defaults(func=cmd_auth_subkey_list)

    subkey_show = subkey_sub.add_parser("show", help="show one subkey by public key")
    subkey_show.add_argument("public_key", help="subkey public key (0x...)")
    subkey_show.set_defaults(func=cmd_auth_subkey_show)

    subkey_create = subkey_sub.add_parser(
        "create",
        help="generate and register a new active trading subkey",
        description=(
            "Generate a Starknet subkey pair, register its public key with the main "
            "signer, store and activate the private key in the OS keyring, and scrub "
            "the main signer unless --preserve-signer is passed."
        ),
    )
    subkey_create.add_argument("--name", required=True, help="subkey label")
    subkey_create.add_argument(
        "--cidr",
        action="append",
        help="allowed IPv4/IPv6 CIDR (repeatable or comma-separated; max 50)",
    )
    subkey_create.add_argument(
        "--no-use",
        action="store_true",
        help="do not activate the new subkey (requires --preserve-signer)",
    )
    subkey_create.add_argument(
        "--preserve-signer",
        action="store_true",
        help="keep the main signer key in the OS keyring after registration",
    )
    add_write_arguments(subkey_create)
    subkey_create.set_defaults(func=cmd_auth_subkey_create)

    subkey_rename = subkey_sub.add_parser("rename", help="rename a registered subkey")
    subkey_rename.add_argument("public_key", help="subkey public key (0x...)")
    subkey_rename.add_argument("--name", required=True, help="new subkey label")
    add_write_arguments(subkey_rename)
    subkey_rename.set_defaults(func=cmd_auth_subkey_rename)

    subkey_cidrs = subkey_sub.add_parser(
        "cidrs",
        help="replace or clear a subkey IP CIDR allowlist",
        description=(
            "Replace the IP CIDR allowlist on a registered subkey (requires the main "
            "signer and account IP restrictions enabled)."
        ),
    )
    subkey_cidrs.add_argument("public_key", help="subkey public key (0x...)")
    cidr_group = subkey_cidrs.add_mutually_exclusive_group()
    cidr_group.add_argument(
        "--cidr",
        action="append",
        help="allowed IPv4/IPv6 CIDR (repeatable or comma-separated; max 50)",
    )
    cidr_group.add_argument(
        "--clear",
        action="store_true",
        help="clear the CIDR allowlist so any IP may use the subkey",
    )
    add_write_arguments(subkey_cidrs)
    subkey_cidrs.set_defaults(func=cmd_auth_subkey_cidrs)

    subkey_revoke = subkey_sub.add_parser(
        "revoke", help="revoke a subkey permanently and delete it from the OS keyring"
    )
    subkey_revoke.add_argument("public_key", help="subkey public key (0x...)")
    add_write_arguments(subkey_revoke)
    subkey_revoke.set_defaults(func=cmd_auth_subkey_revoke)

    subkey_use = subkey_sub.add_parser(
        "use", help="switch the active local signing key between main and a subkey"
    )
    use_group = subkey_use.add_mutually_exclusive_group(required=True)
    use_group.add_argument("--public-key", help="stored subkey public key to activate")
    use_group.add_argument(
        "--main",
        action="store_true",
        help="switch back to the stored main signer key",
    )
    subkey_use.set_defaults(func=cmd_auth_subkey_use)


__all__ = [
    "AUTH_KEY_KINDS",
    "cmd_auth_keys",
    "cmd_auth_subkey_cidrs",
    "cmd_auth_subkey_create",
    "cmd_auth_subkey_list",
    "cmd_auth_subkey_rename",
    "cmd_auth_subkey_revoke",
    "cmd_auth_subkey_show",
    "cmd_auth_subkey_use",
    "register_subkey_parsers",
]
