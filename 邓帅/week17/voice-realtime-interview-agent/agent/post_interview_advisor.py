"""Business agent that turns one finished interview into coaching advice for the candidate."""
from models import InterviewAdvice, InterviewEvaluationReport, InterviewTranscriptEntry

from .base.llm_client import LLMClient

STATUS_LABELS = {
    "answered": "已回答",
    "partial": "部分回答",
    "unanswered": "已提问未回答",
    "not_asked": "未提问",
    "insufficient_evidence": "证据不足",
    "unknown": "状态待确认",
}
CATEGORY_LABELS = {"technical": "技术题", "non_technical": "非技术题"}

INSTRUCTIONS = """你是资深面试教练。模拟面试已经结束，请基于岗位资料、面试题目、JEV 评分结果和完整对话转写，为候选人写一份具体、可执行的复盘建议。
要求：
- 只依据转写中候选人真实说过的内容；不得编造、推测或替候选人补写经历；引用的证据必须来自转写原话。
- JEV 的状态与分数是参考输入：建议应与之大致一致，优先帮助得分低、证据不足或未回答的题目。
- 建议要具体到“怎么说得更好”，例如应补充哪些要点、如何量化结果、如何说明技术取舍；不要写空泛的鼓励。
- 只评价岗位相关的表现，不推断或评价年龄、性别、民族、婚育、健康等敏感个人属性；不做录用决定。
- 语气专业、友善、直接；全程使用中文。"""


def _question_values(item):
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


def _format_question_line(index, question, result) -> str:
    text, category, focus, expected_points = _question_values(question)
    status = STATUS_LABELS.get(result.status if result else "", STATUS_LABELS["unknown"])
    score = f"{result.score:g}" if result and result.score is not None else "—"
    parts = [f"Q{index} · {CATEGORY_LABELS.get(category, '面试题')} · 状态：{status} · 得分：{score}/100", f"题目：{text}"]
    if focus:
        parts.append(f"考察点：{focus}")
    if expected_points:
        parts.append("参考要点：" + "、".join(expected_points))
    return "\n".join(parts)


def build_advice_prompt(*, job_description, resume, questions, report: InterviewEvaluationReport, transcript) -> str:
    """把岗位、简历、题目与 JEV 结果、维度分和转写拼成建议 agent 的输入。"""
    sections = ["【岗位信息】", job_description.strip() or "（未提供）", "", "【候选人简历】", resume.strip() or "（未提供）", ""]
    sections.append("【面试题目与 JEV 评估】")
    results = list(report.question_results or [])
    for index, question in enumerate(questions or [], 1):
        sections.append(_format_question_line(index, question, results[index - 1] if index <= len(results) else None))
        sections.append("")
    overall = f"{report.overall_score:g}" if report.overall_score is not None else "—"
    model_overall = f"{report.model_overall_score:g}" if report.model_overall_score is not None else "—"
    dimensions = "；".join(f"{item.dimension}：{item.score:g}" if item.score is not None else f"{item.dimension}：—" for item in report.dimension_scores)
    sections.append(f"【能力维度得分】\n五维加权分：{overall}/100；JEV 独立综合分：{model_overall}/100\n{dimensions or '（无维度分）'}")
    sections.append("")
    sections.append("【完整对话转写】")
    for entry in transcript or []:
        if not isinstance(entry, InterviewTranscriptEntry):
            entry = InterviewTranscriptEntry.model_validate(entry)
        speaker = "候选人" if entry.role == "user" else "面试官"
        sections.append(f"{speaker}：{entry.text}")
    return "\n".join(sections)


class PostInterviewAdvisor:
    """Generate structured, evidence-based coaching advice for one archived interview."""

    def __init__(self, *, llm_client: LLMClient):
        self._llm_client = llm_client

    @property
    def model_name(self) -> str:
        return self._llm_client.model

    def advise(self, *, job_description, resume, questions, report, transcript) -> InterviewAdvice:
        prompt = build_advice_prompt(
            job_description=job_description,
            resume=resume,
            questions=questions,
            report=report,
            transcript=transcript,
        )
        advice = self._llm_client.run_structured(
            name="Post Interview Advisor",
            instructions=INSTRUCTIONS,
            output_type=InterviewAdvice,
            prompt=prompt,
        )
        if not isinstance(advice, InterviewAdvice):
            advice = InterviewAdvice.model_validate(advice)
        return advice


__all__ = ["INSTRUCTIONS", "PostInterviewAdvisor", "build_advice_prompt"]
