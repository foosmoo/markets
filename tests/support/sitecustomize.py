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


_install()
