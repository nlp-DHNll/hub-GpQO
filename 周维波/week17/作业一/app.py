"""购物客服机器人入口。

用法：
    python -m shopping.app              # 真实调用（需 DASHSCOPE_API_KEY）
    python -m shopping.app --mock       # 离线演示，用规则模拟 Jev + 模板回复
    python -m shopping.app --demo       # 跑一批样例问题后退出
"""

from __future__ import annotations

import argparse
import sys

from common.qwen import QwenClient
from shopping.agents import build_agents
from shopping.router import OUT_OF_SCOPE_REPLY, build_router

DEMO_CASES = [
    "你好，这件羽绒服 L 码我 175 能穿吗？",
    "订单 20261209001 快递到哪了，等了好几天了",
    "订单 20261205007 的锅用了两天就不粘了，能退吗？",
    "我要退货，这锅不想要了",
    "帮我写一段 Python 快速排序",
    "今天成都天气怎么样",
]


def answer_once(router, agents, text: str, verbose: bool = True) -> str:
    route = router.route(text)

    if not route.ok:
        if verbose:
            print(f"  路由：out_of_scope（{route.detail}）")
        return OUT_OF_SCOPE_REPLY

    agent = agents[route.category]
    if verbose:
        print(f"  路由：{route.category} / 目标 {route.goal} / 严重度 {route.severity:.1f} "
              f"/ 置信度 {route.confidence:.2f}")
        print(f"  处理：{agent.spec.name}")
    return agent.reply(text, route)


def main() -> int:
    parser = argparse.ArgumentParser(description="Jev 路由 + 多 Agent 购物客服")
    parser.add_argument("--mock", action="store_true", help="离线模式，不调用云端模型")
    parser.add_argument("--demo", action="store_true", help="跑内置样例后退出")
    args = parser.parse_args()

    qwen = None if args.mock else QwenClient()
    router = build_router(mock=args.mock)
    agents = build_agents(qwen)

    if args.demo:
        for case in DEMO_CASES:
            print(f"\n用户：{case}")
            print("客服：" + answer_once(router, agents, case))
        return 0

    print("购物客服已就绪（输入 exit 退出）")
    while True:
        try:
            text = input("\n用户：").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if text.lower() in {"exit", "quit", "q"}:
            break
        if not text:
            continue
        print("客服：" + answer_once(router, agents, text))
    return 0


if __name__ == "__main__":
    sys.exit(main())