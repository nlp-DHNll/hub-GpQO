# week17 作业一 · 购物客服对话机器人

> **作业原文**：基于 jev（阿里云云端）构建如下的对话机器人——用户可以输入购物相关的提问，如果提问不是购物相关的，则回答不知道；如果提问购物相关，需要判断为售前 / 售后 / 物流 / 退换货类型；为每个购物提问的类型单独定义 Agent 进行回复。
>
> **接口**：<https://platform.qianwenai.com/docs/api-reference/decision-model-api>

"jev" 即千问AI平台的**决策模型** `decision-model`（TypeSafe System One）：一次请求携带业务 `state` 与若干 typed 问题（`choice` / `noul` / `score`），返回选项、概率分布与置信度，**不生成文本**。本项目用它做路由，回复由四个 LangGraph Agent 节点生成。

- 设计文档：[design.md](design.md)
- 实施计划：[plan.md](plan.md)

## 架构

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	router(router)
	unknown(unknown)
	clarify(clarify)
	presale_agent(presale_agent)
	aftersale_agent(aftersale_agent)
	logistics_agent(logistics_agent)
	return_exchange_agent(return_exchange_agent)
	__end__([<p>__end__</p>]):::last
	__start__ --> router;
	router -.-> __end__;
	router -.-> aftersale_agent;
	router -.-> clarify;
	router -.-> logistics_agent;
	router -.-> presale_agent;
	router -.-> return_exchange_agent;
	router -.-> unknown;
	aftersale_agent --> __end__;
	clarify --> __end__;
	logistics_agent --> __end__;
	presale_agent --> __end__;
	return_exchange_agent --> __end__;
	unknown --> __end__;
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc
```

| 节点 | 职责 |
|---|---|
| `router` | 调 JEV，一次前向回答两个问题：是否购物相关（`noul`）、四分类（`choice`） |
| `presale_agent` | 售前客服 Agent：推荐、参数对比、价格优惠、下单流程 |
| `aftersale_agent` | 售后客服 Agent：质量问题、故障排查、维修保修、投诉安抚 |
| `logistics_agent` | 物流客服 Agent：发货时间、快递进度、配送时效、收货签收 |
| `return_exchange_agent` | 退换货客服 Agent：退货 / 换货 / 退款政策与流程 |
| `clarify` | 购物相关但类别不明 → 固定话术请用户说明类别 |
| `unknown` | 非购物相关 → 固定话术"不知道"（不调 LLM） |

四个 Agent 在 `backend/graph.py` 的 `AGENTS` 中各自单独定义（类别键、显示名、各自的 system prompt），末尾共用同一段回答规则。

## JEV 路由

`backend/jev_client.py` 向 `JEV_URL`（默认 `https://maas.qianwenaiapi.com/compatible-mode/v1/systemone`）发一次请求，同时问两个问题：

```json
{
  "model": "decision-model",
  "state": { "user_question": "我上周买的耳机什么时候能到？" },
  "questions": {
    "is_shopping": { "type": "noul", "instructions": "用户的问题是否与购物相关？……" },
    "category": {
      "type": "choice",
      "instructions": "若与购物相关，用户的问题属于哪一类？按问题的主要意图判断。",
      "criteria": {
        "presale": "售前：商品推荐、参数对比、价格优惠、下单前的咨询",
        "aftersale": "售后：商品质量问题、使用故障、维修、投诉",
        "logistics": "物流：发货进度、快递到哪了、配送时间、收货",
        "return_exchange": "退换货：退货、换货、退款进度与政策",
        "other": "其他或无法判断"
      }
    }
  }
}
```

| 条件（按顺序判断） | 去向 |
|---|---|
| `is_shopping < 0.5` | `unknown` |
| `category == "other"` 或 `confidence < 0.5` | `clarify` |
| `category` 为四类之一 | 同名 Agent 节点 |

JEV 调用失败（网络错误 / 超时 / 5xx 重试一次，4xx 不重试）时返回 `error` 事件，**不用 LLM 兜底分类**。

## SSE 协议

`POST /api/chat`，请求体 `{"question": "…"}`（1–500 字），响应 `text/event-stream`：

| event | data | 时机 |
|---|---|---|
| `route` | `{is_shopping, category, confidence, probabilities, latency_ms, input_tokens, target}` | JEV 返回后，一定早于 `agent` |
| `agent` | `{node, name, category}` | 进入回复节点 |
| `token` | `{text}` | 回复增量 |
| `done` | `{}` | 流结束，无论成败 |
| `error` | `{message}` | JEV / LLM 失败或内部异常 |

`GET /api/health` 返回 `{"status": "ok", "mock": true|false}`。

## 运行

依赖：后端用 conda 环境 py312（见 `requirements.txt`，均已安装）；前端 Vue 3.5 + element-plus + Vite 6，包管理用 pnpm（node 20）。

配置：可把 `.env.example` 复制为 `.env` 填写，也可以沿用上级 `邓帅/.env`——后端从 `backend/` 逐级向上合并每一级 `.env`（近的覆盖远的，进程环境变量优先）。JEV 的密钥取 `DASHSCOPE_API_KEY`，没有则回退 `API_KEY`。

