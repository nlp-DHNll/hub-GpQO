"""评估脚本：混淆矩阵、拒答/意图指标与 p95 样本口径。"""

from __future__ import annotations

import pytest

from scripts.eval_router import Sample, SampleOutcome, build_report, evaluate_samples
from shopbot.router.decision_router import RouteDecision
from shopbot.utils.log import TurnBudgetExceeded, current_turn


def _sample(sample_id: str, shopping: bool, intent: str | None = None) -> Sample:
    return Sample(
        id=sample_id,
        user="测试输入",
        expect_is_shopping=shopping,
        expect_intent=intent,
    )


def test_build_report_confusion_and_rates() -> None:
    samples = [_sample("s1", True, "presale"), _sample("s2", False)]
    outcomes = [
        SampleOutcome(RouteDecision(is_shopping=True, intent="presale"), 10),
        SampleOutcome(RouteDecision(is_shopping=False, intent=None), 20),
    ]

    report = build_report("balanced", samples, outcomes)

    assert report.correct_total == 2
    assert report.refusal_rate == 1.0
    assert report.intent_accuracy == 1.0
    assert report.rejudge_rate == 0.0
    assert report.error_rate == 0.0
    assert report.confusion["presale"]["presale"] == 1
    assert report.confusion["not_shopping"]["unknown"] == 1
    assert report.latency_sample_count == 2
    assert report.p95_latency_ms == 20


def test_build_report_excludes_rejudge_and_timeout_from_latency() -> None:
    samples = [
        _sample("s1", True, "presale"),
        _sample("s2", True, "presale"),
        _sample("s3", False),
    ]
    outcomes = [
        SampleOutcome(RouteDecision(is_shopping=True, intent="presale"), 10),
        SampleOutcome(
            RouteDecision(is_shopping=True, intent="presale"),
            1000,
            rejudge_used=True,
        ),
        SampleOutcome(None, 60000, timed_out=True),
    ]

    report = build_report("balanced", samples, outcomes)

    assert report.latency_sample_count == 1
    assert report.p95_latency_ms == 10
    assert report.rejudge_count == 1
    assert report.timeout_count == 1


def test_build_report_flags_misclassification() -> None:
    samples = [_sample("s1", True, "presale")]
    outcomes = [SampleOutcome(RouteDecision(is_shopping=True, intent="logistics"), 5)]

    report = build_report("balanced", samples, outcomes)

    assert report.correct_total == 0
    assert report.error_rate == 1.0
    assert report.misclassified == ["s1→logistics"]


def test_build_report_rejects_mismatched_lengths() -> None:
    with pytest.raises(ValueError, match="数量不一致"):
        build_report("balanced", [_sample("s1", False)], [])


class FakeRouter:
    def __init__(self, actions: list[str]) -> None:
        self.actions = iter(actions)

    def route(self, user_input: str, history: list[dict] | None = None) -> RouteDecision:
        action = next(self.actions)
        if action == "timeout":
            raise TurnBudgetExceeded("decision")
        if action == "rejudge":
            turn = current_turn()
            assert turn is not None
            turn.mark_rejudge("intent_low")
        return RouteDecision(is_shopping=True, intent="presale")


def test_evaluate_samples_counts_rejudge_and_timeout_separately() -> None:
    samples = [
        _sample("s1", True, "presale"),
        _sample("s2", True, "presale"),
        _sample("s3", False),
    ]
    router = FakeRouter(["ok", "rejudge", "timeout"])

    report = evaluate_samples(
        "balanced",
        samples,
        router,
        {"is_shopping": 0.5, "intent": 0.8},
        60,
    )

    assert report.rejudge_count == 1
    assert report.timeout_count == 1
    assert report.latency_sample_count == 1
    assert report.p95_latency_ms is not None


def main() -> None:
    raise SystemExit(pytest.main([__file__, "-v"]))


if __name__ == "__main__":
    main()
