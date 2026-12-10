import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shopping_bot.decision import decide  # noqa: E402
from shopping_bot.router import route  # noqa: E402

CASES = [
    # 非购物（6）
    {"q": "今天北京天气怎么样？", "expect": "unknown"},
    {"q": "帮我写一个Python快速排序函数。", "expect": "unknown"},
    {"q": "讲个笑话吧。", "expect": "unknown"},
    {"q": "地球到月球有多远？", "expect": "unknown"},
    {"q": "你是谁？", "expect": "unknown"},
    {"q": "帮我写一篇购物节的营销文案。", "expect": "unknown"},
    # 售前（4）
    {"q": "这款洗衣机支持烘干吗？", "expect": "presale"},
    {"q": "有没有3000元以内的手机推荐？", "expect": "presale"},
    {"q": "这件毛衣尺码怎么选？", "expect": "presale"},
    {"q": "现在买有什么优惠活动？", "expect": "presale"},
    # 售后（4）
    {"q": "咖啡机不出水了怎么办？", "expect": "aftersale"},
    {"q": "保修期是多久？", "expect": "aftersale"},
    {"q": "怎么开发票？", "expect": "aftersale"},
    {"q": "商品质量有问题想投诉。", "expect": "aftersale"},
    # 物流（4）
    {"q": "我的订单什么时候发货？", "expect": "logistics"},
    {"q": "快递现在到哪了？", "expect": "logistics"},
    {"q": "运费多少，满多少包邮？", "expect": "logistics"},
    {"q": "还没发货能改成公司地址吗？", "expect": "logistics"},
    # 退换货（4）
    {"q": "不合适想退货怎么操作？", "expect": "returns"},
    {"q": "退款多久到账？", "expect": "returns"},
    {"q": "换货的运费谁出？", "expect": "returns"},
    {"q": "可以七天无理由退货吗？", "expect": "returns"},
    # 混合意图（2，接受多答案）
    {"q": "我要退货，另外帮我查下物流到哪了。", "expect": ["returns", "logistics"]},
    {"q": "这款手机有什么优惠？买完之后如果不合适能退吗？", "expect": ["presale", "returns"]},
    # other 兜底（2）
    {"q": "在你们商城怎么注销账号？", "expect": "fallback"},
    {"q": "你们商城的会员积分怎么兑换礼品？", "expect": "fallback"},
]


def accepts(case) -> set[str]:
    e = case["expect"]
    return {e} if isinstance(e, str) else set(e)


def main() -> None:
    rows = []
    gate_ok = cat_ok = overall_ok = 0
    cat_total = 0
    for case in CASES:
        d = decide(case["q"])
        r = route(d)
        exp = accepts(case)
        expected_shopping = "unknown" not in exp
        gate_hit = d.is_shopping == expected_shopping
        if r.action == "agent":
            route_hit = r.agent in exp
            cat_hit = route_hit
        else:
            route_hit = r.action in exp
            cat_hit = None
        gate_ok += gate_hit
        if cat_hit is not None:
            cat_total += 1
            cat_ok += cat_hit
        overall_ok += route_hit
        rows.append((case["q"], "、".join(sorted(exp)), r.trace, gate_hit and route_hit))
        mark = "✓" if (gate_hit and route_hit) else "✗"
        print(f"[{mark}] {case['q']} -> {r.trace}")

    n = len(CASES)
    lines = [
        "# 路由评估报告",
        "",
        f"运行时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}　用例数：{n}",
        "",
        f"- 门禁准确率（是否购物）：{gate_ok}/{n} = {gate_ok / n:.1%}",
        f"- 四分类准确率（购物用例命中期望类）：{cat_ok}/{cat_total} = {cat_ok / cat_total:.1%}",
        f"- 整体路由正确率：{overall_ok}/{n} = {overall_ok / n:.1%}",
        "",
        "| 问题 | 期望 | 路由轨迹 | 判定 |",
        "|---|---|---|---|",
    ]
    for q, exp, trace, hit in rows:
        lines.append(f"| {q} | {exp} | {trace} | {'✓' if hit else '✗'} |")
    out = Path(__file__).resolve().parents[1] / "output" / "routing_report.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print(f"\n报告已写入 {out}")


if __name__ == "__main__":
    main()
