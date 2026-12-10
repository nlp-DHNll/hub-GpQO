"""记录显式流程操作，与回答质量和 JEV 判断分开。"""
import copy

from models import ArchivedSessionConfig
from storage.archive import SessionArchive
from utils.time import now_iso
from .session import STATE

NOTICE = "仅记录显式操作，不自动识别模型换题；追问上限约束操作记录和提示词，不能保证阻止模型自主追问。"


def read_progress(session_id):
    """旧档案可按原题顺序建立稳定流程 ID，不推测已问/已答状态。"""
    archive = SessionArchive(session_id)
    with archive.exclusive():
        progress = archive.read_json("progress.json")
        if progress:
            return progress
        config = archive.read_json("session_config.json", model_type=ArchivedSessionConfig)
        if config is None:
            raise ValueError("未找到已开始的面试配置")
        progress = {"revision": 0, "phase": "introduction", "current_question_id": "", "events": [],
                    "notice": NOTICE, "error": "", "max_followups": config.max_followups,
                    "questions": [{"id": getattr(q, "id", "") or f"q{i}", "status": "pending", "followups": 0}
                                  for i, q in enumerate(config.questions, 1)]}
        if config.assessment_scope == "single_question" and progress["questions"]:
            progress["assessment_scope"] = "single_question"
            progress["phase"] = "questions"
            progress["current_question_id"] = progress["questions"][0]["id"]
            progress["questions"][0]["status"] = "current"
        archive.write_json("progress.json", progress)
        return progress


def control_progress(request):
    """一次显式操作一个修订号；上游发送不持归档锁，允许接收线程落盘转写。"""
    session = STATE.get(request.session_id)
    if not session or session.closed.is_set():
        raise ValueError("会话已结束或不存在")
    archive = SessionArchive(request.session_id)
    with session.control_lock:
        progress = read_progress(request.session_id)
        if request.expected_revision != progress["revision"]:
            return {"ok": not bool(progress["error"]), "progress": progress, "error": progress["error"]}
        current = next((q for q in progress["questions"] if q["id"] == progress["current_question_id"]), None)
        if request.action in {"skip", "followup"} and (not current or request.question_id != current["id"]):
            raise ValueError("当前题已变化，请刷新流程记录")
        candidate = copy.deepcopy(progress)
        rows = candidate["questions"]
        index = next((i for i, q in enumerate(rows) if q["id"] == candidate["current_question_id"]), -1)
        target = None
        if request.action == "followup":
            if rows[index]["followups"] >= progress["max_followups"]:
                raise ValueError("该题已达到追问记录上限；模型自主追问尚无法硬性限制")
            rows[index]["followups"] += 1
        else:
            if request.action == "select":
                next_index = next((i for i, q in enumerate(rows) if q["id"] == request.question_id), -1)
                if next_index < 0:
                    raise ValueError("题目 ID 不属于当前面试")
            else:
                if candidate["phase"] in {"candidate_questions", "finished"}:
                    raise ValueError("预设题目已结束")
                next_index = index + 1
            if index >= 0:
                rows[index]["status"] = "skipped" if request.action == "skip" else "asked"
            if next_index < len(rows):
                rows[next_index]["status"] = "current"
                candidate["current_question_id"] = rows[next_index]["id"]
                candidate["phase"] = "questions"
                target = session.config.questions[next_index]
                if isinstance(target, str):
                    from models import InterviewQuestion
                    target = InterviewQuestion(question=target, category="technical", focus="", expected_points=[])
            else:
                candidate["current_question_id"], candidate["phase"] = "", "candidate_questions"
                if session.config.assessment_scope == "single_question":
                    candidate["phase"] = "finished"
        progress["revision"] += 1
        candidate["revision"] = progress["revision"]
        event = {"action": request.action, "question_id": request.question_id or progress["current_question_id"],
                 "target_id": candidate["current_question_id"], "revision": progress["revision"], "ts": now_iso(), "status": "processing"}
        progress["events"].append(event)
        progress["error"] = "控制请求正在处理，结果尚未确认"
        archive.write_json("progress.json", progress)
        try:
            if request.action != "followup":
                session.guide_question(target, [q["id"] for q in rows if q["status"] == "skipped"])
            event["status"] = "recorded" if request.action == "followup" else "sent"
            candidate["events"], candidate["error"] = progress["events"], ""
            progress = candidate
        except Exception:
            event["status"] = "uncertain"
            progress["error"] = "控制未完成或结果不确定，进度未推进。请确认语音状态；更新超时后需要结束并重连。"
        archive.write_json("progress.json", progress)
        session.emit("local.progress", {"progress": progress})
        return {"ok": not bool(progress["error"]), "progress": progress, "error": progress["error"]}
