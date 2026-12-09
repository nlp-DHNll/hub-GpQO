"""Router 装配：CLI 与评估脚本共用同一套客户端与路由构造。"""

from __future__ import annotations

from dataclasses import dataclass

from shopbot.clients.decision_client import DecisionClient
from shopbot.clients.llm_client import LLMClient
from shopbot.config.loader import ConfigError
from shopbot.config.schema import RouterPolicy, Settings
from shopbot.router.decision_router import DecisionRouter
from shopbot.router.rejudge import RejudgeClient


@dataclass(frozen=True)
class RouterBundle:
    policy: RouterPolicy
    decision_client: DecisionClient
    llm: LLMClient
    router: DecisionRouter


def preflight_dependencies(*, need_decision: bool = True) -> None:
    if need_decision:
        try:
            from dashscope import Client  # noqa: F401
        except ImportError as exc:
            raise ConfigError(
                "dashscope 版本过低或不兼容：需要 >=2.0.1（dashscope.Client 不可用）。"
                "请执行 pip install -U 'dashscope>=2.0.1'"
            ) from exc
    try:
        from openai import OpenAI  # noqa: F401
    except ImportError as exc:
        raise ConfigError(
            "缺少 openai SDK 或版本过低：请执行 pip install -U 'openai>=1.40,<3'"
        ) from exc


def build_router_bundle(
    settings: Settings,
    policy: RouterPolicy,
    api_key: str,
    *,
    llm_model: str | None = None,
    decision_client: DecisionClient | None = None,
) -> RouterBundle:
    preflight_dependencies(need_decision=decision_client is None)
    decision_client = decision_client or DecisionClient(
        api_key,
        settings.workspace_id or "",
        settings.region or "",
        timeout_s=settings.decision.timeout_s,
        max_retries=settings.decision.max_retries,
    )
    llm = LLMClient(
        api_key,
        model=llm_model or settings.model,
        timeout_s=settings.llm.timeout_s,
        max_retries=settings.llm.max_retries,
    )
    rejudge = RejudgeClient(
        llm,
        model=policy.rejudge.model,
        max_retries=policy.rejudge.max_retries,
        timeout_s=policy.rejudge.timeout_s,
    )
    return RouterBundle(
        policy=policy,
        decision_client=decision_client,
        llm=llm,
        router=DecisionRouter(policy, decision_client, rejudge),
    )


def main() -> None:
    print("build_router_bundle(settings, policy, api_key, llm_model=None) -> RouterBundle")


if __name__ == "__main__":
    main()
