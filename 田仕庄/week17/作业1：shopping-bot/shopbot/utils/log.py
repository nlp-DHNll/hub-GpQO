"""结构化日志与单轮预算：三层关联 ID、turn_summary、错误事件。"""

from __future__ import annotations

import contextvars
import json
import logging
import os
import sys
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

LOGGER_NAME = "shopbot"
LOGGER = logging.getLogger(LOGGER_NAME)
LOGGER.propagate = False
LOGGER.addHandler(logging.NullHandler())

_ID_KEYS = ("conversation_id", "turn_id", "call_id", "request_id")


class TurnBudgetExceeded(RuntimeError):
    def __init__(self, stage: str) -> None:
        self.stage = stage
        super().__init__(f"单轮预算耗尽于 {stage}")


class _JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "event": getattr(record, "event", None),
            "message": record.getMessage(),
        }
        for key in _ID_KEYS:
            payload[key] = getattr(record, key, None)
        payload.update(getattr(record, "fields", None) or {})
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: str | None = None) -> None:
    for handler in list(LOGGER.handlers):
        if isinstance(handler, logging.NullHandler):
            LOGGER.removeHandler(handler)
    if not any(getattr(handler, "shopbot_handler", False) for handler in LOGGER.handlers):
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(_JsonFormatter())
        setattr(handler, "shopbot_handler", True)
        LOGGER.addHandler(handler)
    LOGGER.setLevel((level or os.environ.get("LOG_LEVEL", "INFO")).upper())


def new_call_id() -> str:
    return str(uuid.uuid4())


def request_id_of(value: Any) -> str | None:
    request_id = getattr(value, "request_id", None) or getattr(value, "_request_id", None)
    return str(request_id) if request_id else None


def error_code_of(exc: BaseException) -> str | None:
    for attribute in ("code", "error_code", "status_code"):
        value = getattr(exc, attribute, None)
        if value:
            return str(value)
    return None


_UNSET = object()


def _emit(
    level: int,
    event: str,
    message: str = "",
    *,
    conversation_id: Any = _UNSET,
    turn_id: Any = _UNSET,
    call_id: str | None = None,
    request_id: str | None = None,
    **fields: Any,
) -> None:
    turn = current_turn()
    if conversation_id is _UNSET:
        conversation_id = turn.conversation_id if turn is not None else None
    if turn_id is _UNSET:
        turn_id = turn.turn_id if turn is not None else None
    LOGGER.log(
        level,
        message or event,
        extra={
            "event": event,
            "conversation_id": conversation_id,
            "turn_id": turn_id,
            "call_id": call_id,
            "request_id": request_id,
            "fields": fields,
        },
    )


def log_info(event: str, *, call_id: str | None = None, request_id: str | None = None, **fields: Any) -> None:
    _emit(logging.INFO, event, call_id=call_id, request_id=request_id, **fields)


def log_error(
    stage: str,
    exc: BaseException,
    *,
    call_id: str,
    attempt: int = 1,
    retryable: bool = False,
    request_id: str | None = None,
    error_code: str | None = None,
) -> None:
    _emit(
        logging.ERROR,
        "error",
        f"{stage}: {type(exc).__name__}",
        call_id=call_id,
        request_id=request_id,
        stage=stage,
        exception_type=type(exc).__name__,
        error_code=error_code or error_code_of(exc),
        retryable=retryable,
        attempt=attempt,
    )
    turn = current_turn()
    if turn is not None:
        turn.error_count += 1


def log_startup_error(stage: str, exc: BaseException) -> None:
    _emit(
        logging.ERROR,
        "error",
        f"startup {stage}: {type(exc).__name__}",
        conversation_id=None,
        turn_id=None,
        call_id=new_call_id(),
        request_id=request_id_of(exc),
        stage=stage,
        exception_type=type(exc).__name__,
        error_code=error_code_of(exc),
        retryable=False,
        attempt=1,
    )


