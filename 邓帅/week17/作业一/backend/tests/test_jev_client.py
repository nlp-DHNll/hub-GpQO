"""JEVClient：请求体、响应解析与错误分支；urlopen 全部 mock，不触网。"""

import io
import json
import urllib.error

import pytest

import jev_client
from jev_client import JEVClient, JEVError, parse_response
from schemas import RoutingDecision

# 结构取自官方文档的响应样例，内容换成购物路由的两个问题
SAMPLE_RESPONSE = {
    "model": "decision-model",
    "request_id": "7b986c65-b223-9341-b5f0-b988e27ecaac",
    "answers": {
        "is_shopping": {"type": "noul", "noul": 1.0},
        "category": {
            "type": "choice",
            "choice": "logistics",
            "confidence": 0.88,
            "probabilities": {
                "presale": 0.06,
                "aftersale": 0.0,
                "logistics": 0.94,
                "return_exchange": 0.0,
                "other": 0.0,
            },
        },
    },
    "usage": {"input_tokens": 270},
    "latency_ms": 90.8,
}


def make_client(**overrides) -> JEVClient:
    params = {
        "api_key": "test-key",
        "url": "https://jev.example/systemone",
        "model": "decision-model",
    }
    params.update(overrides)
    return JEVClient(**params)


def respond_with(payload: dict) -> io.BytesIO:
    return io.BytesIO(json.dumps(payload, ensure_ascii=False).encode("utf-8"))


def test_parse_response_reads_both_answers() -> None:
    decision = parse_response(SAMPLE_RESPONSE)

    assert decision == RoutingDecision(
        is_shopping=1.0,
        category="logistics",
        confidence=0.88,
        probabilities={
            "presale": 0.06,
            "aftersale": 0.0,
            "logistics": 0.94,
            "return_exchange": 0.0,
            "other": 0.0,
        },
        latency_ms=90.8,
        input_tokens=270,
    )


def test_parse_response_rejects_unknown_category() -> None:
    payload = json.loads(json.dumps(SAMPLE_RESPONSE))
    payload["answers"]["category"]["choice"] = "weather"

    with pytest.raises(JEVError, match="未知类别"):
        parse_response(payload)


def test_parse_response_rejects_missing_answer() -> None:
    with pytest.raises(JEVError, match="不合约定的格式"):
        parse_response({"answers": {"is_shopping": {"noul": 1.0}}})


def test_decide_sends_state_and_two_questions(monkeypatch) -> None:
    seen = {}

    def fake_urlopen(request, timeout):
        seen["body"] = json.loads(request.data.decode("utf-8"))
        seen["auth"] = request.get_header("Authorization")
        seen["timeout"] = timeout
        return respond_with(SAMPLE_RESPONSE)

    monkeypatch.setattr(jev_client.urllib.request, "urlopen", fake_urlopen)

    decision = make_client().decide("我上周买的耳机什么时候能到？")

    assert decision.category == "logistics"
    assert seen["auth"] == "Bearer test-key"
    assert seen["timeout"] == 10.0
    body = seen["body"]
    assert body["model"] == "decision-model"
    assert body["state"] == {"user_question": "我上周买的耳机什么时候能到？"}
    assert body["questions"]["is_shopping"]["type"] == "noul"
    assert body["questions"]["category"]["type"] == "choice"
    assert set(body["questions"]["category"]["criteria"]) == {
        "presale",
        "aftersale",
        "logistics",
        "return_exchange",
        "other",
    }


def test_decide_retries_once_on_5xx_then_succeeds(monkeypatch) -> None:
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(
                request.full_url, 503, "Service Unavailable", {}, io.BytesIO(b"busy")
            )
        return respond_with(SAMPLE_RESPONSE)

    monkeypatch.setattr(jev_client.urllib.request, "urlopen", fake_urlopen)

    decision = make_client().decide("今天天气怎么样？")

    assert decision.category == "logistics"
    assert len(calls) == 2


def test_decide_does_not_retry_on_4xx(monkeypatch) -> None:
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.HTTPError(
            request.full_url, 401, "Unauthorized", {}, io.BytesIO(b"bad key")
        )

    monkeypatch.setattr(jev_client.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(JEVError, match="401"):
        make_client().decide("今天天气怎么样？")
    assert len(calls) == 1


def test_decide_gives_up_after_one_retry(monkeypatch) -> None:
    calls = []

    def fake_urlopen(request, timeout):
        calls.append(request.full_url)
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr(jev_client.urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(JEVError, match="已重试 1 次"):
        make_client().decide("今天天气怎么样？")
    assert len(calls) == 2


def test_decide_without_api_key_fails_fast() -> None:
    with pytest.raises(JEVError, match="密钥"):
        make_client(api_key="").decide("今天天气怎么样？")
