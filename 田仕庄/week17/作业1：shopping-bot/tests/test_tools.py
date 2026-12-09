"""工具层：schema/execute 协议、各工具成功与未命中分支、失败归因。"""

from __future__ import annotations

import importlib

import pytest
from pydantic import BaseModel, ConfigDict, ValidationError

from shopbot.config.schema import INTENT_NAMES
from shopbot.tools import inventory, logistics, order, registry as registry_mod, ticket, warranty

ToolRegistry = registry_mod.ToolRegistry
ToolSpec = registry_mod.ToolSpec
SessionScope = registry_mod.SessionScope


class EmptyArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DictResultArgs(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _raise(_: BaseModel) -> dict:
    raise RuntimeError("backend down")


def _return_dict(_: BaseModel) -> dict:
    return {"ok": True}


def test_schemas_expose_openai_function_shape() -> None:
    registry = ToolRegistry([inventory.INVENTORY_TOOL, inventory.RESTOCK_TOOL])

    schemas = registry.schemas()

    assert [schema["function"]["name"] for schema in schemas] == ["check_inventory", "check_restock"]
    assert all(schema["type"] == "function" for schema in schemas)
    assert schemas[0]["function"]["parameters"]["required"] == ["sku"]


def test_unknown_tool_returns_error() -> None:
    assert ToolRegistry([]).execute("nope", {}) == {"error": "unknown_tool", "tool": "nope"}


def test_invalid_arguments_returns_detail() -> None:
    registry = ToolRegistry([inventory.INVENTORY_TOOL])

    result = registry.execute("check_inventory", {})

    assert result["error"] == "invalid_arguments"
    assert result["detail"][0]["type"] == "missing"


def test_handler_exception_maps_to_data_source_unavailable() -> None:
    registry = ToolRegistry([ToolSpec(name="boom", description="x", args_model=EmptyArgs, handler=_raise)])

    assert registry.execute("boom", {}) == {"error": "data_source_unavailable"}


def test_handler_dict_result_passes_through() -> None:
    registry = ToolRegistry([ToolSpec(name="dict", description="x", args_model=DictResultArgs, handler=_return_dict)])

    assert registry.execute("dict", {}) == {"ok": True}


def test_handler_model_result_is_dumped() -> None:
    registry = ToolRegistry([inventory.INVENTORY_TOOL])

    result = registry.execute("check_inventory", {"sku": "SKU-1001"})

    assert isinstance(result, dict)
    assert result["name"] == "降噪蓝牙耳机"
    assert result["in_stock"] is True
    assert result["quantity"] == 32


@pytest.mark.parametrize(
    ("sku", "expected"),
    [
        ("SKU-1002", {"in_stock": False, "quantity": 0}),
        ("SKU-9999", {"error": "sku_not_found", "sku": "SKU-9999"}),
    ],
)
def test_check_inventory_branches(sku: str, expected: dict) -> None:
    result = inventory.check_inventory(inventory.SkuArgs(sku=sku))

    actual = result if isinstance(result, dict) else result.model_dump()
    for key, value in expected.items():
        assert actual[key] == value


@pytest.mark.parametrize(
    ("sku", "restock_eta", "on_order"),
    [("SKU-1002", "2026-12-15", True), ("SKU-1001", None, False)],
)
def test_check_restock_branches(sku: str, restock_eta: str | None, on_order: bool) -> None:
    result = inventory.check_restock(inventory.SkuArgs(sku=sku))

    assert result.restock_eta == restock_eta
    assert result.on_order is on_order


def test_check_restock_unknown_sku() -> None:
    assert inventory.check_restock(inventory.SkuArgs(sku="SKU-0")) == {"error": "sku_not_found", "sku": "SKU-0"}


def test_query_order_found_and_missing() -> None:
    found = order.query_order(order.OrderArgs(order_id="20241201001"))
    missing = order.query_order(order.OrderArgs(order_id="missing"))

    assert found.status == "已发货"
    assert found.updated_at == "2026-12-05 10:00"
    assert missing == {"error": "order_not_found", "order_id": "missing"}


def test_create_ticket_assigns_incrementing_ids() -> None:
    first = ticket.create_ticket(ticket.TicketArgs(order_id="20241201001", issue="无声"))
    second = ticket.create_ticket(
        ticket.TicketArgs(order_id="20241201001", issue="无声", contact="13800000000")
    )

    assert first.ticket_id.startswith("T")
    assert len(first.ticket_id) == 7
    assert first.ticket_id != second.ticket_id
    assert first.status == "created"


def test_create_ticket_requires_issue() -> None:
    with pytest.raises(ValidationError):
        ticket.TicketArgs(order_id="20241201001")


def test_check_warranty_found_and_missing() -> None:
    found = warranty.check_warranty(warranty.WarrantyArgs(sku="SKU-1002"))
    missing = warranty.check_warranty(warranty.WarrantyArgs(sku="SKU-0"))

    assert found.policy == "整机保修 24 个月"
    assert found.valid_until == "2028-01-01"
    assert missing == {"error": "sku_not_found", "sku": "SKU-0"}


def test_query_logistics_found_and_missing() -> None:
    found = logistics.query_logistics(logistics.LogisticsArgs(order_id="20241201001"))
    missing = logistics.query_logistics(logistics.LogisticsArgs(order_id="missing"))

    assert found.carrier == "顺丰"
    assert found.tracking_no == "SF1234567890"
    assert missing == {"error": "order_not_found", "order_id": "missing"}


def test_build_tool_registries_maps_intents() -> None:
    registries = registry_mod.build_tool_registries(SessionScope())

    assert set(registries) == set(INTENT_NAMES)
    assert [s["function"]["name"] for s in registries["presale"].schemas()] == [
        "check_inventory",
        "check_restock",
    ]
    assert registries["return"].schemas() == []


def test_scoped_registry_allows_only_session_orders() -> None:
    registries = registry_mod.build_tool_registries(
        SessionScope(order_ids=frozenset({"20241201001"}))
    )

    allowed = registries["logistics"].execute(
        "query_logistics", {"order_id": "20241201001"}
    )
    denied = registries["logistics"].execute(
        "query_logistics", {"order_id": "20241201002"}
    )
    denied_order = registries["aftersale"].execute(
        "query_order", {"order_id": "20241201002"}
    )

    assert allowed["carrier"] == "顺丰"
    assert denied == {"error": "order_not_found", "order_id": "20241201002"}
    assert denied_order == {"error": "order_not_found", "order_id": "20241201002"}


def test_identifier_fields_require_user_provided_values() -> None:
    registries = registry_mod.build_tool_registries(SessionScope())

    for registry in registries.values():
        for schema in registry.schemas():
            properties = schema["function"]["parameters"].get("properties", {})
            for field in ("order_id", "sku"):
                if field not in properties:
                    continue
                description = properties[field]["description"]
                assert "用户明确提供" in description
                assert "先追问" in description


def test_empty_scope_denies_all_order_lookups() -> None:
    registries = registry_mod.build_tool_registries(SessionScope())

    result = registries["logistics"].execute(
        "query_logistics", {"order_id": "20241201001"}
    )

    assert result == {"error": "order_not_found", "order_id": "20241201001"}


@pytest.mark.parametrize(
    "module_name",
    [
        "shopbot.tools",
        "shopbot.tools.inventory",
        "shopbot.tools.logistics",
        "shopbot.tools.order",
        "shopbot.tools.registry",
        "shopbot.tools.ticket",
        "shopbot.tools.warranty",
    ],
)
def test_module_demo_main_runs(module_name: str, capsys: pytest.CaptureFixture[str]) -> None:
    module = importlib.import_module(module_name)

    module.main()

    assert capsys.readouterr().out


def main() -> None:
    raise SystemExit(pytest.main([__file__, "-v"]))


if __name__ == "__main__":
    main()
