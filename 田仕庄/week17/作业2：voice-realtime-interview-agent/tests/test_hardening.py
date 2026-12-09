"""性能与可维护性回归：过程分窗口、锁外网络调用、历史索引缓存与 API 序列化。"""
import threading
import time
from types import SimpleNamespace

from models import (
    ArchivedSessionConfig,
    EvaluateInterviewRequest,
    InterviewAdvice,
    InterviewTranscriptEntry,
    JEVNormalizedScore,
    JEVResult,
    LiveScoreRecord,
)
from service import evaluation as evaluation_service


def _agent(module, *, transcript=None):
    agent = module.RealtimeInterviewerAgent.__new__(module.RealtimeInterviewerAgent)
    agent.id = "c" * 32
    agent.config = SimpleNamespace(topic="后端工程师", resume="候选人简历", evaluation_criteria="")
    agent.archive = SimpleNamespace(append_jsonl=lambda *args, **kwargs: None)
    agent.closed = threading.Event()
    agent.ready = threading.Event()
    agent.ready.set()
    agent.started_at = time.time()
    agent.transcript_lock = threading.RLock()
    agent.transcript = transcript or []
    return agent


def test_live_scoring_sends_only_recent_turns(monkeypatch):
    from agent.realtime import interviewer as module

    captured = {}

    def _fake_score(**kwargs):
        captured["transcript_turns"] = len(kwargs["state"].transcript)
        captured["turn_count"] = kwargs["turn_count"]
        return LiveScoreRecord(turn_count=kwargs["turn_count"], average=70.0)

    monkeypatch.setattr(module, "LIVE_SCORE_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(module, "LIVE_SCORE_MAX_TURNS", 30)
    monkeypatch.setattr(module, "jev_api_key", lambda: "test-key")
    monkeypatch.setattr(module, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(module, "score_live_snapshot", _fake_score)

    agent = _agent(module, transcript=[
        InterviewTranscriptEntry(role="user", text=f"第 {index} 轮") for index in range(40)
    ])
    thread = threading.Thread(target=agent._score_loop, daemon=True)
    thread.start()
    deadline = time.time() + 2
    while "transcript_turns" not in captured and time.time() < deadline:
        time.sleep(0.01)
    agent.closed.set()
    thread.join(timeout=2)

    assert captured == {"transcript_turns": 30, "turn_count": 40}, "只传最近 30 轮，但轮数统计仍用全量"


def _evaluation_archive(tmp_path, monkeypatch):
    from storage import archive as archive_module

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    session_id = "d" * 32
    archive = archive_module.SessionArchive.create(session_id, {"status": "completed"})
    archive.write_text("job_description.txt", "后端工程师")
    archive.write_text("resume.txt", "候选人简历")
    archive.write_json("session_config.json", ArchivedSessionConfig(questions=["介绍一个项目"]))
    archive.write_json("transcript.json", [
        {"role": "user", "text": "我负责订单服务", "ts": "2026-12-07T00:01:00Z"},
    ])
    return archive, session_id


def test_evaluation_does_not_hold_archive_lock_during_jev_call(tmp_path, monkeypatch):
    from storage import archive as archive_module

    archive, session_id = _evaluation_archive(tmp_path, monkeypatch)
    probes = []

    class _ProbeEvaluator:
        def evaluate(self, *, state, questions):
            def _probe():
                lock = archive_module._lock_for(session_id)
                acquired = lock.acquire(timeout=0.5)
                probes.append(acquired)
                if acquired:
                    lock.release()

            worker = threading.Thread(target=_probe)
            worker.start()
            worker.join()
            return JEVResult(available=True, scores={"job_match": JEVNormalizedScore(score=80)})

    monkeypatch.setattr(evaluation_service, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(evaluation_service, "jev_api_key", lambda: "key")
    monkeypatch.setattr(evaluation_service, "PostInterviewEvaluator", lambda **_kwargs: _ProbeEvaluator())
    monkeypatch.setattr(evaluation_service, "ensure_advice", lambda _sid: None)

    evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))

    assert probes == [True], "JEV 调用期间归档锁必须释放，否则会阻塞同场会话的其它请求"
    assert (archive.path / "report.json").is_file()


def test_history_list_reuses_scan_until_archive_changes(tmp_path, monkeypatch):
    from storage import archive as archive_module
    from storage import history as history_module

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    archive_module.SessionArchive.create("a" * 32, {"status": "completed"})

    calls = []
    real_read_summary = history_module._read_summary

    def _counting_read_summary(path):
        calls.append(path.name)
        return real_read_summary(path)

    monkeypatch.setattr(history_module, "_read_summary", _counting_read_summary)

    first = history_module.list_archives()
    second = history_module.list_archives()

    assert first == second
    assert len(calls) == 1, "目录签名未变化时应命中缓存，不重复读取 metadata"

    archive_module.SessionArchive.create("b" * 32, {"status": "completed"})
    third = history_module.list_archives()

    assert len(third) == 2
    assert len(calls) == 3, "新增归档后签名变化，应重新扫描"


def test_api_dump_keeps_unset_defaults():
    advice = InterviewAdvice(summary="只有总结")

    assert "available" not in advice.model_dump(mode="json", exclude_unset=True)
    assert advice.api_dump()["available"] is True


def test_shared_fake_jev_supports_failure_injection(fake_jev):
    fake_jev.fail_on = {1}

    payload, error = fake_jev.request(state=None, questions={}, api_key="key")
    recovered, recovered_error = fake_jev.request(state=None, questions={}, api_key="key")

    assert payload is None and "HTTP 503" in error
    assert recovered_error == ""
    assert recovered.request_id == "mock-jev-2"
