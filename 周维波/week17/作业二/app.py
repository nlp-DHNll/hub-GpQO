"""实时面试机器人（改进版）。

相对基础版的三处改动：
1. 面试进行中每 60 秒调用一次 Jev 打分，形成"分数时间线"，而不是结束后一次性评。
2. 打分结果回灌给面试官：某个维度分低时，下一题自动切成追问，而不是按剧本念下一题。
3. 面试结束后新增建议 Agent，输出可执行的复盘报告（改写示范 + 7 天计划）。

用法：
    python -m interview.app                      # 真实模式（需 DASHSCOPE_API_KEY）
    python -m interview.app --mock               # 离线演示，2 秒一个打分窗口
    python -m interview.app --interval 30 --job "Java 后端工程师"
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import datetime
from pathlib import Path

from common.qwen import QwenClient
from interview.advisor import InterviewAdvisor, save_report
from interview.scorer import IntervalScorer, MockScorer, RoundScore

INTERVIEWER_SYSTEM = """你是{job}岗位的面试官，级别要求{level}。你在做 25 分钟的技术面。

规则：
1. 一次只问一个问题，不超过 60 字，不要一次抛三个问题。
2. 根据上一轮回答决定：答得具体就换维度深入；答得空泛就针对同一件事追问细节（数字、你具体做了什么、怎么验证的）。
3. 如果系统给出的"实时评分"里 depth 或 relevance 低于 3 分，这一轮必须追问，不许换题。
4. 不要点评、不要安慰、不要解释你在考察什么，只输出问题本身。
5. 避免连续两轮问同一个技术点。"""

MOCK_QUESTIONS = [
    "先介绍一下你最近一个项目里你个人负责的部分。",
    "这个接口的 QPS 大概多少？瓶颈出现在哪里？",
    "你刚说的缓存方案，缓存击穿是怎么处理的？",
    "如果让你重新设计，你会改哪一处？",
    "团队里如果有人的方案和你冲突，你怎么处理？",
    "最后，你有什么想问我的？",
]

MOCK_ANSWERS = [
    "我负责订单服务的重构，把原来的单体拆成三个服务。",
    "峰值大概 3000 QPS，瓶颈在数据库连接池，后来加了读写分离。",
    "用的是互斥锁加逻辑过期，热点 key 预热。",
    "会把幂等做成统一组件，现在每个接口各写一套。",
    "先看数据，再拉一个小范围灰度验证。",
    "想问下团队的技术栈和发布节奏。",
]

DEFAULT_OUT = Path(__file__).resolve().parent.parent / "reports"


class InterviewSession:
    def __init__(self, job: str, level: str, interval: float, mock: bool) -> None:
        self.job = job
        self.level = level
        self.interval = interval
        self.mock = mock
        self.qwen = None if mock else QwenClient()
        self.scorer: IntervalScorer = (
            MockScorer(interval=interval, job=job, level=level, on_score=self._on_score)
            if mock
            else IntervalScorer(interval=interval, job=job, level=level, on_score=self._on_score)
        )
        self.transcript: list[dict[str, str]] = []
        self.last_score: RoundScore | None = None

    @staticmethod
    def _on_score(rs: RoundScore) -> None:
        print(f"\n  ⏱ {rs.brief()}\n", flush=True)

    # ---------------- 面试官 ----------------
    def next_question(self, index: int) -> str:
        if self.mock:
            return MOCK_QUESTIONS[index % len(MOCK_QUESTIONS)]

        hint = ""
        if self.last_score:
            hint = (
                f"\n上一轮实时评分：清晰{self.last_score.clarity:.1f} 切题{self.last_score.relevance:.1f} "
                f"深度{self.last_score.depth:.1f} 结构{self.last_score.structure:.1f}，"
                f"风险标签 {self.last_score.risk}。"
            )
        history = "\n".join(
            f"问：{t['question']}\n答：{t['answer']}" for t in self.transcript[-4:]
        )
        prompt = (
            f"{hint}\n已进行的问答：\n{history or '（这是第一个问题）'}\n\n"
            f"现在给出第 {index + 1} 个问题。"
        )
        try:
            return self.qwen.chat(  # type: ignore[union-attr]
                [
                    {"role": "system", "content": INTERVIEWER_SYSTEM.format(job=self.job, level=self.level)},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.7,
                max_tokens=200,
            )
        except Exception as exc:
            print(f"[warn] 面试官生成问题失败，改用固定题：{exc}")
            return MOCK_QUESTIONS[index % len(MOCK_QUESTIONS)]

    # ---------------- 主流程 ----------------
    def run(self, max_rounds: int = 8) -> None:
        print(f"=== 模拟面试：{self.job}（{self.level}）| 每 {self.interval:.0f} 秒自动打分 ===")
        print("提示：输入 \\end 提前结束。\n")

        self.scorer.start()
        try:
            for i in range(max_rounds):
                question = self.next_question(i)
                print(f"\n面试官：{question}")

                if self.mock:
                    answer = MOCK_ANSWERS[i % len(MOCK_ANSWERS)]
                    time.sleep(max(self.interval * 0.6, 1))
                    print(f"候选人：{answer}")
                else:
                    try:
                        answer = input("你：").strip()
                    except (EOFError, KeyboardInterrupt):
                        print()
                        break
                    if answer in {"\\end", "end", "exit", "quit"}:
                        break
                    if not answer:
                        continue

                self.transcript.append({"question": question, "answer": answer})
                self.scorer.add_qa(question, answer)
                if self.mock:
                    time.sleep(max(self.interval * 0.4, 0.5))
        finally:
            last = self.scorer.stop()
            if last:
                print(f"\n  ⏱ 收尾打分：{last.brief()}")

        self._finalize()

    def _finalize(self) -> None:
        print("\n=== 面试结束 ===")
        print("\n分数时间线：")
        print(self.scorer.timeline_text())

        if not self.transcript:
            print("\n没有有效对话，跳过复盘。")
            return

        print("\n正在生成复盘建议…\n")
        advisor = InterviewAdvisor(self.qwen if not self.mock else None)  # type: ignore[arg-type]

        if self.mock:
            report = self._mock_report()
        else:
            report = advisor.build_report(
                summary=self.scorer.summary(),
                timeline=self.scorer.timeline_text(),
                transcript=self.transcript,
            )

        print(report)

        DEFAULT_OUT.mkdir(parents=True, exist_ok=True)
        path = DEFAULT_OUT / f"interview_{datetime.now():%Y%m%d_%H%M%S}.md"
        save_report(report, str(path))
        print(f"\n报告已保存：{path}")

    def _mock_report(self) -> str:
        summary = self.scorer.summary()
        return f"""## 结论
离线演示模式：链路已跑通（{summary.get('count', 0)} 次打分，综合 {summary.get('overall', 0):.0f}/100）。
接入 DASHSCOPE_API_KEY 后，这里由建议 Agent 生成完整复盘。

## 打分时间线
```
{self.scorer.timeline_text()}
```
"""


def main() -> int:
    parser = argparse.ArgumentParser(description="Jev 实时打分 + 面试后建议 Agent")
    parser.add_argument("--mock", action="store_true", help="离线演示，不调用云端模型")
    parser.add_argument("--interval", type=float, default=60.0, help="打分间隔秒数，默认 60")
    parser.add_argument("--job", default="Python 后端开发工程师")
    parser.add_argument("--level", default="3~5 年经验")
    parser.add_argument("--rounds", type=int, default=8)
    args = parser.parse_args()

    if args.mock and args.interval == 60.0:
        args.interval = 2.0  # 演示时压缩时间轴

    InterviewSession(args.job, args.level, args.interval, args.mock).run(args.rounds)
    return 0


if __name__ == "__main__":
    sys.exit(main())