"""重判：JSON 解析失败、超时、label 越界与重试。"""

from __future__ import annotations

import pytest

from shopbot.router import rejudge as rejudge_mod

RejudgeClient = rejudge_mod.RejudgeClient
RejudgeResult = rejudge_mod.RejudgeResult


class FakeLLM:
    def __init__(self, outputs: list[str | Exception]) -> None:
        self.outputs = list(outputs)
        self.calls: list[list[dict]] = []

    def complete(self, messages: list[dict]) -> str:
        self.calls.append(messages)
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return output


def _client(*outputs: str | Exception) -> tuple[RejudgeClient, FakeLLM]:
    llm = FakeLLM(list(outputs))
    return RejudgeClient(llm, model="qwen-flash", max_retries=1, timeout_s=15), llm


def test_valid_json_returns_label() -> None:
    client, _ = _client('{"label": "logistics", "confidence": 0.91}')
    result = client.rejudge("intent", "到哪了", [])
    assert result is not None
    assert result.label == "logistics"
    assert result.confidence == pytest.approx(0.91)


def test_invalid_json_retries_then_returns_none() -> None:
    client, llm = _client("not json", "still not json")
    assert client.rejudge("intent", "帮我退货", []) is None
    assert len(llm.calls) == 2


def test_retry_then_success() -> None:
    client, llm = _client("not json", '{"label": "return", "confidence": 0.8}')
    result = client.rejudge("intent", "帮我退货", [])
    assert result is not None
    assert result.label == "return"
    assert len(llm.calls) == 2


def test_timeout_returns_none() -> None:
    client, llm = _client(TimeoutError("timeout"), TimeoutError("timeout"))
    assert client.rejudge("is_shopping", "你好", []) is None
    assert len(llm.calls) == 2


def test_intent_label_outside_subset_returns_none() -> None:
    client, _ = _client('{"label": "shopping", "confidence": 0.9}')
    assert client.rejudge("intent", "你好", []) is None


def test_is_shopping_labels_accepted() -> None:
    client, _ = _client('{"label": "not_shopping", "confidence": 0.8}')
    result = client.rejudge("is_shopping", "帮我写代码", [])
    assert isinstance(result, RejudgeResult)
    assert result.label == "not_shopping"


def test_prompt_contains_user_input_and_history() -> None:
    client, llm = _client('{"label": "return", "confidence": 0.8}')
    client.rejudge(
        "intent",
        "那运费谁出？",
        [{"role": "user", "content": "我想退货"}],
    )
    rendered = str(llm.calls[0])
    assert "那运费谁出" in rendered
    assert "我想退货" in rendered


def main() -> None:
    raise SystemExit(pytest.main([__file__, "-v"]))


if __name__ == "__main__":
    main()
