"""按 docs/真实通话验收清单.md 的关键节点补充的自动化用例。

依赖真实语音上游或浏览器渲染的项（SSE 重连、静音、视觉状态）仍需人工执行，其余节点在此覆盖。
"""
import json
import queue
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from agent.realtime import interviewer as interviewer_module
from config import ENV
from models import (
    ArchivedSessionConfig,
    EvaluateInterviewRequest,
    InterviewAdvice,
    InterviewEvaluationReport,
    InterviewTranscriptEntry,
    JEVNormalizedScore,
    JEVResult,
    LiveScoreRecord,
)
from router import app as app_module
from service import advice as advice_service
from service import evaluation as evaluation_service
from storage import archive as archive_module


def _archive_with_report(tmp_path, monkeypatch, *, status="completed", with_report=True):
    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    session_id = "a" * 31 + "1"
    archive = archive_module.SessionArchive.create(session_id, {"status": status, "title": "验收"})
    archive.write_text("job_description.txt", "后端工程师")
    archive.write_text("resume.txt", "候选人简历")
    archive.write_json("session_config.json", ArchivedSessionConfig(questions=["介绍一个项目"]))
    archive.write_json("transcript.json", [
        {"role": "user", "text": "我负责订单服务", "ts": "2026-12-07T00:01:00Z"},
    ])
    if with_report:
        archive.write_json("report.json", InterviewEvaluationReport(overall_score=66.0))
    return archive, session_id


