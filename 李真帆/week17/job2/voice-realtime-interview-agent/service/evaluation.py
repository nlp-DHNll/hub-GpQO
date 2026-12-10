"""Final interview evaluation orchestration and archive persistence."""
from typing import Optional

from models import (
    AdviceReport,
    ArchivedSessionConfig,
    EvaluateInterviewRequest,
    EvaluateInterviewResponse,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewTranscriptEntry,
    JEVInterviewState,
    TurnScoreRecord,
)

from agent.base.jev_client import JEVClient
from agent.post_interview_advisor import build_post_interview_advisor
from agent.post_interview_evaluator import PostInterviewEvaluator
from config import JEV_MODEL, JEV_URL, jev_api_key
from storage.archive import SessionArchive
from utils.time import now_iso
from .report import assemble_interview_report
from .summary import render_advice_summary, render_interview_summary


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
        metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata) or InterviewArchiveMetadata(
            session_id=archive.id,
            created_at="",
            updated_at="",
        )
        advice = _ensure_advice(archive, metadata, config, report, transcript)
        archive.write_text("summary.md", render_interview_summary(
            metadata=metadata,
            config=config,
            job_description=archive.read_text("job_description.txt"),
            role_summary=archive.read_text("role_summary.txt"),
            transcript=transcript,
            report=report,
        ))
    return EvaluateInterviewResponse(answers=report, turn_count=len(transcript), advice=advice)


def _ensure_advice(archive, metadata, config, report, transcript) -> Optional[AdviceReport]:
    """终评成功后生成一次面试建议并缓存；失败保持报告可用，下次评估时重试。"""
    advice = archive.read_json("advice.json", model_type=AdviceReport)
    if advice is not None:
        return advice
    advisor = build_post_interview_advisor()
    if advisor is None:
        archive.update_metadata(advice_error="未配置 OPENAI_API_KEY")
        return None
    try:
        advice = advisor.advise(
            job_description=archive.read_text("job_description.txt"),
            resume=archive.read_text("resume.txt"),
            transcript=transcript,
            report=report,
            turn_scores=archive.read_jsonl("live_evaluations.jsonl", TurnScoreRecord),
        )
        archive.write_json("advice.json", advice)
        archive.write_text("advice.md", render_advice_summary(
            advice=advice,
            title=metadata.title or config.title or "模拟面试",
        ))
        archive.update_metadata(advice_generated_at=now_iso(), advice_error=None)
        return advice
    except Exception as exc:
        archive.update_metadata(advice_error=str(exc))
        return None
