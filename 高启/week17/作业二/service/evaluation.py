"""以档案输入指纹和修订号控制评估缓存、恢复及并发重试。"""
import hashlib
import json

from models import (ArchivedSessionConfig, EvaluateInterviewRequest, EvaluateInterviewResponse,
                    InterviewArchiveMetadata, InterviewEvaluationReport, InterviewTranscriptEntry, JEVInterviewState, JEVStageResult)
from agent.base.jev_client import JEVClient
from agent.post_interview_evaluator import PostInterviewEvaluator
from config import JEV_MODEL, JEV_URL, jev_api_key
from storage.archive import SessionArchive
from utils.time import now_iso
from .report import assemble_interview_report
from .summary import render_interview_summary
from .comparison import comparison_context

# 评分策略有语义变化时递增，避免旧缓存被当成同一规则的结果。
EVALUATION_RULE_VERSION = "1"


def _fingerprint(state, config):
    state_data = state.model_dump(mode="json")
    # 记录 ID 只用于引用定位，不改变已有 JEV 输入语义和缓存。
    for entry in state_data["transcript"]:
        entry.pop("id", None)
    config_data = config.model_dump(mode="json")
    if config.assessment_scope == "full":
        config_data.pop("assessment_scope", None)
    payload = {"state": state_data, "config": config_data,
               "model": JEV_MODEL, "endpoint": JEV_URL, "rules": EVALUATION_RULE_VERSION}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def evaluate_interview(request: EvaluateInterviewRequest) -> EvaluateInterviewResponse:
    """同一档案串行评估；重试必须匹配用户已读取的修订号。"""
    archive = SessionArchive(request.session_id)
    if not archive.exists():
        raise ValueError("session not found")
    with archive.exclusive():
        metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
        if metadata.status not in ("completed", "failed"):
            raise ValueError("面试尚未结束，请稍后从历史记录生成报告")
        config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig)
        if config is None:
            raise ValueError("未找到面试配置")
        transcript = [InterviewTranscriptEntry.model_validate(item) for item in archive.read_json("transcript.json", [])]
        report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
        if not transcript:
            raise ValueError("本次没有转写记录，无法评估；可以复用准备资料重新连接")
        state = JEVInterviewState(job_description=archive.read_text("job_description.txt"),
                                  candidate_resume=archive.read_text("resume.txt"),
                                  evaluation_criteria=config.evaluation_criteria, transcript=transcript)
        fingerprint = _fingerprint(state, config)
        cache = archive.read_json("evaluation_cache.json", {})
        revision = max(cache.get("revision", 0), report.revision if report else 0)
        valid_report = report is not None and report.input_fingerprint == fingerprint
        interrupted = (cache.get("input_fingerprint") == fingerprint and
                       cache.get("revision", 0) > (report.revision if report else 0))
        retry_failed = request.retry_failed
        if request.retry_failed and request.expected_revision != revision:
            if interrupted:
                # 先恢复最新快照，供用户确认不确定结果后再次主动重试。
                retry_failed = False
            elif valid_report:
                return EvaluateInterviewResponse(answers=report, turn_count=len(transcript))
            else:
                raise ValueError("报告状态已变化，请刷新后再重试")
        legacy = report is not None and not report.input_fingerprint and not cache
        should_run = interrupted or (not valid_report and not legacy) or (request.retry_failed and
                     (not report or not report.jev or report.jev.partial or not report.jev.available))
        if should_run:
            if cache.get("input_fingerprint") != fingerprint:
                cache = {"input_fingerprint": fingerprint, "stages": {}}
                if legacy and report.jev:
                    # 老报告没有阶段快照，已完整返回的逐题状态仍可复用。
                    expected = {f"q{index}" for index in range(1, len(config.questions) + 1)}
                    status_ok = expected.issubset(report.jev.answer_statuses)
                    status = JEVStageResult(answer_statuses=report.jev.answer_statuses,
                                            errors=[] if status_ok else ["旧报告的回答状态不完整"])
                    cache["stages"]["status"] = {"status": "succeeded" if status_ok else "partial",
                                                  "result": status.model_dump(mode="json")}
                    scores = JEVStageResult(scores=report.jev.scores, errors=["旧报告评分尚未完整完成"])
                    cache["stages"]["score"] = {"status": "partial" if scores.scores else "failed",
                                                 "result": scores.model_dump(mode="json")}
            cache["revision"] = revision + 1

            def save_stage():
                archive.write_json("evaluation_cache.json", cache)
                archive.update_metadata(evaluation_stages={key: value["status"] for key, value in cache["stages"].items()})

            save_stage()
            result = PostInterviewEvaluator(client=JEVClient(url=JEV_URL, model=JEV_MODEL), api_key=jev_api_key()).evaluate(
                state=state, questions=config.questions, cached_stages=cache["stages"],
                retry_failed=retry_failed, save_stage=save_stage, single_question=config.assessment_scope == "single_question")
            report = assemble_interview_report(config.questions, result)
            report.assessment_scope = config.assessment_scope
            report.scoring_version = EVALUATION_RULE_VERSION + (":single" if config.assessment_scope == "single_question" else "")
            report.comparison_context = comparison_context(archive)
            report.revision = cache["revision"]
            report.input_fingerprint = fingerprint
            report.stages = {key: value["status"] for key, value in cache["stages"].items()}
            archive.write_json("report.json", report)
            archive.update_metadata(report_generated_at=now_iso(), overall_score=report.overall_score,
                                    report_available=True, evaluation_stages=report.stages)
        if report.assessment_scope != "single_question" and report.model_overall_score is None and report.jev and report.jev.scores.get("overall"):
            rebuilt = assemble_interview_report(config.questions, report.jev)
            report = report.model_copy(update={"overall_score": rebuilt.overall_score,
                                              "model_overall_score": rebuilt.model_overall_score})
            archive.write_json("report.json", report)
        metadata = archive.read_json("metadata.json", model_type=InterviewArchiveMetadata)
        archive.write_text("summary.md", render_interview_summary(
            metadata=metadata, config=config, job_description=state.job_description,
            role_summary=archive.read_text("role_summary.txt"), transcript=transcript, report=report))
        return EvaluateInterviewResponse(answers=report, turn_count=len(transcript))
