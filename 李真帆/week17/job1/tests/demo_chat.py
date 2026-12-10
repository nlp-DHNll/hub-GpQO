import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shopping_bot.pipeline import handle_turn  # noqa: E402

CONVERSATIONS = [
    ("售前多轮", ["这款洗衣机支持烘干吗？", "那现在买有什么优惠？"]),
    ("物流多轮", ["我的订单什么时候发货？", "大概几天能到？"]),
    ("退换货", ["不合适想退货，怎么操作？"]),
    ("售后", ["咖啡机不出水了怎么办？"]),
    ("非购物", ["今天天气怎么样？"]),
    ("跨类型多轮", ["这款手机有什么优惠？", "好，那下单后如果不合适能退吗？", "退款多久到账？"]),
]


def main() -> None:
    lines = [
        "# 全流程演示记录",
        "",
        f"运行时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
    ]
    for name, questions in CONVERSATIONS:
        lines.append(f"\n## {name}\n")
        history: list[dict] = []
        for q in questions:
            turn = handle_turn(q, history)
            lines.append(f"**用户**：{q}\n")
            lines.append(f"**路由**：`{turn.trace}`\n")
            lines.append(f"**{turn.tag}**：{turn.content}\n")
            history.append({"role": "user", "content": q})
            history.append({"role": "assistant", "content": turn.content})
    out = Path(__file__).resolve().parents[1] / "output" / "demo_transcript.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"演示记录已写入 {out}")


if __name__ == "__main__":
    main()
