"""工具注册表：暴露 OpenAI function schema，统一参数校验与失败归因。"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from shopbot.config.schema import INTENT_NAMES, Intent
from shopbot.utils.log import log_error, log_info, new_call_id


ToolHandler = Callable[[BaseModel], BaseModel | dict[str, Any]]


class SessionScope(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    order_ids: frozenset[str] = frozenset()


def _guard_order_access(handler: ToolHandler, scope: SessionScope) -> ToolHandler:
    def guarded(args: BaseModel) -> BaseModel | dict[str, Any]:
        order_id = getattr(args, "order_id", None)
        # 越权与不存在统一返回同一错误，避免泄露订单是否存在
        if order_id is not None and order_id not in scope.order_ids:
            return {"error": "order_not_found", "order_id": order_id}
        return handler(args)

    return guarded


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    args_model: type[BaseModel]
    handler: ToolHandler


class ToolRegistry:
    def __init__(self, tools: Iterable[ToolSpec]) -> None:
        self._tools = {tool.name: tool for tool in tools}

    def schemas(self) -> list[dict[str, Any]]:
        return [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.args_model.model_json_schema(),
                },
            }
            for tool in self._tools.values()
        ]

    def execute(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        call_id = new_call_id()
        started = time.perf_counter()
        tool = self._tools.get(name)
        if tool is None:
            log_error(
                "tool",
                KeyError(name),
                call_id=call_id,
                retryable=False,
                error_code="unknown_tool",
            )
            return {"error": "unknown_tool", "tool": name}
        try:
            args = tool.args_model.model_validate(arguments)
        except ValidationError as exc:
            log_error(
                "tool",
                exc,
                call_id=call_id,
                retryable=False,
                error_code="invalid_arguments",
            )
            return {"error": "invalid_arguments", "detail": exc.errors(include_url=False)}
        try:
            result = tool.handler(args)
        except Exception as exc:
            log_error(
                "tool",
                exc,
                call_id=call_id,
                retryable=False,
                error_code="data_source_unavailable",
            )
            return {"error": "data_source_unavailable"}
        log_info(
            "tool_call",
            call_id=call_id,
            stage="tool",
            tool=name,
            latency_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        if isinstance(result, BaseModel):
            return result.model_dump()
        return result


def build_tool_registries(scope: SessionScope) -> dict[Intent, ToolRegistry]:
    from shopbot.tools.inventory import INVENTORY_TOOL, RESTOCK_TOOL
    from shopbot.tools.logistics import LOGISTICS_TOOL
    from shopbot.tools.order import ORDER_TOOL
    from shopbot.tools.ticket import TICKET_TOOL
    from shopbot.tools.warranty import WARRANTY_TOOL

    def scoped(spec: ToolSpec) -> ToolSpec:
        return ToolSpec(
            spec.name,
            spec.description,
            spec.args_model,
            _guard_order_access(spec.handler, scope),
        )

    registries: dict[Intent, ToolRegistry] = {
        "presale": ToolRegistry([scoped(INVENTORY_TOOL), scoped(RESTOCK_TOOL)]),
        "aftersale": ToolRegistry([scoped(ORDER_TOOL), scoped(TICKET_TOOL), scoped(WARRANTY_TOOL)]),
        "logistics": ToolRegistry([scoped(LOGISTICS_TOOL)]),
        "return": ToolRegistry([]),
    }
    missing = set(INTENT_NAMES) - set(registries)
    if missing:
        raise ValueError(f"未配置工具注册表：{sorted(missing)}")
    return registries


def main() -> None:
    registries = build_tool_registries(SessionScope(order_ids=frozenset({"20241201001"})))
    for intent, registry in registries.items():
        print(f"{intent}: {[s['function']['name'] for s in registry.schemas()]}")
    print(registries["presale"].execute("check_inventory", {"sku": "SKU-1001"}))


if __name__ == "__main__":
    main()
