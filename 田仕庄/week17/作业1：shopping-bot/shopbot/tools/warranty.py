"""保修政策查询工具。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from shopbot.tools.registry import ToolSpec, ToolRegistry


class WarrantyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: str = Field(
        min_length=1,
        description="用户明确提供的商品 SKU；用户未提供时不要调用工具，先追问",
    )


class WarrantyResult(BaseModel):
    sku: str
    policy: str
    valid_until: str


_WARRANTY: dict[str, dict[str, str]] = {
    "SKU-1001": {"policy": "整机保修 12 个月", "valid_until": "2027-01-01"},
    "SKU-1002": {"policy": "整机保修 24 个月", "valid_until": "2028-01-01"},
}


def check_warranty(args: WarrantyArgs) -> WarrantyResult | dict[str, Any]:
    record = _WARRANTY.get(args.sku)
    if record is None:
        return {"error": "sku_not_found", "sku": args.sku}
    return WarrantyResult(sku=args.sku, **record)


WARRANTY_TOOL = ToolSpec(
    name="check_warranty",
    description="查询指定 SKU 的保修政策与有效期",
    args_model=WarrantyArgs,
    handler=check_warranty,
)


def main() -> None:
    registry = ToolRegistry([WARRANTY_TOOL])
    print(registry.execute("check_warranty", {"sku": "SKU-1002"}))
    print(registry.execute("check_warranty", {"sku": "SKU-9999"}))


if __name__ == "__main__":
    main()
