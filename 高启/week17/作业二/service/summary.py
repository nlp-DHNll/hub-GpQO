"""Render a readable Markdown recap from one archived interview."""
from typing import Any

from models import (
    ArchivedSessionConfig,
    InterviewArchiveMetadata,
    InterviewEvaluationReport,
    InterviewTranscriptEntry,
)


STATUS_LABELS = {
    "answered": "已回答",
    "partial": "部分回答",
    "unanswered": "已提问未回答",
    "not_asked": "未提问",
    "insufficient_evidence": "证据不足",
    "unknown": "待确认",
}
CATEGORY_LABELS = {"technical": "技术题", "non_technical": "非技术题"}


def _score(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):g}"
    except (TypeError, ValueError):
        return str(value)


def _table_cell(value: Any) -> str:
    return str(value if value is not None else "—").replace("|", "\\|").replace("\r", "").replace("\n", "<br>")


def _quote(value: str) -> str:
    lines = str(value or "").strip().splitlines()
    if not lines:
        return "> （无内容）"
    return "\n".join("> " + line if line else ">" for line in lines)


def _question_values(item: Any):
    if hasattr(item, "model_dump"):
        item = item.model_dump(mode="python")
    if isinstance(item, dict):
        return (
            str(item.get("question") or "").strip(),
            str(item.get("category") or ""),
            str(item.get("focus") or "").strip(),
            [str(point).strip() for point in item.get("expected_points", []) if str(point).strip()],
        )
    return str(item or "").strip(), "", "", []


def _duration(seconds: Any) -> str:
    if seconds is None:
        return "—"
    try:
        seconds = max(0, int(float(seconds)))
    except (TypeError, ValueError):
        return str(seconds)
    minutes, remainder = divmod(seconds, 60)
    return f"{minutes} 分 {remainder} 秒" if minutes else f"{remainder} 秒"


def _timestamp(value: Any) -> str:
    return str(value or "时间未知").replace("T", " ").replace("Z", " UTC")


def render_interview_summary(
    *,
    metadata: InterviewArchiveMetadata,
    config: ArchivedSessionConfig,
    job_description: str,
    role_summary: str,
    transcript: list[InterviewTranscriptEntry],
    report: InterviewEvaluationReport,
    review=None,
    coach=None,
) -> str:
    """Build the downloadable per-session Markdown summary."""
    jev = report.jev
    single = report.assessment_scope == "single_question"
    main_score = report.question_results[0].score if single and report.question_results else report.overall_score
    if jev is None:
        jev_status = "未返回 JEV 结果"
    elif not jev.available:
        jev_status = "不可用"
    elif jev.partial:
        jev_status = "部分结果"
    else:
        jev_status = "完整结果"

    lines = [
        f"# {metadata.title or config.title or '模拟面试'} · 面试总结",
        "",
        f"> 面试时间：{_timestamp(metadata.started_at or metadata.created_at)}  ",
        f"> 面试时长：{_duration(metadata.duration_seconds)}  ",
        f"> 面试模式：{'练习' if config.mode == 'practice' else '模拟'} · 题目方案版本：{config.plan_version or '旧档案未记录'}  ",
        f"> 评价状态：{jev_status}" + (f" · JEV 模型：{jev.model}" if jev and jev.model else ""),
        "",
        "---",
        "",
        "## 评价摘要",
        "",
        f"**本题得分：{_score(main_score)} / 100**（单题专项练习，不计算整场总分）" if single else
        f"**五维加权分：{_score(report.overall_score)} / 100**（五个能力维度等权；缺少维度时按可用维度重归一）",
        "",
    ]
    model_overall_score = report.model_overall_score
    if model_overall_score is None and jev and jev.scores.get("overall"):
        model_overall_score = jev.scores["overall"].score
    if model_overall_score is not None:
        difference = (
            f"；与五维加权分相差 {abs(float(report.overall_score) - float(model_overall_score)):.1f} 分"
            if report.overall_score is not None else ""
        )
        lines.extend([f"JEV 独立综合评分：{_score(model_overall_score)} / 100（交叉验证{difference}）。", ""])
    if jev and jev.error:
        lines.extend([f"> JEV 提示：{jev.error}", ""])

    lines.extend(["## 岗位说明", ""])
    if role_summary.strip():
        lines.extend(["**岗位摘要**", "", _quote(role_summary), ""])
    lines.extend(["**原始岗位信息**", "", _quote(job_description), ""])

    lines.extend(["## 面试问题与回答要点", ""])
    if not config.questions:
        lines.extend(["未找到归档的面试问题。", ""])
    else:
        results = report.question_results
        for index, item in enumerate(config.questions, 1):
            question, category, focus, expected_points = _question_values(item)
            result = results[index - 1] if index <= len(results) else None
            category_label = CATEGORY_LABELS.get(category, "面试题")
            lines.extend([f"### Q{index} · {category_label}", "", _quote(question), ""])
            if focus:
                lines.extend([f"**考察重点：** {focus}", ""])
            if expected_points:
                lines.extend(["**回答参考要点：**", ""])
                lines.extend(f"- {point}" for point in expected_points)
                lines.append("")
            if result:
                status = STATUS_LABELS.get(result.status, STATUS_LABELS["unknown"])
                lines.append(f"**JEV 判断：** {status}　**得分：** {_score(result.score)} / 100")
                lines.append("")

    lines.extend(["## JEV 评分明细", ""])
    lines.extend([
        "| 评分项 | 得分 | 评价 |",
        "| --- | ---: | --- |",
        f"| 本题得分 | {_score(main_score)} / 100 | 单题专项练习，不计算整场五维分 |" if single else
        f"| 五维加权分 | {_score(report.overall_score)} / 100 | 各能力维度等权，JEV 独立综合分仅作交叉验证 |",
    ])
    for dimension in report.dimension_scores:
        lines.append(
            f"| {_table_cell(dimension.dimension)} | {_score(dimension.score)} / 100 | {_table_cell(dimension.comment or '—')} |"
        )
    if jev:
        for index, result in enumerate(report.question_results, 1):
            score = jev.scores.get(f"q{index}")
            confidence = f"置信度 {_score(score.confidence * 100)}%" if score and score.confidence else "—"
            status = STATUS_LABELS.get(result.status, STATUS_LABELS["unknown"])
            lines.append(
                f"| Q{index} · {_table_cell(result.question)} | {_score(result.score)} / 100 | {status}；{confidence} |"
            )
    lines.append("")
    if jev and jev.latency_ms is not None:
        lines.extend([f"JEV 累计响应时间：{_score(jev.latency_ms)} ms。", ""])

    lines.extend(render_review_summary(review, coach))
    lines.extend([f"## 面试对话记忆（完整转写，共 {len(transcript)} 条）", ""])
    if not transcript:
        lines.extend(["没有可用的语音转写记录。", ""])
    else:
        for entry in transcript:
            speaker = "候选人" if entry.role == "user" else "面试官"
            lines.extend([f"### {entry.id or '旧记录'} · {speaker} · {_timestamp(entry.ts)}", "", _quote(entry.text), ""])

    lines.extend(["---", "", "*本总结由本场面试归档、语音转写与 JEV 评价结果生成。*", ""])
    return "\n".join(lines)


