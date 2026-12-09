"""集成回归：通过完整 ASGI 应用与真实归档验证安全加固与性能修复。"""
import io
import logging
import threading
import time
import urllib.error
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from agent.realtime import interviewer as interviewer_module
from config import ENV
from devtools.fakes import FakeJEV
from models import (
    ArchivedSessionConfig,
    EvaluateInterviewRequest,
    InterviewTranscriptEntry,
    JEVNormalizedScore,
    JEVResult,
)
from router import app as app_module
from router import interview as interview_router
from service import evaluation as evaluation_service
from storage import archive as archive_module


def _client() -> TestClient:
    return TestClient(app_module.app)


def _sign_required(monkeypatch, value="secret") -> TestClient:
    monkeypatch.setitem(ENV, "ACCESS_SIGN", value)
    return _client()


def _archive(tmp_path, monkeypatch, *, status="completed"):
    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    session_id = "e" * 32
    archive = archive_module.SessionArchive.create(session_id, {"status": status, "title": "集成"})
    archive.write_text("job_description.txt", "后端工程师")
    archive.write_text("resume.txt", "候选人简历")
    archive.write_json("session_config.json", ArchivedSessionConfig(questions=["介绍一个项目"]))
    archive.write_json("transcript.json", [
        {"role": "user", "text": "我负责订单服务", "ts": "2026-12-07T00:01:00Z"},
    ])
    return archive, session_id


def test_integration_api_gate_covers_read_and_write_methods(monkeypatch):
    client = _sign_required(monkeypatch)

    read = client.get("/api/history")
    write = client.post("/api/extract", json={"session_id": "a" * 32})

    assert read.status_code == 403
    assert write.status_code == 403


def test_integration_api_gate_rejects_voice_interview_prefix(monkeypatch):
    client = _sign_required(monkeypatch)

    assert client.get("/voice-interview/api/history").status_code == 403
    assert client.get("/api/history?sign=wrong").status_code == 403


def test_integration_page_sign_unlocks_both_api_prefixes(monkeypatch):
    client = _sign_required(monkeypatch)

    page = client.get("/voice-interview/?sign=secret")

    assert page.status_code == 200
    assert client.get("/api/history").status_code == 200
    assert client.get("/voice-interview/api/history").status_code == 200


def test_integration_websocket_rejects_handshake_without_sign(monkeypatch):
    client = _sign_required(monkeypatch)

    with pytest.raises(WebSocketDisconnect) as exc:
        with client.websocket_connect(f"/api/audio/ws?session_id={'a' * 32}"):
            pass

    assert exc.value.code == 4401


def test_integration_body_limit_rejects_declared_oversize(monkeypatch):
    monkeypatch.setitem(ENV, "ACCESS_SIGN", "")

    response = _client().post(
        "/api/extract",
        content=b"{}",
        headers={"content-length": str(app_module.MAX_JSON_BODY_BYTES + 1)},
    )

    assert response.status_code == 413
    assert "请求内容过大" in response.json()["error"]


def test_integration_body_limit_rejects_stream_without_content_length(monkeypatch):
    monkeypatch.setitem(ENV, "ACCESS_SIGN", "")

    response = _client().post("/api/extract", content=iter([b"{}"]))

    assert response.status_code == 411


def test_integration_unexpected_error_returns_generic_500(monkeypatch):
    monkeypatch.setitem(ENV, "ACCESS_SIGN", "")

    def _boom(_payload):
        raise RuntimeError("secret-internal-detail")

    monkeypatch.setattr(interview_router, "prepare_interview", _boom)
    # Starlette 会在返回 500 后继续抛出异常交由服务器记录；集成测试只校验响应。
    client = TestClient(app_module.app, raise_server_exceptions=False)
    response = client.post("/api/prepare", json={
        "job_description": "后端工程师",
        "resume": "候选人简历",
        "technical_question_count": 1,
        "nontechnical_question_count": 0,
    })

    body = response.json()
    assert response.status_code == 500
    assert "secret-internal-detail" not in response.text
    assert body["error"] == "服务器内部错误，请稍后重试"
    assert body["request_id"]


def test_integration_jev_failure_is_redacted_in_extract_response(tmp_path, monkeypatch, caplog):
    _, session_id = _archive(tmp_path, monkeypatch)
    monkeypatch.setitem(ENV, "ACCESS_SIGN", "")
    monkeypatch.setattr(evaluation_service, "JEV_URL", "https://jev.example")
    monkeypatch.setattr(evaluation_service, "JEV_MODEL", "decision-model")
    monkeypatch.setattr(evaluation_service, "jev_api_key", lambda: "key")

    def _raise(*_args, **_kwargs):
        raise urllib.error.HTTPError(
            "https://jev.example",
            503,
            "Service Unavailable",
            {},
            io.BytesIO(b"upstream-internal-secret"),
        )

    monkeypatch.setattr("providers.jev.urllib.request.urlopen", _raise)

    with caplog.at_level(logging.WARNING):
        response = _client().post("/api/extract", json={"session_id": session_id})

    assert response.status_code == 400
    assert "HTTP 503" in response.json()["error"]
    assert "upstream-internal-secret" not in response.text
    assert "upstream-internal-secret" in caplog.text


