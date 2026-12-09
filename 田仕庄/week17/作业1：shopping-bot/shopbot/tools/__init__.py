"""工具层：每类意图一个 ToolRegistry，统一 schemas/execute 协议。"""

from __future__ import annotations


def main() -> None:
    from shopbot.tools.registry import SessionScope, build_tool_registries

    for intent, registry in build_tool_registries(SessionScope()).items():
        print(f"{intent}: {len(registry.schemas())} tools")


if __name__ == "__main__":
    main()
