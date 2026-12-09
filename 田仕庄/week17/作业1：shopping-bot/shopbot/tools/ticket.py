"""售后工单创建工具。"""

from __future__ import annotations

from itertools import count

from pydantic import BaseModel, ConfigDict, Field

from shopbot.tools.registry import ToolSpec, ToolRegistry


class TicketArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_id: str = Field(
        min_length=1,
        description="用户明确提供的订单号；用户未提供时不要调用工具，先追问",
    )
    issue: str = Field(min_length=1, description="问题描述")
    contact: str | None = Field(default=None, description="回访联系方式")


class TicketResult(BaseModel):
    ticket_id: str
    order_id: str
    status: str


_ticket_seq = count(1)


def create_ticket(args: TicketArgs) -> TicketResult:
    return TicketResult(
        ticket_id=f"T{next(_ticket_seq):06d}",
        order_id=args.order_id,
        status="created",
    )


TICKET_TOOL = ToolSpec(
    name="create_ticket",
    description="为指定订单创建售后工单，返回工单号",
    args_model=TicketArgs,
    handler=create_ticket,
)


def main() -> None:
    registry = ToolRegistry([TICKET_TOOL])
    print(
        registry.execute(
            "create_ticket",
            {"order_id": "20241201001", "issue": "耳机左声道无声"},
        )
    )
    print(registry.execute("create_ticket", {"order_id": ""}))


if __name__ == "__main__":
    main()
