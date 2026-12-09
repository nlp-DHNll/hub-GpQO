"""样本集评估：真实调用决策模型，对比各 preset 的混淆矩阵与误判率。"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from shopbot.config.loader import ConfigError, load_router_policy, load_settings
from shopbot.config.schema import Intent, RouterPolicy
from shopbot.router.decision_router import RouteDecision
from shopbot.utils.log import TurnBudgetExceeded, TurnLogger, configure_logging
from shopbot.wiring import build_router_bundle


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SAMPLES = ROOT / "tests" / "fixtures" / "dialogue_samples.json"
POLICY_PATH = ROOT / "resources" / "router_policy.yaml"
SETTINGS_PATH = ROOT / "resources" / "settings.yaml"

EXPECTED_ROWS: tuple[str, ...] = ("presale", "aftersale", "logistics", "return", "not_shopping")
PREDICTED_COLS: tuple[str, ...] = ("presale", "aftersale", "logistics", "return", "unknown")

TARGET_REFUSAL = 0.95
TARGET_INTENT_ACCURACY = 0.90
TARGET_REJUDGE_RATE = 0.15
TARGET_P95_MS = 3000.0


class SampleValidationError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("; ".join(errors))


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1)


class Sample(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1)
    history: list[Message] = Field(default_factory=list)
    user: str = Field(min_length=1)
    expect_is_shopping: bool
    expect_intent: Intent | None = None

    @model_validator(mode="after")
    def _check_expectation(self) -> "Sample":
        if self.expect_is_shopping and self.expect_intent is None:
            raise ValueError("expect_is_shopping=true 时 expect_intent 不得为 null")
        if not self.expect_is_shopping and self.expect_intent is not None:
            raise ValueError("expect_is_shopping=false 时 expect_intent 必须为 null")
        return self


def load_samples(path: Path) -> list[Sample]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise SampleValidationError([f"样本文件不存在：{path}"]) from exc
    except json.JSONDecodeError as exc:
        raise SampleValidationError([f"样本文件不是合法 JSON：{exc}"]) from exc

    if not isinstance(raw, list):
        raise SampleValidationError(["样本文件顶层必须是数组"])

    samples: list[Sample] = []
    errors: list[str] = []
    seen: set[str] = set()
    for index, item in enumerate(raw, start=1):
        try:
            sample = Sample.model_validate(item)
        except ValidationError as exc:
            for error in exc.errors():
                location = ".".join(str(part) for part in error["loc"]) or "<root>"
                errors.append(f"样本 #{index}: {location}: {error['msg']}")
            continue
        if sample.id in seen:
            errors.append(f"样本 #{index}: id 重复：{sample.id}")
            continue
        seen.add(sample.id)
        samples.append(sample)

    if errors:
        raise SampleValidationError(errors)
    if not samples:
        raise SampleValidationError(["样本集为空"])
    return samples


class SupportsRoute(Protocol):
    def route(self, user_input: str, history: list[dict] | None = None) -> RouteDecision: ...


@dataclass
class PresetReport:
    preset: str
    sample_total: int
    correct_total: int
    refusal_hits: int
    refusal_total: int
    intent_hits: int
    intent_total: int
    rejudge_count: int
    timeout_count: int
    latency_sample_count: int
    p95_latency_ms: float | None
    confusion: dict[str, dict[str, int]]
    misclassified: list[str] = field(default_factory=list)

    @property
    def refusal_rate(self) -> float | None:
        return None if self.refusal_total == 0 else self.refusal_hits / self.refusal_total

    @property
    def intent_accuracy(self) -> float | None:
        return None if self.intent_total == 0 else self.intent_hits / self.intent_total

    @property
    def rejudge_rate(self) -> float:
        return self.rejudge_count / self.sample_total

    @property
    def error_rate(self) -> float:
        return (self.sample_total - self.correct_total) / self.sample_total


def _predicted_intent(decision: RouteDecision | None) -> str:
    if decision is not None and decision.is_shopping and decision.intent is not None:
        return decision.intent
    return "unknown"


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, math.ceil(0.95 * len(ordered)) - 1)
    return ordered[index]


@dataclass(frozen=True)
class SampleOutcome:
    decision: RouteDecision | None
    latency_ms: float
    rejudge_used: bool = False
    timed_out: bool = False


def build_report(
    preset: str,
    samples: list[Sample],
    outcomes: list[SampleOutcome],
) -> PresetReport:
    if len(samples) != len(outcomes):
        raise ValueError("samples 与 outcomes 数量不一致")

    confusion = {
        row: {column: 0 for column in PREDICTED_COLS} for row in EXPECTED_ROWS
    }
    correct_total = 0
    refusal_hits = 0
    intent_hits = 0
    rejudge_count = 0
    timeout_count = 0
    latencies: list[float] = []
    misclassified: list[str] = []

    for sample, outcome in zip(samples, outcomes, strict=True):
        if outcome.rejudge_used:
            rejudge_count += 1
        elif not outcome.timed_out:
            latencies.append(outcome.latency_ms)
        if outcome.timed_out:
            timeout_count += 1

        predicted = _predicted_intent(outcome.decision)
        expected = sample.expect_intent if sample.expect_is_shopping else "not_shopping"
        confusion[expected][predicted] += 1

        if sample.expect_is_shopping:
            correct = predicted == sample.expect_intent
            if correct:
                intent_hits += 1
        else:
            correct = predicted == "unknown"
            if predicted == "unknown":
                refusal_hits += 1
        if correct:
            correct_total += 1
        else:
            misclassified.append(f"{sample.id}→{predicted}")

    return PresetReport(
        preset=preset,
        sample_total=len(samples),
        correct_total=correct_total,
        refusal_hits=refusal_hits,
        refusal_total=sum(1 for sample in samples if not sample.expect_is_shopping),
        intent_hits=intent_hits,
        intent_total=sum(1 for sample in samples if sample.expect_is_shopping),
        rejudge_count=rejudge_count,
        timeout_count=timeout_count,
        latency_sample_count=len(latencies),
        p95_latency_ms=_p95(latencies),
        confusion=confusion,
        misclassified=misclassified,
    )


def evaluate_samples(
    preset: str,
    samples: list[Sample],
    router: SupportsRoute,
    thresholds: dict[str, float],
    max_turn_seconds: float,
) -> PresetReport:
    turn_logger = TurnLogger(preset=preset, thresholds=thresholds)
    outcomes: list[SampleOutcome] = []

    for sample in samples:
        history = [message.model_dump() for message in sample.history]
        decision: RouteDecision | None = None
        turn_state = None
        timed_out = False
        started = time.perf_counter()
        try:
            with turn_logger.turn(max_turn_seconds) as turn:
                turn_state = turn
                decision = router.route(sample.user, history)
        except TurnBudgetExceeded:
            timed_out = True
        outcomes.append(
            SampleOutcome(
                decision=decision,
                latency_ms=(time.perf_counter() - started) * 1000,
                rejudge_used=turn_state.rejudge_used if turn_state is not None else False,
                timed_out=timed_out,
            )
        )

    return build_report(preset, samples, outcomes)


def _rate(value: float | None) -> str:
    return "N/A" if value is None else f"{value:.1%}"


def _status(ok: bool | None) -> str:
    if ok is None:
        return "N/A"
    return "PASS" if ok else "FAIL"


def print_report(report: PresetReport) -> None:
    print(f"\n===== 预设 {report.preset} =====")
    header = "期望\\预测".ljust(12) + "".join(column.rjust(10) for column in PREDICTED_COLS)
    print(header)
    for row in EXPECTED_ROWS:
        cells = "".join(str(report.confusion[row][column]).rjust(10) for column in PREDICTED_COLS)
        print(row.ljust(12) + cells)

    print(
        f"无关问题拒答率：{_rate(report.refusal_rate)} "
        f"({report.refusal_hits}/{report.refusal_total}) "
        f"[{_status(None if report.refusal_rate is None else report.refusal_rate >= TARGET_REFUSAL)}"
        f" ≥ {TARGET_REFUSAL:.0%}]"
    )
    print(
        f"主导意图准确率：{_rate(report.intent_accuracy)} "
        f"({report.intent_hits}/{report.intent_total}) "
        f"[{_status(None if report.intent_accuracy is None else report.intent_accuracy >= TARGET_INTENT_ACCURACY)}"
        f" ≥ {TARGET_INTENT_ACCURACY:.0%}]"
    )
    print(
        f"rejudge 触发率：{_rate(report.rejudge_rate)} "
        f"({report.rejudge_count}/{report.sample_total}) "
        f"[{_status(report.rejudge_rate <= TARGET_REJUDGE_RATE)} ≤ {TARGET_REJUDGE_RATE:.0%}]"
    )
    p95_text = "N/A" if report.p95_latency_ms is None else f"{report.p95_latency_ms:.0f}ms"
    print(
        f"p95 决策延迟：{p95_text}（成功单跳样本 {report.latency_sample_count}/{report.sample_total}；"
        "rejudge 与超时样本不计入，仅路由阶段参考，CLI 端到端 p95 单独验收）"
    )
    print(f"总体误判率：{_rate(report.error_rate)} ({(report.sample_total - report.correct_total)}/{report.sample_total})")
    if report.timeout_count:
        print(f"预算超时样本：{report.timeout_count}")
    if report.misclassified:
        print("误判样本：" + "、".join(report.misclassified))


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="对比 router preset 的样本集表现（真实调用决策模型）")
    parser.add_argument("--samples", type=Path, default=DEFAULT_SAMPLES, help="样本集 JSON 路径")
    parser.add_argument(
        "--presets",
        nargs="+",
        default=["balanced"],
        help="要对比的预设，如 strict balanced lenient",
    )
    return parser.parse_args()


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")

    args = _parse_args()
    try:
        samples = load_samples(args.samples)
    except SampleValidationError as exc:
        for error in exc.errors:
            print(f"[FAIL] {error}", file=sys.stderr)
        sys.exit(1)

    load_dotenv(override=False)
    configure_logging("WARNING")

    try:
        settings = load_settings(SETTINGS_PATH)
    except ConfigError as exc:
        print(f"[FAIL] 配置加载失败：{exc}", file=sys.stderr)
        sys.exit(1)

    api_key = os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        print("[FAIL] 缺少 DASHSCOPE_API_KEY，请在 .env 中配置", file=sys.stderr)
        sys.exit(1)
    if not settings.workspace_id or not settings.region:
        print("[FAIL] 缺少 workspace_id / region，请在 .env 或 settings.yaml 中配置", file=sys.stderr)
        sys.exit(1)

    policies: dict[str, RouterPolicy] = {}
    for preset in dict.fromkeys(args.presets):
        try:
            policies[preset] = load_router_policy(POLICY_PATH, {"ROUTER_PRESET": preset})
        except ConfigError as exc:
            print(f"[FAIL] 预设 {preset} 加载失败：{exc}", file=sys.stderr)
            sys.exit(1)

    shopping_total = sum(1 for sample in samples if sample.expect_is_shopping)
    print(
        f"样本集：{args.samples}（共 {len(samples)} 条，"
        f"购物 {shopping_total} 条，非购物 {len(samples) - shopping_total} 条）"
    )
    print("说明：评估仅使用 YAML 预设，忽略 ROUTER_* 环境覆盖。")

    reports: list[PresetReport] = []
    decision_client = None
    for preset, policy in policies.items():
        try:
            bundle = build_router_bundle(
                settings,
                policy,
                api_key,
                llm_model=policy.rejudge.model,
                decision_client=decision_client,
            )
        except ConfigError as exc:
            print(f"[FAIL] 依赖检查失败：{exc}", file=sys.stderr)
            sys.exit(1)
        decision_client = bundle.decision_client
        router = bundle.router
        print(
            f"\n----- {preset}：is_shopping {policy.is_shopping.threshold}/{policy.is_shopping.fallback}；"
            f"intent {policy.intent.threshold}/{policy.intent.fallback} -----"
        )
        report = evaluate_samples(
            preset,
            samples,
            router,
            {
                "is_shopping": policy.is_shopping.threshold,
                "intent": policy.intent.threshold,
            },
            settings.agent.max_turn_seconds,
        )
        print_report(report)
        reports.append(report)

    print(
        "\n验收线（balanced）：无关拒答 ≥95%、意图准确 ≥90%、"
        f"rejudge ≤15%、CLI 端到端 p95 ≤{TARGET_P95_MS / 1000:.0f}s。"
        "未达标先调 overrides 或 prompt，再重跑同一命令。"
    )


if __name__ == "__main__":
    main()