class TurnLog:
    def __init__(
        self,
        conversation_id: str,
        turn_id: int,
        preset: str | None = None,
        thresholds: dict[str, float] | None = None,
        max_turn_seconds: float = 60.0,
    ) -> None:
        self.conversation_id = conversation_id
        self.turn_id = turn_id
        self.preset = preset
        self.thresholds = dict(thresholds or {})
        self.started_at = time.monotonic()
        self.deadline = self.started_at + max_turn_seconds

        self.is_shopping_p_yes: float | None = None
        self.intent_choice: str | None = None
        self.intent_confidence: float | None = None
        self.fallback_stage = "none"
        self.final_intent = "unknown"
        self.answer_source = "unknown"
        self.total_input_tokens = 0
        self.timed_out = False
        self.error_count = 0

        self.rejudge_used = False
        self.rejudge_reason: str | None = None
        self.rejudge_label: str | None = None
        self.rejudge_outcome: str | None = None

    def remaining(self) -> float:
        return self.deadline - time.monotonic()

    def latency_ms(self) -> float:
        return round((time.monotonic() - self.started_at) * 1000, 1)

    def add_tokens(self, tokens: int) -> None:
        self.total_input_tokens += max(0, tokens)

    def record_decision(
        self,
        *,
        p_yes: float | None,
        choice: str | None,
        confidence: float | None,
    ) -> None:
        self.is_shopping_p_yes = p_yes
        self.intent_choice = choice
        self.intent_confidence = confidence

    def mark_rejudge(self, reason: str) -> None:
        self.rejudge_used = True
        self.rejudge_reason = reason

    def record_rejudge_label(self, label: str | None) -> None:
        self.rejudge_label = label

    def record_rejudge_outcome(self, outcome: str) -> None:
        self.rejudge_outcome = outcome

    def error(
        self,
        stage: str,
        exc: BaseException,
        *,
        call_id: str,
        attempt: int = 1,
        retryable: bool = False,
        request_id: str | None = None,
        error_code: str | None = None,
    ) -> None:
        log_error(
            stage,
            exc,
            call_id=call_id,
            attempt=attempt,
            retryable=retryable,
            request_id=request_id,
            error_code=error_code,
        )

    def emit_summary(self) -> None:
        _emit(
            logging.INFO,
            "turn_summary",
            conversation_id=self.conversation_id,
            turn_id=self.turn_id,
            preset=self.preset,
            thresholds={
                "is_shopping": self.thresholds.get("is_shopping"),
                "intent": self.thresholds.get("intent"),
            },
            is_shopping={"p_yes": self.is_shopping_p_yes},
            intent={"choice": self.intent_choice, "confidence": self.intent_confidence},
            fallback_stage=self.fallback_stage,
            rejudge={
                "used": self.rejudge_used,
                "reason": self.rejudge_reason,
                "label": self.rejudge_label,
                "outcome": self.rejudge_outcome,
            },
            final_intent=self.final_intent,
            answer_source=self.answer_source,
            latency_ms=self.latency_ms(),
            total_input_tokens=self.total_input_tokens,
            timed_out=self.timed_out,
        )


class TurnLogger:
    def __init__(
        self,
        conversation_id: str | None = None,
        preset: str | None = None,
        thresholds: dict[str, float] | None = None,
    ) -> None:
        self.conversation_id = conversation_id or uuid.uuid4().hex
        self.preset = preset
        self.thresholds = dict(thresholds or {})
        self._turn_id = 0

    @contextmanager
    def turn(self, max_turn_seconds: float = 60.0) -> Iterator[TurnLog]:
        self._turn_id += 1
        turn = TurnLog(
            self.conversation_id,
            self._turn_id,
            preset=self.preset,
            thresholds=self.thresholds,
            max_turn_seconds=max_turn_seconds,
        )
        token = _CURRENT_TURN.set(turn)
        try:
            yield turn
        finally:
            _CURRENT_TURN.reset(token)


_CURRENT_TURN: contextvars.ContextVar[TurnLog | None] = contextvars.ContextVar(
    "shopbot_turn", default=None
)
_CALL_TIMEOUT: contextvars.ContextVar[float | None] = contextvars.ContextVar(
    "shopbot_call_timeout", default=None
)


def current_turn() -> TurnLog | None:
    return _CURRENT_TURN.get()


@contextmanager
def call_timeout(seconds: float) -> Iterator[None]:
    token = _CALL_TIMEOUT.set(seconds)
    try:
        yield
    finally:
        _CALL_TIMEOUT.reset(token)


def request_timeout(configured: float, stage: str, call_id: str, attempt: int = 1) -> float:
    limit = configured
    scoped = _CALL_TIMEOUT.get()
    if scoped is not None:
        limit = min(limit, scoped)
    turn = current_turn()
    if turn is None:
        return limit
    remaining = turn.remaining()
    if remaining <= 0:
        turn.error(
            stage,
            TurnBudgetExceeded(stage),
            call_id=call_id,
            attempt=attempt,
            retryable=False,
            error_code="TURN_BUDGET_EXCEEDED",
        )
        raise TurnBudgetExceeded(stage)
    return min(limit, remaining)


def main() -> None:
    configure_logging("INFO")
    logger = TurnLogger(preset="balanced", thresholds={"is_shopping": 0.5, "intent": 0.8})
    with logger.turn(max_turn_seconds=60) as turn:
        turn.record_decision(p_yes=0.91, choice="presale", confidence=0.93)
        turn.add_tokens(1200)
        turn.answer_source = "agent"
        turn.final_intent = "presale"
        log_info("demo_call", call_id=new_call_id(), request_id="req-demo", stage="llm")
        turn.emit_summary()


if __name__ == "__main__":
    main()
