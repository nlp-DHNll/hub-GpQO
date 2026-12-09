"""订单查询工具。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from shopbot.tools.registry import ToolSpec, ToolRegistry


class OrderArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(
        min_length=1,
        description="用户明确提供的订单号；用户未提供时不要调用工具，先追问",
    )


class OrderResult(BaseModel):
    order_id: str
    status: str
    item: str
    updated_at: str


_ORDERS: dict[str, dict[str, str]] = {
    "20241201001": {
        "status": "已发货",
        "item": "降噪蓝牙耳机",
        "updated_at": "2026-12-05 10:00",
    },
    "20241201002": {
        "status": "待付款",
        "item": "机械键盘",
        "updated_at": "2026-12-06 09:30",
    },
}


def query_order(args: OrderArgs) -> OrderResult | dict[str, Any]:
    record = _ORDERS.get(args.order_id)
    if record is None:
        return {"error": "order_not_found", "order_id": args.order_id}
    return OrderResult(order_id=args.order_id, **record)


ORDER_TOOL = ToolSpec(
    name="query_order",
    description="查询指定订单号的当前状态、商品与更新时间",
    args_model=OrderArgs,
    handler=query_order,
)


def main() -> None:
    registry = ToolRegistry([ORDER_TOOL])
    print(registry.execute("query_order", {"order_id": "20241201001"}))
    print(registry.execute("query_order", {"order_id": "missing"}))


if __name__ == "__main__":
    main()
