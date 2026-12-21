from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from clients.slack_bot.harness import (
    HarnessError,
    HarnessHandle,
    HarnessNotFound,
    HarnessRequest,
)
from clients.slack_bot.opencode import (
    OpenCodeHarness,
    OpenCodeService,
    discover_opencode_service,
)


def make_harness(handler, tmp_path: Path | None = None) -> OpenCodeHarness:
    return OpenCodeHarness(
        base_url="http://opencode.test",
        password="secret-password",
        transport=httpx.MockTransport(handler),
        timeout=5.0,
    )


def handle() -> HarnessHandle:
    return HarnessHandle(external_ref="ses_1", metadata={"session_id": "ses_1"})


def test_opencode_adapter_start_and_ref() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "POST" and request.url.path == "/api/session":
            return httpx.Response(200, json={"data": {"id": "ses_123"}})
        if (
            request.method == "POST"
            and request.url.path == "/api/session/ses_123/prompt"
        ):
            return httpx.Response(200, json={"data": {"id": "msg_1"}})
        return httpx.Response(404, json={"message": "Not Found"})

    adapter = make_harness(handler)
    result = adapter.start(
        HarnessRequest(
            job_id=7,
            repo="foosmoo/markets",
            issue_number=42,
            issue_title="Add Slack build trigger",
            prompt="Build the feature.",
            worktree=Path("/tmp/worktree"),
        )
    )

    assert result.external_ref == "ses_123"
    assert result.metadata == {"session_id": "ses_123"}
    assert [request.method for request in requests] == ["POST", "POST"]
    session_body = json.loads(requests[0].content)
    assert session_body["title"] == "Issue #42: Add Slack build trigger"
    assert session_body["location"] == {"directory": "/tmp/worktree"}
    assert session_body["agent"] == "build"
    assert session_body["metadata"]["markets_bot_job_id"] == 7
    prompt_body = json.loads(requests[1].content)
    assert prompt_body == {"text": "Build the feature."}


def test_opencode_adapter_status_mapping() -> None:
    def handler_for(
        active: bool = True, outcome: str | None = None, form=None, permission=None
    ):
        def handler(request: httpx.Request) -> httpx.Response:
            path = request.url.path
            if path == "/api/session/ses_1/permission":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "perm_1",
                                "sessionID": "ses_1",
                                "action": "bash",
                                "resources": ["rm -rf build"],
                                "message": "Allow command?",
                            }
                        ]
                        if permission
                        else []
                    },
                )
            if path == "/api/session/ses_1/form":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": "form_1",
                                "sessionID": "ses_1",
                                "title": "Missing scope",
                                "fields": [
                                    {
                                        "key": "scope",
                                        "type": "string",
                                        "title": "What is the scope?",
                                    }
                                ],
                            }
                        ]
                        if form
                        else []
                    },
                )
            if path == "/api/session/active":
                return httpx.Response(
                    200,
                    json={"data": {"ses_1": {"type": "running"}} if active else {}},
                )
            if path == "/api/session/ses_1":
                payload = {
                    "id": "ses_1",
                    "projectID": "proj_1",
                    "cost": 0,
                    "tokens": {},
                    "time": {"created": 1, "updated": 2},
                    "location": {"directory": "/tmp/worktree"},
                }
                if outcome:
                    payload["outcome"] = outcome
                return httpx.Response(200, json={"data": payload})
            return httpx.Response(404, json={"message": "Not Found"})

        return handler

    running = make_harness(handler_for(active=True)).status(handle())
    assert running.state == "running"

    waiting_form = make_harness(handler_for(active=True, form=True)).status(handle())
    assert waiting_form.state == "waiting_input"
    assert waiting_form.form.id == "form_1"
    assert waiting_form.form.fields[0]["key"] == "scope"

    waiting_permission = make_harness(handler_for(active=True, permission=True)).status(
        handle()
    )
    assert waiting_permission.state == "waiting_permission"
    assert waiting_permission.permission.id == "perm_1"
    assert waiting_permission.permission.action == "bash"
    assert waiting_permission.permission.resources == ("rm -rf build",)

    for outcome, expected in [
        ("succeeded", "succeeded"),
        ("failed", "failed"),
        ("interrupted", "cancelled"),
        (None, "unknown"),
    ]:
        status = make_harness(handler_for(active=False, outcome=outcome)).status(
            handle()
        )
        assert status.state == expected


