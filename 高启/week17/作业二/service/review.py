"""复盘与点评独立于 JEV，缓存绑定输入且失败只允许显式重试。"""
import hashlib
import json
import threading

from agent.answer_review import AnswerReviewAgent
from agent.interview_coach import InterviewCoachAgent
from agent.base.llm_client import LLMClient
from config import openai_env, coach_env
from models import ArchivedSessionConfig, InterviewArchiveMetadata, InterviewEvaluationReport, InterviewTranscriptEntry
from storage.archive import SessionArchive, _lock_for
from utils.time import now_iso
from .review_validation import validate_review, validate_coach
from .summary import render_interview_summary

RULE_VERSION = "2"
_RUNNING = set()
_RUNNING_LOCK = threading.Lock()


def _snapshot(archive):
    """统一旧题和旧转写标识，不改动评分报告或原始数据。"""
    config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig)
    if config is None:
        raise ValueError("未找到面试配置")
    questions = []
    for index, item in enumerate(config.questions, 1):
        question = item.model_dump() if hasattr(item, "model_dump") else {"question": item, "expected_points": []}
        question["id"] = question.get("id") or f"q{index}"
        questions.append(question)
    if len({q["id"] for q in questions}) != len(questions):
        raise ValueError("归档题目 ID 重复，无法建立可靠证据关联")
    return {"questions": questions, "plan_version": config.plan_version,
            "transcript": archive.read_transcript(), "resume": archive.read_text("resume.txt"),
            "job_description": archive.read_text("job_description.txt"),
            "progress": archive.read_json("progress.json", {}) or {}}


def _fingerprint(snapshot, stage):
    _, endpoint, model = coach_env() if stage == "coach" else openai_env()
    data = {"input": snapshot, "model": model, "endpoint": endpoint, "rules": RULE_VERSION}
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _record(archive, stage, fingerprint):
    """读取状态不触发模型；旧输入结果隐藏，中断任务标为不确定。"""
    record = archive.read_json(stage + ".json")
    if not record:
        return {"status": "not_generated", "revision": 0, "data": None, "error": ""}
    if record.get("input_fingerprint") != fingerprint:
        return {**record, "status": "stale", "data": None, "error": "输入或模型已变化，请重新生成"}
    with _RUNNING_LOCK:
        running = (archive.id, stage) in _RUNNING
    if record["status"] == "processing" and not running:
        record = {**record, "status": "failed", "data": None, "error": "上次生成中断，结果不确定；可主动重试，可能再次计费"}
        archive.write_json(stage + ".json", record)
    return record


def _states(archive, snapshot):
    review = _record(archive, "review", _fingerprint(snapshot, "review"))
    coach_input = {**snapshot, "review": review, "report": archive.read_json("report.json")}
    coach = _record(archive, "coach", _fingerprint(coach_input, "coach"))
    return review, coach, coach_input


def read_review(session_id):
    """报告和历史使用同一份当前有效的补充结果。"""
    archive = SessionArchive(session_id)
    with archive.exclusive():
        snapshot = _snapshot(archive)
        review, coach, _ = _states(archive, snapshot)
        # 未问状态展示采用 JEV 原始判断，生成缓存不因此重新调用模型。
        report = archive.read_json("report.json", {}) or {}
        if review.get("data"):
            for index, question in enumerate(review["data"]["questions"]):
                results = report.get("question_results", [])
                question["jev_status"] = results[index].get("status", "unknown") if index < len(results) else "unknown"
        return {"ok": True, "review": review, "coach": coach, "transcript": snapshot["transcript"]}


def write_review_summary(archive):
    """复盘更新只重建导出文件，不写入或重算 JEV 分数。"""
    config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig)
    report = archive.read_json("report.json", model_type=InterviewEvaluationReport)
    if config is None or report is None:
        return
    state = read_review(archive.id)
    text = render_interview_summary(metadata=archive.read_json("metadata.json", model_type=InterviewArchiveMetadata),
        config=config, job_description=archive.read_text("job_description.txt"), role_summary=archive.read_text("role_summary.txt"),
        transcript=[InterviewTranscriptEntry.model_validate(t) for t in state["transcript"]], report=report,
        review=state["review"], coach=state["coach"])
    archive.write_text("summary.md", text)


def generate_review(request, stage="review"):
    """任务锁跨模型调用，档案锁仅保护快照和落盘，历史与分数可继续读取。"""
    archive = SessionArchive(request.session_id)
    with _lock_for(archive.id + ":" + stage):
        with archive.exclusive():
            if archive.read_json("metadata.json", {}).get("status") not in {"completed", "failed"}:
                raise ValueError("面试尚未结束，不能生成复盘或点评")
            snapshot = _snapshot(archive)
            review, coach, coach_input = _states(archive, snapshot)
            current = review if stage == "review" else coach
            if request.retry_failed and request.expected_revision != current["revision"]:
                return read_review(archive.id)
            if current["status"] == "succeeded" or (current["status"] in {"failed", "partial"} and not request.retry_failed):
                return read_review(archive.id)
            if stage == "coach":
                if (review["status"] not in {"succeeded", "partial"} or not review.get("data") or
                    not any(q["answer_refs"] for q in review["data"]["questions"]) or not coach_input["report"]):
                    raise ValueError("请先生成包含有效候选人回答证据的复盘和 JEV 报告")
                snapshot = coach_input
            fingerprint = _fingerprint(snapshot, stage)
            record = {"status": "processing", "revision": current["revision"] + 1, "input_fingerprint": fingerprint,
                      "data": None, "error": "", "rejected_count": 0, "generated_at": None}
            with _RUNNING_LOCK:
                _RUNNING.add((archive.id, stage))
            archive.write_json(stage + ".json", record)
        try:
            if stage == "review" and not snapshot["transcript"]:
                result, rejected = validate_review({"questions": []}, snapshot)
            else:
                key, base_url, model = coach_env() if stage == "coach" else openai_env()
                client = LLMClient(model=model, api_key=key, base_url=base_url)
                agent = InterviewCoachAgent(client) if stage == "coach" else AnswerReviewAgent(client)
                output = agent.generate(snapshot)
                result, rejected = (validate_coach if stage == "coach" else validate_review)(output, snapshot)
            record.update(status="partial" if rejected else "succeeded", data=result, rejected_count=rejected,
                          error=f"已剔除或标记 {rejected} 项无效/缺失证据，可单独重试" if rejected else "", generated_at=now_iso())
        except Exception:
            record.update(status="failed", error="生成失败或结果不确定，已有分数和转写不受影响；请检查配置后主动重试，可能再次计费")
        finally:
            with archive.exclusive():
                latest = _snapshot(archive)
                if stage == "coach":
                    _, _, latest = _states(archive, latest)
                if _fingerprint(latest, stage) != fingerprint:
                    record.update(status="stale", data=None, error="生成期间输入已变化，请重新生成")
                archive.write_json(stage + ".json", record)
                with _RUNNING_LOCK:
                    _RUNNING.discard((archive.id, stage))
                write_review_summary(archive)
        return read_review(archive.id)
