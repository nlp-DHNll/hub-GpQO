"""无网络的冒烟测试：评分组装、摘要渲染、提示词边界与文档解析。"""
from models import (
    ArchivedSessionConfig,
    InterviewArchiveMetadata,
    InterviewQuestion,
    JEVNormalizedAnswerStatus,
    JEVNormalizedScore,
    JEVResult,
)
from agent.realtime.prompt import build_instructions
from service.documents import DOCUMENT_PARSER
from service.reporting.report import assemble_interview_report
from service.reporting.summary import render_interview_summary


def _jev(**scores):
    return JEVResult(
        available=True,
        scores={key: JEVNormalizedScore(score=value) for key, value in scores.items()},
    )


def _question():
    return InterviewQuestion(
        question="介绍一个你做过的项目",
        category="technical",
        focus="项目实现与技术取舍",
        expected_points=["说明具体实现", "说明技术选型理由"],
    )


def test_report_weights_available_dimensions_equally():
    report = assemble_interview_report(
        [_question()],
        _jev(job_match=80, professional_skill=60, q1=70, overall=90),
    )

    assert report.overall_score == 70.0
    assert report.model_overall_score == 90
    assert [item.dimension for item in report.dimension_scores] == ["岗位匹配度", "专业能力"]
    assert report.question_results[0].score == 70


def test_report_maps_answer_status_per_question():
    jev = _jev(job_match=80)
    jev.answer_statuses["q1"] = JEVNormalizedAnswerStatus(status="answered", confidence=0.9)

    report = assemble_interview_report([_question()], jev)

    assert report.question_results[0].status == "answered"
    assert report.question_results[0].category == "technical"


def test_markdown_summary_contains_score_and_questions():
    report = assemble_interview_report([_question()], _jev(job_match=80, q1=70))
    summary = render_interview_summary(
        metadata=InterviewArchiveMetadata(session_id="a" * 32, created_at="", updated_at=""),
        config=ArchivedSessionConfig(questions=[_question()]),
        job_description="岗位描述",
        role_summary="岗位摘要",
        transcript=[],
        report=report,
    )

    assert "五维加权分" in summary
    assert "Q1" in summary
    assert "岗位摘要" in summary


def test_live_prompt_never_exposes_expected_points():
    instructions = build_instructions(
        "后端工程师",
        [{"question": "讲讲你的项目", "focus": "技术深度", "expected_points": ["不可泄露的要点"]}],
    )

    assert "讲讲你的项目" in instructions
    assert "技术深度" in instructions
    assert "不可泄露的要点" not in instructions


def test_plain_text_document_is_normalized():
    text = DOCUMENT_PARSER.parse("resume.txt", "第一行\t\t  内容\n\n\n\n第二行".encode("utf-8"))

    assert text == "第一行 内容\n\n第二行"


def test_advice_prompt_uses_private_points_transcript_and_report():
    from agent.post_interview.advice_prompt import build_advice_input
    from models import AdviceDraft, InterviewAdvice

    text = build_advice_input(
        job_description="后端工程师",
        resume="候选人简历",
        questions=[_question()],
        transcript=[{"role": "user", "text": "我负责订单服务", "ts": "2026-12-05T01:00:00Z"}],
        report=assemble_interview_report([_question()], _jev(job_match=80, q1=70)),
    )

    assert "参考要点" in text
    assert "说明具体实现" in text
    assert "[候选人] 我负责订单服务" in text
    assert "逐题状态" in text

    draft = AdviceDraft(summary="整体结构清楚，但项目细节不足。", strengths=["Q1 用数据说明了结果"])
    advice = InterviewAdvice.from_draft(
        draft,
        model="deepseek-flash",
        generated_at="2026-12-05T02:00:00Z",
        disclaimer="仅供练习",
    )

    assert advice.available is True
    assert advice.summary == draft.summary
    assert advice.model == "deepseek-flash"

