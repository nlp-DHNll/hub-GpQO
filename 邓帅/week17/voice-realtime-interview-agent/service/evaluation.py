"""Final interview evaluation orchestration and archive persistence."""
from agent.base.jev_client import JEVClient
from agent.base.llm_client import LLMClient
from agent.post_interview_advisor import PostInterviewAdvisor
from agent.post_interview_evaluator import PostInterviewEvaluator
from config import JEV_MODEL, JEV_URL, jev_api_key, openai_env
from models import (
    ArchivedSessionConfig,
    EvaluateInterviewRequest,
    EvaluateInterviewResponse,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewTranscriptEntry,
    JEVInterviewState,
    LiveScoreRecord,
)
from storage.archive import SessionArchive
from utils.time import now_iso

from .report import assemble_interview_report
from .summary import render_interview_summary


def build_advisor():
    """按 OPENAI_* 配置构造面试后建议 agent；未配置时抛错，由调用方记录为建议不可用。"""
    api_key, base_url, model = openai_env()
    if not api_key:
        raise ValueError("未配置 OPENAI_API_KEY，无法生成面试建议")
    return PostInterviewAdvisor(llm_client=LLMClient(model=model, api_key=api_key, base_url=base_url))


def merge_advice(report: InterviewEvaluationReport, advice) -> InterviewEvaluationReport:
    """把建议 agent 的结构化输出合并进报告：总体字段与逐题复盘字段。"""
    report.summary = advice.summary
    report.strengths = list(advice.strengths)
    report.improvements = list(advice.improvements)
    report.recommendation = advice.recommendation
    by_index = {item.index: item for item in advice.questions}
    for index, result in enumerate(report.question_results, 1):
        item = by_index.get(index)
        if item:
            result.answer_summary = item.answer_summary
            result.evidence = item.evidence
            result.missing_points = list(item.missing_points)
            result.advice = item.advice
    return report


def _attach_advice(archive, config, transcript, report):
    """建议只生成一次并随报告持久化；失败时保留 JEV 报告并记录原因，下次调用再试。"""
    if report.advice_model is not None:
        return
    try:
        advisor = build_advisor()
        advice = advisor.advise(
            job_description=archive.read_text("job_description.txt"),
            resume=archive.read_text("resume.txt"),
            questions=config.questions,
            report=report,
            transcript=transcript,
        )
        merge_advice(report, advice)
        report.advice_model = advisor.model_name
        report.advice_error = None
    except Exception as exc:
        report.advice_error = f"建议生成失败：{exc}"
    archive.write_json("report.json", report)
    archive.update_metadata(advice_available=report.advice_model is not None)


def evaluate_interview(request: EvaluateInterviewRequest) -> EvaluateInterviewResponse:
    try:
        archive = SessionArchive(request.session_id)
    except ValueError as exc:
        raise ValueError("session not found") from exc
    if not archive.exists():
        raise ValueError("session not found")

    # 归档是评估输入与结果的唯一持久来源；锁覆盖缓存检查到写回，避免并发重复计分。
    with archive.exclusive():
        report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
        transcript = [
            InterviewTranscriptEntry.model_validate(item)
            for item in archive.read_json("transcript.json", [])
        ]
        if report is None:
            metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
            if metadata is None or metadata.status not in ("completed", "failed"):
                raise ValueError("interview has not finished")
            config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig)
            if config is None:
                raise ValueError("session archive configuration not found")
            if not transcript:
                raise ValueError("no transcript recorded for this session")

            evaluator = PostInterviewEvaluator(
                client=JEVClient(url=JEV_URL, model=JEV_MODEL),
                api_key=jev_api_key(),
            )
            result = evaluator.evaluate(
                state=JEVInterviewState(
                    job_description=archive.read_text("job_description.txt"),
                    candidate_resume=archive.read_text("resume.txt"),
                    evaluation_criteria=config.evaluation_criteria,
                    transcript=transcript,
                ),
                questions=config.questions,
            )
            report = assemble_interview_report(config.questions, result)
            archive.write_json("report.json", report)
            archive.update_metadata(
                report_generated_at=now_iso(),
                overall_score=report.overall_score,
                report_available=True,
            )
        config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig) or ArchivedSessionConfig()
        # Reports written before the programmatic aggregate was introduced stored
        # JEV's independent overall score in `overall_score`. Rebuild those reports
        # from their saved dimension scores so history uses the same aggregation.
        if (
            report.model_overall_score is None
            and report.jev is not None
            and report.jev.scores.get("overall") is not None
        ):
            report = assemble_interview_report(config.questions, report.jev)
            archive.write_json("report.json", report)
            archive.update_metadata(overall_score=report.overall_score)
        # JEV 只给状态和分数；面向候选人的文字建议由独立的建议 agent 生成。
        _attach_advice(archive, config, transcript, report)
        # 赋值不触发 pydantic 校验，这里显式转成模型，便于 summary 渲染和接口输出一致。
        report.live_scores = [LiveScoreRecord.model_validate(item) for item in archive.read_jsonl("live_scores.jsonl")]
        metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata) or InterviewArchiveMetadata(
            session_id=archive.id,
            created_at="",
            updated_at="",
        )
        archive.write_text("summary.md", render_interview_summary(
            metadata=metadata,
            config=config,
            job_description=archive.read_text("job_description.txt"),
            role_summary=archive.read_text("role_summary.txt"),
            transcript=transcript,
            report=report,
        ))
    return EvaluateInterviewResponse(answers=report, turn_count=len(transcript))
