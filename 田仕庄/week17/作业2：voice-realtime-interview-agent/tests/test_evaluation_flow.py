"""二次开发：最终评估链路对过程分的注入、缓存补齐与前置校验。"""
import json
from pathlib import Path

import pytest

from models import (
    ArchivedSessionConfig,
    EvaluateInterviewRequest,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewTranscriptEntry,
    JEVInterviewState,
    JEVNormalizedScore,
    JEVResult,
)
from service import evaluation as evaluation_service

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _archive(tmp_path, monkeypatch, *, status="completed", transcript=True):
    from storage import archive as archive_module

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    session_id = "d" * 32
    archive = archive_module.SessionArchive.create(session_id, {"status": status, "title": "评估链路"})
    archive.write_text("job_description.txt", "后端工程师")
    archive.write_text("resume.txt", "候选人简历")
    archive.write_text("role_summary.txt", "")
    archive.write_json("session_config.json", ArchivedSessionConfig(questions=["介绍一个项目"]))
    if transcript:
        archive.write_json("transcript.json", [
            {"role": "user", "text": "我负责订单服务", "ts": "2026-12-07T00:01:00Z"},
        ])
    else:
        archive.write_json("transcript.json", [])
    archive.append_jsonl("live_scores.jsonl", {
        "ts": "2026-12-07T00:01:00Z",
        "elapsed_seconds": 60,
        "turn_count": 2,
        "scores": {"job_match": 70},
        "average": 70.0,
        "overall": 72.0,
    })
    archive.append_jsonl("live_scores.jsonl", {
        "ts": "2026-12-07T00:02:00Z",
        "elapsed_seconds": 120,
        "turn_count": 4,
        "scores": {"job_match": 80},
        "average": 80.0,
        "overall": 82.0,
    })
    archive.append_jsonl("live_scores.jsonl", {
        "ts": "2026-12-07T00:03:00Z",
        "elapsed_seconds": 180,
        "turn_count": 6,
        "error": "JEV 请求失败",
    })
    return archive, session_id


def _fake_evaluator(monkeypatch, calls):
    class _FakeEvaluator:
        def evaluate(self, *, state, questions):
            calls.append(len(questions))
            return JEVResult(
                available=True,
                scores={
                    "job_match": JEVNormalizedScore(score=80),
                    "q1": JEVNormalizedScore(score=70),
                },
            )

    monkeypatch.setattr(evaluation_service, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(evaluation_service, "jev_api_key", lambda: "key")
    monkeypatch.setattr(evaluation_service, "PostInterviewEvaluator", lambda **_kwargs: _FakeEvaluator())


def test_evaluate_interview_injects_trend_and_writes_summary(tmp_path, monkeypatch):
    archive, session_id = _archive(tmp_path, monkeypatch)
    calls = []
    _fake_evaluator(monkeypatch, calls)
    ensured = []
    monkeypatch.setattr(evaluation_service, "ensure_advice", lambda sid: ensured.append(sid))

    response = evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))

    report = response.answers
    assert calls == [1]
    assert [point.elapsed_seconds for point in report.live_trend] == [60, 120]
    assert report.live_trend[0].average == 70.0
    assert report.live_trend[1].overall == 82.0
    assert report.overall_score == 80.0
    assert response.turn_count == 1
    assert ensured == [session_id]

    summary = (archive.path / "summary.md").read_text(encoding="utf-8")
    assert "过程分趋势" in summary
    assert "01:00" in summary

    persisted = archive.read_json("report.json", model_type=InterviewEvaluationReport)
    assert [point.elapsed_seconds for point in persisted.live_trend] == [60, 120]
    metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
    assert metadata.report_available is True
    assert metadata.overall_score == 80.0


def test_evaluate_interview_backfills_trend_for_cached_report(tmp_path, monkeypatch):
    archive, session_id = _archive(tmp_path, monkeypatch)
    archive.write_json("report.json", InterviewEvaluationReport(overall_score=66.0))
    monkeypatch.setattr(
        evaluation_service,
        "PostInterviewEvaluator",
        lambda **_kwargs: pytest.fail("已有报告时不应再次调用 JEV"),
    )
    ensured = []
    monkeypatch.setattr(evaluation_service, "ensure_advice", lambda sid: ensured.append(sid))

    response = evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))

    assert [point.elapsed_seconds for point in response.answers.live_trend] == [60, 120]
    assert response.answers.overall_score == 66.0
    persisted = archive.read_json("report.json", model_type=InterviewEvaluationReport)
    assert len(persisted.live_trend) == 2
    assert ensured == [session_id]


def test_evaluate_interview_requires_finished_interview(tmp_path, monkeypatch):
    archive, session_id = _archive(tmp_path, monkeypatch, status="active")
    monkeypatch.setattr(
        evaluation_service,
        "PostInterviewEvaluator",
        lambda **_kwargs: pytest.fail("未结束的面试不应调用 JEV"),
    )

    with pytest.raises(ValueError, match="interview has not finished"):
        evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))

    assert not (archive.path / "report.json").exists()


def test_evaluate_interview_requires_transcript(tmp_path, monkeypatch):
    _, session_id = _archive(tmp_path, monkeypatch, transcript=False)

    with pytest.raises(ValueError, match="no transcript recorded"):
        evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))


def test_evaluate_interview_rejects_unknown_session(tmp_path, monkeypatch):
    from storage import archive as archive_module

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)

    with pytest.raises(ValueError, match="session not found"):
        evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id="9" * 32))


