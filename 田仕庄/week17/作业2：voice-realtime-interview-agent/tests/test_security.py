"""安全加固回归：访问口令、请求体积限制与错误脱敏。"""
import asyncio
import io
import json
import logging
import urllib.error

import pytest
from config import ENV
from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.websockets import WebSocketDisconnect

from router import app as app_module
from router import access
from router import session as session_module

SESSION_ID = "a" * 32


def _client() -> TestClient:
    return TestClient(app_module.app)


def _request(*, method="POST", path="/api/extract", headers=None) -> Request:
    return Request({
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(key.lower().encode(), value.encode()) for key, value in (headers or {}).items()],
        "server": ("testserver", 80),
        "client": ("testclient", 50000),
    })


async def _passthrough(_request):
    return "ok"


def _call_body_limit(headers):
    return asyncio.run(app_module.enforce_body_limit(_request(headers=headers), _passthrough))


def _with_sign(monkeypatch):
    monkeypatch.setitem(ENV, "ACCESS_SIGN", "secret")


def test_api_post_requires_sign(monkeypatch):
    _with_sign(monkeypatch)
    response = _client().post("/api/extract", json={"session_id": SESSION_ID})

    assert response.status_code == 403
    assert response.json()["ok"] is False


def test_api_accepts_cookie_and_header(monkeypatch):
    _with_sign(monkeypatch)

    cookie_client = _client()
    cookie_client.cookies.set(access.SIGN_COOKIE, "secret")
    assert cookie_client.get("/api/history").status_code == 200

    header_client = _client()
    response = header_client.get("/api/history", headers={"X-Access-Sign": "secret"})
    assert response.status_code == 200


def test_wrong_sign_is_rejected_on_api(monkeypatch):
    _with_sign(monkeypatch)
    response = _client().get("/api/history?sign=wrong")

    assert response.status_code == 403


def test_page_sign_query_sets_cookie_for_later_api_calls(monkeypatch):
    _with_sign(monkeypatch)
    client = _client()

    page = client.get("/voice-interview/?sign=secret")

    assert page.status_code == 200
    assert client.cookies.get(access.SIGN_COOKIE) == "secret"
    assert client.get("/api/history").status_code == 200


def test_api_path_normalization_covers_voice_interview_prefix():
    assert access.is_api_path("/api/history")
    assert access.is_api_path("/voice-interview/api/history")
    assert not access.is_api_path("/voice-interview/")
    assert not access.is_api_path("/static/app.js")


class _FakeWebSocket:
    def __init__(self, *, cookies=None, headers=None, query=None):
        self.cookies = cookies or {}
        self.headers = headers or {}
        self.query_params = query or {}
        self.accepted = False
        self.close_code = None

    async def accept(self):
        self.accepted = True

    async def close(self, code=1000, reason=""):
        self.close_code = code


def _connect_ws(websocket):
    asyncio.run(session_module.audio_uplink(websocket, session_id=SESSION_ID))


def test_audio_websocket_rejects_missing_sign_before_accept(monkeypatch):
    _with_sign(monkeypatch)
    client = _client()

    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/api/audio/ws?session_id={SESSION_ID}"):
            pass

    assert exc.value.code == 4401


def test_audio_websocket_accepts_valid_sign(monkeypatch):
    _with_sign(monkeypatch)
    websocket = _FakeWebSocket(query={"sign": "secret"})

    _connect_ws(websocket)

    assert websocket.accepted is True
    assert websocket.close_code == 4404, "口令通过后应继续按会话是否存在处理"


def test_post_without_content_length_is_rejected():
    response = _call_body_limit({})

    assert response.status_code == 411


def test_post_with_invalid_content_length_is_rejected():
    response = _call_body_limit({"Content-Length": "abc"})

    assert response.status_code == 400


def test_post_over_limit_is_rejected_with_413():
    response = _call_body_limit({"Content-Length": str(app_module.MAX_JSON_BODY_BYTES + 1)})

    assert response.status_code == 413
    assert "请求内容过大" in json.loads(response.body)["error"]


def test_small_post_and_get_pass_through():
    assert _call_body_limit({"Content-Length": "10"}) == "ok"
    get_request = _request(method="GET")
    assert asyncio.run(app_module.enforce_body_limit(get_request, _passthrough)) == "ok"


def test_internal_error_hides_details_and_returns_request_id(caplog):
    handler = app_module.app.exception_handlers[Exception]
    request = _request(method="GET", path="/api/boom")

    with caplog.at_level(logging.ERROR):
        response = asyncio.run(handler(request, RuntimeError("secret-stack-trace")))

    body = json.loads(response.body)
    assert response.status_code == 500
    assert "secret-stack-trace" not in response.body.decode()
    assert body["error"] == "服务器内部错误，请稍后重试"
    assert body["request_id"]
    assert "secret-stack-trace" in caplog.text, "内部细节只应写日志，便于排查"


def test_jev_http_error_hides_upstream_body(monkeypatch, caplog):
    from models import JEVInterviewState
    from providers import jev

    def _raise(*_args, **_kwargs):
        raise urllib.error.HTTPError(
            "https://jev.example",
            503,
            "Service Unavailable",
            {},
            io.BytesIO(b"upstream-internal-secret"),
        )

    monkeypatch.setattr(jev.urllib.request, "urlopen", _raise)
    client = jev.JEVClient(url="https://jev.example", model="decision-model")

    with caplog.at_level(logging.WARNING):
        payload, error = client.request(state=JEVInterviewState(), questions={}, api_key="key")

    assert payload is None
    assert "HTTP 503" in error
    assert "upstream-internal-secret" not in error
    assert "upstream-internal-secret" in caplog.text
