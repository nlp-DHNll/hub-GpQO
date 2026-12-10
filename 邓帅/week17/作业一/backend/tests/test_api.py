"""API：SSE 事件序列、输入校验、health；固定走演示模式（假客户端），不触网。"""

import json

import pytest

import config
from fakes import FakeJEVClient
from main import create_app

EVENT_KEYS = {"presale", "aftersale", "logistics", "return_exchange", "other"}


def parse_sse(text: str) -> list[tuple[str, dict]]:
    """把 SSE 文本解析成 (event, data) 列表；兼容 \\n 与 \\r\\n 行尾。"""
    events: list[tuple[str, dict]] = []
    event, data = "", ""
    for line in text.splitlines():
        line = line.rstrip("\r")
        if not line:
            if event:
                events.append((event, json.loads(data) if data else {}))
            event, data = "", ""
            continue
        if line.startswith("event:"):
            event = line[len("event:") :].strip()
        elif line.startswith("data:"):
            data += line[len("data:") :].strip()
    if event:
        events.append((event, json.loads(data) if data else {}))
    return events


def sse_post(client, question: str):
    response = client.post("/api/chat", json={"question": question})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return parse_sse(response.text)


def test_chat_event_sequence_routes_to_agent(client) -> None:
    with client:
        events = sse_post(client, "我昨天下单的鞋子什么时候能发货？")

    names = [name for name, _ in events]
    assert names[0] == "route"
    assert names[1] == "agent"
    assert names[-1] == "done"
    assert "token" in names
    assert "error" not in names

    route = events[0][1]
    assert route["target"] == "logistics_agent"
    assert route["is_shopping"] >= 0.5
    assert set(route["probabilities"]) == EVENT_KEYS
    agent = events[1][1]
    assert agent == {"node": "logistics_agent", "name": "物流客服 Agent", "category": "logistics"}
    reply = "".join(data["text"] for name, data in events if name == "token")
    assert reply.startswith("【演示】我是物流客服 Agent")


def test_chat_non_shopping_question_answers_unknown(client) -> None:
    with client:
        events = sse_post(client, "今天天气怎么样？")

    route = events[0][1]
    assert route["target"] == "unknown"
    assert route["is_shopping"] < 0.5
    reply = "".join(data["text"] for name, data in events if name == "token")
    assert "不知道" in reply


def test_chat_jev_failure_reports_error_then_done(fake_llm) -> None:
    from fastapi.testclient import TestClient

    from main import create_app

    app = create_app(mock=True, jev=FakeJEVClient(error="JEV 请求失败（HTTP 503）"), llm=fake_llm)
    with TestClient(app) as client:
        events = sse_post(client, "今天天气怎么样？")

    assert [name for name, _ in events] == ["error", "done"]
    assert "503" in events[0][1]["message"]


def test_blank_question_rejected(client) -> None:
    with client:
        response = client.post("/api/chat", json={"question": "   "})
    assert response.status_code == 422


def test_overlong_question_rejected(client) -> None:
    with client:
        response = client.post("/api/chat", json={"question": "买" * 501})
    assert response.status_code == 422


def test_question_is_trimmed_before_routing(client) -> None:
    with client:
        events = sse_post(client, "  我昨天下单的鞋子什么时候能发货？  ")

    assert events[0][1]["target"] == "logistics_agent"


def test_health_reports_mock_mode(client) -> None:
    with client:
        body = client.get("/api/health").json()
    assert body == {"status": "ok", "mock": True}


def test_real_mode_without_credentials_fails_fast(monkeypatch) -> None:
    """非演示模式且 .env 缺凭据：建应用即报错，而不是静默降级到假客户端。"""
    monkeypatch.setattr(config, "llm_settings", lambda: ("", "", ""))
    with pytest.raises(RuntimeError, match="MOCK_MODE"):
        create_app(mock=False)
