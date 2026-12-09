"""重判：用 qwen-flash 输出严格 JSON；解析、超时与 label 越界一律返回 None。"""

from __future__ import annotations

import json
import time
from typing import Protocol

from pydantic import BaseModel

from shopbot.router.prompts import LEGAL_LABELS, Question, build_rejudge_messages
from shopbot.utils.log import (
    TurnBudgetExceeded,
    call_timeout,
    log_error,
    log_info,
    new_call_id,
)


class SupportsComplete(Protocol):
    def complete(self, messages: list[dict]) -> str: ...


class RejudgeResult(BaseModel):
    label: str
    confidence: float


class RejudgeClient:
    def __init__(
        self,
        llm: SupportsComplete,
        model: str = "qwen-flash",
        max_retries: int = 1,
        timeout_s: float = 15.0,
    ) -> None:
        self.llm = llm
        self.model = model
        self.max_retries = max_retries
        self.timeout_s = timeout_s

    def rejudge(
        self,
        question: Question,
        user_input: str,
        history: list[dict] | None = None,
    ) -> RejudgeResult | None:
        messages = build_rejudge_messages(question, user_input, history)
        legal = set(LEGAL_LABELS[question])
        call_id = new_call_id()
        started = time.perf_counter()

        for attempt in range(self.max_retries + 1):
            try:
                with call_timeout(self.timeout_s):
                    raw = self.llm.complete(messages)
                data = json.loads(raw)
                label = data["label"]
                confidence = float(data["confidence"])
            except TurnBudgetExceeded:
                raise
            except Exception as exc:
                log_error(
                    "rejudge",
                    exc,
                    call_id=call_id,
                    attempt=attempt + 1,
                    retryable=attempt < self.max_retries,
                )
                continue

            if label not in legal or not 0.0 <= confidence <= 1.0:
                log_error(
                    "rejudge",
                    ValueError(f"illegal label: {label}"),
                    call_id=call_id,
                    attempt=attempt + 1,
                    retryable=False,
                    error_code="invalid_label",
                )
                return None
            log_info(
                "rejudge_call",
                call_id=call_id,
                stage="rejudge",
                question=question,
                label=label,
                confidence=confidence,
                attempts=attempt + 1,
                latency_ms=round((time.perf_counter() - started) * 1000, 1),
            )
            return RejudgeResult(label=label, confidence=confidence)

        return None


def main() -> None:
    class DemoLLM:
        def complete(self, messages: list[dict]) -> str:
            return '{"label": "return", "confidence": 0.86}'

    result = RejudgeClient(DemoLLM()).rejudge("intent", "那运费谁出？", [])
    print(result.model_dump_json() if result else "rejudge failed → unknown")


if __name__ == "__main__":
    main()
