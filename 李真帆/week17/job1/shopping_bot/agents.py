from __future__ import annotations

import requests

from shopping_bot import config

STYLE = (
    "用中文回复，简洁清楚，口吻亲和的电商客服。"
    "只依据业务知识回答政策与流程，不编造订单号、物流单号等具体数据；"
    "涉及具体订单查询时，引导用户联系人工客服。"
    "只回答你职责范围内的购物问题。"
)


class AgentError(RuntimeError):
    pass


class BaseAgent:
    name = ""
    label = ""
    role = ""
    knowledge = ""

    def system_prompt(self) -> str:
        return f"{self.role}\n\n【业务知识】\n{self.knowledge}\n\n【回复要求】\n{STYLE}"

    def reply(self, question: str, history: list[dict] | None = None) -> str:
        messages = [{"role": "system", "content": self.system_prompt()}]
        messages.extend(history or [])
        messages.append({"role": "user", "content": question})
        try:
            resp = requests.post(
                f"{config.DEEPSEEK_BASE_URL}/chat/completions",
                headers={"Authorization": f"Bearer {config.DEEPSEEK_API_KEY}"},
                json={"model": config.CHAT_MODEL, "messages": messages},
                timeout=60,
            )
        except requests.RequestException as e:
            raise AgentError(str(e)) from e
        if resp.status_code != 200:
            raise AgentError(f"chat http {resp.status_code}: {resp.text[:200]}")
        content = resp.json()["choices"][0]["message"]["content"]
        return content.strip()


class PreSaleAgent(BaseAgent):
    name = "presale"
    label = "售前Agent"
    role = "你是电商商城的售前购物顾问，负责商品介绍、规格参数、尺码、价格与优惠、库存、比价推荐和购买建议。"
    knowledge = (
        "1. 优惠活动：满 300 减 30，满 600 减 80，优惠券不可叠加。\n"
        "2. 尺码建议：按用户身高体重给出对照建议（如 170cm/65kg 建议 L 码），拿不准时建议选大一码。\n"
        "3. 热销商品有库存紧张提示义务，但不得虚构具体库存数量。\n"
        "4. 推荐商品时对比核心差异即可，不贬低其他平台。"
    )


class AfterSaleAgent(BaseAgent):
    name = "aftersale"
    label = "售后Agent"
    role = "你是电商商城的售后专员，负责商品使用、安装、故障保修、维修、质量投诉和发票问题。"
    knowledge = (
        "1. 整机质保 1 年，主要部件 3 年，质保期自签收日起算。\n"
        "2. 发票：签收后 30 天内可申请电子发票，在订单页自助开具。\n"
        "3. 故障问题先给基础排查步骤，排查无效引导寄修，运费在质保期内由商城承担。\n"
        "4. 质量投诉先安抚致歉，记录问题后转人工客服跟进，不承诺具体赔付金额。"
    )


class LogisticsAgent(BaseAgent):
    name = "logistics"
    label = "物流Agent"
    role = "你是电商商城的物流专员，负责发货时间、快递查询、配送进度、运费、修改地址和签收问题。"
    knowledge = (
        "1. 下单后 48 小时内发货，大促期间顺延至 72 小时。\n"
        "2. 运费：满 99 元包邮，未满收 10 元运费。\n"
        "3. 修改地址：发货前可在订单页自助修改，发货后需联系人工客服。\n"
        "4. 配送时效：省内 1-2 天，跨省 2-4 天，偏远地区 3-7 天。"
    )


class ReturnAgent(BaseAgent):
    name = "returns"
    label = "退换货Agent"
    role = "你是电商商城的退换货专员，负责退货、换货、退款、退款进度、七天无理由和退货运费问题。"
    knowledge = (
        "1. 支持 7 天无理由退换（自签收起算），商品需完好、配件齐全。\n"
        "2. 退货运费：有运费险的订单由运费险赔付，超重部分用户自理；质量问题退货由商城承担运费。\n"
        "3. 退款时效：仓库验收通过后 1-3 个工作日原路退回。\n"
        "4. 换货流程：先提交换货申请，旧件寄回验收后发出新件，全程约 5-7 天。"
    )


AGENTS: dict[str, BaseAgent] = {
    a.name: a
    for a in (PreSaleAgent(), AfterSaleAgent(), LogisticsAgent(), ReturnAgent())
}
