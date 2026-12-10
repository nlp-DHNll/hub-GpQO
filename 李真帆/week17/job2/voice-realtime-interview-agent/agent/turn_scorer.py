"""面试进行中对每轮用户回答做一次即时打分的业务 agent。"""
from typing import Any

from agent.base.llm_client import LLMClient
from config import openai_env
from models import TurnScoreResult


INSTRUCTIONS = (
    "你是一名面试回答评分助手。根据给定的岗位、简历、面试题清单和当前对话上下文，"
    "对候选人刚刚说的一句话（语音转写）做一次快速评分。\n"
    "先判断这句话是否在回答某道面试题：寒暄、对面试官的提问、确认语（如“好的”“听不清”）、"
    "与面试无关的题外话，一律 scoreable=false、score 留空。\n"
    "若在回答问题，先判断它对应题目清单中的哪一道（question_index 从 1 开始），"
    "追问或续答归到最初那道题；确实无法对应任何题目时 scoreable=false。\n"
    "计分时只看这句话本身展示出的内容，按 0-100 打分：\n"
    "0-19 偏题或关键事实错误；20-39 泛泛而谈、没有触及考察重点；40-59 覆盖部分要点但过程、理由或结果不完整；"
    "60-79 基本正确具体、覆盖多数要点；80-100 准确完整、有具体实现或取舍论证。\n"
    "不猜测没说出口的内容，不因表达流畅就给高分。comment 用一句简短的中文口语点评，"
    "直接指出回答好在哪里或缺了什么，不超过 40 字。"
)


def _question_lines(questions: list[Any]) -> list[str]:
    lines = []
    for index, source in enumerate(questions or [], 1):
        if hasattr(source, "model_dump"):
            source = source.model_dump(mode="python")
        if isinstance(source, dict):
            question = str(source.get("question") or "").strip()
            focus = str(source.get("focus") or "").strip()
            points = [str(point) for point in source.get("expected_points", []) if point]
        else:
            question, focus, points = str(source).strip(), "", []
        if not question:
            continue
        detail = f"{index}. {question}"
        if focus:
            detail += f"（考察：{focus}）"
        if points:
            detail += f"（要点：{'、'.join(points)}）"
        lines.append(detail)
    return lines


def _transcript_lines(transcript: list[Any], limit: int = 8) -> list[str]:
    lines = []
    for item in (transcript or [])[-limit:]:
        if hasattr(item, "model_dump"):
            item = item.model_dump(mode="python")
        role = "面试官" if item.get("role") == "assistant" else "候选人"
        lines.append(f"[{role}] {item.get('text', '')}")
    return lines


class TurnScorerAgent:
    """单轮回答打分：一次结构化调用完成题目匹配、打分和一句点评。"""

    def __init__(self, *, client: LLMClient):
        self._client = client

    def score(self, *, job_description: str, resume: str, questions: list[Any], transcript: list[Any], answer: str) -> TurnScoreResult:
        parts = ["【岗位】", job_description or "（未提供）", "", "【简历】", resume or "（未提供）", ""]
        question_lines = _question_lines(questions)
        parts += ["【面试题清单】"] + (question_lines or ["（无）"]) + [""]
        parts += ["【最近对话】"] + _transcript_lines(transcript) + [""]
        parts += ["【候选人刚刚说的话】", answer]
        return self._client.run_structured(
            name="turn-scorer",
            instructions=INSTRUCTIONS,
            output_type=TurnScoreResult,
            prompt="\n".join(parts),
        )


def build_turn_scorer():
    """按环境配置构建打分 agent；未配置文本模型时返回 None，逐轮按“暂不可用”记录。"""
    api_key, base_url, model = openai_env()
    if not api_key:
        return None
    return TurnScorerAgent(client=LLMClient(model=model, api_key=api_key, base_url=base_url))


__all__ = ["TurnScorerAgent", "build_turn_scorer"]
