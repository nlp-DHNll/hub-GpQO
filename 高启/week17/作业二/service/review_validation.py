"""在模型输出与可展示内容之间校验题目、角色及原文引用。"""
from models import AnswerReviewOutput, InterviewCoachOutput


def validated_refs(refs, transcript, role, allowed=None):
    """可选 allowed 限定本题回答片段；拒绝其它题的合法原文冒充覆盖。"""
    records = {row["id"]: row for row in transcript}
    valid, rejected = [], 0
    for ref in refs:
        item = ref.model_dump() if hasattr(ref, "model_dump") else ref
        row = records.get(item["transcript_id"])
        quote = item["quote"].strip()
        permitted = allowed is None or any(r["transcript_id"] == item["transcript_id"] and quote in r["quote"] for r in allowed)
        if not row or row["role"] != role or not quote or quote not in row["text"] or not permitted:
            rejected += 1
            continue
        value = {"transcript_id": row["id"], "quote": quote, "role": role, "ts": row.get("ts")}
        if value not in valid:
            valid.append(value)
    return valid, rejected


def validate_review(output, snapshot):
    """补齐所有原始题目；只有核验成功的候选人引用才能支撑覆盖判断。"""
    output = AnswerReviewOutput.model_validate(output)
    questions = {q["id"]: q for q in snapshot["questions"]}
    mapped, rejected = {}, 0
    for item in output.questions:
        if item.question_id not in questions or item.question_id in mapped:
            rejected += 1
            continue
        mapped[item.question_id] = item
    rows = []
    progress = {q["id"]: q["status"] for q in snapshot["progress"].get("questions", [])}
    for question in snapshot["questions"]:
        item = mapped.get(question["id"])
        if item is None and snapshot["transcript"]:
            rejected += 1
        asked, invalid = validated_refs(item.asked_refs if item else [], snapshot["transcript"], "assistant")
        rejected += invalid
        answers, invalid = validated_refs(item.answer_refs if item else [], snapshot["transcript"], "user")
        rejected += invalid
        covered, indices = [], set()
        points = question["expected_points"]
        for point in item.covered_points if item else []:
            refs, invalid = validated_refs(point.evidence, snapshot["transcript"], "user", answers)
            rejected += invalid
            if point.point_index >= len(points) or point.point_index in indices or not refs:
                rejected += 1
                continue
            indices.add(point.point_index)
            covered.append({"point": points[point.point_index], "evidence": refs})
        state = "available" if answers else "insufficient_evidence"
        if not snapshot["transcript"]:
            state = "no_transcript"
        elif progress.get(question["id"]) == "skipped":
            state = "skipped"
        rows.append({"question_id": question["id"], "question": question["question"], "evidence_state": state,
                     "asked_refs": asked, "answer_refs": answers, "covered_points": covered,
                     "missing_points": [p for i, p in enumerate(points) if i not in indices] if answers else []})
    return {"questions": rows}, rejected


def validate_coach(output, snapshot):
    """示例正文由已校验引用拼接，未通过的具体事实不会落入展示结果。"""
    output = InterviewCoachOutput.model_validate(output)
    review = {q["question_id"]: q for q in snapshot["review"]["data"]["questions"]}
    all_answers = [ref for q in review.values() for ref in q["answer_refs"]]
    rejected = 0

    def facts(values, allowed, allow_resume):
        nonlocal rejected
        valid = []
        for value in values:
            if value.source == "resume":
                if allow_resume and value.quote.strip() and value.quote in snapshot["resume"]:
                    valid.append({"source": "resume", "transcript_id": "", "quote": value.quote})
                else:
                    rejected += 1
            else:
                refs, invalid = validated_refs([value], snapshot["transcript"], "user", allowed)
                rejected += invalid
                valid.extend({"source": "transcript", **ref} for ref in refs)
        return valid

    strengths = []
    for strength in output.strengths:
        evidence = facts(strength.evidence, all_answers, False)
        if evidence:
            strengths.append({"text": strength.text, "evidence": evidence})
    answers, seen = [], set()
    for answer in output.answers:
        if answer.question_id not in review or answer.question_id in seen or not answer.parts:
            rejected += 1
            continue
        seen.add(answer.question_id)
        parts, lines = [], []
        for part in answer.parts:
            refs = facts(part.facts, review[answer.question_id]["answer_refs"], True)
            missing = [label.strip()[:200] for label in part.missing if label.strip()]
            if len(refs) != len(part.facts):
                missing.append("已剔除无效事实，请补充可核实信息")
            text = "；".join([ref["quote"] for ref in refs] + [f"[待补充：{label}]" for label in missing])
            parts.append({"section": part.section, "facts": refs, "missing": missing})
            lines.append(f"{part.section}：{text or '[待补充：相关事实]'}")
        answers.append({"question_id": answer.question_id, "parts": parts, "example": "\n".join(lines)})
    improvements = [s.strip()[:2000] for s in output.improvements if s.strip()]
    practice_focus = [s.strip()[:2000] for s in output.practice_focus if s.strip()]
    if not any((strengths, improvements, practice_focus, answers)):
        raise ValueError("点评没有可展示的有效内容")
    # 有回答证据却缺少示例时显式留空并允许重试，不把缺项缓存为完整成功。
    for question_id, question in review.items():
        if question["answer_refs"] and question_id not in seen:
            rejected += 1
            answers.append({"question_id": question_id, "parts": [], "example": "[待补充：本题回答组织示例未生成，可重试点评]"})
    return {"strengths": strengths, "improvements": improvements,
            "practice_focus": practice_focus, "answers": answers}, rejected
