"""模型客户端：成功解析、重试/预算、错误透传与 SDK 参数。"""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from shopbot.clients import decision_client, llm_client
from shopbot.utils import log as log_mod

import shopbot.clients as clients_init

DecisionClient = decision_client.DecisionClient
LLMClient = llm_client.LLMClient


class FakeDecisionApi:
    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeDashscopeClient:
    api: FakeDecisionApi
    init_calls: list[dict[str, Any]] = []

    def __init__(self, **kwargs: Any) -> None:
        type(self).init_calls.append(kwargs)
        self.decision = type(self).api


def _install_dashscope(monkeypatch: pytest.MonkeyPatch, responses: list[Any]) -> FakeDecisionApi:
    api = FakeDecisionApi(responses)
    FakeDashscopeClient.api = api
    FakeDashscopeClient.init_calls = []

    module = types.ModuleType("dashscope")
    module.Client = FakeDashscopeClient  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "dashscope", module)
    return api


def _decision_payload(tokens: int = 800) -> dict[str, Any]:
    return {
        "request_id": "req-1",
        "model": "decision-model",
        "answers": {
            "is_shopping": {"noul": 0.96},
            "intent_type": {
                "choice": "presale",
                "confidence": 0.91,
                "probabilities": {"presale": 0.94},
            },
        },
        "usage": {"input_tokens": tokens},
    }


