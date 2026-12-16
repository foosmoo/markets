"""Test-only shim: point the Paradex SDK at a local fake server.

Placed on ``PYTHONPATH`` by the CLI subprocess tests, so Python imports it at
interpreter startup. It does nothing unless ``PARADEX_TEST_API_URL`` is set, and
the file is never installed or shipped — production never sees it. This is how
the subprocess tests redirect the console scripts without adding a base-URL
override to the CLI itself.
"""

from __future__ import annotations

import os


def _install() -> None:
    base = os.environ.get("PARADEX_TEST_API_URL")
    if not base:
        return

    from paradex_py.api.api_client import ParadexApiClient

    original = ParadexApiClient.__init__

    def patched(self, env, *args, **kwargs):  # type: ignore[no-untyped-def]
        kwargs.setdefault("api_base_url", base.rstrip("/") + "/v1")
        return original(self, env, *args, **kwargs)

    ParadexApiClient.__init__ = patched  # type: ignore[method-assign]


def _install_keyring() -> None:
    keyring_file = os.environ.get("PARADEX_TEST_KEYRING_FILE")
    if not keyring_file:
        return

    import json
    from pathlib import Path

    import keyring
    from keyring.backend import KeyringBackend

    store_path = Path(keyring_file)

    class _FileTestKeyring(KeyringBackend):
        priority = 10

        def _load(self) -> dict[str, str]:
            if not store_path.exists():
                return {}
            return json.loads(store_path.read_text(encoding="utf-8"))

        def get_password(self, service: str, username: str) -> str | None:
            return self._load().get(f"{service}\0{username}")

        def set_password(self, service: str, username: str, password: str) -> None:
            data = self._load()
            data[f"{service}\0{username}"] = password
            store_path.write_text(json.dumps(data), encoding="utf-8")

        def delete_password(self, service: str, username: str) -> None:
            data = self._load()
            key = f"{service}\0{username}"
            if key not in data:
                raise KeyError(username)
            del data[key]
            store_path.write_text(json.dumps(data), encoding="utf-8")

    keyring.set_keyring(_FileTestKeyring())


_install()
_install_keyring()
