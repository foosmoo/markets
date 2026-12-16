from dataclasses import dataclass

import httpx
import pytest

from paradex_cli import client as pc
from paradex_cli.credentials import Credential


def test_http_client_configures_timeout_and_redirects():
    client = pc._http_client(2.5)
    try:
        assert client.follow_redirects is True
        assert client.timeout == httpx.Timeout(2.5)
    finally:
        client.close()


def test_make_public_client_builds_for_the_environment(monkeypatch):
    captured = {}

    class Recorder:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(pc, "ParadexApiClient", Recorder)

    result = pc.make_public_client("testnet", timeout=7.0)
    try:
        assert isinstance(result, Recorder)
        assert captured["env"] == "testnet"
        assert captured["http_client"].follow_redirects is True
        assert captured["http_client"].timeout == httpx.Timeout(7.0)
    finally:
        captured["http_client"].close()


def test_make_public_client_defaults_to_the_module_timeout(monkeypatch):
    captured = {}
    monkeypatch.setattr(
        pc, "ParadexApiClient", lambda **kwargs: captured.update(kwargs)
    )

    pc.make_public_client("mainnet")
    try:
        assert captured["env"] == "prod"  # sdk-2: our mainnet, the SDK's literal
        assert captured["http_client"].timeout == httpx.Timeout(pc.DEFAULT_TIMEOUT)
    finally:
        captured["http_client"].close()


def test_make_authenticated_client_disables_websockets_and_forwards_the_key(
    monkeypatch,
):
    captured = {}

    class Recorder:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(pc, "ParadexL2", Recorder)
    credential = Credential(l2_address="0xabc", l2_private_key="0xdef")

    result = pc.make_authenticated_client("mainnet", credential, timeout=9.0)
    try:
        assert isinstance(result, Recorder)
        assert captured["env"] == "prod"  # sdk-2
        assert captured["l2_address"] == "0xabc"
        assert captured["l2_private_key"] == "0xdef"
        assert captured["ws_enabled"] is False
        assert captured["http_client"].timeout == httpx.Timeout(9.0)
    finally:
        captured["http_client"].close()


def test_sdk_env_maps_mainnet_to_prod():
    """sdk-1: the SDK only accepts prod/testnet/nightly, so mainnet must translate."""
    assert pc.sdk_env("mainnet") == "prod"
    assert pc.sdk_env("testnet") == "testnet"
    assert pc.sdk_env("nightly") == "nightly"


@dataclass
class _Point:
    x: int
    y: int


def test_jsonable_converts_dataclasses_dicts_and_sequences():
    assert pc.jsonable(_Point(1, 2)) == {"x": 1, "y": 2}
    assert pc.jsonable({"k": [_Point(1, 2), 3]}) == {"k": [{"x": 1, "y": 2}, 3]}
    assert pc.jsonable((1, 2)) == [1, 2]
    assert pc.jsonable(["a", _Point(0, 0)]) == ["a", {"x": 0, "y": 0}]
    assert pc.jsonable(None) is None
    assert pc.jsonable("s") == "s"
    # A dataclass *type*, not an instance, must pass through untouched.
    assert pc.jsonable(_Point) is _Point


def _guard_client(handler):
    client = pc._JsonGuardClient(transport=httpx.MockTransport(handler))
    return client


def test_http_client_rejects_a_non_json_2xx_body():
    """resp-1/4: a 2xx body that is not JSON raises ApiResponseError."""
    client = _guard_client(
        lambda request: httpx.Response(200, text="<html>nope</html>")
    )
    try:
        with pytest.raises(pc.ApiResponseError, match="non-JSON"):
            client.get("https://api.testnet.paradex.trade/v1/markets")
    finally:
        client.close()


def test_http_client_passes_valid_json_and_204_through():
    """resp-4."""
    valid = _guard_client(lambda request: httpx.Response(200, json={"ok": True}))
    no_content = _guard_client(lambda request: httpx.Response(204))
    try:
        assert valid.get("https://x/v1/markets").json() == {"ok": True}
        assert no_content.get("https://x/v1/orders/1").status_code == 204
    finally:
        valid.close()
        no_content.close()


def test_http_client_leaves_error_statuses_to_the_sdk():
    """resp-3: the guard only inspects 2xx, so a 5xx is returned, not raised."""
    client = _guard_client(
        lambda request: httpx.Response(500, text="<html>boom</html>")
    )
    try:
        response = client.get("https://x/v1/markets")
        assert response.status_code == 500
    finally:
        client.close()


def test_make_authenticated_client_selects_paradex_subkey(monkeypatch):
    """client-1: active subkey credentials instantiate ParadexSubkey (AuthLevel.TRADING)."""
    from paradex_py import AuthLevel, ParadexSubkey
    from tests.paradex_cli.fakes import FakeParadex, make_system_config

    captured: dict = {}

    class Recorder:
        def __init__(self, **kwargs):
            captured.update(kwargs)

    monkeypatch.setattr(pc, "ParadexSubkey", Recorder)
    sub_cred = Credential(
        l2_address="0xabc",
        l2_private_key="0xdef",
        is_subkey=True,
        subkey_public_key="0x123",
    )

    result = pc.make_authenticated_client("testnet", sub_cred, timeout=5.0)
    try:
        assert isinstance(result, Recorder)
        assert captured["env"] == "testnet"
        assert captured["l2_address"] == "0xabc"
        assert captured["l2_private_key"] == "0xdef"
        assert captured["ws_enabled"] is False
        assert pc.key_kind(result, sub_cred) == "subkey"
    finally:
        captured["http_client"].close()

    http_client = pc._JsonGuardClient(transport=FakeParadex().transport)
    try:
        real_sub = ParadexSubkey(
            env="testnet",
            l2_private_key="0xdef",
            l2_address="0xabc",
            ws_enabled=False,
            config=make_system_config(),
            http_client=http_client,
        )
        assert real_sub.can_withdraw is False
        assert real_sub.auth_level == AuthLevel.TRADING
    finally:
        http_client.close()


def test_http_client_allows_empty_201_but_rejects_non_json_201_and_empty_200():
    """client-2: empty 201 passes through; non-JSON 201 and empty 200 raise ApiResponseError."""
    empty_201 = _guard_client(lambda request: httpx.Response(201, content=b""))
    json_201 = _guard_client(lambda request: httpx.Response(201, json={"ok": True}))
    bad_201 = _guard_client(
        lambda request: httpx.Response(201, text="<html>bad</html>")
    )
    empty_200 = _guard_client(lambda request: httpx.Response(200, content=b""))
    try:
        res = empty_201.post("https://x/v1/account/keys/subkeys")
        assert res.status_code == 201
        assert res.json() is None
        assert json_201.post("https://x/v1/account/keys/subkeys").json() == {"ok": True}
        with pytest.raises(pc.ApiResponseError, match="non-JSON"):
            bad_201.post("https://x/v1/account/keys/subkeys")
        with pytest.raises(pc.ApiResponseError, match="non-JSON"):
            empty_200.get("https://x/v1/markets")
    finally:
        empty_201.close()
        json_201.close()
        bad_201.close()
        empty_200.close()