def test_opencode_adapter_cancel_and_failures() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.url.path == "/api/session/ses_1/interrupt":
            return httpx.Response(200, json={"data": {"interrupted": True}})
        return httpx.Response(404, json={"message": "Not Found"})

    adapter = make_harness(handler)
    adapter.cancel(handle())
    assert len(calls) == 1
    assert calls[0].method == "POST"
    assert calls[0].url.params.get("resume") == "false"

    def fail_500(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"message": "boom"})

    with pytest.raises(HarnessError, match="unavailable") as exc:
        make_harness(fail_500).status(handle())
    assert "secret-password" not in str(exc.value)

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(HarnessError, match="timed out"):
        make_harness(timeout).status(handle())

    def missing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Session not found"})

    with pytest.raises(HarnessNotFound):
        make_harness(missing).status(handle())


def test_opencode_adapter_delete_session() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "DELETE" and request.url.path == "/api/session/ses_1":
            return httpx.Response(204)
        return httpx.Response(404, json={"message": "Not Found"})

    make_harness(handler).delete(handle())

    assert [(request.method, request.url.path) for request in calls] == [
        ("DELETE", "/api/session/ses_1")
    ]

    def missing(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Session not found"})

    with pytest.raises(HarnessNotFound):
        make_harness(missing).delete(handle())


def test_opencode_adapter_forms_and_permissions() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.method == "POST" and request.url.path.endswith("/form/form_1/reply"):
            return httpx.Response(204)
        if request.method == "POST" and request.url.path.endswith(
            "/permission/perm_1/reply"
        ):
            return httpx.Response(204)
        return httpx.Response(404, json={"message": "Not Found"})

    adapter = make_harness(handler)
    adapter.answer_form(handle(), "form_1", {"scope": "Add the feature"})
    adapter.reply_permission(handle(), "perm_1", "once")

    assert calls[0].url.path == "/api/session/ses_1/form/form_1/reply"
    assert json.loads(calls[0].content) == {"answer": {"scope": "Add the feature"}}
    assert calls[1].url.path == "/api/session/ses_1/permission/perm_1/reply"
    assert json.loads(calls[1].content) == {"decision": "once"}


def test_opencode_info_uses_get_without_session() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.method == "GET" and request.url.path == "/api/info":
            return httpx.Response(
                200, json={"version": "2.6.6", "pid": 123, "urls": []}
            )
        return httpx.Response(404, json={"message": "Not Found"})

    adapter = make_harness(handler)
    info = adapter.info()

    assert info.version == "2.6.6"
    assert [(request.method, request.url.path) for request in requests] == [
        ("GET", "/api/info")
    ]
    assert "secret-password" not in repr(info)


def test_opencode_info_failures() -> None:
    def unauthorized(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "Unauthorized"})

    with pytest.raises(HarnessError, match="authentication"):
        make_harness(unauthorized).info()

    def timeout(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out", request=request)

    with pytest.raises(HarnessError, match="timed out"):
        make_harness(timeout).info()

    def invalid(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=["not", "a", "dict"])

    with pytest.raises(HarnessError, match="invalid response"):
        make_harness(invalid).info()


def test_discover_opencode_service(tmp_path: Path) -> None:
    path = tmp_path / "service.json"
    path.write_text(
        json.dumps(
            {
                "id": "service-1",
                "version": "2.5.1",
                "url": "http://127.0.0.1:12345",
                "password": "pw",
            }
        )
    )
    assert discover_opencode_service(path) == OpenCodeService(
        url="http://127.0.0.1:12345", password="pw"
    )