def test_checklist_1_preparation_failure_marks_archive(tmp_path, monkeypatch):
    """清单 1：方案生成失败时归档要落 preparation_failed，而不是停留在 preparing。"""
    from service import preparation as preparation_service

    class _BoomAgent:
        def __init__(self, **_kwargs):
            pass

        def generate_plan(self, **_kwargs):
            raise RuntimeError("模型不可用")

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    monkeypatch.setattr(preparation_service, "InterviewQuestionAgent", _BoomAgent)
    monkeypatch.setattr(preparation_service, "LLMClient", lambda **_kwargs: object())
    monkeypatch.setattr(preparation_service, "openai_env", lambda: ("key", "", "model"))

    with pytest.raises(RuntimeError, match="模型不可用"):
        preparation_service.prepare_interview(preparation_service.PrepareInterviewRequest(
            job_description="后端工程师",
            resume="候选人简历",
            technical_question_count=2,
            nontechnical_question_count=1,
        ))

    archives = [path for path in tmp_path.iterdir() if path.is_dir()]
    assert len(archives) == 1
    metadata = json.loads((archives[0] / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["status"] == "preparation_failed"
    assert "模型不可用" in metadata["last_error"]


def test_checklist_2_transcript_ignores_blank_and_persists():
    """清单 2：转写节点只记录有效文本，并同步写入归档。"""

    class _Archive:
        def __init__(self):
            self.writes = []

        def write_transcript(self, transcript):
            self.writes.append(list(transcript))

    agent = interviewer_module.RealtimeInterviewerAgent.__new__(interviewer_module.RealtimeInterviewerAgent)
    agent.archive = _Archive()
    agent.transcript_lock = threading.RLock()
    agent.transcript = []

    agent._record_transcript("user", "   ")
    assert agent.transcript == []
    assert agent.archive.writes == []

    agent._record_transcript("user", "  我负责订单服务  ")
    assert [item.text for item in agent.transcript] == ["我负责订单服务"]
    assert len(agent.archive.writes) == 1
    assert agent.archive.writes[0][0].text == "我负责订单服务"


def test_checklist_3_live_scoring_keeps_silent(monkeypatch):
    """清单 3：过程分只写 live_scores.jsonl，不向前端事件队列发任何消息。"""

    class _Archive:
        def __init__(self):
            self.records = []

        def append_jsonl(self, name, value, model_type=None):
            self.records.append((name, value))

    monkeypatch.setattr(interviewer_module, "LIVE_SCORE_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(interviewer_module, "jev_api_key", lambda: "test-key")
    monkeypatch.setattr(interviewer_module, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(
        interviewer_module,
        "score_live_snapshot",
        lambda **kwargs: LiveScoreRecord(turn_count=kwargs["turn_count"], average=70.0),
    )

    agent = interviewer_module.RealtimeInterviewerAgent.__new__(interviewer_module.RealtimeInterviewerAgent)
    agent.id = "b" * 32
    agent.config = SimpleNamespace(topic="后端工程师", resume="简历", evaluation_criteria="")
    agent.archive = _Archive()
    agent.events = queue.Queue()
    agent.closed = threading.Event()
    agent.ready = threading.Event()
    agent.ready.set()
    agent.started_at = time.time()
    agent.transcript_lock = threading.RLock()
    agent.transcript = []

    thread = threading.Thread(target=agent._score_loop, daemon=True)
    thread.start()
    with agent.transcript_lock:
        agent.transcript.append(InterviewTranscriptEntry(role="user", text="我负责订单服务"))

    deadline = time.time() + 2
    while not agent.archive.records and time.time() < deadline:
        time.sleep(0.01)
    agent.closed.set()
    thread.join(timeout=2)

    assert [name for name, _ in agent.archive.records] == ["live_scores.jsonl"]
    assert agent.events.empty(), "过程分不应向通话界面发送任何事件"


def test_checklist_5_short_call_has_no_trend_section(tmp_path, monkeypatch):
    """清单 5 / 9：不足 1 分钟的通话没有过程分，报告与摘要都不应出现趋势。"""
    archive, session_id = _archive_with_report(tmp_path, monkeypatch, with_report=False)

    class _Evaluator:
        def evaluate(self, *, state, questions):
            return JEVResult(available=True, scores={"job_match": JEVNormalizedScore(score=70)})

    monkeypatch.setattr(evaluation_service, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(evaluation_service, "jev_api_key", lambda: "key")
    monkeypatch.setattr(evaluation_service, "PostInterviewEvaluator", lambda **_kwargs: _Evaluator())
    monkeypatch.setattr(evaluation_service, "ensure_advice", lambda _sid: None)

    response = evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))

    assert response.answers.live_trend == []
    summary = (archive.path / "summary.md").read_text(encoding="utf-8")
    assert "过程分趋势" not in summary


def test_checklist_9_unavailable_jev_fails_without_report(tmp_path, monkeypatch):
    """清单 9：JEV 不可用时应明确失败，不落一份没有分数的报告。"""
    archive, session_id = _archive_with_report(tmp_path, monkeypatch, with_report=False)

    class _UnavailableEvaluator:
        def evaluate(self, *, state, questions):
            return JEVResult(available=False, error="JEV 请求失败（HTTP 503）")

    monkeypatch.setattr(evaluation_service, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(evaluation_service, "jev_api_key", lambda: "key")
    monkeypatch.setattr(evaluation_service, "PostInterviewEvaluator", lambda **_kwargs: _UnavailableEvaluator())

    with pytest.raises(ValueError, match="JEV"):
        evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))

    assert not (archive.path / "report.json").exists()


def test_checklist_7_history_without_advice_stays_readable(tmp_path, monkeypatch):
    """清单 7：旧归档没有 advice.json 时历史可读，建议接口按需触发并返回 pending。"""
    archive, session_id = _archive_with_report(tmp_path, monkeypatch)
    monkeypatch.setattr(advice_service, "openai_env", lambda: ("key", "", "model"))
    monkeypatch.setattr(advice_service, "_start_generation", lambda _sid: True)
    monkeypatch.setitem(ENV, "ACCESS_SIGN", "")
    client = TestClient(app_module.app)

    detail = client.get(f"/api/history/{session_id}")
    assert detail.status_code == 200
    assert detail.json()["advice"] is None

    pending = client.get(f"/api/advice/{session_id}")
    assert pending.status_code == 200
    assert pending.json()["status"] == "pending"


def test_checklist_6_advice_failure_is_reported_over_http(tmp_path, monkeypatch):
    """清单 6：建议失败要通过接口暴露状态，且评分与报告不受影响。"""
    archive, session_id = _archive_with_report(tmp_path, monkeypatch)
    archive.write_json("advice.json", InterviewAdvice(available=False, error="模型超时"))
    monkeypatch.setitem(ENV, "ACCESS_SIGN", "")
    client = TestClient(app_module.app)

    response = client.get(f"/api/advice/{session_id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "failed"
    assert payload["advice"]["available"] is False
    assert payload["advice"]["error"] == "模型超时"
    assert client.get(f"/api/history/{session_id}").json()["report"]["overall_score"] == 66.0
