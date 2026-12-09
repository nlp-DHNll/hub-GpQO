"""主流程：无关问题回"不知道"、正常路由到对应 Agent。"""

from __future__ import annotations

import logging
import sys
import threading
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

import shopbot.main as main_mod
from shopbot.clients.decision_client import DecisionClient
from shopbot.config.loader import ConfigError, load_router_policy
from shopbot.config.schema import Settings
from shopbot.router.decision_router import RouteDecision
from shopbot.utils import log as log_mod
from shopbot.wiring import build_router_bundle

handle_turn = main_mod.handle_turn
TurnBudgetExceeded = log_mod.TurnBudgetExceeded
TurnLogger = log_mod.TurnLogger


class FakeRouter:
    def __init__(self, decision: RouteDecision) -> None:
        self.decision = decision
        self.calls: list[str] = []

    def route(self, user_input: str, history: list[dict] | None = None) -> RouteDecision:
        self.calls.append(user_input)
        return self.decision


class FakeAgent:
    def __init__(self, reply: str) -> None:
        self.reply = reply
        self.calls: list[str] = []

    def answer(self, user_input: str, history: list[dict] | None = None) -> str:
        self.calls.append(user_input)
        return self.reply


class FakeRegistry:
    def __init__(self, agents: dict[str, FakeAgent]) -> None:
        self.agents = agents

    def get(self, intent: str) -> FakeAgent:
        return self.agents[intent]


def test_oversized_input_rejected_before_routing() -> None:
    router = FakeRouter(RouteDecision(is_shopping=False, intent=None, fallback_stage="is_shopping"))

    reply = handle_turn(
        "x" * (main_mod.MAX_INPUT_CHARS + 1),
        None,
        router,
        FakeRegistry({}),
    )

    assert reply == main_mod.INPUT_TOO_LONG_REPLY
    assert router.calls == []


def test_safe_terminal_strips_escape_and_control_sequences() -> None:
    raw = "正常\n\x1b[31m红\x1b[0m\x1b]52;c;evil\x07尾\x00"

    assert main_mod.safe_terminal(raw) == "正常\n红尾"


def test_non_shopping_replies_unknown() -> None:
    agent = FakeAgent("不该被调用")
    registry = FakeRegistry({"presale": agent})
    router = FakeRouter(RouteDecision(is_shopping=False, intent=None, fallback_stage="is_shopping"))

    reply = handle_turn("帮我写代码", None, router, registry)

    assert reply == "不知道"
    assert agent.calls == []


def test_intent_fallback_unknown_replies_unknown() -> None:
    agent = FakeAgent("不该被调用")
    registry = FakeRegistry({"presale": agent})
    router = FakeRouter(RouteDecision(is_shopping=True, intent=None, fallback_stage="intent"))

    reply = handle_turn("那个东西怎么弄", None, router, registry)

    assert reply == "不知道"
    assert agent.calls == []


def test_shopping_routes_to_agent() -> None:
    agent = FakeAgent("这款手机支持 5G。")
    registry = FakeRegistry({"presale": agent})
    router = FakeRouter(RouteDecision(is_shopping=True, intent="presale", fallback_stage="none"))

    reply = handle_turn("这个手机支持5G吗？", None, router, registry)

    assert reply == "这款手机支持 5G。"
    assert agent.calls == ["这个手机支持5G吗？"]


def test_turn_budget_timeout_replies_timeout() -> None:
    class BudgetRouter:
        def route(self, user_input: str, history: list[dict] | None = None) -> RouteDecision:
            raise TurnBudgetExceeded("decision")

    reply = handle_turn("耳机有货吗", None, BudgetRouter(), FakeRegistry({}))

    assert reply == main_mod.TIMEOUT_REPLY


class FakeWarmClient:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls = 0

    def warmup(self) -> None:
        self.calls += 1
        if self.error is not None:
            raise self.error


def test_warm_up_calls_both_clients() -> None:
    decision = FakeWarmClient()
    llm = FakeWarmClient()

    failed = main_mod.warm_up(SimpleNamespace(decision_client=decision, llm=llm))

    assert decision.calls == 1
    assert llm.calls == 1
    assert failed == set()


def test_warm_up_continues_after_failure() -> None:
    decision = FakeWarmClient(error=RuntimeError("boom"))
    llm = FakeWarmClient()

    failed = main_mod.warm_up(SimpleNamespace(decision_client=decision, llm=llm))

    assert decision.calls == 1
    assert llm.calls == 1
    assert failed == {"decision"}


def test_warm_up_reports_all_failed_clients() -> None:
    decision = FakeWarmClient(error=RuntimeError("decision boom"))
    llm = FakeWarmClient(error=RuntimeError("llm boom"))

    failed = main_mod.warm_up(SimpleNamespace(decision_client=decision, llm=llm))

    assert failed == {"decision", "llm"}


