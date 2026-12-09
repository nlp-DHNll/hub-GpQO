"""二次开发：面试后建议 Agent 的输入、结构、幂等与状态流转。"""
import json
import threading
import time
from pathlib import Path

import pytest

from agent.post_interview.advice_prompt import ADVICE_INSTRUCTIONS, build_advice_input
from models import (
    AdviceDraft,
    ArchivedSessionConfig,
    InterviewAdvice,
    InterviewEvaluationReport,
    LiveTrendPoint,
)
from service import advice as advice_service

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _prepare(tmp_path, monkeypatch, *, status="completed", with_report=True):
    from storage import archive as archive_module

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    session_id = "a1b2" + "0" * 28
    archive = archive_module.SessionArchive.create(session_id, {"status": status, "title": "测试"})
    archive.write_text("job_description.txt", "后端工程师")
    archive.write_text("resume.txt", "候选人简历")
    archive.write_json("session_config.json", ArchivedSessionConfig(questions=["介绍一个项目"]))
    archive.write_json("transcript.json", [
        {"role": "user", "text": "我负责订单服务", "ts": "2026-12-07T00:01:00Z"},
    ])
    if with_report:
        archive.write_json("report.json", InterviewEvaluationReport(overall_score=66.0))
    return archive, session_id


def test_detail_keeps_advice_available_when_default_was_not_persisted(tmp_path, monkeypatch):
    """历史详情不能因 advice.json 省略默认值而把可用建议判为不可用。"""
    archive, _ = _prepare(tmp_path, monkeypatch)
    archive.write_json("advice.json", {"summary": "只有总结"})
    assert "available" not in archive.read_json("advice.json")

    detail = archive.detail()

    assert detail["advice"]["available"] is True
    assert detail["advice"]["summary"] == "只有总结"


def test_detail_preserves_failed_advice_flags(tmp_path, monkeypatch):
    """修复不能把失败建议强行改成可用，available/error 必须原样保留。"""
    archive, _ = _prepare(tmp_path, monkeypatch)
    archive.write_json("advice.json", {"available": False, "error": "模型超时"})

    detail = archive.detail()

    assert detail["advice"]["available"] is False
    assert detail["advice"]["error"] == "模型超时"


def test_detail_without_advice_returns_none(tmp_path, monkeypatch):
    """未生成建议的旧归档仍返回 None，前端走待生成分支。"""
    archive, _ = _prepare(tmp_path, monkeypatch)

    assert archive.detail()["advice"] is None


def test_advice_input_places_empty_resume_and_truncates_long_transcript():
    text = build_advice_input(
        resume="",
        transcript=[{"role": "user", "text": "很长的回答" * 200, "ts": "t"}],
        max_transcript_chars=300,
    )

    assert "未提取到文本" in text
    assert "中间省略" in text


def test_advice_input_includes_trend_digest_and_category_labels():
    trend = [
        LiveTrendPoint(elapsed_seconds=60, average=70.0, scores={"job_match": 70}),
        LiveTrendPoint(elapsed_seconds=120, average=76.0, scores={"job_match": 76}),
    ]
    text = build_advice_input(
        questions=[{"question": "如何做容量规划", "category": "non_technical"}],
        transcript=[{"role": "assistant", "text": "请介绍一下项目"}],
        report=InterviewEvaluationReport(overall_score=66.0),
        live_trend=trend,
    )

    assert "过程分趋势" in text
    assert "首末" in text
    assert "非技术题" in text
    assert "面试官" in text


def test_advice_instructions_forbid_rescoring_and_fabrication():
    assert "不要重新打分" in ADVICE_INSTRUCTIONS
    assert "不要编造" in ADVICE_INSTRUCTIONS
    assert "年龄、性别" in ADVICE_INSTRUCTIONS
    assert "录用结论" in ADVICE_INSTRUCTIONS


def test_advice_schema_defaults_and_from_draft_metadata():
    draft = AdviceDraft(summary="总评")
    advice = InterviewAdvice.from_draft(draft, model="m", generated_at="t", disclaimer="d")

    assert draft.strengths == []
    assert draft.question_advices == []
    assert advice.available is True
    assert advice.error == ""
    assert advice.model == "m"
    assert advice.disclaimer == "d"
    assert advice.summary == "总评"


def test_generate_advice_requires_report(tmp_path, monkeypatch):
    archive, session_id = _prepare(tmp_path, monkeypatch, with_report=False)
    monkeypatch.setattr(advice_service, "_advisor", lambda: pytest.fail("不应调用模型"))

    with pytest.raises(ValueError):
        advice_service.generate_advice(session_id)

    assert not (archive.path / "advice.json").exists()


def test_generate_advice_records_failure_without_raising(tmp_path, monkeypatch):
    archive, session_id = _prepare(tmp_path, monkeypatch)

    class _BoomAdvisor:
        def generate_advice(self, **_kwargs):
            raise RuntimeError("模型超时")

    monkeypatch.setattr(advice_service, "_advisor", lambda: _BoomAdvisor())

    advice = advice_service.generate_advice(session_id)

    assert advice.available is False
    assert "模型超时" in advice.error
    detail = archive.detail()
    assert detail["metadata"]["advice_status"] == "failed"
    assert detail["metadata"]["advice_error"] == "模型超时"
    assert detail["advice"]["available"] is False


