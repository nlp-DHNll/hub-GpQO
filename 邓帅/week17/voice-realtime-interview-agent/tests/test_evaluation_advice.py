"""最终评估编排：JEV 报告之后生成建议，幂等、失败兜底，并附带实时评分记录。"""
import pytest

import service.evaluation as evaluation_module
import storage.archive
from models import (
    EvaluateInterviewRequest,
    InterviewAdvice,
    LiveScoreRecord,
    QuestionAdvice,
)
from storage.archive import SessionArchive
from tests.fakes import FakeJEVClient, FakeLLMClient

SESSION_ID = "c" * 32
QUESTIONS = [
    {"question": "说说你负责的 RAG 项目", "category": "technical", "focus": "项目深度", "expected_points": ["检索链路", "重排策略", "效果数据"]},
    {"question": "为什么选混合检索", "category": "technical", "focus": "技术取舍", "expected_points": ["召回率", "延迟"]},
]
TRANSCRIPT = [
    {"role": "assistant", "text": "先介绍一下你负责的 RAG 项目。", "ts": "2026-12-09T00:00:00+00:00"},
    {"role": "user", "text": "我负责检索链路，用了混合检索。", "ts": "2026-12-09T00:00:10+00:00"},
    {"role": "assistant", "text": "为什么选混合检索？", "ts": "2026-12-09T00:00:20+00:00"},
    {"role": "user", "text": "因为单路召回不够。", "ts": "2026-12-09T00:00:30+00:00"},
]
CANNED = InterviewAdvice(
    summary="整体有相关项目经验，但细节和结果说得不够。",
    strengths=["能说清检索链路的基本方案"],
    improvements=["补充量化结果", "解释技术取舍"],
    recommendation="下次用 STAR 结构准备项目题。",
    questions=[QuestionAdvice(index=1, answer_summary="介绍了检索链路", evidence="我负责检索链路", missing_points=["效果数据"], advice="补上召回率提升的具体数字")],
)


