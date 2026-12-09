"""日志契约：JSON 输出、三层 ID、启动错误、TurnLog 累加与超时取小。"""

from __future__ import annotations

import json
import logging

import pytest

from shopbot.utils import log as log_mod


@pytest.fixture
def capture_logs():
    records: list[logging.LogRecord] = []

    class Capture(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            records.append(record)

    handler = Capture()
    previous_level = log_mod.LOGGER.level
    log_mod.LOGGER.setLevel(logging.INFO)
    log_mod.LOGGER.addHandler(handler)
    try:
        yield records
    finally:
        log_mod.LOGGER.removeHandler(handler)
        log_mod.LOGGER.setLevel(previous_level)


def test_configure_logging_writes_json_lines(capsys: pytest.CaptureFixture[str]) -> None:
    handlers = list(log_mod.LOGGER.handlers)
    level = log_mod.LOGGER.level
    try:
        log_mod.configure_logging("INFO")
        log_mod.configure_logging("INFO")
        log_mod.log_info("demo", call_id="call-1", request_id="req-1", note="中文")

        stream_handlers = [h for h in log_mod.LOGGER.handlers if getattr(h, "shopbot_handler", False)]
        payload = json.loads(capsys.readouterr().err.strip().splitlines()[-1])
    finally:
        log_mod.LOGGER.handlers = handlers
        log_mod.LOGGER.setLevel(level)

    assert len(stream_handlers) == 1
    assert payload["event"] == "demo"
    assert payload["level"] == "INFO"
    assert payload["call_id"] == "call-1"
    assert payload["request_id"] == "req-1"
    assert payload["conversation_id"] is None
    assert payload["turn_id"] is None
    assert payload["note"] == "中文"


def test_error_event_carries_required_fields(capture_logs: list[logging.LogRecord]) -> None:
    logger = log_mod.TurnLogger()
    exc = RuntimeError("boom")
    exc.code = "REQUEST_TIMEOUT"  # type: ignore[attr-defined]

    with logger.turn() as turn:
        log_mod.log_error("llm", exc, call_id="call-2", attempt=2, retryable=True)

    record = capture_logs[-1]
    assert record.event == "error"
    assert record.conversation_id == turn.conversation_id
    assert record.turn_id == turn.turn_id
    assert record.fields["stage"] == "llm"
    assert record.fields["exception_type"] == "RuntimeError"
    assert record.fields["error_code"] == "REQUEST_TIMEOUT"
    assert record.fields["retryable"] is True
    assert record.fields["attempt"] == 2
    assert turn.error_count == 1


def test_startup_error_has_null_conversation_and_turn(capture_logs: list[logging.LogRecord]) -> None:
    exc = FileNotFoundError("missing settings")

    log_mod.log_startup_error("config", exc)

    record = capture_logs[-1]
    assert record.event == "error"
    assert record.conversation_id is None
    assert record.turn_id is None
    assert record.call_id
    assert record.fields["stage"] == "config"
    assert record.fields["exception_type"] == "FileNotFoundError"
    assert record.fields["retryable"] is False


def test_request_id_and_error_code_helpers() -> None:
    class WithIds:
        request_id = "req-9"
        status_code = 503

    assert log_mod.request_id_of(WithIds()) == "req-9"
    assert log_mod.error_code_of(WithIds()) == "503"
    assert log_mod.request_id_of(object()) is None
    assert log_mod.error_code_of(ValueError("x")) is None


def test_turn_log_records_rejudge_and_tokens() -> None:
    logger = log_mod.TurnLogger("conv", preset="balanced", thresholds={"intent": 0.8})

    with logger.turn() as turn:
        turn.record_decision(p_yes=0.4, choice="return", confidence=0.7)
        turn.mark_rejudge("intent_low")
        turn.record_rejudge_label("return")
        turn.record_rejudge_outcome("routed")
        turn.add_tokens(-5)
        turn.add_tokens(30)
        turn.error("tool", ValueError("x"), call_id="call-3")

    assert turn.is_shopping_p_yes == 0.4
    assert turn.intent_choice == "return"
    assert turn.intent_confidence == 0.7
    assert turn.rejudge_used is True
    assert turn.rejudge_reason == "intent_low"
    assert turn.rejudge_label == "return"
    assert turn.rejudge_outcome == "routed"
    assert turn.total_input_tokens == 30
    assert turn.error_count == 1
    assert turn.latency_ms() >= 0
    assert turn.remaining() > 0


def test_request_timeout_uses_min_of_configured_scoped_and_remaining() -> None:
    assert log_mod.request_timeout(15.0, "llm", "call") == 15.0

    with log_mod.call_timeout(5.0):
        assert log_mod.request_timeout(15.0, "llm", "call") == 5.0

    logger = log_mod.TurnLogger()
    with logger.turn(max_turn_seconds=60) as turn:
        remaining = turn.remaining()
        assert log_mod.request_timeout(15.0, "llm", "call") <= min(15.0, remaining)


def test_turn_context_resets_after_exit() -> None:
    logger = log_mod.TurnLogger(conversation_id="conv-1")

    with logger.turn() as turn:
        assert log_mod.current_turn() is turn
        assert turn.turn_id == 1

    assert log_mod.current_turn() is None

    with logger.turn() as second:
        assert second.turn_id == 2


def test_log_module_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    handlers = list(log_mod.LOGGER.handlers)
    level = log_mod.LOGGER.level
    try:
        log_mod.main()
        assert json.loads(capsys.readouterr().err.strip().splitlines()[-1])["event"] == "turn_summary"
    finally:
        log_mod.LOGGER.handlers = handlers
        log_mod.LOGGER.setLevel(level)


def test_utils_package_demo_runs(capsys: pytest.CaptureFixture[str]) -> None:
    from shopbot import utils

    utils.main()

    assert "shopbot.utils" in capsys.readouterr().out


def main() -> None:
    raise SystemExit(pytest.main([__file__, "-v"]))


if __name__ == "__main__":
    main()
