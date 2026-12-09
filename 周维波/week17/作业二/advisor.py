"""面试结束后的建议 Agent。

和打分器分工明确：打分器在过程中每 60 秒产出结构分（Jev），
建议 Agent 在结束时只做一次深度整合（Qwen）——把时间线、原始对话、
风险标签合成一份可执行的复盘报告。数字由代码算好再喂进去，不让模型自己编。
"""

from __future__ import annotations

from typing import Any

from common.qwen import QwenClient

ADVISOR_SYSTEM = """你是一位带过 50+ 人的技术面试官，现在给刚结束面试的候选人做复盘。

写作要求：
1. 直接、具体、不客套。不要说“感谢您的时间”这类话。
2. 每条判断都要落到证据：引用候选人原话的短句（用引号），或指出问题出现在第几分钟。
3. 反馈必须可执行：给的是“下次把这条经历改成什么结构”，不是“要更自信”。
4. 不要重复给分，分数和曲线由系统已经算好，你只解释分数的含义。
5. 全文控制在 900 字以内，用 markdown，层级不超过三级。

输出结构（严格按此顺序，标题照抄）：
## 结论
一句话判断（推荐 / 待定 / 不推荐）+ 核心理由。
## 你的回答在说什么
用 3 句话概括候选人的表达风格与知识结构（例如“例子都是团队成果，看不到个人判断”）。
## 亮点
3 条，每条格式：`- 亮点：<事实>；证据：“<原话>”；可复用：<下次怎么继续用>`
## 关键短板
3 条，按严重程度排序，每条格式：`- 短板：<问题>；出现位置：<第 N 分钟 / 哪道题>；影响：<面试官会怎么想>`
## 两题改写示范
挑表现最差的两道题。每题给：原回答的问题（1 句）→ 改写后的回答（150 字内，第一人称，要有具体做法和数字）。
## 7 天改进计划
按天给，每天一个 30~60 分钟能做完的动作，要具体到材料或练习方式。
## 下次面试前必须准备的三件事
3 条，每条一句话。"""


class InterviewAdvisor:
    def __init__(self, qwen: QwenClient | None = None, job: str = "Python 后端开发工程师") -> None:
        self.qwen = qwen or QwenClient()
        self.job = job

    def build_report(
        self,
        summary: dict[str, Any],
        timeline: str,
        transcript: list[dict[str, str]],
        candidate: str = "候选人",
    ) -> str:
        stats = self._stats_block(summary)
        dialogue = "\n".join(
            f"Q{i + 1}: {t['question']}\nA{i + 1}: {t['answer']}" for i, t in enumerate(transcript)
        )

        user_prompt = f"""岗位：{self.job}
候选人：{candidate}

【系统算好的分数，直接引用，不要改动数字】
{stats}

【每分钟打分时间线】
{timeline}

【完整对话】
{dialogue}

请按系统提示里的结构输出复盘报告。"""

        try:
            return self.qwen.chat(
                [
                    {"role": "system", "content": ADVISOR_SYSTEM},
                    {"role": "user", "content": user_prompt},
                ],
                temperature=0.6,
                max_tokens=2200,
            )
        except Exception as exc:
            return self._fallback(summary, timeline, exc)

    @staticmethod
    def _stats_block(summary: dict[str, Any]) -> str:
        if not summary.get("count"):
            return "（本次面试没有产生有效打分）"
        avg = summary["avg"]
        worst = summary["worst"]
        return (
            f"- 打分次数：{summary['count']} 次（每 1 分钟一次）\n"
            f"- 综合分：{summary['overall']:.0f}/100\n"
            f"- 维度均分（1~5）：清晰 {avg['clarity']:.1f}｜切题 {avg['relevance']:.1f}｜"
            f"深度 {avg['depth']:.1f}｜结构 {avg['structure']:.1f}\n"
            f"- 达标概率均值：{summary['fit_avg']:.2f}\n"
            f"- 趋势：{summary['trend']:+.0f} 分（正数代表越聊越好）\n"
            f"- 最差窗口：第 {worst.round_no} 次打分（第 {worst.minute:.0f} 分钟），"
            f"综合 {worst.overall:.0f} 分，风险标签 {worst.risk}\n"
            f"- 风险标签分布：{summary['risk_counter']}"
        )

    @staticmethod
    def _fallback(summary: dict[str, Any], timeline: str, exc: Exception) -> str:
        return (
            "## 结论\n生成建议失败，以下是原始数据，可据此人工复盘。\n\n"
            f"错误信息：`{exc}`\n\n## 打分时间线\n```\n{timeline}\n```\n\n"
            f"## 汇总\n```\n{summary}\n```"
        )


def save_report(report: str, path: str) -> str:
    with open(path, "w", encoding="utf-8") as f:
        f.write(report)
    return path