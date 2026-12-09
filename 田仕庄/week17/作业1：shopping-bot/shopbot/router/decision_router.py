"""决策路由：阈值判定 + fallback（unknown / rejudge），is_shopping 重判后可回流。"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict

from shopbot.config.schema import INTENT_NAMES, Intent, RouterPolicy
from shopbot.router.prompts import LEGAL_LABELS, Question
from shopbot.utils.log import TurnBudgetExceeded, current_turn


class SupportsDecide(Protocol):
    def decide(self, user_input: str, history: list[dict] | None = None): ...


class SupportsRejudge(Protocol):
    def rejudge(
        self, question: Question, user_input: str, history: list[dict] | None = None
    ): ...


class RouteDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_shopping: bool
    intent: Intent | None
    fallback_stage: Literal["none", "is_shopping", "intent"] = "none"


class DecisionRouter:
    def __init__(
        self,
        policy: RouterPolicy,
        decision_client: SupportsDecide,
        rejudge: SupportsRejudge,
    ) -> None:
        self.policy = policy
        self.decision_client = decision_client
        self.rejudge = rejudge

    def route(self, user_input: str, history: list[dict] | None = None) -> RouteDecision:
        history = history or []
        try:
            response = self.decision_client.decide(user_input, history)
        except TurnBudgetExceeded:
            raise
        except Exception:
            return self._is_shopping_fallback(None, user_input, history)

        answers = response.answers
        intent_answer = answers.intent_type
        shopping_answer = answers.is_shopping
        p_yes = shopping_answer.noul if shopping_answer is not None else None
        valid = p_yes is not None and 0.0 <= p_yes <= 1.0

        choice = getattr(intent_answer, "choice", None)
        confidence = getattr(intent_answer, "confidence", None)
        usable = (
            choice in INTENT_NAMES
            and isinstance(confidence, (int, float))
            and 0.0 <= confidence <= 1.0
        )
        turn = current_turn()
        if turn is not None:
            turn.record_decision(
                p_yes=p_yes if valid else None,
                choice=choice if choice in INTENT_NAMES else None,
                confidence=confidence if usable else None,
            )

        if not valid or p_yes < self.policy.is_shopping.threshold:
            return self._is_shopping_fallback(intent_answer, user_input, history)
        return self._resolve_intent(intent_answer, user_input, history, "none")

    def _is_shopping_fallback(
        self,
        intent_answer,
        user_input: str,
        history: list[dict],
    ) -> RouteDecision:
        if self.policy.is_shopping.fallback == "rejudge":
            turn = current_turn()
            if turn is not None:
                turn.mark_rejudge("is_shopping_low")
            label = self._rejudge_label("is_shopping", user_input, history)
            if label == "shopping":
                if turn is not None:
                    turn.record_rejudge_outcome("routed")
                return self._resolve_intent(intent_answer, user_input, history, "is_shopping")
            if label == "not_shopping":
                if turn is not None:
                    turn.record_rejudge_outcome("not_shopping")
                return RouteDecision(is_shopping=False, intent=None, fallback_stage="is_shopping")
            if turn is not None:
                turn.record_rejudge_outcome("failed")
        return RouteDecision(is_shopping=False, intent=None, fallback_stage="is_shopping")

    def _resolve_intent(
        self,
        intent_answer,
        user_input: str,
        history: list[dict],
        stage: Literal["none", "is_shopping", "intent"],
    ) -> RouteDecision:
        choice = getattr(intent_answer, "choice", None)
        confidence = getattr(intent_answer, "confidence", None)
        usable = (
            choice in INTENT_NAMES
            and isinstance(confidence, (int, float))
            and 0.0 <= confidence <= 1.0
        )
        if usable and confidence >= self.policy.intent.threshold:
            return RouteDecision(is_shopping=True, intent=choice, fallback_stage=stage)

        next_stage: Literal["is_shopping", "intent"] = (
            stage if stage != "none" else "intent"
        )
        fallback = self.policy.intent.fallback
        if fallback == "accept" and usable:
            return RouteDecision(is_shopping=True, intent=choice, fallback_stage=next_stage)
        if fallback == "rejudge":
            turn = current_turn()
            if turn is not None:
                turn.mark_rejudge("intent_low")
            label = self._rejudge_label("intent", user_input, history)
            if label in INTENT_NAMES:
                if turn is not None:
                    turn.record_rejudge_outcome("routed")
                return RouteDecision(is_shopping=True, intent=label, fallback_stage=next_stage)
            if turn is not None:
                turn.record_rejudge_outcome("failed")
        return RouteDecision(is_shopping=True, intent=None, fallback_stage=next_stage)

    def _rejudge_label(self, question: Question, user_input: str, history: list[dict]) -> str | None:
        try:
            result = self.rejudge.rejudge(question, user_input, history)
        except TurnBudgetExceeded:
            raise
        except Exception:
            return None
        if result is None:
            return None
        label = getattr(result, "label", None)
        legal_label = label if label in LEGAL_LABELS[question] else None
        turn = current_turn()
        if turn is not None:
            turn.record_rejudge_label(legal_label)
        return legal_label


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    from shopbot.config.loader import load_router_policy

    policy = load_router_policy(root / "resources" / "router_policy.yaml")
    print(
        "DecisionRouter(policy, decision_client, rejudge).route(user_input, history)\n"
        f"preset={policy.active_preset} "
        f"is_shopping={policy.is_shopping.threshold}/{policy.is_shopping.fallback} "
        f"intent={policy.intent.threshold}/{policy.intent.fallback}"
    )


if __name__ == "__main__":
    main()
