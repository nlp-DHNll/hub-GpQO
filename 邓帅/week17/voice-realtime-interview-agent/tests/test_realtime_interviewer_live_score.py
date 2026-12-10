"""实时会话中的定时评分：何时评分、何时跳过、如何推送与归档。"""
import time

import agent.realtime_interviewer as interviewer_module
from agent.realtime_interviewer import RealtimeInterviewerAgent
from models import DuplexSessionConfig, LiveScoreRecord
from tests.fakes import FakeArchive


class FakeScorer:
    """记录调用并返回预设快照；可模拟配置缺失、请求失败或抛异常。"""

    def __init__(self, *, disabled_reason="", available=True, error="", overall=40.0, raise_exc=None):
        self.disabled_reason = disabled_reason
        self.available = available
        self.error = error
        self.overall = overall
        self.raise_exc = raise_exc
        self.calls = []

    def score(self, *, transcript, elapsed_seconds):
        self.calls.append({"transcript": transcript, "elapsed_seconds": elapsed_seconds})
        if self.raise_exc:
            raise self.raise_exc
        return LiveScoreRecord(
            recorded_at="2026-12-09T00:00:00+00:00",
            elapsed_seconds=elapsed_seconds,
            turn_count=len(transcript),
            available=self.available,
            overall=self.overall if self.available else None,
            error=self.error,
        )


def make_agent(scorer):
    config = DuplexSessionConfig(api_key="test-key", archive_id="a" * 32, topic="岗位：后端工程师")
    archive = FakeArchive("a" * 32)
    agent = RealtimeInterviewerAgent(config, archive=archive, live_scorer=scorer)
    agent.started_at = time.time() - 65
    return agent, archive


def drain(agent):
    events = []
    while not agent.events.empty():
        events.append(agent.events.get_nowait())
    return events


def wait_until(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return False


def test_tick_is_skipped_until_the_candidate_speaks():
    scorer = FakeScorer()
    agent, archive = make_agent(scorer)
    agent._record_transcript("assistant", "请介绍一下你的项目。")

    assert agent.run_live_score_tick() is None
    assert scorer.calls == [] and drain(agent) == [] and archive.jsonl == {}


def test_tick_scores_current_transcript_emits_event_and_archives():
    scorer = FakeScorer()
    agent, archive = make_agent(scorer)
    agent._record_transcript("assistant", "请介绍一下你的项目。")
    agent._record_transcript("user", "我做过一个 RAG 项目。")

    record = agent.run_live_score_tick()

    assert record is not None and record.available is True and record.overall == 40.0
    assert scorer.calls[0]["elapsed_seconds"] == 65
    assert [item["text"] for item in scorer.calls[0]["transcript"]] == ["请介绍一下你的项目。", "我做过一个 RAG 项目。"]
    events = drain(agent)
    assert [event["type"] for event in events] == ["local.score"]
    assert events[0]["overall"] == 40.0 and events[0]["elapsed_seconds"] == 65 and "ts" in events[0]
    assert archive.jsonl["live_scores.jsonl"] == [record]


def test_tick_is_skipped_until_a_new_candidate_turn_arrives():
    scorer = FakeScorer()
    agent, _ = make_agent(scorer)
    agent._record_transcript("user", "第一次回答。")
    assert agent.run_live_score_tick() is not None

    agent._record_transcript("assistant", "追问：具体怎么做的？")
    assert agent.run_live_score_tick() is None
    assert len(scorer.calls) == 1

    agent._record_transcript("user", "用了混合检索。")
    assert agent.run_live_score_tick() is not None
    assert len(scorer.calls) == 2


def test_failed_score_is_reported_and_retried_on_the_next_tick():
    scorer = FakeScorer(available=False, error="JEV 请求失败（HTTP 500）")
    agent, archive = make_agent(scorer)
    agent._record_transcript("user", "第一次回答。")

    first = agent.run_live_score_tick()
    second = agent.run_live_score_tick()

    assert first is not None and first.available is False and first.error == "JEV 请求失败（HTTP 500）"
    assert second is not None and len(scorer.calls) == 2
    assert [event["error"] for event in drain(agent)] == ["JEV 请求失败（HTTP 500）"] * 2
    assert len(archive.jsonl["live_scores.jsonl"]) == 2


def test_tick_is_skipped_while_a_previous_call_is_in_flight():
    scorer = FakeScorer()
    agent, _ = make_agent(scorer)
    agent._record_transcript("user", "第一次回答。")
    with agent._live_score_lock:
        assert agent.run_live_score_tick() is None
    assert scorer.calls == []


def test_tick_without_scorer_does_nothing():
    agent, _ = make_agent(None)
    agent._record_transcript("user", "第一次回答。")

    assert agent.run_live_score_tick() is None
    assert drain(agent) == []


def test_loop_scores_periodically_and_stops_when_closed(monkeypatch):
    monkeypatch.setattr(interviewer_module, "LIVE_SCORE_INTERVAL_SECONDS", 0.01)
    scorer = FakeScorer()
    agent, archive = make_agent(scorer)
    agent._record_transcript("user", "第一次回答。")
    agent.ready.set()

    agent._start_live_score_loop()
    assert wait_until(lambda: len(archive.jsonl.get("live_scores.jsonl", [])) >= 1)
    agent._record_transcript("user", "第二次回答。")
    assert wait_until(lambda: len(archive.jsonl.get("live_scores.jsonl", [])) >= 2)
    agent.closed.set()
    agent._live_score_thread.join(2)

    # 关闭后不再评分；转写无新候选人发言时同一分钟内也不会重复评分。
    time.sleep(0.05)
    assert len(archive.jsonl["live_scores.jsonl"]) == 2


def test_loop_with_disabled_scorer_publishes_reason_once_without_calling(monkeypatch):
    monkeypatch.setattr(interviewer_module, "LIVE_SCORE_INTERVAL_SECONDS", 0.01)
    scorer = FakeScorer(disabled_reason="未配置 DASHSCOPE_API_KEY，实时评分不可用")
    agent, archive = make_agent(scorer)
    agent._record_transcript("user", "第一次回答。")
    agent.ready.set()

    agent._start_live_score_loop()
    agent._live_score_thread.join(2)

    events = drain(agent)
    assert [event["type"] for event in events] == ["local.score"]
    assert events[0]["available"] is False and events[0]["error"] == scorer.disabled_reason
    assert scorer.calls == []


def test_loop_keeps_running_when_a_tick_raises(monkeypatch):
    monkeypatch.setattr(interviewer_module, "LIVE_SCORE_INTERVAL_SECONDS", 0.01)
    scorer = FakeScorer(raise_exc=RuntimeError("boom"))
    agent, _ = make_agent(scorer)
    agent._record_transcript("user", "第一次回答。")
    agent.ready.set()

    agent._start_live_score_loop()
    assert wait_until(lambda: len(scorer.calls) >= 2)
    agent.closed.set()
    agent._live_score_thread.join(2)

    errors = [event.get("error", "") for event in drain(agent) if event["type"] == "local.score"]
    assert errors and all("实时评分异常" in message and "boom" in message for message in errors)