def test_integration_live_scoring_sends_recent_window_to_jev(monkeypatch):
    class _CapturingJEV(FakeJEV):
        def __init__(self):
            super().__init__()
            self.transcript_lengths = []

        def request(self, *, state, questions, api_key):
            self.transcript_lengths.append(len(state.transcript))
            return super().request(state=state, questions=questions, api_key=api_key)

    fake_jev = _CapturingJEV()
    records = []
    monkeypatch.setattr(interviewer_module, "LIVE_SCORE_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(interviewer_module, "LIVE_SCORE_MAX_TURNS", 30)
    monkeypatch.setattr(interviewer_module, "jev_api_key", lambda: "key")
    monkeypatch.setattr(interviewer_module, "JEVClient", lambda **_kwargs: fake_jev)

    agent = interviewer_module.RealtimeInterviewerAgent.__new__(interviewer_module.RealtimeInterviewerAgent)
    agent.id = "c" * 32
    agent.config = SimpleNamespace(topic="后端工程师", resume="候选人简历", evaluation_criteria="")
    agent.archive = SimpleNamespace(
        append_jsonl=lambda name, value, model_type=None: records.append(value)
    )
    agent.closed = threading.Event()
    agent.ready = threading.Event()
    agent.ready.set()
    agent.started_at = time.time()
    agent.transcript_lock = threading.RLock()
    agent.transcript = [
        InterviewTranscriptEntry(role="user", text=f"第 {index} 轮") for index in range(40)
    ]

    thread = threading.Thread(target=agent._score_loop, daemon=True)
    thread.start()
    deadline = time.time() + 2
    while not records and time.time() < deadline:
        time.sleep(0.01)
    agent.closed.set()
    thread.join(timeout=2)

    assert fake_jev.transcript_lengths == [30], "真实过程分链路应只把最近 30 轮发给 JEV"
    assert records[0].turn_count == 40
    assert records[0].error == ""
    assert records[0].scores, "窗口内评分仍应正常归一化"


def test_integration_evaluation_keeps_archive_writable_during_jev(tmp_path, monkeypatch):
    archive, session_id = _archive(tmp_path, monkeypatch)
    started = threading.Event()
    release = threading.Event()

    class _BlockingEvaluator:
        def evaluate(self, *, state, questions):
            started.set()
            assert release.wait(5), "测试未能及时释放评估器"
            return JEVResult(available=True, scores={"job_match": JEVNormalizedScore(score=80)})

    monkeypatch.setattr(evaluation_service, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(evaluation_service, "jev_api_key", lambda: "key")
    monkeypatch.setattr(evaluation_service, "PostInterviewEvaluator", lambda **_kwargs: _BlockingEvaluator())
    monkeypatch.setattr(evaluation_service, "ensure_advice", lambda _sid: None)

    outcome = {}

    def _evaluate():
        outcome["response"] = evaluation_service.evaluate_interview(
            EvaluateInterviewRequest(session_id=session_id)
        )

    evaluation_thread = threading.Thread(target=_evaluate)
    evaluation_thread.start()
    assert started.wait(5), "评估器未被调用"

    probe = {}

    def _probe_write():
        begin = time.monotonic()
        archive.update_metadata(turn_count=1)
        probe["seconds"] = time.monotonic() - begin

    probe_thread = threading.Thread(target=_probe_write, daemon=True)
    probe_thread.start()
    probe_thread.join(timeout=2)
    writable_while_network = not probe_thread.is_alive()

    release.set()
    evaluation_thread.join(timeout=5)

    assert writable_while_network, "JEV 网络调用期间不应持有归档锁"
    assert probe["seconds"] < 1.0
    assert not evaluation_thread.is_alive()
    assert outcome["response"].answers.overall_score == 80.0


def test_integration_history_endpoint_caches_until_archive_changes(tmp_path, monkeypatch):
    from storage import history as history_module

    _archive(tmp_path, monkeypatch)
    monkeypatch.setitem(ENV, "ACCESS_SIGN", "")
    client = _client()

    scans = []
    real_scan = history_module._scan
    monkeypatch.setattr(history_module, "_scan", lambda: scans.append(1) or real_scan())

    first = client.get("/api/history")
    second = client.get("/api/history")

    assert first.status_code == second.status_code == 200
    assert first.json()["items"] == second.json()["items"]
    assert len(scans) == 1, "签名未变化时历史接口不应重新扫描归档"

    archive_module.SessionArchive.create("f" * 32, {"status": "completed"})
    third = client.get("/api/history")

    assert third.status_code == 200
    assert len(third.json()["items"]) == 2
    assert len(scans) == 2, "新增归档后应重新扫描"