def render_review_summary(review, coach):
    """导出独立生成结果；过期/失败结果只显示状态，不输出陈旧内容。"""
    lines = ["## 逐题证据复盘", ""]
    for title, stage in [("证据复盘", review), ("可选教练点评", coach)]:
        lines.extend([f"### {title}", "", f"状态：{(stage or {}).get('status', 'not_generated')}", ""])
        if not stage or not stage.get("data") or stage["status"] not in {"succeeded", "partial"}:
            lines.extend([str((stage or {}).get("error") or "尚未生成"), ""])
            continue
        data = stage["data"]
        if title == "证据复盘":
            for question in data["questions"]:
                lines.extend([f"#### {question['question_id']} · {question['question']}", "",
                              f"证据状态：{question['evidence_state']}（独立于 JEV 判断）", ""])
                for label, refs in [("实际提问", question["asked_refs"]), ("候选人回答", question["answer_refs"])]:
                    for ref in refs:
                        lines.extend([f"{label} · {ref['transcript_id']} · {_timestamp(ref.get('ts'))}", "", _quote(ref["quote"]), ""])
                lines.extend(["覆盖要点：" + "、".join(p["point"] for p in question["covered_points"]), "",
                              "未找到覆盖证据的参考要点：" + "、".join(question["missing_points"]), ""])
        else:
            for strength in data["strengths"]:
                lines.extend(["亮点：" + strength["text"], ""])
                for ref in strength["evidence"]:
                    lines.extend([f"出处：{ref.get('transcript_id') or '简历'}", _quote(ref["quote"]), ""])
            for label, items in [("改进建议", data["improvements"]), ("下次练习重点", data["practice_focus"])]:
                lines.extend([label, "", *[f"- {item}" for item in items], ""])
            for answer in data["answers"]:
                lines.extend([f"回答组织示例 · {answer['question_id']}（原文事实与待补充项）", "", _quote(answer["example"]), ""])
                for part in answer["parts"]:
                    for fact in part["facts"]:
                        lines.extend([f"出处：{fact.get('transcript_id') or '简历'}", _quote(fact["quote"]), ""])
    lines.extend(["引用校验仅核对原文及角色；关联、覆盖与建议仍可能有误。用于练习，不替代 JEV，也不代表招聘结论。", ""])
    return lines
