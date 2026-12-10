"""路由图：六个去向 + JEV 失败 + LLM 失败；全部使用假客户端，不触网。"""

import asyncio

import pytest

from fakes import FAKE_REPLIES, FakeJEVClient
from graph import AGENTS, CLARIFY_TEXT, UNKNOWN_TEXT, build_graph
from schemas import AgentSpec, JEVError, RoutingDecision


def collect(graph, question: str) -> list[dict]:
    """跑一遍图，收集全部 custom 事件。"""

    async def run() -> list[dict]:
        events = []
        async for event in graph.astream(
            {"question": question, "decision": None, "node": "", "reply": ""}, stream_mode="custom"
        ):
            events.append(event)
        return events

    return asyncio.run(run())


def types(events: list[dict]) -> list[str]:
    return [event["type"] for event in events]


def reply(events: list[dict]) -> str:
    return "".join(event["text"] for event in events if event["type"] == "token")


@pytest.mark.parametrize(
    ("question", "agent_key"),
    [
        ("想买一款 500 元以内的蓝牙耳机，有什么推荐？", "presale"),
        ("刚买的电饭煲按键失灵了，怎么办？", "aftersale"),
        ("我昨天下单的鞋子什么时候能发货？", "logistics"),
        ("买了七天的外套想退货，怎么申请？", "return_exchange"),
    ],
)
def test_shopping_question_reaches_matching_agent(graph, fake_llm, question, agent_key) -> None:
    events = collect(graph, question)

    assert types(events)[:2] == ["route", "agent"]
    assert types(events)[2:] == ["token"] * (len(events) - 2)
    route, agent = events[0], events[1]
    assert route["target"] == f"{agent_key}_agent"
    assert route["is_shopping"] >= 0.5
    assert route["category"] == agent_key
    assert agent == {
        "type": "agent",
        "node": f"{agent_key}_agent",
        "name": AGENTS[agent_key].name,
        "category": agent_key,
    }
    assert reply(events) == FAKE_REPLIES[agent_key]
    assert fake_llm.calls == [agent_key]


def test_non_shopping_question_gets_unknown_without_llm(graph, fake_llm) -> None:
    events = collect(graph, "今天天气怎么样？")

    assert types(events) == ["route", "agent", "token"]
    assert events[0]["is_shopping"] < 0.5
    assert events[0]["target"] == "unknown"
    assert events[1]["category"] == "none"
    assert reply(events) == UNKNOWN_TEXT
    assert "不知道" in UNKNOWN_TEXT
    assert fake_llm.calls == []


def test_unclear_category_gets_clarify_without_llm(graph, fake_llm) -> None:
    events = collect(graph, "我的订单有问题")

    assert types(events) == ["route", "agent", "token"]
    assert events[0]["is_shopping"] >= 0.5
    assert events[0]["category"] == "other"
    assert events[0]["target"] == "clarify"
    assert events[1]["category"] == "other"
    assert reply(events) == CLARIFY_TEXT
    assert fake_llm.calls == []


def test_low_confidence_category_gets_clarify_without_llm(fake_llm) -> None:
    """类别是四类之一但置信度低于阈值 → clarify，不调 LLM。"""

    class LowConfidenceJEV:
        def decide(self, question: str) -> RoutingDecision:
            return RoutingDecision(
                is_shopping=0.9,
                category="logistics",
                confidence=0.4,
                probabilities={"logistics": 0.4, "other": 0.3, "presale": 0.3},
            )

    graph = build_graph(LowConfidenceJEV(), fake_llm)

    events = collect(graph, "这个大概多久")

    assert types(events) == ["route", "agent", "token"]
    assert events[0]["target"] == "clarify"
    assert events[1]["category"] == "other"
    assert reply(events) == CLARIFY_TEXT
    assert fake_llm.calls == []


def test_route_event_carries_probabilities_and_latency(graph) -> None:
    events = collect(graph, "我昨天下单的鞋子什么时候能发货？")

    route = events[0]
    expected_keys = {"presale", "aftersale", "logistics", "return_exchange", "other"}
    assert set(route["probabilities"]) == expected_keys
    assert route["confidence"] == 0.95
    assert route["latency_ms"] == 88.0
    assert route["input_tokens"] == 260


def test_jev_failure_emits_only_error(fake_llm) -> None:
    graph = build_graph(FakeJEVClient(error="JEV 请求失败（HTTP 503）"), fake_llm)

    events = collect(graph, "我昨天下单的鞋子什么时候能发货？")

    assert types(events) == ["error"]
    assert "503" in events[0]["message"]
    assert fake_llm.calls == []


def test_llm_failure_emits_agent_then_error(fake_llm) -> None:
    class BrokenLLM:
        async def stream_reply(self, spec: AgentSpec, question: str):
            raise RuntimeError("上游模型超时")
            yield ""  # pragma: no cover — 让本函数成为异步生成器

    graph = build_graph(FakeJEVClient(), BrokenLLM())

    events = collect(graph, "我昨天下单的鞋子什么时候能发货？")

    assert types(events) == ["route", "agent", "error"]
    assert "上游模型超时" in events[2]["message"]


def test_four_agents_are_defined_separately() -> None:
    assert list(AGENTS) == ["presale", "aftersale", "logistics", "return_exchange"]
    assert len({spec.instructions for spec in AGENTS.values()}) == 4
    assert len({spec.name for spec in AGENTS.values()}) == 4


def test_jev_error_is_not_swallowed_as_decision() -> None:
    with pytest.raises(JEVError):
        FakeJEVClient(error="boom").decide("随便问问")
