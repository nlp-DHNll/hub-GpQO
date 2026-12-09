"""二次开发：面试中每分钟过程分的策略、趋势组装与后台调度。"""
import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from agent.live_scoring import build_live_questions, score_live_snapshot
from agent.post_interview.scoring import NORMALIZED_SCORE_MAX, RAW_SCORE_MAX
from models import (
    InterviewTranscriptEntry,
    JEVInterviewState,
    JEVRawAnswer,
    JEVResponse,
    LiveScoreRecord,
)


FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _expected_score(band: int) -> float:
    """把 JEV 的 0–4 档位换算成断言用的 0–100 分，超出范围按端点截断。"""
    level = min(max(band, 0), RAW_SCORE_MAX)
    return round(level * NORMALIZED_SCORE_MAX / RAW_SCORE_MAX, 1)


def _state() -> JEVInterviewState:
    return JEVInterviewState(
        transcript=[InterviewTranscriptEntry(role="user", text="我负责订单服务的拆分")],
    )


def _payload(**bands) -> JEVResponse:
    """bands 传入 JEV 原始档位（0–4），而不是 0–100 分。"""
    return JEVResponse(
        answers={
            key: JEVRawAnswer(type="score", score=value, confidence=0.8)
            for key, value in bands.items()
        },
        model="jev-test",
        request_id="req-1",
        latency_ms=120,
    )


class _FakeClient:
    def __init__(self, payload=None, error=""):
        self.payload = payload
        self.error = error
        self.calls = []

    def request(self, *, state, questions, api_key):
        self.calls.append({"state": state, "questions": questions, "api_key": api_key})
        return self.payload, self.error


def test_live_questions_are_six_dimensions_with_process_note():
    questions = build_live_questions()

    assert set(questions) == {
        "overall", "job_match", "professional_skill", "evidence", "structure", "communication",
    }
    assert all(item.type == "score" for item in questions.values())
    assert all("未出现" in item.instructions or "尚未" in item.instructions for item in questions.values())


def test_live_snapshot_scores_five_dimensions_and_overall_separately():
    bands = {"job_match": 3, "professional_skill": 2, "evidence": 3, "structure": 2, "communication": 4}
    client = _FakeClient(_payload(**bands, overall=3))

    record = score_live_snapshot(
        client=client,
        state=_state(),
        api_key="key",
        elapsed_seconds=61.24,
        turn_count=3,
    )

    assert record.error == ""
    assert record.average == round(sum(_expected_score(band) for band in bands.values()) / len(bands), 1)
    assert record.overall == _expected_score(3)
    assert record.scores["job_match"] == _expected_score(3)
    assert record.scores["communication"] == _expected_score(4)
    assert record.turn_count == 3
    assert record.elapsed_seconds == 61.2
    assert set(record.scores) == {"job_match", "professional_skill", "evidence", "structure", "communication"}
    assert record.confidences["job_match"] == 0.8
    assert record.model == "jev-test"
    assert record.request_id == "req-1"
    assert record.latency_ms == 120
    assert set(client.calls[0]["questions"]) == set(build_live_questions())
    assert client.calls[0]["api_key"] == "key"


@pytest.mark.parametrize(
    ("band", "expected"),
    [(0, 0.0), (1, 25.0), (2, 50.0), (3, 75.0), (4, 100.0), (5, 100.0), (-1, 0.0)],
)
def test_live_band_scores_map_to_documented_scale(band, expected):
    """0–4 档位对应 0/25/50/75/100；越界值按端点截断。"""
    record = score_live_snapshot(
        client=_FakeClient(_payload(job_match=band)),
        state=_state(),
        api_key="key",
        elapsed_seconds=60,
        turn_count=1,
    )

    assert record.scores["job_match"] == expected


def test_live_snapshot_averages_only_returned_dimensions():
    client = _FakeClient(_payload(job_match=4, structure=2))

    record = score_live_snapshot(
        client=client, state=_state(), api_key="key", elapsed_seconds=30, turn_count=1
    )

    assert record.error == ""
    assert record.average == round((_expected_score(4) + _expected_score(2)) / 2, 1)
    assert record.overall is None


def test_live_snapshot_records_failure_without_raising():
    client = _FakeClient(payload=None, error="JEV 请求失败（HTTP 500）")

    record = score_live_snapshot(
        client=client, state=_state(), api_key="key", elapsed_seconds=60, turn_count=2
    )

    assert record.error.startswith("JEV 请求失败")
    assert record.scores == {}
    assert record.average is None
    assert record.turn_count == 2


def test_live_snapshot_marks_missing_dimensions_as_error():
    client = _FakeClient(_payload(overall=4))

    record = score_live_snapshot(
        client=client, state=_state(), api_key="key", elapsed_seconds=60, turn_count=2
    )

    assert record.overall == _expected_score(4)
    assert record.error == "JEV 未返回五维过程分"


