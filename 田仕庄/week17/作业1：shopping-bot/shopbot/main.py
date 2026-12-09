"""CLI 入口：一轮问答 = 一次决策 + 一个子 Agent 回复。"""

from __future__ import annotations

import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from dotenv import load_dotenv
from pathlib import Path
import time
from typing import Any, NamedTuple

from shopbot.agents.base import AgentReply
from shopbot.agents.registry import AgentRegistry, build_registry
from shopbot.clients.decision_client import DecisionClient
from shopbot.clients.llm_client import LLMClient
from shopbot.config.loader import ConfigError, load_router_policy, load_settings
from shopbot.context import ConversationContext
from shopbot.router.decision_router import DecisionRouter
from shopbot.tools.registry import SessionScope, build_tool_registries
from shopbot.utils.faq_loader import FaqValidationError
from shopbot.utils.log import (
    TurnBudgetExceeded,
    TurnLogger,
    configure_logging,
    log_error,
    log_info,
    log_startup_error,
    new_call_id,
)
from shopbot.wiring import build_router_bundle


RESOURCES_DIR = Path(__file__).resolve().parents[1] / "resources"

UNKNOWN_REPLY = "不知道"
TIMEOUT_REPLY = "这次查询超时了，请稍后再试。"
MAX_INPUT_CHARS = 2000
INPUT_TOO_LONG_REPLY = f"输入过长，请控制在 {MAX_INPUT_CHARS} 字以内。"
WARMUP_DECISION_WARNING = (
    "警告：决策模型预热失败，后续购物问题可能统一回答“不知道”。"
    "请检查 DASHSCOPE_API_KEY、workspace、region、网络与模型权限。"
)
WARMUP_LLM_WARNING = (
    "警告：qwen-flash 预热失败，后续回答可能失败。请检查网络与模型权限。"
)
WARMUP_ALL_WARNING = (
    "警告：决策模型与 qwen-flash 预热均失败，当前可能无法正常回答。"
    "请检查 DASHSCOPE_API_KEY、workspace、region、网络与模型权限。"
)

_ESCAPE_SEQUENCE = re.compile(
    r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07]*(?:\x07|\x1b\\)|[@-_])"
)
_CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")


def safe_terminal(text: str) -> str:
    """剥离 ANSI/OSC 转义与不可见控制字符，保留换行和制表符。"""
    return _CONTROL_CHARS.sub("", _ESCAPE_SEQUENCE.sub("", text))


def configure_stdio() -> None:
    """管道/重定向下按本地代码页解码会破坏中文，统一改用 UTF-8。"""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")


class Runtime(NamedTuple):
    router: DecisionRouter
    registry: AgentRegistry
    context: ConversationContext
    turn_logger: TurnLogger
    max_turn_seconds: float
    decision_client: DecisionClient
    llm: LLMClient


def handle_turn(
    user_input: str,
    context: ConversationContext | None,
    router: Any,
    registry: Any,
    turn_logger: TurnLogger | None = None,
    max_turn_seconds: float = 60.0,
) -> str:
    if len(user_input) > MAX_INPUT_CHARS:
        return INPUT_TOO_LONG_REPLY
    logger = turn_logger or TurnLogger()
    with logger.turn(max_turn_seconds) as turn:
        decision = None
        try:
            history = context.router_state(user_input)["history"] if context is not None else []
            decision = router.route(user_input, history)
            turn.fallback_stage = decision.fallback_stage
            if not decision.is_shopping or decision.intent is None:
                turn.final_intent = "unknown"
                turn.answer_source = "unknown"
                return UNKNOWN_REPLY

            turn.final_intent = decision.intent
            agent = registry.get(decision.intent)
            snapshot = context.snapshot() if context is not None else []
            reply = agent.answer(user_input, snapshot)

            if isinstance(reply, AgentReply):
                text = reply.text
                turn_messages = reply.messages
                turn.answer_source = reply.source
            else:
                text = str(reply)
                turn_messages = []
                turn.answer_source = "agent"

            if context is not None:
                context.add_turn(
                    turn_messages
                    or [
                        {"role": "user", "content": user_input},
                        {"role": "assistant", "content": text},
                    ]
                )
            return text
        except TurnBudgetExceeded:
            turn.timed_out = True
            turn.answer_source = "unknown"
            if decision is None:
                turn.fallback_stage = "is_shopping"
                turn.final_intent = "unknown"
            return TIMEOUT_REPLY
        except Exception as exc:
            turn.answer_source = "unknown"
            if turn.error_count == 0:
                log_error(
                    "llm",
                    exc,
                    call_id=new_call_id(),
                    retryable=False,
                )
            raise
        finally:
            turn.emit_summary()


