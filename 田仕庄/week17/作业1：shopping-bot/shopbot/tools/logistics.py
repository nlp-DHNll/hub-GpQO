"""物流轨迹查询工具。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from shopbot.tools.registry import ToolSpec, ToolRegistry


class LogisticsArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(
        min_length=1,
        description="用户明确提供的订单号；用户未提供时不要调用工具，先追问",
    )


class LogisticsResult(BaseModel):
    order_id: str
    carrier: str
    tracking_no: str
    latest: str
    updated_at: str


_TRACKING: dict[str, dict[str, str]] = {
    "20241201001": {
        "carrier": "顺丰",
        "tracking_no": "SF1234567890",
        "latest": "快件已到达北京分拨中心",
        "updated_at": "2026-12-06 08:20",
    },
}


def query_logistics(args: LogisticsArgs) -> LogisticsResult | dict[str, Any]:
    record = _TRACKING.get(args.order_id)
    if record is None:
        return {"error": "order_not_found", "order_id": args.order_id}
    return LogisticsResult(order_id=args.order_id, **record)


LOGISTICS_TOOL = ToolSpec(
    name="query_logistics",
    description="查询指定订单的承运商、运单号与最新物流节点",
    args_model=LogisticsArgs,
    handler=query_logistics,
)


def main() -> None:
    registry = ToolRegistry([LOGISTICS_TOOL])
    print(registry.execute("query_logistics", {"order_id": "20241201001"}))
    print(registry.execute("query_logistics", {"order_id": "missing"}))


if __name__ == "__main__":
    main()
