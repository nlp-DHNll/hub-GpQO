"""面试结束后为候选人生成可执行改进建议的业务 agent。"""
from typing import Any

from agent.base.llm_client import LLMClient
from agent.post_interview_scoring import DIMENSION_LABELS
from config import openai_env
from models import AdviceReport


INSTRUCTIONS = (
    "你是一名面试辅导顾问。根据岗位、简历、面试对话和评分结果，为候选人写一份面试改进建议。\n"
    "要求：建议必须具体、可执行，紧扣本次面试中真实出现的回答内容，不写空话套话；"
    "只评价岗位相关的面试表现，不评价年龄、性别等个人属性；语气专业、友善、直接。\n"
    "输出结构：overall_comment 是两三句话的整体评价；strengths 是做得好的地方，3 条左右，"
    "每条都引用本次面试中的具体表现；improvements 是待改进的地方，3 条左右；"
    "per_question 挑最值得复盘的 3-5 道题逐题给建议，弱项题附上建议回答应覆盖的要点；"
    "next_steps 是接下来的准备计划，3 条左右。全部用中文。\n"
    "行文中不要出现英文单词、字段名或状态代码（如 job_match、partial），"
    "提到维度和状态时用中文说法（如“证据充分性偏弱”“只答了一部分”）；分数数字可以直接引用。"
)

STATUS_LABELS = {
    "answered": "已回答",
    "partial": "部分回答",
    "unanswered": "已提问未回答",
    "not_asked": "未提问",
    "insufficient_evidence": "证据不足",
}


def _report_lines(report: Any) -> list[str]:
    if report is None:
        return ["（暂无评分报告）"]
    if hasattr(report, "model_dump"):
        report = report.model_dump(mode="json", exclude_unset=True)
    lines = []
    if report.get("overall_score") is not None:
        lines.append(f"五维加权总分：{report['overall_score']} / 100")
    for item in report.get("dimension_scores") or []:
        key = str(item.get("dimension") or "")
        lines.append(f"维度「{DIMENSION_LABELS.get(key, key)}」：{item.get('score', '—')} 分")
    for index, item in enumerate(report.get("question_results") or [], 1):
        status = STATUS_LABELS.get(str(item.get("status") or ""), "状态待确认")
        lines.append(f"Q{index}（{status}，{item.get('score', '—')} 分）：{item.get('question', '')}")
    if not lines:
        lines.append("（评分报告不可用）")
    return lines


def _turn_score_lines(turn_scores: list[Any]) -> list[str]:
    lines = []
    for item in turn_scores or []:
        if hasattr(item, "model_dump"):
            item = item.model_dump(mode="json", exclude_unset=True)
        if item.get("status") == "scored" and item.get("score") is not None:
            lines.append(f"第 {item.get('turn_index', '?')} 轮 {item.get('score')} 分：{item.get('comment', '')}")
    return lines


def _transcript_lines(transcript: list[Any]) -> list[str]:
    lines = []
    for item in transcript or []:
        if hasattr(item, "model_dump"):
            item = item.model_dump(mode="python")
        role = "面试官" if item.get("role") == "assistant" else "候选人"
        lines.append(f"[{role}] {item.get('text', '')}")
    return lines


class PostInterviewAdvisor:
    """结合终评报告与逐轮打分，产出面向候选人的结构化建议。"""

    def __init__(self, *, client: LLMClient):
        self._client = client

    def advise(self, *, job_description: str, resume: str, transcript: list[Any], report: Any, turn_scores: list[Any]) -> AdviceReport:
        parts = ["【岗位】", job_description or "（未提供）", "", "【简历】", resume or "（未提供）", ""]
        parts += ["【评分报告】"] + _report_lines(report) + [""]
        turn_lines = _turn_score_lines(turn_scores)
        if turn_lines:
            parts += ["【面试中逐轮得分】"] + turn_lines + [""]
        parts += ["【完整面试对话】"] + _transcript_lines(transcript)
        return self._client.run_structured(
            name="post-interview-advisor",
            instructions=INSTRUCTIONS,
            output_type=AdviceReport,
            prompt="\n".join(parts),
        )


def build_post_interview_advisor():
    """按环境配置构建建议 agent；未配置文本模型时返回 None，建议按“暂不可用”展示。"""
    api_key, base_url, model = openai_env()
    if not api_key:
        return None
    return PostInterviewAdvisor(client=LLMClient(model=model, api_key=api_key, base_url=base_url))


__all__ = ["PostInterviewAdvisor", "build_post_interview_advisor"]
