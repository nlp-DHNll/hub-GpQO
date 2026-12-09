"""Jev 决策模型（TypeSafe System One）客户端。

特点：一次前向调用可同时回答多个"类型化问题"，只返回结构化判定 + 概率分布，
不生成文本，因此延迟（几十毫秒级）和成本与回答长度无关。

适用：意图路由、工单分流、质量打分、结果校验。
不适用：任何需要生成自然语言的场景（那部分交给 Qwen）。

接口：POST {base_url}/systemone
文档：https://help.aliyun.com/zh/model-studio/decision-model-api
"""

from __future__ import annotations

import json
import os
import random
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

DEFAULT_BASE_URL = "https://dashscope.aliyuncs.com/compatible-mode/v1"
# decision-model 为正式版；decision-model-preview 已于 2026-12-14 下线
DEFAULT_MODEL = "decision-model"


class JevError(RuntimeError):
    """决策模型调用失败（鉴权、限流、网络、返回结构异常等）。"""


# --------------------------------------------------------------------------- #
# 结果对象
# --------------------------------------------------------------------------- #
@dataclass
class Choice:
    """从候选集中选一项。"""

    question_id: str
    choice: str
    confidence: float
    probabilities: dict[str, float] = field(default_factory=dict)


@dataclass
class Noul:
    """是非判断，probability 表示"是"的概率。"""

    question_id: str
    probability: float

    @property
    def value(self) -> bool:
        return self.probability >= 0.5

    @property
    def confidence(self) -> float:
        # 距离 0.5 越远越有把握
        return abs(self.probability - 0.5) * 2


@dataclass
class Score:
    """有序档位打分，score 是各档位的概率期望值（可能带小数）。"""

    question_id: str
    score: float
    confidence: float
    legend: dict[str, str] = field(default_factory=dict)
    probabilities: dict[str, float] = field(default_factory=dict)

    def normalized(self, low: float = 1.0, high: float = 5.0) -> float:
        """把原始分映射到 [low, high] 区间，便于跨维度比较。"""
        keys = sorted(int(k) for k in self.probabilities) if self.probabilities else []
        if not keys:
            return self.score
        src_low, src_high = keys[0], keys[-1]
        if src_high == src_low:
            return low
        return low + (self.score - src_low) / (src_high - src_low) * (high - low)


# --------------------------------------------------------------------------- #
# 问题构造器
# --------------------------------------------------------------------------- #
def choice_q(instructions: str, criteria: dict[str, str]) -> dict[str, Any]:
    """单选项。criteria 的 key 会原样出现在结果的 choice 里。"""
    return {"type": "choice", "instructions": instructions, "criteria": criteria}


def noul_q(instructions: str) -> dict[str, Any]:
    """是 / 否。"""
    return {"type": "noul", "instructions": instructions}


def score_q(instructions: str, criteria: list[str]) -> dict[str, Any]:
    """有序档位打分。criteria 从低到高排列，返回连续期望分。"""
    return {"type": "score", "instructions": instructions, "criteria": criteria}


# --------------------------------------------------------------------------- #
# 客户端
# --------------------------------------------------------------------------- #
class DecisionClient:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        model: str | None = None,
        timeout: float = 15.0,
        max_retries: int = 3,
    ) -> None:
        self.api_key = api_key or os.getenv("DASHSCOPE_API_KEY", "")
        self.base_url = (base_url or os.getenv("JEV_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or os.getenv("JEV_MODEL") or DEFAULT_MODEL
        self.timeout = timeout
        self.max_retries = max_retries

    @property
    def endpoint(self) -> str:
        return f"{self.base_url}/systemone"

    def decide(self, state: Any, questions: dict[str, dict[str, Any]]) -> dict[str, Any]:
        """一次调用回答全部问题，返回 {question_id: Choice | Noul | Score}。"""
        if not self.api_key:
            raise JevError("未设置 DASHSCOPE_API_KEY，无法调用决策模型。")
        if not questions:
            raise ValueError("questions 不能为空")

        payload = {"model": self.model, "state": state, "questions": questions}
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.endpoint,
            data=body,
            method="POST",
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
        )

        last_err: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return self._parse(data.get("answers", {}))
            except urllib.error.HTTPError as e:
                detail = e.read().decode("utf-8", "replace")[:500]
                last_err = JevError(f"HTTP {e.code}: {detail}")
                # 4xx 里只有 429 值得重试
                if 400 <= e.code < 500 and e.code != 429:
                    raise last_err from e
            except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as e:
                last_err = JevError(f"网络或解析异常: {e}")
            # 指数退避 + 抖动
            time.sleep(min(2**attempt * 0.5, 4) + random.uniform(0, 0.3))

        raise last_err or JevError("决策模型调用失败")

    @staticmethod
    def _parse(answers: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for qid, ans in answers.items():
            kind = ans.get("type")
            if kind == "choice":
                out[qid] = Choice(
                    question_id=qid,
                    choice=str(ans.get("choice", "")),
                    confidence=float(ans.get("confidence", 0.0)),
                    probabilities={k: float(v) for k, v in (ans.get("probabilities") or {}).items()},
                )
            elif kind == "noul":
                prob = ans.get("noul", ans.get("probability", 0.0))
                out[qid] = Noul(question_id=qid, probability=float(prob))
            elif kind == "score":
                out[qid] = Score(
                    question_id=qid,
                    score=float(ans.get("score", 0.0)),
                    confidence=float(ans.get("confidence", 0.0)),
                    legend={str(k): v for k, v in (ans.get("legend") or {}).items()},
                    probabilities={str(k): float(v) for k, v in (ans.get("probabilities") or {}).items()},
                )
            else:
                raise JevError(f"未知的答案类型: {kind}")
        return out


def log_decision(tag: str, result: dict[str, Any]) -> None:
    """把决策结果打印成一行可读日志，方便排查路由是否合理。"""
    parts = []
    for qid, item in result.items():
        if isinstance(item, Choice):
            parts.append(f"{qid}={item.choice}({item.confidence:.2f})")
        elif isinstance(item, Noul):
            parts.append(f"{qid}={'Y' if item.value else 'N'}({item.probability:.2f})")
        elif isinstance(item, Score):
            parts.append(f"{qid}={item.score:.2f}({item.confidence:.2f})")
    print(f"[decision:{tag}] " + " ".join(parts))