@pytest.mark.parametrize(
    ("failed", "expected"),
    [
        (set(), None),
        ({"decision"}, main_mod.WARMUP_DECISION_WARNING),
        ({"llm"}, main_mod.WARMUP_LLM_WARNING),
        ({"decision", "llm"}, main_mod.WARMUP_ALL_WARNING),
    ],
)
def test_warmup_warning_matches_failure_set(
    failed: set[str], expected: str | None
) -> None:
    assert main_mod.warmup_warning(failed) == expected


class BarrierWarmClient:
    def __init__(self, barrier: threading.Barrier) -> None:
        self.barrier = barrier
        self.calls = 0
        self.ok = False

    def warmup(self) -> None:
        self.calls += 1
        try:
            self.barrier.wait(timeout=5)
            self.ok = True
        except threading.BrokenBarrierError:
            self.ok = False


def test_warm_up_runs_clients_concurrently() -> None:
    barrier = threading.Barrier(2, timeout=5)
    decision = BarrierWarmClient(barrier)
    llm = BarrierWarmClient(barrier)

    main_mod.warm_up(SimpleNamespace(decision_client=decision, llm=llm))

    assert decision.calls == 1
    assert llm.calls == 1
    assert decision.ok is True
    assert llm.ok is True


def test_build_router_bundle_shares_wiring_and_allows_client_reuse(
    router_policy_path: Path,
) -> None:
    settings = Settings(workspace_id="ws", region="cn-beijing")
    policy = load_router_policy(
        router_policy_path,
        environ={"ROUTER_PRESET": "balanced"},
    )

    bundle = build_router_bundle(
        settings,
        policy,
        "test-key",
        llm_model="qwen-eval",
    )
    reused = build_router_bundle(
        settings,
        policy,
        "test-key",
        decision_client=bundle.decision_client,
    )

    assert bundle.policy is policy
    assert bundle.router.policy is policy
    assert bundle.llm.model == "qwen-eval"
    assert bundle.llm.max_retries == settings.llm.max_retries
    assert bundle.decision_client.workspace_id == "ws"
    assert bundle.decision_client.region == "cn-beijing"
    assert reused.decision_client is bundle.decision_client


def test_build_router_bundle_rejects_old_dashscope(
    monkeypatch: pytest.MonkeyPatch,
    router_policy_path: Path,
) -> None:
    monkeypatch.setitem(sys.modules, "dashscope", types.ModuleType("dashscope"))
    settings = Settings(workspace_id="ws", region="cn-beijing")
    policy = load_router_policy(
        router_policy_path,
        environ={"ROUTER_PRESET": "balanced"},
    )

    with pytest.raises(ConfigError, match="dashscope"):
        build_router_bundle(settings, policy, "test-key")


def test_build_router_bundle_rejects_missing_openai(
    monkeypatch: pytest.MonkeyPatch,
    router_policy_path: Path,
) -> None:
    monkeypatch.setitem(sys.modules, "openai", None)
    settings = Settings(workspace_id="ws", region="cn-beijing")
    policy = load_router_policy(
        router_policy_path,
        environ={"ROUTER_PRESET": "balanced"},
    )

    with pytest.raises(ConfigError, match="openai"):
        build_router_bundle(
            settings,
            policy,
            "test-key",
            decision_client=DecisionClient("key", "ws", "cn-beijing"),
        )


def test_turn_summary_keeps_contract_fields_and_ids() -> None:
    records: list[logging.LogRecord] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = Capture()
    previous_level = log_mod.LOGGER.level
    log_mod.LOGGER.setLevel(logging.INFO)
    log_mod.LOGGER.addHandler(handler)
    logger = TurnLogger(preset="balanced", thresholds={"is_shopping": 0.5, "intent": 0.8})
    registry = FakeRegistry({"presale": FakeAgent("有货。")})
    router = FakeRouter(RouteDecision(is_shopping=True, intent="presale", fallback_stage="none"))
    try:
        handle_turn("耳机有货吗", None, router, registry, logger)
        handle_turn("耳机有货吗", None, router, registry, logger)
    finally:
        log_mod.LOGGER.removeHandler(handler)
        log_mod.LOGGER.setLevel(previous_level)

    summaries = [record for record in records if getattr(record, "event", None) == "turn_summary"]
    assert [record.turn_id for record in summaries] == [1, 2]
    assert len({record.conversation_id for record in summaries}) == 1

    summary = summaries[0]
    fields = summary.fields
    assert fields["preset"] == "balanced"
    assert fields["thresholds"] == {"is_shopping": 0.5, "intent": 0.8}
    assert fields["is_shopping"] == {"p_yes": None}
    assert fields["intent"] == {"choice": None, "confidence": None}
    assert fields["fallback_stage"] == "none"
    assert fields["rejudge"] == {
        "used": False,
        "reason": None,
        "label": None,
        "outcome": None,
    }
    assert fields["final_intent"] == "presale"
    assert fields["answer_source"] == "agent"
    assert fields["total_input_tokens"] == 0


def main() -> None:
    raise SystemExit(pytest.main([__file__, "-v"]))


if __name__ == "__main__":
    main()
