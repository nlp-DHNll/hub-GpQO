"""二次开发：Mock 降级链路——JEV 与建议失败后能否正确降级、重试并保持数据一致。"""
import threading
import time

import pytest

from agent.post_interview.advisor import PostInterviewAdvisor
from agent.live_scoring import score_live_snapshot
from models import (
    AdviceDraft,
    ArchivedSessionConfig,
    EvaluateInterviewRequest,
    InterviewAdvice,
    InterviewPlan,
    InterviewQuestion,
    InterviewTranscriptEntry,
    JEVInterviewState,
    JEVResponse,
    PrepareInterviewRequest,
)
from service import advice as advice_service
from service import evaluation as evaluation_service
from service import preparation as preparation_service
from storage import archive as archive_module

PLAN = InterviewPlan(
    role_title="Mock 降级演示",
    role_summary="验证 JEV 与建议失败后的降级行为。",
    questions=[
        InterviewQuestion(
            question="介绍一个你主导的项目",
            category="technical",
            focus="项目深度",
            expected_points=["背景", "结果"],
        ),
    ],
    evaluation_criteria=["岗位匹配度", "项目事实证据"],
)

TRANSCRIPT = [
    {"role": "user", "text": "我负责订单服务拆分，接口耗时从 800ms 降到 220ms。", "ts": "2026-12-07T10:00:00Z"},
    {"role": "assistant", "text": "能具体说说拆分依据吗？", "ts": "2026-12-07T10:01:00Z"},
]

ADVICE_DRAFT = AdviceDraft(
    summary="重试后生成的建议。",
    strengths=["有量化结果"],
    action_plan=[{"priority": "high", "title": "补充拆分依据", "detail": "说明为什么这样拆"}],
)


class _FakeLLM:
    """首次生成建议时失败，第二次成功；出题始终成功。"""

    model = "mock-gpt"

    def __init__(self):
        self.advice_calls = 0

    def run_structured(self, *, name, instructions, output_type, prompt="", input_content=None):
        if output_type is InterviewPlan:
            return PLAN
        if output_type is AdviceDraft:
            self.advice_calls += 1
            if self.advice_calls == 1:
                raise RuntimeError("Mock 建议模型失败")
            return ADVICE_DRAFT
        raise AssertionError(f"未预期的输出类型：{output_type}")


class _FakeJEV:
    """第 1 次（首个过程分）与第 4 次（最终评分第一批）请求失败。"""

    def __init__(self):
        self.calls = 0

    def request(self, *, state, questions, api_key):
        self.calls += 1
        if self.calls in {1, 4}:
            return None, "Mock JEV 请求失败"
        answers = {}
        for key, definition in questions.items():
            if definition.type == "choice":
                answers[key] = {"type": "choice", "choice": "answered", "confidence": 0.9}
            else:
                answers[key] = {"type": "score", "score": 3.6, "confidence": 0.85}
        return JEVResponse.model_validate({
            "answers": answers,
            "model": "mock-jev",
            "request_id": f"mock-{self.calls}",
            "latency_ms": 20,
        }), ""


def _wait_advice(session_id, expected, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        status = advice_service.query_advice(session_id).status
        if status in expected:
            return status
        time.sleep(0.05)
    pytest.fail(f"建议状态未在 {timeout}s 内变为 {expected}")


def test_mock_degraded_chain_degrades_and_retries(tmp_path, monkeypatch):
    monkeypatch.setattr(archive_module, "ARCHIVE_ROOT", tmp_path)
    fake_llm = _FakeLLM()
    fake_jev = _FakeJEV()
    monkeypatch.setattr(preparation_service, "LLMClient", lambda **_kwargs: fake_llm)
    monkeypatch.setattr(preparation_service, "openai_env", lambda: ("mock-key", "", "mock-gpt"))
    monkeypatch.setattr(evaluation_service, "JEVClient", lambda **_kwargs: fake_jev)
    monkeypatch.setattr(evaluation_service, "jev_api_key", lambda: "mock-key")
    monkeypatch.setattr(advice_service, "_advisor", lambda: PostInterviewAdvisor(llm_client=fake_llm))
    monkeypatch.setattr(advice_service, "openai_env", lambda: ("mock-key", "", "mock-gpt"))

    prepared = preparation_service.prepare_interview(PrepareInterviewRequest(
        job_description="负责订单服务",
        resume="五年经验",
        technical_question_count=1,
        nontechnical_question_count=0,
        difficulty="medium",
    ))
    session_id = prepared.preparation_id
    archive = archive_module.SessionArchive(session_id)
    archive.write_json("session_config.json", ArchivedSessionConfig(
        questions=[item.model_dump(mode="json") for item in PLAN.questions],
        evaluation_criteria="\n".join(PLAN.evaluation_criteria),
    ))
    entries = [InterviewTranscriptEntry.model_validate(item) for item in TRANSCRIPT]
    archive.write_json("transcript.json", [item.model_dump(mode="json") for item in entries])

    # 第 1 个过程分失败、第 2 个成功：趋势只保留成功的一条。
    for elapsed, turns in ((60.0, 1), (120.0, 2)):
        record = score_live_snapshot(
            client=fake_jev,
            state=JEVInterviewState(transcript=entries[:turns]),
            api_key="mock-key",
            elapsed_seconds=elapsed,
            turn_count=turns,
        )
        archive.append_jsonl("live_scores.jsonl", record)
    archive.update_metadata(status="completed", duration_seconds=150.0)

    # 第一次评估：最终评分首批失败 → 明确报错且不落报告。
    with pytest.raises(ValueError, match="Mock JEV 请求失败"):
        evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))
    assert not (archive.path / "report.json").exists()

    # 第二次评估：JEV 恢复 → 出报告，趋势只含 60s 之后成功的那个点。
    report = evaluation_service.evaluate_interview(
        EvaluateInterviewRequest(session_id=session_id)
    ).answers
    assert [point.elapsed_seconds for point in report.live_trend] == [120.0]
    assert report.overall_score is not None

    # 建议首次失败：状态 failed，且不影响评分报告。
    assert _wait_advice(session_id, {"failed"}) == "failed"
    failed_advice = InterviewAdvice.model_validate(archive.read_json("advice.json") or {})
    assert failed_advice.available is False
    assert "Mock 建议模型失败" in failed_advice.error

    # 再次调用生成：失败缓存不复用，重试成功。
    retried = advice_service.generate_advice(session_id)
    assert retried.available is True
    assert retried.summary == "重试后生成的建议。"
    assert fake_llm.advice_calls == 2
    detail = archive.detail()
    assert detail["metadata"]["advice_status"] == "completed"
    assert detail["advice"]["available"] is True

    # 评分缓存生效：再次评估不应新增 JEV 调用。
    calls_before = fake_jev.calls
    evaluation_service.evaluate_interview(EvaluateInterviewRequest(session_id=session_id))
    assert fake_jev.calls == calls_before