注意：`BASE_MODEL` 必须是端点上实际存在的模型 ID（大小写敏感，可用 `GET {BASE_URL}/models` 查询）。上级 `邓帅/.env` 里写的 `qwen3.8-Flash` 因大小写不存在（404 `Model not exist`），本机已在 `作业一/.env`（不入库）写一行 `BASE_MODEL=qwen3.8-flash` 覆盖；换一台机器运行时请照样在 `作业一/.env` 里写上有效的模型 ID。

**方式一：前后端分开（开发）**

```bash
# 终端 1 —— 后端（8000 常被占用，固定用 8001）
cd 邓帅/week17/作业一
/opt/miniconda3/envs/py312/bin/python -m uvicorn main:create_app --factory --app-dir backend --port 8001

# 终端 2 —— 前端 dev server（/api 代理到 8001）
cd 邓帅/week17/作业一/frontend
PATH=~/.nvs/default/bin:$PATH pnpm install
PATH=~/.nvs/default/bin:$PATH pnpm dev
# 浏览器打开 http://localhost:5173
```

**方式二：只起后端**

```bash
cd 邓帅/week17/作业一/frontend
PATH=~/.nvs/default/bin:$PATH pnpm install && PATH=~/.nvs/default/bin:$PATH pnpm build
cd ..
/opt/miniconda3/envs/py312/bin/python -m uvicorn main:create_app --factory --app-dir backend --port 8001
# 浏览器打开 http://127.0.0.1:8001
```

**演示模式**（不调用任何模型、不产生费用）：启动时加 `MOCK_MODE=1`，后端换用关键词规则的假 JEV 与固定话术的假 LLM，页面右上角显示"演示模式"标记。

```bash
MOCK_MODE=1 /opt/miniconda3/envs/py312/bin/python -m uvicorn main:create_app --factory --app-dir backend --port 8001
curl -N -X POST localhost:8001/api/chat -H 'Content-Type: application/json' \
  -d '{"question":"我昨天下单的鞋子什么时候能发货？"}'
```

## 测试

全部离线（假 JEV / 假 LLM 客户端），不产生费用：

```bash
cd 邓帅/week17/作业一
/opt/miniconda3/envs/py312/bin/python -m pytest backend -q     # 33 passed
/opt/miniconda3/envs/py312/bin/python -m ruff check backend     # All checks passed!
cd frontend && PATH=~/.nvs/default/bin:$PATH pnpm build
```

| 测试文件 | 覆盖 |
|---|---|
| `test_config.py` | `.env` 逐级合并（近的覆盖远的、空值不遮蔽）、取值优先级、`MOCK_MODE` 真值 |
| `test_jev_client.py` | 请求体（`state` + 两个问题）、响应解析、4xx 不重试、5xx / 网络错误重试一次 |
| `test_llm_client.py` | 只取 `delta.content`，忽略 `reasoning_content` 与空块 |
| `test_graph.py` | 四类各路由到对应 Agent、`clarify`（含低置信度）、`unknown`（不调 LLM）、JEV 失败、LLM 失败 |
| `test_api.py` | SSE 事件序列、输入裁剪与 422、`/api/health`、非演示模式缺凭据时启动即报错 |

## 截图

真实运行（非演示模式，2026-12-10，回复模型 `qwen3.8-flash`）的截图：

| 文件 | 场景 | 实测路由 |
|---|---|---|
| `screenshots/01-售前.png` | "想买一款 500 元以内的蓝牙耳机，有什么推荐？" → 售前客服 Agent | 售前 · 置信度 1.00 · 154 ms |
| `screenshots/02-售后.png` | "刚买的电饭煲按键失灵了，怎么办？" → 售后客服 Agent | 售后 · 置信度 1.00 · 86 ms |
| `screenshots/03-物流.png` | "我昨天下单的鞋子什么时候能发货？" → 物流客服 Agent | 物流 · 置信度 1.00 · 150 ms |
| `screenshots/04-退换货.png` | "买了七天的外套想退货，怎么申请？" → 退换货客服 Agent | 退换货 · 置信度 1.00 · 86 ms |
| `screenshots/05-不知道.png` | "今天天气怎么样？" → 非购物，回答"不知道" | 非购物 · 相关度 0.00 · 140 ms |

## 设计取舍

- **单轮**：每条消息独立路由与回复，不带对话历史；路由依据当前消息，最可解释。
- **决策与生成分离**：JEV 只做判断不生成文本；唯一生成文本的地方是四个 Agent 节点。JEV 不可用时明确报错，不用 LLM 替代判断。
- **图只接收注入的客户端**：`build_graph(jev, llm)` 不读环境变量，这是"开发测试零真实请求"的结构保证。
- **纯文本回复**：Agent 被要求不使用 Markdown，前端按纯文本渲染，不引入 marked。
- 与作业二共用同一 JEV 端点与配置名（`JEV_URL` / `JEV_MODEL`，密钥 `DASHSCOPE_API_KEY` 回退 `API_KEY`）。

