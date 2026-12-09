"""上下文：快照只读、增量合并、轮数/字符截断与 Router state 过滤。"""

from __future__ import annotations

import pytest

from shopbot.context import ConversationContext


def _turn(user: str, assistant: str) -> list[dict]:
    return [
        {"role": "user", "content": user},
        {"role": "assistant", "content": assistant},
    ]


def test_snapshot_returns_isolated_copy() -> None:
    ctx = ConversationContext(max_turns=10, max_chars=24000)
    ctx.add_turn(_turn("你好", "您好"))
    snapshot = ctx.snapshot()
    assert [m["content"] for m in snapshot] == ["你好", "您好"]
    snapshot.append({"role": "user", "content": "篡改"})
    assert len(ctx.snapshot()) == 2


def test_truncates_by_turn_count() -> None:
    ctx = ConversationContext(max_turns=2, max_chars=24000)
    for index in range(3):
        ctx.add_turn(_turn(f"u{index}", f"a{index}"))
    contents = [m["content"] for m in ctx.snapshot()]
    assert contents == ["u1", "a1", "u2", "a2"]


def test_truncates_oldest_turns_by_char_budget() -> None:
    ctx = ConversationContext(max_turns=10, max_chars=12)
    ctx.add_turn(_turn("a" * 5, "b" * 5))
    ctx.add_turn(_turn("c" * 4, "d" * 4))
    contents = [m["content"] for m in ctx.snapshot()]
    assert contents == ["c" * 4, "d" * 4]


def test_router_state_contains_only_text_history() -> None:
    ctx = ConversationContext(max_turns=10, max_chars=24000)
    ctx.add_turn(
        [
            {"role": "user", "content": "帮我查订单"},
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [{"id": "call-1", "function": {"name": "query_order"}}],
            },
            {"role": "tool", "tool_call_id": "call-1", "content": '{"status": "运输中"}'},
            {"role": "assistant", "content": "包裹运输中"},
        ]
    )
    state = ctx.router_state("到哪了")
    assert state["user_input"] == "到哪了"
    assert [m["role"] for m in state["history"]] == ["user", "assistant"]
    assert state["history"][-1]["content"] == "包裹运输中"
    assert all("tool_calls" not in message for message in state["history"])
    assert len(ctx.snapshot()) == 4


def test_router_state_caps_history_by_its_own_budget() -> None:
    ctx = ConversationContext(
        max_turns=10,
        max_chars=24000,
        router_history_max_chars=12,
    )
    ctx.add_turn(_turn("a" * 5, "b" * 5))
    ctx.add_turn(_turn("c" * 5, "d" * 5))

    state = ctx.router_state("下一句")

    assert [m["content"] for m in state["history"]] == ["c" * 5, "d" * 5]
    assert len(ctx.snapshot()) == 4


def test_router_state_keeps_latest_message_even_if_over_budget() -> None:
    ctx = ConversationContext(router_history_max_chars=3)
    ctx.add_turn(_turn("old", "很长的一条回复"))

    state = ctx.router_state("继续")

    assert [m["content"] for m in state["history"]] == ["很长的一条回复"]


def test_char_budget_remains_correct_after_repeated_truncation() -> None:
    ctx = ConversationContext(max_turns=10, max_chars=12)
    for index in range(5):
        ctx.add_turn(_turn(f"u{index}" * 3, f"a{index}" * 3))

    contents = [m["content"] for m in ctx.snapshot()]

    assert contents == ["u4" * 3, "a4" * 3]


def test_char_budget_counts_tool_call_arguments() -> None:
    ctx = ConversationContext(max_turns=10, max_chars=300)
    ctx.add_turn(
        [
            {"role": "user", "content": "查库存"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call-1",
                        "type": "function",
                        "function": {
                            "name": "check_inventory",
                            "arguments": "x" * 500,
                        },
                    }
                ],
            },
        ]
    )
    ctx.add_turn(_turn("下一轮", "回复"))

    contents = [m["content"] for m in ctx.snapshot()]
    assert contents == ["下一轮", "回复"]


def test_merge_appends_without_rewriting_old_messages() -> None:
    ctx = ConversationContext(max_turns=10, max_chars=24000)
    ctx.add_turn(_turn("第一轮", "回复一"))
    before = ctx.snapshot()
    ctx.add_turn(_turn("第二轮", "回复二"))
    after = ctx.snapshot()
    assert after[: len(before)] == before
    assert [m["content"] for m in after[len(before) :]] == ["第二轮", "回复二"]


def main() -> None:
    raise SystemExit(pytest.main([__file__, "-v"]))


if __name__ == "__main__":
    main()
