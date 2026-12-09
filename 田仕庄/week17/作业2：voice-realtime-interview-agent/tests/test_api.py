"""二次开发：建议查询接口与历史详情接口的装配。"""
import json

from fastapi.testclient import TestClient

from config import ENV
from models import (
    ArchivedSessionConfig,
    InterviewAdvice,
    InterviewEvaluationReport,
    LiveTrendPoint,
)
from router import app as app_module


def _client(monkeypatch):
    monkeypatch.setitem(ENV, "ACCESS_SIGN", "")
    return TestClient(app_module.app)


def _archive(tmp_path, monkeypatch, *, with_report=True):
    from storage import archive as archive_module

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    session_id = "e" * 32
    archive = archive_module.SessionArchive.create(session_id, {"status": "completed", "title": "接口"})
    archive.write_json("session_config.json", ArchivedSessionConfig(questions=["介绍一个项目"]))
    archive.write_json("transcript.json", [
        {"role": "user", "text": "我负责订单服务", "ts": "2026-12-07T00:01:00Z"},
    ])
    if with_report:
        archive.write_json("report.json", InterviewEvaluationReport(
            overall_score=66.0,
            live_trend=[LiveTrendPoint(elapsed_seconds=60, average=70.0, scores={"job_match": 70})],
        ))
    archive.write_json("advice.json", InterviewAdvice(available=True, summary="缓存建议"))
    return archive, session_id


def test_advice_and_history_endpoints_expose_secondary_features(tmp_path, monkeypatch):
    _, session_id = _archive(tmp_path, monkeypatch)
    client = _client(monkeypatch)

    response = client.get(f"/api/advice/{session_id}")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "completed"
    assert payload["advice"]["summary"] == "缓存建议"

    detail = client.get(f"/api/history/{session_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["advice"]["summary"] == "缓存建议"
    assert body["advice"]["available"] is True
    assert body["report"]["live_trend"][0]["elapsed_seconds"] == 60


def test_history_advice_available_survives_default_serialization(tmp_path, monkeypatch):
    """HTTP 出口回归：默认值未落盘时，历史详情仍要返回 available=true。"""
    archive, session_id = _archive(tmp_path, monkeypatch)
    # 与真实生成路径一致：from_draft 未显式设置 available，写盘时该字段缺失。
    archive.write_json("advice.json", {"summary": "缓存建议"})
    raw = json.loads((archive.path / "advice.json").read_text(encoding="utf-8"))
    assert "available" not in raw, "前置条件：默认值不应写入归档"

    response = _client(monkeypatch).get(f"/api/history/{session_id}")

    assert response.status_code == 200
    assert response.json()["advice"]["available"] is True


def test_advice_endpoint_returns_pending_without_advice(monkeypatch, tmp_path):
    from models import InterviewAdviceResponse
    from router import interview as interview_module

    monkeypatch.setattr(
        interview_module,
        "query_advice",
        lambda session_id: InterviewAdviceResponse(session_id=session_id, status="pending"),
    )
    client = _client(monkeypatch)

    response = client.get("/api/advice/" + "7" * 32)

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "pending"
    assert payload["advice"] is None


def test_advice_endpoint_rejects_unknown_session(tmp_path, monkeypatch):
    from storage import archive as archive_module

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    client = _client(monkeypatch)

    response = client.get("/api/advice/" + "8" * 32)

    assert response.status_code == 404
    assert "不存在" in response.json()["error"]


def test_history_detail_returns_404_for_unknown_session(tmp_path, monkeypatch):
    from storage import archive as archive_module

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    client = _client(monkeypatch)

    response = client.get("/api/history/" + "6" * 32)

    assert response.status_code == 404


def test_extract_returns_400_when_jev_unavailable(tmp_path, monkeypatch):
    from models import JEVResult
    from service import evaluation as evaluation_service

    archive, session_id = _archive(tmp_path, monkeypatch, with_report=False)

    class _UnavailableEvaluator:
        def evaluate(self, *, state, questions):
            return JEVResult(available=False, error="JEV 请求失败（HTTP 503）")

    monkeypatch.setattr(evaluation_service, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(evaluation_service, "jev_api_key", lambda: "key")
    monkeypatch.setattr(evaluation_service, "PostInterviewEvaluator", lambda **_kwargs: _UnavailableEvaluator())
    client = _client(monkeypatch)

    response = client.post("/api/extract", json={"session_id": session_id})

    assert response.status_code == 400
    assert "HTTP 503" in response.json()["error"]
    assert not (archive.path / "report.json").exists()
