"""Final interview evaluation orchestration and archive persistence."""
from pydantic import ValidationError

from models import (
    ArchivedSessionConfig,
    EvaluateInterviewRequest,
    EvaluateInterviewResponse,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewTranscriptEntry,
    JEVInterviewState,
    LiveScoreRecord,
    LiveTrendPoint,
)

from agent.post_interview.evaluator import PostInterviewEvaluator
from config import JEV_MODEL, JEV_URL, jev_api_key
from providers.jev import JEVClient
from storage.archive import SessionArchive
from storage.names import (
    JOB_DESCRIPTION_FILE,
    LIVE_SCORES_FILE,
    METADATA_FILE,
    REPORT_FILE,
    RESUME_FILE,
    ROLE_SUMMARY_FILE,
    SESSION_CONFIG_FILE,
    SUMMARY_FILE,
    TRANSCRIPT_FILE,
)
from utils.time import now_iso
from .advice import ensure_advice
from .reporting.report import assemble_interview_report
from .reporting.summary import render_interview_summary


def _load_live_trend(archive) -> list[LiveTrendPoint]:
    """读取面试中的过程分；跳过失败记录，缺失文件时返回空列表。"""
    trend = []
    for item in archive.read_jsonl(LIVE_SCORES_FILE):
        try:
            record = LiveScoreRecord.model_validate(item)
        except ValidationError:
            continue
        if record.error or not record.scores:
            continue
        trend.append(LiveTrendPoint(
            elapsed_seconds=record.elapsed_seconds,
            ts=record.ts,
            average=record.average,
            overall=record.overall,
            scores=record.scores,
        ))
    return trend


def _archive_or_404(session_id: str) -> SessionArchive:
    try:
        archive = SessionArchive(session_id)
    except ValueError as exc:
        raise ValueError("session not found") from exc
    if not archive.exists():
        raise ValueError("session not found")
    return archive


def _read_transcript(archive: SessionArchive) -> list[InterviewTranscriptEntry]:
    return [
        InterviewTranscriptEntry.model_validate(item)
        for item in archive.read_json(TRANSCRIPT_FILE, [])
    ]


def _assert_ready(archive: SessionArchive, transcript, config) -> ArchivedSessionConfig:
    """确认面试已结束、配置与转写齐备；不满足时明确报错，避免落空报告。"""
    if config is None:
        raise ValueError("session archive configuration not found")
    if not transcript:
        raise ValueError("no transcript recorded for this session")
    metadata = archive.read_json(METADATA_FILE, model_type=InterviewArchiveMetadata)
    if metadata is None or metadata.status not in ("completed", "failed"):
        raise ValueError("interview has not finished")
    return config


def _load_inputs(archive: SessionArchive, config: ArchivedSessionConfig) -> JEVInterviewState:
    return JEVInterviewState(
        job_description=archive.read_text(JOB_DESCRIPTION_FILE),
        candidate_resume=archive.read_text(RESUME_FILE),
        evaluation_criteria=config.evaluation_criteria,
        transcript=_read_transcript(archive),
    )


def _run_evaluator(state: JEVInterviewState, questions):
    """只做网络调用；调用方不能在持有归档锁时执行本函数。"""
    evaluator = PostInterviewEvaluator(
        client=JEVClient(url=JEV_URL, model=JEV_MODEL),
        api_key=jev_api_key(),
    )
    return evaluator.evaluate(state=state, questions=questions)


def _finalize(
    archive: SessionArchive,
    report: InterviewEvaluationReport,
    config: ArchivedSessionConfig,
    transcript: list[InterviewTranscriptEntry],
) -> InterviewEvaluationReport:
    """补齐旧报告的过程分与聚合分，并重写摘要；此阶段不再发起网络请求。"""
    # Reports written before the programmatic aggregate was introduced stored
    # JEV's independent overall score in `overall_score`. Rebuild those reports
    # from their saved dimension scores so history uses the same aggregation.
    if (
        report.model_overall_score is None
        and report.jev is not None
        and report.jev.scores.get("overall") is not None
    ):
        report = assemble_interview_report(config.questions, report.jev)
        archive.write_json(REPORT_FILE, report)
        archive.update_metadata(overall_score=report.overall_score)
    # 旧报告或重试场景可能缺少过程分：归档里有时补齐一次，保证历史与报告一致。
    if not report.live_trend:
        live_trend = _load_live_trend(archive)
        if live_trend:
            report = report.model_copy(update={"live_trend": live_trend})
            archive.write_json(REPORT_FILE, report)
    metadata = archive.read_json(METADATA_FILE, model_type=InterviewArchiveMetadata) or InterviewArchiveMetadata(
        session_id=archive.id,
        created_at="",
        updated_at="",
    )
    archive.write_text(SUMMARY_FILE, render_interview_summary(
        metadata=metadata,
        config=config,
        job_description=archive.read_text(JOB_DESCRIPTION_FILE),
        role_summary=archive.read_text(ROLE_SUMMARY_FILE),
        transcript=transcript,
        report=report,
    ))
    return report


def evaluate_interview(request: EvaluateInterviewRequest) -> EvaluateInterviewResponse:
    archive = _archive_or_404(request.session_id)

    # 锁内只做读取与校验；JEV 网络调用放在锁外，避免整场评估阻塞同一归档的其它操作。
    with archive.exclusive():
        report = archive.read_json(REPORT_FILE, model_type=InterviewEvaluationReport)
        transcript = _read_transcript(archive)
        config = archive.read_json(SESSION_CONFIG_FILE, model_type=ArchivedSessionConfig)
        inputs = None
        if report is None:
            config = _assert_ready(archive, transcript, config)
            inputs = _load_inputs(archive, config)
        else:
            config = config or ArchivedSessionConfig()
            report = _finalize(archive, report, config, transcript)

    if inputs is not None:
        result = _run_evaluator(inputs, config.questions)
        # JEV 不可用时没有任何维度分，不能落一份空报告冒充已完成评分。
        if not result.scores:
            raise ValueError(result.error or "JEV 未返回可用评分，请检查 DASHSCOPE_API_KEY 与 JEV 配置")
        generated = assemble_interview_report(
            config.questions,
            result,
            live_trend=_load_live_trend(archive),
        )
        with archive.exclusive():
            cached = archive.read_json(REPORT_FILE, model_type=InterviewEvaluationReport)
            if cached is not None:
                # 并发请求已先写入报告：复用已有结果，避免重复覆盖与重复计费。
                report = _finalize(archive, cached, config, transcript)
            else:
                archive.write_json(REPORT_FILE, generated)
                archive.update_metadata(
                    report_generated_at=now_iso(),
                    overall_score=generated.overall_score,
                    report_available=True,
                )
                report = _finalize(archive, generated, config, transcript)

    # 报告与摘要落盘后再触发建议生成，避免后台任务与评估争用归档。
    ensure_advice(archive.id)
    return EvaluateInterviewResponse(answers=report, turn_count=len(transcript))
