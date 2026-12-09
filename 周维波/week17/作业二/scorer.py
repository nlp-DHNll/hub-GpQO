"""面试期间的实时打分：每 60 秒一次，用 Jev 而不是大模型。

为什么用 Jev：打分是高频、结构化、要稳定数值的任务。对话模型每次措辞不同，
分数会飘；Jev 一次前向直接给出「多维度分数 + 是否达标 + 风险类型」和概率分布，
延迟几十毫秒，成本与输出长度无关，适合每分钟跑一次。
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from common.jev import Choice, DecisionClient, Noul, Score, choice_q, log_decision, noul_q, score_q

# 1~5 档的锚点描述。锚点写得越具体，模型的分数越稳定、越可复现。
LEGEND_5 = [
    "很差：答不上来、跑题或明显错误",
    "偏弱：答了但空泛，缺少具体事实或细节",
    "及格：方向正确，细节一般，需要追问才能落地",
    "良好：结构清楚、有具体案例、能自圆其说",
    "优秀：有量化结果、有取舍权衡、能主动补充边界",
]

RISK_CRITERIA = {
    "none": "本轮回答没有明显问题",
    "knowledge_gap": "暴露了关键知识空白或概念错误",
    "vague": "回答空泛，全是形容词，没有具体事实",
    "off_topic": "没有回答被问到的问题，答非所问",
    "overclaim": "夸大或包装经历，细节经不起追问",
    "communication": "表达混乱、没有结构、听不明白",
}


@dataclass
class QAPair:
    question: str
    answer: str
    ts: float = field(default_factory=time.time)


@dataclass
class RoundScore:
    """一次打分的结果，构成面试过程中的时间线。"""

    round_no: int
    minute: float
    clarity: float
    relevance: float
    depth: float
    structure: float
    fit_prob: float          # 0~1，达到下一轮标准的概率
    risk: str
    qa_count: int
    comment: str = ""

    @property
    def overall(self) -> float:
        """综合分：四个维度的等权平均，映射到 0~100。"""
        return sum([self.clarity, self.relevance, self.depth, self.structure]) / 4 * 20

    def brief(self) -> str:
        return (
            f"[第{self.round_no}次/第{self.minute:.0f}分钟] "
            f"综合{self.overall:.0f} | 清晰{self.clarity:.1f} 切题{self.relevance:.1f} "
            f"深度{self.depth:.1f} 结构{self.structure:.1f} | 达标率{self.fit_prob:.2f} | 风险={self.risk}"
        )


class IntervalScorer:
    """按固定间隔对"这段时间内的回答"打分。

    关键设计：只对**新增**的问答打分；这一分钟候选人没说话就不打分，避免用空内容
    生成虚假分数。打分时把最近几轮也放进 state，让模型知道上下文，但分数只记在新内容上。
    """

    def __init__(
        self,
        client: DecisionClient | None = None,
        interval: float = 60.0,
        job: str = "Python 后端开发工程师",
        level: str = "3~5 年经验",
        on_score=None,
        context_rounds: int = 3,
    ) -> None:
        self.client = client or DecisionClient()
        self.interval = interval
        self.job = job
        self.level = level
        self.on_score = on_score
        self.context_rounds = context_rounds

        self._lock = threading.Lock()
        self._pending: list[QAPair] = []
        self._history: list[QAPair] = []
        self.scores: list[RoundScore] = []
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_at = time.time()

    # ---------------- 数据写入 ----------------
    def add_qa(self, question: str, answer: str) -> None:
        pair = QAPair(question=question, answer=answer)
        with self._lock:
            self._pending.append(pair)
            self._history.append(pair)

    def _drain(self) -> list[QAPair]:
        with self._lock:
            pairs, self._pending = self._pending, []
            return pairs

    # ---------------- 单次打分 ----------------
    def score_once(self) -> RoundScore | None:
        pairs = self._drain()
        if not pairs:
            return None  # 这一分钟没有新回答，不打分

        with self._lock:
            recent = self._history[-self.context_rounds - len(pairs):]

        state = {
            "岗位": self.job,
            "级别": self.level,
            "已进行分钟数": round((time.time() - self._started_at) / 60, 1),
            "最近问答": [{"问": p.question, "答": p.answer} for p in recent],
            "本次待评问答": [{"问": p.question, "答": p.answer} for p in pairs],
        }

        result = self.client.decide(
            state=state,
            questions={
                "clarity": score_q("候选人表达是否清晰、有条理？", LEGEND_5),
                "relevance": score_q("回答是否切中被问的问题、有没有正面回答？", LEGEND_5),
                "depth": score_q("回答的技术深度与具体性如何？是否有人才市场认可的细节？", LEGEND_5),
                "structure": score_q("回答结构是否完整（背景-做法-结果-坑）？", LEGEND_5),
                "fit": noul_q(
                    f"仅根据这几轮回答，候选人是否达到『{self.job}·{self.level}』进入下一轮面试的标准？"
                ),
                "risk": choice_q("本轮回答最大的风险信号是什么？", RISK_CRITERIA),
            },
        )
        log_decision("interview", result)

        def _s(key: str) -> float:
            item = result[key]
            assert isinstance(item, Score)
            return item.normalized(1.0, 5.0)

        fit: Noul = result["fit"]  # type: ignore[assignment]
        risk: Choice = result["risk"]  # type: ignore[assignment]

        rs = RoundScore(
            round_no=len(self.scores) + 1,
            minute=(time.time() - self._started_at) / 60,
            clarity=_s("clarity"),
            relevance=_s("relevance"),
            depth=_s("depth"),
            structure=_s("structure"),
            fit_prob=fit.probability,
            risk=risk.choice,
            qa_count=len(pairs),
        )
        self.scores.append(rs)
        if self.on_score:
            self.on_score(rs)
        return rs

    # ---------------- 定时线程 ----------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._started_at = time.time()

        def loop() -> None:
            while not self._stop.wait(self.interval):
                try:
                    self.score_once()
                except Exception as exc:  # 打分失败不能中断面试
                    print(f"[warn] 第 {len(self.scores) + 1} 次打分失败：{exc}")

        self._thread = threading.Thread(target=loop, name="interview-scorer", daemon=True)
        self._thread.start()

    def stop(self) -> RoundScore | None:
        """停止定时器，并把最后一个不满一分钟的窗口补打一次分。"""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        try:
            return self.score_once()
        except Exception as exc:
            print(f"[warn] 收尾打分失败：{exc}")
            return None

    # ---------------- 汇总 ----------------
    def summary(self) -> dict:
        if not self.scores:
            return {"count": 0}
        dims = ["clarity", "relevance", "depth", "structure"]
        avg = {d: sum(getattr(s, d) for s in self.scores) / len(self.scores) for d in dims}
        first = self.scores[0].overall
        last = sum(s.overall for s in self.scores[-2:]) / len(self.scores[-2:])
        return {
            "count": len(self.scores),
            "avg": avg,
            "overall": sum(avg.values()) / 4 * 20,
            "trend": last - first,  # 正数说明越聊越好
            "worst": min(self.scores, key=lambda s: s.overall),
            "fit_avg": sum(s.fit_prob for s in self.scores) / len(self.scores),
            "risk_counter": _count([s.risk for s in self.scores]),
        }

    def timeline_text(self) -> str:
        return "\n".join(s.brief() for s in self.scores) or "（无打分记录）"


def _count(items: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for i in items:
        out[i] = out.get(i, 0) + 1
    return out


class MockScorer(IntervalScorer):
    """离线演示：用启发式规则模拟 Jev 打分（回答越长、越有数字，分越高）。"""

    def __init__(self, interval: float = 60.0, **kwargs):
        super().__init__(client=None, interval=interval, **kwargs)  # type: ignore[arg-type]

    def score_once(self) -> RoundScore | None:
        pairs = self._drain()
        if not pairs:
            return None
        text = " ".join(p.answer for p in pairs)
        length = len(text)
        has_number = any(ch.isdigit() for ch in text)
        base = 2.0 + min(length / 120, 2.4) + (0.4 if has_number else 0.0)
        base = min(base, 5.0)
        risk = "none" if length > 60 else ("vague" if length > 20 else "knowledge_gap")
        rs = RoundScore(
            round_no=len(self.scores) + 1,
            minute=(time.time() - self._started_at) / 60,
            clarity=min(base + 0.2, 5),
            relevance=min(base, 5),
            depth=min(base - 0.3, 5),
            structure=min(base - 0.1, 5),
            fit_prob=min(0.25 + length / 400, 0.92),
            risk=risk,
            qa_count=len(pairs),
            comment="mock",
        )
        self.scores.append(rs)
        if self.on_score:
            self.on_score(rs)
        return rs