def test_load_live_trend_skips_failed_and_invalid_records(tmp_path, monkeypatch):
    from service.evaluation import _load_live_trend
    from storage import archive as archive_module

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    archive = archive_module.SessionArchive.create("f" * 32, {"status": "completed"})
    archive.append_jsonl("live_scores.jsonl", {
        "ts": "2026-12-07T00:01:00Z",
        "elapsed_seconds": 60,
        "turn_count": 2,
        "scores": {"job_match": 80, "professional_skill": 70},
        "average": 75.0,
        "overall": 78,
    })
    archive.append_jsonl("live_scores.jsonl", {
        "elapsed_seconds": 120,
        "turn_count": 4,
        "error": "JEV 请求失败",
    })
    with (archive.path / "live_scores.jsonl").open("a", encoding="utf-8") as stream:
        stream.write("{not-json}\n")
        stream.write('{"elapsed_seconds": "not-a-number", "scores": {"job_match": 70}}\n')

    trend = _load_live_trend(archive)

    assert len(trend) == 1
    assert trend[0].elapsed_seconds == 60
    assert trend[0].average == 75.0
    assert trend[0].overall == 78
    assert trend[0].scores["job_match"] == 80


def test_live_ticker_retries_only_after_new_transcript(monkeypatch):
    """失败后重试：失败记录落盘，但只有出现新转写才会再次评分。"""
    from agent.realtime import interviewer as module

    class _FakeArchive:
        def __init__(self):
            self.records = []

        def append_jsonl(self, name, value, model_type=None):
            self.records.append(value)

    attempts = []
    failed = _fixture("live_score_failed.json")
    recovered = _fixture("live_score_recovered.json")

    def _fake_score(**kwargs):
        attempts.append(kwargs["turn_count"])
        source = failed if len(attempts) == 1 else recovered
        return LiveScoreRecord.model_validate({
            **source,
            "turn_count": kwargs["turn_count"],
            "elapsed_seconds": round(kwargs["elapsed_seconds"], 1),
        })

    monkeypatch.setattr(module, "LIVE_SCORE_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(module, "jev_api_key", lambda: "test-key")
    monkeypatch.setattr(module, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(module, "score_live_snapshot", _fake_score)

    agent = module.RealtimeInterviewerAgent.__new__(module.RealtimeInterviewerAgent)
    agent.id = "c" * 32
    agent.config = SimpleNamespace(topic="后端工程师", resume="简历", evaluation_criteria="")
    agent.archive = _FakeArchive()
    agent.closed = threading.Event()
    agent.ready = threading.Event()
    agent.ready.set()
    agent.started_at = time.time()
    agent.transcript_lock = threading.RLock()
    agent.transcript = [InterviewTranscriptEntry(role="user", text="我负责订单服务")]

    thread = threading.Thread(target=agent._score_loop, daemon=True)
    thread.start()
    deadline = time.time() + 2
    while not attempts and time.time() < deadline:
        time.sleep(0.01)
    assert attempts == [1]
    assert agent.archive.records[0].error == "JEV 请求失败"

    # 没有新转写时即使上一轮失败也不重试，避免同一批证据反复计费。
    time.sleep(0.05)
    assert attempts == [1]

    with agent.transcript_lock:
        agent.transcript.append(InterviewTranscriptEntry(role="assistant", text="请继续介绍"))
    deadline = time.time() + 2
    while len(attempts) < 2 and time.time() < deadline:
        time.sleep(0.01)
    agent.closed.set()
    thread.join(timeout=2)

    assert attempts == [1, 2]
    assert [record.error for record in agent.archive.records] == ["JEV 请求失败", ""]
    assert agent.archive.records[1].average == 72.0


def test_live_ticker_skips_ticks_without_new_transcript(monkeypatch):
    from agent.realtime import interviewer as module

    class _FakeArchive:
        def __init__(self):
            self.records = []

        def append_jsonl(self, name, value, model_type=None):
            self.records.append((name, value))

    scored_turns = []

    def _fake_score(**kwargs):
        scored_turns.append(kwargs["turn_count"])
        return LiveScoreRecord(turn_count=kwargs["turn_count"], average=70.0)

    monkeypatch.setattr(module, "LIVE_SCORE_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(module, "jev_api_key", lambda: "test-key")
    monkeypatch.setattr(module, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(module, "score_live_snapshot", _fake_score)

    agent = module.RealtimeInterviewerAgent.__new__(module.RealtimeInterviewerAgent)
    agent.id = "e" * 32
    agent.config = SimpleNamespace(topic="后端工程师", resume="候选人简历", evaluation_criteria="")
    agent.archive = _FakeArchive()
    agent.closed = threading.Event()
    agent.ready = threading.Event()
    agent.ready.set()
    agent.started_at = time.time()
    agent.transcript_lock = threading.RLock()
    agent.transcript = []

    thread = threading.Thread(target=agent._score_loop, daemon=True)
    thread.start()

    time.sleep(0.05)
    assert scored_turns == []

    with agent.transcript_lock:
        agent.transcript.append(InterviewTranscriptEntry(role="user", text="我负责订单服务"))
    deadline = time.time() + 2
    while not scored_turns and time.time() < deadline:
        time.sleep(0.01)
    assert scored_turns == [1]

    time.sleep(0.05)
    assert scored_turns == [1]

    with agent.transcript_lock:
        agent.transcript.append(InterviewTranscriptEntry(role="assistant", text="请继续介绍"))
    deadline = time.time() + 2
    while len(scored_turns) < 2 and time.time() < deadline:
        time.sleep(0.01)
    assert scored_turns == [1, 2]

    agent.closed.set()
    thread.join(timeout=2)

    assert not thread.is_alive()
    assert [name for name, _ in agent.archive.records] == ["live_scores.jsonl", "live_scores.jsonl"]
