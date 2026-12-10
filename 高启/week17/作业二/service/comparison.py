"""按已保存的评分条件比较；缺失信息只并列展示，不推断进步。"""
import hashlib
import json
from contextlib import ExitStack

from agent.post_interview_scoring import DIMENSION_LABELS
from config import JEV_MODEL, JEV_URL
from storage.archive import SessionArchive, _lock_for


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def question_rows(config):
    """旧题按顺序兼容；指纹不依赖跨场随机 ID，包含评分参考标准。"""
    rows = []
    for index, value in enumerate(config.get("questions", []), 1):
        row = dict(value) if isinstance(value, dict) else {"question": value, "category": "", "focus": "", "expected_points": []}
        row["id"] = row.get("id") or f"q{index}"
        rows.append(row)
    return rows


def question_key(question):
    return digest({key: question.get(key) for key in ("question", "category", "focus", "expected_points")})


def comparison_context(archive):
    """在评分时保存条件和输入摘要；旧报告不会被回填为已知条件。"""
    config = archive.read_json("session_config.json", {})
    settings = archive.read_json("plan_settings.json", {})
    transcript = [{key: row.get(key) for key in ("role", "text", "ts")} for row in archive.read_transcript()]
    return {"job": digest(archive.read_text("job_description.txt")) if archive.read_text("job_description.txt").strip() else None,
        "resume": digest(archive.read_text("resume.txt")), "mode": config.get("mode"),
        "scope": config.get("assessment_scope", "full"), "difficulty": settings.get("difficulty"),
        "questions": sorted(question_key(q) for q in question_rows(config)),
        "criteria": digest(config.get("evaluation_criteria", "")), "model": JEV_MODEL,
        "provider": digest(JEV_URL), "input": digest({"config": config, "transcript": transcript})}


def _record(archive):
    from .review import read_review
    metadata = archive.read_json("metadata.json", {})
    if not archive.exists() or metadata.get("status") not in {"completed", "failed"}:
        raise ValueError("请选择两场已结束的面试")
    config = archive.read_json("session_config.json", {})
    if not config:
        raise ValueError("档案没有最终题目，无法比较")
    review = read_review(archive.id)["review"]
    return {"session_id": archive.id, "title": metadata.get("title") or "模拟面试", "created_at": metadata.get("created_at"),
        "report": archive.read_json("report.json", {}) or {}, "context": comparison_context(archive),
        "questions": question_rows(config), "review": review.get("data") or {}, "scope": config.get("assessment_scope", "full")}


def compare_archives(left_id, right_id):
    """非阻塞读取两份一致快照，避免与根→子重连锁互相等待。"""
    if left_id == right_id:
        raise ValueError("请选择不同的两场记录")
    archives = {sid: SessionArchive(sid) for sid in (left_id, right_id)}
    with ExitStack() as stack:
        for sid in sorted(archives):
            lock = _lock_for(sid)
            if not lock.acquire(blocking=False):
                raise ValueError("档案正在处理，请稍后重新比较")
            stack.callback(lock.release)
        left, right = [_record(archives[sid]) for sid in (left_id, right_id)]
    reasons = []
    labels = {"job": "岗位正文", "resume": "简历版本", "mode": "面试模式", "scope": "整场/单题类型",
              "difficulty": "难度", "questions": "题目集合与参考标准", "criteria": "评分要求", "model": "评分模型", "provider": "评分服务"}
    for item in (left, right):
        saved = item["report"].get("comparison_context")
        if not saved:
            reasons.append("旧报告缺少评分时的比较条件")
        elif saved != item["context"]:
            reasons.append("档案输入或评分配置已变化，报告条件已过期")
    for key, label in labels.items():
        a, b = left["context"].get(key), right["context"].get(key)
        if a is None or b is None or a in ("", []) or b in ("", []):
            reasons.append(label + "未记录")
        elif a != b:
            reasons.append(label + "不同")
    a, b = (item["report"].get("scoring_version") for item in (left, right))
    if not a or not b or a != b:
        reasons.append("评分规则版本缺失或不同")
    comparable = not reasons
    dimensions = []
    for label in DIMENSION_LABELS.values():
        values = [next((q.get("score") for q in item["report"].get("dimension_scores", []) if q["dimension"] == label), None)
                  for item in (left, right)]
        dimensions.append({"dimension": label, "left": values[0], "right": values[1],
                           "delta": round(values[1] - values[0], 1) if comparable and None not in values else None})
    questions, repeated = [], []
    for question in left["questions"]:
        matches = [q for q in right["questions"] if question_key(q) == question_key(question)]
        if len(matches) != 1:
            continue
        details = []
        for item, q in zip((left, right), (question, matches[0])):
            index = item["questions"].index(q)
            results = item["report"].get("question_results", [])
            score = next((r for r in results if r.get("question_id") == q["id"]), results[index] if index < len(results) else {})
            evidence = next((r for r in item["review"].get("questions", []) if r["question_id"] == q["id"]), {})
            details.append({"question_id": q["id"], "score": score.get("score"), "status": score.get("status", "unknown"),
                            "answer_refs": evidence.get("answer_refs", []), "covered_points": evidence.get("covered_points", []),
                            "missing_points": evidence.get("missing_points", [])})
        questions.append({"question": question["question"], "left": details[0], "right": details[1]})
        if all(d["answer_refs"] for d in details):
            points = [p for p in details[0]["missing_points"] if p in details[1]["missing_points"]]
            if points:
                repeated.append({"question": question["question"], "points": points})
    overall = [item["report"].get("overall_score") for item in (left, right)]
    complete = all(row["left"] is not None and row["right"] is not None for row in dimensions)
    return {"ok": True, "left": left, "right": right, "comparable": comparable, "reasons": list(dict.fromkeys(reasons)),
        "dimensions": dimensions, "questions": questions, "repeated_missing": repeated,
        "overall_delta": round(overall[1] - overall[0], 1) if comparable and complete and None not in overall else None,
        "notice": "差值为右侧减左侧，仅供练习参考，不自动判断能力进步。缺失值不是零分；重复缺项仅来自两次有效复盘的同题参考点交集。"}
