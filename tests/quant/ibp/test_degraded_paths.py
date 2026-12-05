"""A failed kline fetch raises; an empty upstream is empty, not fabricated."""

from __future__ import annotations

import pytest
import requests

from quant.ibp import btc_slicer


class _Response:
    def __init__(self, *, payload: object = None, error: bool = False) -> None:
        self._payload = payload
        self._error = error

    def raise_for_status(self) -> None:
        if self._error:
            raise requests.HTTPError("500 Server Error")

    def json(self) -> object:
        return self._payload


def test_fetch_raises_on_http_error(monkeypatch):
    """deg-ibp-1."""
    monkeypatch.setattr(
        requests.Session, "get", lambda self, *a, **k: _Response(error=True)
    )

    with pytest.raises(requests.HTTPError):
        btc_slicer.fetch_binance_klines(days_back=1)


def test_empty_upstream_is_an_empty_frame(monkeypatch):
    """deg-ibp-2: no rows are invented when the upstream returns nothing."""
    monkeypatch.setattr(
        requests.Session, "get", lambda self, *a, **k: _Response(payload=[])
    )

    frame = btc_slicer.fetch_binance_klines(days_back=1)

    assert frame.empty