class FakeAdvisor:
    instances = []

    def __init__(self, canned=CANNED, error=None):
        self.canned = canned
        self.error = error
        self.calls = []
        self.model_name = "llm-test"
        FakeAdvisor.instances.append(self)

    def advise(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.canned


@pytest.fixture
def archive_root(monkeypatch, tmp_path):
    monkeypatch.setattr(storage.archive, "ARCHIVE_ROOT", tmp_path)
    FakeJEVClient.instances.clear()
    FakeAdvisor.instances.clear()
    return tmp_path


def make_archive(*, report=None, live_scores=0):
    archive = SessionArchive.create(SESSION_ID, {"status": "completed", "title": "算法工程师"})
    archive.write_text("job_description.txt", "岗位：算法工程师，负责 RAG 检索优化")
    archive.write_text("resume.txt", "简历：三年 LLM 经验")
    archive.write_text("role_summary.txt", "岗位摘要：RAG 检索优化")
    archive.write_json("session_config.json", {"title": "算法工程师", "questions": QUESTIONS, "evaluation_criteria": "岗位匹配度、专业能力"})
    archive.write_json("transcript.json", TRANSCRIPT)
    if report is not None:
        archive.write_json("report.json", report)
    for index in range(live_scores):
        archive.append_jsonl("live_scores.jsonl", LiveScoreRecord(
            recorded_at=f"2026-12-09T00:0{index}:00+00:00", elapsed_seconds=60 * (index + 1), turn_count=2 * (index + 2),
            available=True, overall=20.0 + 10 * index,
        ), LiveScoreRecord)
    return archive


def patch_providers(monkeypatch, advisor):
    monkeypatch.setattr(evaluation_module, "JEVClient", FakeJEVClient)
    monkeypatch.setattr(evaluation_module, "jev_api_key", lambda: "dash-key")
    monkeypatch.setattr(evaluation_module, "JEV_URL", "https://jev.test/v1/systemone")
    monkeypatch.setattr(evaluation_module, "JEV_MODEL", "decision-model-test")
    monkeypatch.setattr(evaluation_module, "build_advisor", lambda: advisor)


def test_evaluate_interview_merges_advice_into_report_and_persists_it(archive_root, monkeypatch):
    make_archive()
    advisor = FakeAdvisor()
    patch_providers(monkeypatch, advisor)

    response = evaluation_module.evaluate_interview(EvaluateInterviewRequest(session_id=SESSION_ID))

    report = response.answers
    assert report.summary == CANNED.summary
    assert report.strengths == CANNED.strengths and report.improvements == CANNED.improvements
    assert report.recommendation == CANNED.recommendation
    assert report.advice_model == "llm-test" and report.advice_error is None
    assert report.question_results[0].answer_summary == "介绍了检索链路"
    assert report.question_results[0].evidence == "我负责检索链路"
    assert report.question_results[0].missing_points == ["效果数据"]
    assert report.question_results[0].advice == "补上召回率提升的具体数字"
    assert report.question_results[1].advice == ""
    # JEV 评分仍然存在，建议不覆盖分数。
    assert report.overall_score is not None and report.dimension_scores

    saved = storage.archive.SessionArchive(SESSION_ID).read_json("report.json")
    assert saved["summary"] == CANNED.summary and saved["question_results"][0]["advice"]
    assert storage.archive.SessionArchive(SESSION_ID).read_json("metadata.json")["advice_available"] is True

    call = advisor.calls[0]
    assert [entry.text for entry in call["transcript"]] == [item["text"] for item in TRANSCRIPT]
    assert call["job_description"].startswith("岗位：算法工程师")
    assert [item.question for item in call["questions"]] == [item["question"] for item in QUESTIONS]
    assert call["report"].overall_score == report.overall_score


def test_evaluate_interview_does_not_regenerate_advice_on_second_call(archive_root, monkeypatch):
    make_archive()
    advisor = FakeAdvisor()
    patch_providers(monkeypatch, advisor)

    evaluation_module.evaluate_interview(EvaluateInterviewRequest(session_id=SESSION_ID))
    evaluation_module.evaluate_interview(EvaluateInterviewRequest(session_id=SESSION_ID))

    assert len(advisor.calls) == 1
    assert len(FakeJEVClient.instances[-1].requests) == 2  # 状态 + 评分各一次，第二次调用未重复 JEV


def test_evaluate_interview_backfills_advice_for_legacy_report_without_jev(archive_root, monkeypatch):
    legacy_report = {
        "overall_score": 30,
        "model_overall_score": 35,
        "dimension_scores": [{"dimension": "专业能力", "score": 30}],
        "question_results": [
            {"question": QUESTIONS[0]["question"], "category": "technical", "status": "answered", "score": 30},
            {"question": QUESTIONS[1]["question"], "category": "technical", "status": "partial", "score": 30},
        ],
        "jev": {"available": True, "scores": {"overall": {"score": 35, "confidence": 0.9}}},
    }
    make_archive(report=legacy_report)
    advisor = FakeAdvisor()
    patch_providers(monkeypatch, advisor)

    report = evaluation_module.evaluate_interview(EvaluateInterviewRequest(session_id=SESSION_ID)).answers

    assert len(advisor.calls) == 1 and FakeJEVClient.instances == []
    assert report.summary == CANNED.summary and report.question_results[0].advice
    # 旧报告按已保存的维度分重新聚合，不被建议步骤改写。
    assert report.overall_score == 30 and report.model_overall_score == 35


def test_evaluate_interview_keeps_jev_report_when_advisor_fails(archive_root, monkeypatch):
    make_archive()
    advisor = FakeAdvisor(error=RuntimeError("LLM down"))
    patch_providers(monkeypatch, advisor)

    report = evaluation_module.evaluate_interview(EvaluateInterviewRequest(session_id=SESSION_ID)).answers

    assert report.overall_score is not None and report.dimension_scores
    assert report.summary == "" and report.advice_model is None
    assert "LLM down" in report.advice_error
    saved = storage.archive.SessionArchive(SESSION_ID).read_json("report.json")
    assert saved["advice_error"] and saved["overall_score"] == report.overall_score
    assert "建议生成失败" in storage.archive.SessionArchive(SESSION_ID).read_text("summary.md")


def test_evaluate_interview_attaches_live_scores_to_report(archive_root, monkeypatch):
    make_archive(live_scores=3)
    patch_providers(monkeypatch, FakeAdvisor())

    report = evaluation_module.evaluate_interview(EvaluateInterviewRequest(session_id=SESSION_ID)).answers

    assert [item.overall for item in report.live_scores] == [20.0, 30.0, 40.0]
    assert [item.elapsed_seconds for item in report.live_scores] == [60, 120, 180]
    summary = storage.archive.SessionArchive(SESSION_ID).read_text("summary.md")
    assert "实时评分记录" in summary and "40" in summary and "03:00" in summary


def test_summary_markdown_renders_advice_section(archive_root, monkeypatch):
    make_archive()
    patch_providers(monkeypatch, FakeAdvisor())

    evaluation_module.evaluate_interview(EvaluateInterviewRequest(session_id=SESSION_ID))

    summary = storage.archive.SessionArchive(SESSION_ID).read_text("summary.md")
    assert "## 改进建议" in summary
    assert CANNED.summary in summary and "能说清检索链路的基本方案" in summary and "补充量化结果" in summary
    assert "补上召回率提升的具体数字" in summary and "**可补充：** 效果数据" in summary


def test_build_advisor_configures_llm_client_from_openai_env(monkeypatch):
    FakeLLMClient.instances = []
    monkeypatch.setattr(evaluation_module, "openai_env", lambda: ("llm-key", "http://llm.test/v1", "qwen-test"))
    monkeypatch.setattr(evaluation_module, "LLMClient", FakeLLMClient)

    advisor = evaluation_module.build_advisor()

    client = FakeLLMClient.instances[-1]
    assert (client.model, client.api_key, client.base_url) == ("qwen-test", "llm-key", "http://llm.test/v1")
    assert advisor.model_name == "qwen-test"
