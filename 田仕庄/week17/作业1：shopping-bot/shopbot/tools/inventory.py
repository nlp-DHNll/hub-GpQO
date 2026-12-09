"""库存与补货工具；数据源为演示用内存表，接入真实后端时替换查询函数。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from shopbot.tools.registry import ToolSpec, ToolRegistry


class SkuArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: str = Field(
        min_length=1,
        description="用户明确提供的商品 SKU；用户未提供时不要调用工具，先追问",
    )


class InventoryResult(BaseModel):
    sku: str
    name: str
    in_stock: bool
    quantity: int


class RestockResult(BaseModel):
    sku: str
    name: str
    restock_eta: str | None
    on_order: bool


_INVENTORY: dict[str, dict[str, Any]] = {
    "SKU-1001": {"name": "降噪蓝牙耳机", "quantity": 32},
    "SKU-1002": {"name": "机械键盘", "quantity": 0},
}
_RESTOCK: dict[str, str] = {"SKU-1002": "2026-12-15"}


def check_inventory(args: SkuArgs) -> InventoryResult | dict[str, Any]:
    record = _INVENTORY.get(args.sku)
    if record is None:
        return {"error": "sku_not_found", "sku": args.sku}
    return InventoryResult(
        sku=args.sku,
        name=record["name"],
        in_stock=record["quantity"] > 0,
        quantity=record["quantity"],
    )


def check_restock(args: SkuArgs) -> RestockResult | dict[str, Any]:
    record = _INVENTORY.get(args.sku)
    if record is None:
        return {"error": "sku_not_found", "sku": args.sku}
    eta = _RESTOCK.get(args.sku)
    return RestockResult(
        sku=args.sku,
        name=record["name"],
        restock_eta=eta,
        on_order=eta is not None,
    )


INVENTORY_TOOL = ToolSpec(
    name="check_inventory",
    description="查询指定 SKU 的实时库存数量与是否有货",
    args_model=SkuArgs,
    handler=check_inventory,
)

RESTOCK_TOOL = ToolSpec(
    name="check_restock",
    description="查询指定 SKU 是否有在途补货及预计到货日期",
    args_model=SkuArgs,
    handler=check_restock,
)


def main() -> None:
    registry = ToolRegistry([INVENTORY_TOOL, RESTOCK_TOOL])
    print(registry.execute("check_inventory", {"sku": "SKU-1001"}))
    print(registry.execute("check_restock", {"sku": "SKU-1002"}))
    print(registry.execute("check_inventory", {"sku": "SKU-9999"}))


if __name__ == "__main__":
    main()
