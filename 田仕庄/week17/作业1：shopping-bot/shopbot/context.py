"""会话上下文：按轮保存消息，提供只读快照、增量合并与文本历史视图。"""

from __future__ import annotations

import copy
import json
from typing import TypedDict


class RouterState(TypedDict):
    history: list[dict[str, str]]
    user_input: str


def _message_size(message: dict) -> int:
    return len(json.dumps(message, ensure_ascii=False, default=str))


class ConversationContext:
    def __init__(
        self,
        max_turns: int = 10,
        max_chars: int = 24000,
        router_history_max_chars: int = 4000,
    ) -> None:
        self.max_turns = max_turns
        self.max_chars = max_chars
        self.router_history_max_chars = router_history_max_chars
        self._turns: list[list[dict]] = []
        self._chars = 0

    def add_turn(self, messages: list[dict]) -> None:
        """追加一轮消息；只写新增内容，不重写既有轮次。"""
        stored = copy.deepcopy(messages)
        self._turns.append(stored)
        self._chars += sum(_message_size(message) for message in stored)
        self._truncate()

    def snapshot(self) -> list[dict]:
        """返回全部消息的独立副本，可安全交给子 Agent 作为只读快照。"""
        return copy.deepcopy([message for turn in self._turns for message in turn])

    def router_state(self, user_input: str) -> RouterState:
        """Router 只看文本历史，并裁剪到独立字符预算，避免决策输入随会话无界增长。"""
        history = [
            {"role": message["role"], "content": message["content"]}
            for turn in self._turns
            for message in turn
            if message.get("role") in {"user", "assistant"} and message.get("content")
        ]

        trimmed: list[dict[str, str]] = []
        used = 0
        for message in reversed(history):
            size = len(message["content"])
            # 至少保留最近一条，单条超预算时也不返回空历史
            if trimmed and used + size > self.router_history_max_chars:
                break
            trimmed.append(message)
            used += size
        trimmed.reverse()
        return {"history": trimmed, "user_input": user_input}

    def _truncate(self) -> None:
        while len(self._turns) > self.max_turns:
            self._drop_oldest()
        # 至少保留最新一轮，避免单轮超出字符预算时上下文被清空
        while len(self._turns) > 1 and self._chars > self.max_chars:
            self._drop_oldest()

    def _drop_oldest(self) -> None:
        removed = self._turns.pop(0)
        self._chars -= sum(_message_size(message) for message in removed)


def main() -> None:
    context = ConversationContext(max_turns=10, max_chars=24000)
    context.add_turn(
        [
            {"role": "user", "content": "帮我查下订单 20241201001 的物流"},
            {"role": "assistant", "content": "包裹已到达北京分拨中心"},
        ]
    )
    print(context.router_state("大概什么时候到？"))


if __name__ == "__main__":
    main()
