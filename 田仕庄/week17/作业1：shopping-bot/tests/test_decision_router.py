"""决策路由：各 fallback 分支、缺字段、越界与重判回流。"""

from __future__ import annotations

import copy
from pathlib import Path

import pytest
from pydantic import BaseModel

from shopbot.clients import decision_client
from shopbot.config import loader
from shopbot.router import decision_router
from shopbot.router import rejudge as rejudge_mod

DecisionRouter = decision_router.DecisionRouter
DecisionResponse = decision_client.DecisionResponse
RejudgeResult = rejudge_mod.RejudgeResult


class FakeDecisionClient:
    def __init__(self, response: dict | None = None, error: Exception | None = None) -> None:
        self.response = response
        self.error = error
        self.calls = 0

    def decide(self, user_input: str, history: list[dict] | None = None) -> DecisionResponse:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return DecisionResponse.model_validate(self.response)


class FakeRejudge:
    def __init__(self, label: str | None = None, error: Exception | None = None) -> None:
        self.label = label
        self.error = error
        self.calls: list[str] = []

    def rejudge(self, question: str, user_input: str, history: list[dict] | None = None) -> RejudgeResult | None:
        self.calls.append(question)
        if self.error is not None:
            raise self.error
        if self.label is None:
            return None
        return RejudgeResult(label=self.label, confidence=0.9)


@pytest.fixture
def policy(router_policy_path: Path):
    return loader.load_router_policy(router_policy_path, environ={})


def _route(policy, response: dict | None, rejudge: FakeRejudge | None = None, error: Exception | None = None):
    rejudge = rejudge or FakeRejudge()
    router = DecisionRouter(policy, FakeDecisionClient(response, error), rejudge)
    return router.route("测试输入", []), rejudge


@pytest.mark.parametrize(
    ("key", "intent"),
    [
        ("shopping_presale", "presale"),
        ("shopping_aftersale", "aftersale"),
        ("shopping_logistics", "logistics"),
        ("shopping_return", "return"),
    ],
)
def test_high_confidence_routes_each_intent(policy, decision_responses, key: str, intent: str) -> None:
    decision, rejudge = _route(policy, decision_responses[key])
    assert decision.is_shopping is True
    assert decision.intent == intent
    assert decision.fallback_stage == "none"
    assert rejudge.calls == []


def test_confident_not_shopping(policy, decision_responses) -> None:
    decision, _ = _route(policy, decision_responses["not_shopping"])
    assert decision.is_shopping is False
    assert decision.intent is None


def test_missing_is_shopping_is_unavailable(policy, decision_responses) -> None:
    decision, _ = _route(policy, decision_responses["missing_is_shopping"])
    assert decision.is_shopping is False
    assert decision.intent is None
    assert decision.fallback_stage == "is_shopping"


def test_noul_out_of_range_is_unavailable(policy, decision_responses) -> None:
    decision, _ = _route(policy, decision_responses["noul_out_of_range"])
    assert decision.intent is None
    assert decision.fallback_stage == "is_shopping"


def test_low_intent_confidence_triggers_rejudge(policy, decision_responses) -> None:
    rejudge = FakeRejudge(label="logistics")
    decision, _ = _route(policy, decision_responses["intent_low_confidence"], rejudge)
    assert rejudge.calls == ["intent"]
    assert decision.intent == "logistics"
    assert decision.fallback_stage == "intent"


def test_rejudge_illegal_label_returns_unknown(policy, decision_responses) -> None:
    decision, _ = _route(policy, decision_responses["intent_low_confidence"], FakeRejudge(label="shopping"))
    assert decision.intent is None
    assert decision.fallback_stage == "intent"


def test_rejudge_failure_returns_unknown(policy, decision_responses) -> None:
    decision, _ = _route(
        policy, decision_responses["intent_low_confidence"], FakeRejudge(error=RuntimeError("boom"))
    )
    assert decision.intent is None


def test_missing_intent_triggers_rejudge(policy, decision_responses) -> None:
    rejudge = FakeRejudge(label="return")
    decision, _ = _route(policy, decision_responses["missing_intent"], rejudge)
    assert rejudge.calls == ["intent"]
    assert decision.intent == "return"


def test_invalid_choice_triggers_rejudge(policy, decision_responses) -> None:
    rejudge = FakeRejudge(label="presale")
    decision, _ = _route(policy, decision_responses["invalid_choice"], rejudge)
    assert rejudge.calls == ["intent"]
    assert decision.intent == "presale"


def test_is_shopping_rejudge_recovers_with_original_confidence(router_policy_path: Path, decision_responses) -> None:
    policy = loader.load_router_policy(router_policy_path, environ={"ROUTER_PRESET": "lenient"})
    response = copy.deepcopy(decision_responses["is_shopping_low"])
    response["answers"]["is_shopping"]["noul"] = 0.2
    rejudge = FakeRejudge(label="shopping")
    decision, _ = _route(policy, response, rejudge)
    assert rejudge.calls == ["is_shopping"]
    assert decision.is_shopping is True
    assert decision.intent == "presale"
    assert decision.fallback_stage == "is_shopping"


def test_is_shopping_rejudge_to_not_shopping(router_policy_path: Path, decision_responses) -> None:
    policy = loader.load_router_policy(router_policy_path, environ={"ROUTER_PRESET": "lenient"})
    response = copy.deepcopy(decision_responses["is_shopping_low"])
    response["answers"]["is_shopping"]["noul"] = 0.2
    decision, _ = _route(policy, response, FakeRejudge(label="not_shopping"))
    assert decision.is_shopping is False
    assert decision.intent is None


def test_decision_failure_uses_is_shopping_fallback(policy) -> None:
    decision, rejudge = _route(policy, None, error=RuntimeError("REQUEST_TIMEOUT"))
    assert decision.intent is None
    assert decision.fallback_stage == "is_shopping"
    assert rejudge.calls == []


def test_lenient_accept_uses_choice_without_rejudge(router_policy_path: Path, decision_responses) -> None:
    policy = loader.load_router_policy(router_policy_path, environ={"ROUTER_PRESET": "lenient"})
    decision, rejudge = _route(policy, decision_responses["intent_low_confidence"])
    assert decision.intent == "return"
    assert rejudge.calls == []


def test_response_mapping_unwraps_nested_sdk_models() -> None:
    class Nested(BaseModel):
        value: int

    class Response(BaseModel):
        answers: Nested
        usage: Nested

    mapped = decision_client._as_mapping(Response(answers=Nested(value=1), usage=Nested(value=2)))

    assert mapped == {"answers": {"value": 1}, "usage": {"value": 2}}


def main() -> None:
    raise SystemExit(pytest.main([__file__, "-v"]))


if __name__ == "__main__":
    main()