def test_query_advice_status_matrix(tmp_path, monkeypatch):
    archive, session_id = _prepare(tmp_path, monkeypatch)

    # 未完成的面试不可生成建议。
    archive.update_metadata(status="active")
    assert advice_service.query_advice(session_id).status == "unavailable"

    # 面试已结束且报告存在、模型已配置：返回 pending 并启动后台任务。
    archive.update_metadata(status="completed")
    monkeypatch.setattr(advice_service, "openai_env", lambda: ("key", "", "model"))
    started = []
    monkeypatch.setattr(advice_service, "_start_generation", lambda sid: started.append(sid) or True)
    assert advice_service.query_advice(session_id).status == "pending"
    assert started == [session_id]

    # 生成中：返回 running。
    monkeypatch.setattr(advice_service, "_RUNNING", {session_id})
    assert advice_service.query_advice(session_id).status == "running"
    monkeypatch.setattr(advice_service, "_RUNNING", set())

    # 已有失败缓存：返回 failed，不再启动。
    archive.write_json("advice.json", InterviewAdvice(available=False, error="超时"))
    started.clear()
    response = advice_service.query_advice(session_id)
    assert response.status == "failed"
    assert response.advice.error == "超时"
    assert started == []

    # 已有可用缓存：返回 completed。
    archive.write_json("advice.json", InterviewAdvice(available=True, summary="缓存建议"))
    response = advice_service.query_advice(session_id)
    assert response.status == "completed"
    assert response.advice.summary == "缓存建议"


def test_query_advice_rejects_unknown_archive(tmp_path, monkeypatch):
    from storage import archive as archive_module

    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)

    with pytest.raises(ValueError):
        advice_service.query_advice("c" * 32)


def test_generate_advice_retries_after_failure(tmp_path, monkeypatch):
    """失败后重试：失败缓存不被复用，再次调用会重新生成并覆盖为成功。"""
    archive, session_id = _prepare(tmp_path, monkeypatch)

    failed = InterviewAdvice.model_validate(_fixture("advice_failed.json"))
    success = InterviewAdvice.model_validate(_fixture("advice_success.json"))

    class _FlakyAdvisor:
        def __init__(self):
            self.calls = 0

        def generate_advice(self, **_kwargs):
            self.calls += 1
            return failed if self.calls == 1 else success

    fake = _FlakyAdvisor()
    monkeypatch.setattr(advice_service, "_advisor", lambda: fake)

    first = advice_service.generate_advice(session_id)
    assert first.available is False
    assert archive.detail()["metadata"]["advice_status"] == "failed"

    second = advice_service.generate_advice(session_id)

    assert second.available is True
    assert second.summary == "重试成功"
    assert fake.calls == 2
    detail = archive.detail()
    assert detail["metadata"]["advice_status"] == "completed"
    assert detail["advice"]["summary"] == "重试成功"
    assert detail["advice"]["available"] is True


def test_start_generation_deduplicates_concurrent_jobs(tmp_path, monkeypatch):
    archive, session_id = _prepare(tmp_path, monkeypatch)
    entered = threading.Event()
    release = threading.Event()

    class _SlowAdvisor:
        def __init__(self):
            self.calls = 0

        def generate_advice(self, **_kwargs):
            self.calls += 1
            entered.set()
            assert release.wait(timeout=3)
            return InterviewAdvice(available=True, summary="后台建议")

    slow = _SlowAdvisor()
    monkeypatch.setattr(advice_service, "_advisor", lambda: slow)

    assert advice_service._start_generation(session_id) is True
    assert entered.wait(timeout=3)
    assert advice_service._start_generation(session_id) is False

    release.set()
    deadline = time.time() + 3
    while session_id in advice_service._RUNNING and time.time() < deadline:
        time.sleep(0.01)

    assert session_id not in advice_service._RUNNING
    assert slow.calls == 1
    stored = archive.read_json("advice.json", model_type=InterviewAdvice)
    assert stored.summary == "后台建议"


def test_ensure_advice_respects_cache_and_missing_key(tmp_path, monkeypatch):
    archive, session_id = _prepare(tmp_path, monkeypatch)
    started = []
    monkeypatch.setattr(advice_service, "_start_generation", lambda sid: started.append(sid) or True)

    # 未配置模型：不启动后台任务。
    monkeypatch.setattr(advice_service, "openai_env", lambda: ("", "", ""))
    assert advice_service.ensure_advice(session_id) is None
    assert started == []

    # 已配置且无缓存：启动一次。
    monkeypatch.setattr(advice_service, "openai_env", lambda: ("key", "", "model"))
    assert advice_service.ensure_advice(session_id) is None
    assert started == [session_id]

    # 已有可用缓存：直接返回，不重复生成。
    archive.write_json("advice.json", InterviewAdvice(available=True, summary="缓存建议"))
    cached = advice_service.ensure_advice(session_id)
    assert cached.summary == "缓存建议"
    assert started == [session_id]
