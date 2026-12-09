"""面试后建议生成的编排：幂等缓存、后台生成、失败不影响评分。"""
import threading

from agent.post_interview.advisor import PostInterviewAdvisor
from config import openai_env
from models import (
    ArchivedSessionConfig,
    InterviewAdvice,
    InterviewAdviceResponse,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
)
from providers.llm import LLMClient
from storage.archive import SessionArchive
from storage.names import (
    ADVICE_FILE,
    JOB_DESCRIPTION_FILE,
    METADATA_FILE,
    REPORT_FILE,
    RESUME_FILE,
    ROLE_SUMMARY_FILE,
    SESSION_CONFIG_FILE,
    TRANSCRIPT_FILE,
)
from utils.time import now_iso

_RUNNING: set[str] = set()
_LOCK = threading.Lock()


def _advisor() -> PostInterviewAdvisor:
    api_key, base_url, model = openai_env()
    return PostInterviewAdvisor(llm_client=LLMClient(model=model, api_key=api_key, base_url=base_url))


def _read_advice(archive: SessionArchive) -> InterviewAdvice | None:
    return archive.read_json(ADVICE_FILE, model_type=InterviewAdvice)


def _is_usable(advice: InterviewAdvice | None) -> bool:
    return advice is not None and advice.available and not advice.error


def generate_advice(session_id: str) -> InterviewAdvice:
    """同步生成建议；已有可用缓存时直接复用。"""
    archive = SessionArchive(session_id)
    if not archive.exists():
        raise ValueError("面试归档不存在")

    cached = _read_advice(archive)
    if _is_usable(cached):
        return cached

    report = archive.read_json(REPORT_FILE, model_type=InterviewEvaluationReport)
    if report is None:
        raise ValueError("面试报告尚未生成，暂时无法生成建议")

    config = archive.read_json(SESSION_CONFIG_FILE, model_type=ArchivedSessionConfig) or ArchivedSessionConfig()
    archive.update_metadata(advice_status="running", advice_error=None)
    try:
        advice = _advisor().generate_advice(
            job_description=archive.read_text(JOB_DESCRIPTION_FILE),
            role_summary=archive.read_text(ROLE_SUMMARY_FILE),
            resume=archive.read_text(RESUME_FILE),
            evaluation_criteria=config.evaluation_criteria,
            questions=config.questions,
            transcript=archive.read_json(TRANSCRIPT_FILE, []) or [],
            report=report,
            live_trend=report.live_trend,
        )
    except Exception as exc:
        advice = InterviewAdvice(available=False, generated_at=now_iso(), error=str(exc))
        archive.write_json(ADVICE_FILE, advice)
        archive.update_metadata(advice_status="failed", advice_error=str(exc))
        print(f"[advice {session_id[:8]}] generation failed: {exc}", flush=True)
        return advice

    # 模型返回不可用结果时同样按失败记录，不能标记为已完成。
    if not advice.available or advice.error:
        archive.write_json(ADVICE_FILE, advice)
        archive.update_metadata(advice_status="failed", advice_error=advice.error or "建议生成失败")
        return advice

    archive.write_json(ADVICE_FILE, advice)
    archive.update_metadata(
        advice_status="completed",
        advice_generated_at=advice.generated_at,
        advice_error=None,
    )
    return advice


def _start_generation(session_id: str) -> bool:
    """避免同一场面试并发生成；返回是否真正启动了后台任务。"""
    with _LOCK:
        if session_id in _RUNNING:
            return False
        _RUNNING.add(session_id)
    threading.Thread(target=_run_generation, args=(session_id,), daemon=True).start()
    return True


def _run_generation(session_id: str) -> None:
    try:
        generate_advice(session_id)
    finally:
        with _LOCK:
            _RUNNING.discard(session_id)


def ensure_advice(session_id: str) -> InterviewAdvice | None:
    """评分完成后调用：有缓存直接返回，否则后台启动一次生成。"""
    try:
        archive = SessionArchive(session_id)
    except ValueError:
        return None
    if not archive.exists():
        return None

    cached = _read_advice(archive)
    if _is_usable(cached):
        return cached
    if not openai_env()[0]:
        return cached
    _start_generation(session_id)
    return None


def query_advice(session_id: str) -> InterviewAdviceResponse:
    """查询建议状态；未生成时按需启动后台任务，不阻塞请求。"""
    archive = SessionArchive(session_id)
    if not archive.exists():
        raise ValueError("面试归档不存在")

    cached = _read_advice(archive)
    if _is_usable(cached):
        return InterviewAdviceResponse(session_id=session_id, status="completed", advice=cached)
    if cached is not None and cached.error and not cached.available:
        return InterviewAdviceResponse(session_id=session_id, status="failed", advice=cached)

    metadata = archive.read_json(METADATA_FILE, model_type=InterviewArchiveMetadata) or InterviewArchiveMetadata(
        session_id=session_id,
        created_at="",
        updated_at="",
    )
    if metadata.status not in ("completed", "failed"):
        return InterviewAdviceResponse(session_id=session_id, status="unavailable")
    if archive.read_json(REPORT_FILE, model_type=InterviewEvaluationReport) is None:
        return InterviewAdviceResponse(session_id=session_id, status="unavailable")
    if not openai_env()[0]:
        return InterviewAdviceResponse(session_id=session_id, status="unavailable")

    with _LOCK:
        running = session_id in _RUNNING
    if running:
        return InterviewAdviceResponse(session_id=session_id, status="running")
    _start_generation(session_id)
    return InterviewAdviceResponse(session_id=session_id, status="pending")


__all__ = ["ensure_advice", "generate_advice", "query_advice"]