def build_runtime() -> Runtime:
    settings = load_settings(RESOURCES_DIR / "settings.yaml")
    policy = load_router_policy(RESOURCES_DIR / "router_policy.yaml")

    api_key = os.environ.get("DASHSCOPE_API_KEY")
    if not api_key:
        raise ConfigError("缺少 DASHSCOPE_API_KEY，请先复制 .env.example 为 .env 并填写")
    if not settings.workspace_id or not settings.region:
        raise ConfigError("缺少 workspace_id / region，请在 .env 或 settings.yaml 中配置")

    bundle = build_router_bundle(settings, policy, api_key)
    registry = build_registry(
        RESOURCES_DIR / "faq",
        llm=bundle.llm,
        tools=build_tool_registries(SessionScope(order_ids=settings.session.order_ids)),
        max_tool_rounds=settings.agent.max_tool_rounds,
    )
    context = ConversationContext(
        max_turns=settings.context.max_turns,
        max_chars=settings.context.max_chars,
        router_history_max_chars=settings.context.router_history_max_chars,
    )
    turn_logger = TurnLogger(
        preset=policy.active_preset,
        thresholds={
            "is_shopping": policy.is_shopping.threshold,
            "intent": policy.intent.threshold,
        },
    )
    return Runtime(
        bundle.router,
        registry,
        context,
        turn_logger,
        settings.agent.max_turn_seconds,
        bundle.decision_client,
        bundle.llm,
    )


def warm_up(runtime: Runtime) -> set[str]:
    started = time.perf_counter()
    status: dict[str, str] = {}
    failed: set[str] = set()
    tasks = {
        "decision": runtime.decision_client.warmup,
        "llm": runtime.llm.warmup,
    }
    with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
        futures = {pool.submit(call): name for name, call in tasks.items()}
        for future in as_completed(futures):
            name = futures[future]
            try:
                future.result()
                status[name] = "ok"
            except Exception as exc:
                status[name] = "failed"
                failed.add(name)
                log_startup_error("warmup", exc)
    log_info(
        "warmup",
        call_id=new_call_id(),
        stage="warmup",
        decision=status["decision"],
        llm=status["llm"],
        latency_ms=round((time.perf_counter() - started) * 1000, 1),
    )
    return failed


def warmup_warning(failed: set[str]) -> str | None:
    if failed >= {"decision", "llm"}:
        return WARMUP_ALL_WARNING
    if "decision" in failed:
        return WARMUP_DECISION_WARNING
    if "llm" in failed:
        return WARMUP_LLM_WARNING
    return None


def main() -> None:
    configure_stdio()
    load_dotenv(override=False)
    configure_logging()
    try:
        runtime = build_runtime()
    except ConfigError as exc:
        log_startup_error("config", exc)
        raise SystemExit(f"启动失败：{exc}") from exc
    except FaqValidationError as exc:
        log_startup_error("faq", exc)
        raise SystemExit(f"启动失败：{exc}") from exc

    warning = warmup_warning(warm_up(runtime))
    if warning:
        print(warning)
    print("购物客服机器人已启动，输入 exit 退出。")
    while True:
        try:
            user_input = input("你：").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not user_input:
            continue
        if user_input.lower() in {"exit", "quit"}:
            break
        try:
            answer = handle_turn(
                user_input,
                runtime.context,
                runtime.router,
                runtime.registry,
                runtime.turn_logger,
                runtime.max_turn_seconds,
            )
        except Exception as exc:
            print(f"客服：暂时无法完成这次查询，请稍后再试。（{type(exc).__name__}）")
            continue
        print(f"客服：{safe_terminal(answer)}")


if __name__ == "__main__":
    main()