def test_decide_parses_response_and_passes_state(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _install_dashscope(monkeypatch, [_decision_payload()])
    client = DecisionClient("key", "workspace", "cn-beijing")

    response = client.decide("有货吗", [{"role": "user", "content": "hi"}, {"role": "assistant", "content": ""}])

    assert response.answers.is_shopping is not None
    assert response.answers.is_shopping.noul == 0.96
    assert response.answers.intent_type is not None
    assert response.answers.intent_type.choice == "presale"
    state = api.calls[0]["state"]
    assert state["history"] == ["user: hi"]
    assert state["user_input"] == "有货吗"
    assert api.calls[0]["questions"] is decision_client.QUESTIONS
    assert FakeDashscopeClient.init_calls == [
        {"api_key": "key", "workspace": "workspace", "region": "cn-beijing"}
    ]


def test_decide_reuses_sdk_client(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_dashscope(monkeypatch, [_decision_payload(), _decision_payload(tokens=9)])
    client = DecisionClient("key", "workspace", "region")

    client.decide("第一句")
    client.decide("第二句")

    assert len(FakeDashscopeClient.init_calls) == 1


def test_decide_warmup_sends_minimal_request_without_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _install_dashscope(monkeypatch, [_decision_payload()])
    client = DecisionClient("key", "workspace", "region")

    client.warmup()

    assert api.calls[0]["state"] == {"history": [], "user_input": "预热"}
    assert log_mod.current_turn() is None


def test_decide_retries_retryable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _install_dashscope(monkeypatch, [RuntimeError("request timeout"), _decision_payload()])
    monkeypatch.setattr(decision_client.time, "sleep", lambda _seconds: None)
    client = DecisionClient("key", "workspace", "region", max_retries=1)

    response = client.decide("有货吗")

    assert response.usage.input_tokens == 800
    assert len(api.calls) == 2


def test_decide_does_not_retry_non_retryable(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _install_dashscope(monkeypatch, [ValueError("bad input"), _decision_payload()])
    client = DecisionClient("key", "workspace", "region", max_retries=1)

    with pytest.raises(ValueError, match="bad input"):
        client.decide("有货吗")

    assert len(api.calls) == 1


def test_decide_raises_after_retry_exhausted(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _install_dashscope(monkeypatch, [RuntimeError("timeout"), RuntimeError("timeout")])
    monkeypatch.setattr(decision_client.time, "sleep", lambda _seconds: None)
    client = DecisionClient("key", "workspace", "region", max_retries=1)

    with pytest.raises(RuntimeError, match="timeout"):
        client.decide("有货吗")

    assert len(api.calls) == 2


def test_decide_propagates_turn_budget_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _install_dashscope(monkeypatch, [log_mod.TurnBudgetExceeded("decision")])
    client = DecisionClient("key", "workspace", "region", max_retries=1)

    with pytest.raises(log_mod.TurnBudgetExceeded):
        client.decide("有货吗")

    assert len(api.calls) == 1


def test_decide_rejects_http_error_status(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_dashscope(monkeypatch, [types.SimpleNamespace(status_code=500)])
    client = DecisionClient("key", "workspace", "region", max_retries=0)

    with pytest.raises(RuntimeError, match="HTTP 500"):
        client.decide("有货吗")


def test_decide_stops_before_call_when_budget_exhausted(monkeypatch: pytest.MonkeyPatch) -> None:
    api = _install_dashscope(monkeypatch, [_decision_payload()])
    client = DecisionClient("key", "workspace", "region")
    logger = log_mod.TurnLogger()

    with pytest.raises(log_mod.TurnBudgetExceeded):
        with logger.turn(max_turn_seconds=0) as turn:
            client.decide("有货吗")

    assert turn.timed_out is False
    assert api.calls == []
    assert turn.error_count == 1


def test_decide_records_tokens_into_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_dashscope(monkeypatch, [_decision_payload(tokens=321)])
    client = DecisionClient("key", "workspace", "region")
    logger = log_mod.TurnLogger()

    with logger.turn() as turn:
        client.decide("有货吗")

    assert turn.total_input_tokens == 321


class CodedError(Exception):
    def __init__(self, code: Any = None, status_code: Any = None) -> None:
        super().__init__(code)
        self.code = code
        self.status_code = status_code


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (CodedError(code="REQUEST_TIMEOUT"), True),
        (CodedError(code=503), True),
        (CodedError(status_code=502), True),
        (TimeoutError("slow"), True),
        (ValueError("bad"), False),
    ],
)
def test_is_retryable_matrix(exc: Exception, expected: bool) -> None:
    assert decision_client._is_retryable(exc) is expected


def test_as_mapping_supports_mapping_to_dict_and_vars() -> None:
    class WithToDict:
        def to_dict(self) -> dict[str, int]:
            return {"a": 1}

    class Plain:
        def __init__(self) -> None:
            self.value = 2
            self._hidden = 3

    assert decision_client._as_mapping({"x": 1}) == {"x": 1}
    assert decision_client._as_mapping(WithToDict()) == {"a": 1}
    assert decision_client._as_mapping(Plain()) == {"value": 2}


def test_decision_client_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    decision_client.main()

    assert "decision-model" in capsys.readouterr().out


def test_clients_package_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    clients_init.main()

    assert "DecisionClient" in capsys.readouterr().out


class FakeCompletions:
    def __init__(self, responses: Any) -> None:
        self.responses = responses if isinstance(responses, list) else [responses]
        self.calls: list[dict[str, Any]] = []

    def create(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        item = self.responses.pop(0) if len(self.responses) > 1 else self.responses[0]
        if isinstance(item, Exception):
            raise item
        return item


class FakeOpenAI:
    completions: FakeCompletions
    init_calls: list[dict[str, Any]] = []

    def __init__(self, **kwargs: Any) -> None:
        type(self).init_calls.append(kwargs)
        self.chat = types.SimpleNamespace(completions=type(self).completions)


def _install_openai(monkeypatch: pytest.MonkeyPatch, response: Any) -> FakeCompletions:
    completions = FakeCompletions(response)
    FakeOpenAI.completions = completions
    FakeOpenAI.init_calls = []

    module = types.ModuleType("openai")
    module.OpenAI = FakeOpenAI  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "openai", module)
    return completions


def _llm_response(
    content: str | None = "你好",
    tool_calls: list[Any] | None = None,
    prompt_tokens: int | None = 12,
) -> types.SimpleNamespace:
    usage = None if prompt_tokens is None else types.SimpleNamespace(prompt_tokens=prompt_tokens)
    message = types.SimpleNamespace(content=content, tool_calls=tool_calls)
    return types.SimpleNamespace(
        choices=[types.SimpleNamespace(message=message)],
        usage=usage,
        request_id="req-llm",
    )


def _tool_call(name: str, arguments: str) -> types.SimpleNamespace:
    return types.SimpleNamespace(id="call-1", function=types.SimpleNamespace(name=name, arguments=arguments))


def test_chat_without_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    completions = _install_openai(monkeypatch, _llm_response())
    client = LLMClient("key", timeout_s=12)

    result = client.chat([{"role": "user", "content": "hi"}])

    assert result.content == "你好"
    assert result.tool_calls == []
    assert result.input_tokens == 12
    assert "tools" not in completions.calls[0]
    assert completions.calls[0]["temperature"] == 0
    assert completions.calls[0]["timeout"] == 12
    assert FakeOpenAI.init_calls[0]["timeout"] == 12
    assert FakeOpenAI.init_calls[0]["max_retries"] == 0


def test_chat_reuses_sdk_client(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_openai(monkeypatch, _llm_response())
    client = LLMClient("key")

    client.chat([{"role": "user", "content": "hi"}])
    client.chat([{"role": "user", "content": "hi again"}])

    assert len(FakeOpenAI.init_calls) == 1


def test_llm_warmup_sends_minimal_request_without_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    completions = _install_openai(monkeypatch, _llm_response())
    client = LLMClient("key", timeout_s=9)

    client.warmup()

    assert completions.calls[0]["max_tokens"] == 1
    assert completions.calls[0]["timeout"] == 9
    assert log_mod.current_turn() is None


def test_chat_parses_tool_calls_and_invalid_arguments(monkeypatch: pytest.MonkeyPatch) -> None:
    tool_calls = [
        _tool_call("check_inventory", '{"sku": "SKU-1001"}'),
        _tool_call("broken", "{not json"),
        _tool_call("list", "[1, 2]"),
    ]
    completions = _install_openai(monkeypatch, _llm_response(content=None, tool_calls=tool_calls, prompt_tokens=None))
    client = LLMClient("key")

    result = client.chat([{"role": "user", "content": "hi"}], tools=[{"type": "function"}])

    assert result.content == ""
    assert result.input_tokens == 0
    assert [call.name for call in result.tool_calls] == ["check_inventory", "broken", "list"]
    assert result.tool_calls[0].arguments == {"sku": "SKU-1001"}
    assert result.tool_calls[1].arguments == {}
    assert result.tool_calls[2].arguments == {}
    assert completions.calls[0]["tools"] == [{"type": "function"}]


def test_complete_delegates_to_chat(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_openai(monkeypatch, _llm_response(content="ok"))

    assert LLMClient("key").complete([{"role": "user", "content": "hi"}]) == "ok"


def test_chat_propagates_non_retryable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    completions = _install_openai(monkeypatch, ValueError("bad input"))
    client = LLMClient("key", max_retries=1)

    with pytest.raises(ValueError, match="bad input"):
        client.chat([{"role": "user", "content": "hi"}])

    assert len(completions.calls) == 1


def test_chat_retries_retryable_error(monkeypatch: pytest.MonkeyPatch) -> None:
    completions = _install_openai(monkeypatch, [TimeoutError("slow"), _llm_response()])
    monkeypatch.setattr(llm_client.time, "sleep", lambda _seconds: None)
    client = LLMClient("key", max_retries=1)

    result = client.chat([{"role": "user", "content": "hi"}])

    assert result.content == "你好"
    assert len(completions.calls) == 2


def test_chat_raises_after_retry_exhausted(monkeypatch: pytest.MonkeyPatch) -> None:
    completions = _install_openai(monkeypatch, [TimeoutError("slow"), TimeoutError("slow")])
    monkeypatch.setattr(llm_client.time, "sleep", lambda _seconds: None)
    client = LLMClient("key", max_retries=1)

    with pytest.raises(TimeoutError, match="slow"):
        client.chat([{"role": "user", "content": "hi"}])

    assert len(completions.calls) == 2


class _StatusError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (TimeoutError("slow"), True),
        (ConnectionError("down"), True),
        (_StatusError(429), True),
        (_StatusError(503), True),
        (ValueError("bad"), False),
    ],
)
def test_llm_retryable_matrix(exc: Exception, expected: bool) -> None:
    assert llm_client._is_retryable_llm(exc) is expected


def test_chat_propagates_turn_budget_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_openai(monkeypatch, log_mod.TurnBudgetExceeded("llm"))
    client = LLMClient("key")

    with pytest.raises(log_mod.TurnBudgetExceeded):
        client.chat([{"role": "user", "content": "hi"}])


def test_chat_records_tokens_into_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_openai(monkeypatch, _llm_response(prompt_tokens=45))
    client = LLMClient("key")
    logger = log_mod.TurnLogger()

    with logger.turn() as turn:
        client.chat([{"role": "user", "content": "hi"}])

    assert turn.total_input_tokens == 45


def test_chat_stops_before_sdk_when_budget_exhausted(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_openai(monkeypatch, _llm_response())
    client = LLMClient("key")
    logger = log_mod.TurnLogger()

    with pytest.raises(log_mod.TurnBudgetExceeded):
        with logger.turn(max_turn_seconds=0):
            client.chat([{"role": "user", "content": "hi"}])

    assert FakeOpenAI.init_calls == []


@pytest.mark.parametrize(
    ("raw", "expected"),
    [(None, {}), ('{"sku": "x"}', {"sku": "x"}), ("[1]", {}), ("oops", {})],
)
def test_parse_arguments(raw: str | None, expected: dict[str, Any]) -> None:
    assert LLMClient._parse_arguments(raw) == expected


def test_llm_client_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    llm_client.main()

    assert "qwen-flash" in capsys.readouterr().out


def main() -> None:
    raise SystemExit(pytest.main([__file__, "-v"]))


if __name__ == "__main__":
    main()