def _stub_jev(monkeypatch, result):
    class _Evaluator:
        def evaluate(self, *, state, questions):
            return result

    monkeypatch.setattr(evaluation_service, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(evaluation_service, "jev_api_key", lambda: "key")
    monkeypatch.setattr(evaluation_service, "PostInterviewEvaluator", lambda **_kwargs: _Evaluator())


def test_evaluator_without_api_key_returns_unavailable():
    """不可用的来源：未配置密钥时评估器直接返回 available=False，不发起任何请求。"""
    from agent.post_interview.evaluator import PostInterviewEvaluator

    evaluator = PostInterviewEvaluator(client=object(), api_key="")

    result = evaluator.evaluate(state=JEVInterviewState(), questions=[])

    assert result.available is False
    assert result.error == "未配置 DASHSCOPE_API_KEY"
    assert result.scores == {}


def test_evaluate_interview_keeps_partial_dimensions(tmp_path, monkeypatch):
    """部分维度成功：只拿到两维也要出报告，等权重新归一，并保留 partial 标记。"""
    archive, session_id = _archive(tmp_path, monkeypatch)
    _stub_jev(monkeypatch, JEVResult.model_validate(_fixture("jev_partial_result.json")))
    ensured = []
    monkeypatch.setattr(evaluation_service, "ensure_advice", lambda sid: ensured.append(sid))

    response = evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))

    report = response.answers
    assert report.overall_score == 70.0
    assert [item.dimension for item in report.dimension_scores] == ["岗位匹配度", "回答结构"]
    assert report.jev.partial is True
    assert "HTTP 503" in report.jev.error
    assert (archive.path / "report.json").is_file()
    assert ensured == [session_id], "部分成功也应继续生成建议"


def test_evaluate_interview_retries_after_unavailable(tmp_path, monkeypatch):
    """失败后重试：首次无维度分不落报告，原因修复后再次请求应重新调用 JEV 并成功。"""
    archive, session_id = _archive(tmp_path, monkeypatch)
    flags = {"fail": True}
    states = _fixture("jev_unavailable_and_recovered.json")

    class _FlakyEvaluator:
        def evaluate(self, *, state, questions):
            return JEVResult.model_validate(
                states["unavailable"] if flags["fail"] else states["recovered"]
            )

    monkeypatch.setattr(evaluation_service, "JEVClient", lambda **_kwargs: object())
    monkeypatch.setattr(evaluation_service, "jev_api_key", lambda: "key")
    monkeypatch.setattr(evaluation_service, "PostInterviewEvaluator", lambda **_kwargs: _FlakyEvaluator())
    monkeypatch.setattr(evaluation_service, "ensure_advice", lambda _sid: None)

    with pytest.raises(ValueError, match="HTTP 503"):
        evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))
    assert not (archive.path / "report.json").exists()

    flags["fail"] = False
    retried = evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))

    assert retried.answers.overall_score == 75.0
    assert (archive.path / "report.json").is_file()
    metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
    assert metadata.report_available is True


def test_evaluator_reports_unavailable_when_jev_requests_fail():
    """不可用的产生路径：JEV 请求失败时评估器返回 available=False 与原始错误。"""
    from agent.post_interview.evaluator import PostInterviewEvaluator

    class _FailingClient:
        model = "jev-test"

        def __init__(self):
            self.calls = 0

        def request(self, **_kwargs):
            self.calls += 1
            return None, "JEV 请求失败（HTTP 503）"

    client = _FailingClient()
    evaluator = PostInterviewEvaluator(client=client, api_key="key")

    result = evaluator.evaluate(
        state=JEVInterviewState(
            transcript=[InterviewTranscriptEntry(role="user", text="我负责订单服务")],
        ),
        questions=[{"question": "介绍一个项目", "focus": "项目实现", "expected_points": ["结果指标"]}],
    )

    assert client.calls >= 1
    assert result.available is False
    assert "HTTP 503" in result.error
    assert result.scores == {}


def test_evaluate_interview_rejects_unavailable_jev_without_writing_report(tmp_path, monkeypatch):
    archive, session_id = _archive(tmp_path, monkeypatch)
    _stub_jev(monkeypatch, JEVResult(available=False, error="JEV 请求失败（HTTP 503）"))
    ensured = []
    monkeypatch.setattr(evaluation_service, "ensure_advice", lambda sid: ensured.append(sid))

    with pytest.raises(ValueError, match="HTTP 503"):
        evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))

    assert not (archive.path / "report.json").exists()
    assert ensured == [], "评分失败时不应触发建议生成"
    metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
    assert metadata.report_available is not True, "失败时不应标记报告可用"


def test_evaluate_interview_unavailable_jev_without_error_uses_fallback_message(tmp_path, monkeypatch):
    _, session_id = _archive(tmp_path, monkeypatch)
    _stub_jev(monkeypatch, JEVResult(available=False))

    with pytest.raises(ValueError, match="未返回可用评分"):
        evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))


def test_evaluate_interview_builds_report_when_scores_exist(tmp_path, monkeypatch):
    """守卫以“是否有维度分”为准：即使 available 标记异常，只要拿到分数仍应出报告。"""
    archive, session_id = _archive(tmp_path, monkeypatch)
    _stub_jev(monkeypatch, JEVResult(
        available=False,
        scores={"job_match": JEVNormalizedScore(score=70)},
    ))
    monkeypatch.setattr(evaluation_service, "ensure_advice", lambda _sid: None)

    response = evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))

    assert response.answers.overall_score == 70.0
    assert (archive.path / "report.json").is_file()
