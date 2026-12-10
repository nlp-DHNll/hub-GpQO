# week17 作业一 · 购物客服对话机器人 设计文档

> JEV(阿里云千问AI平台决策模型)判断"是否购物相关 + 售前/售后/物流/退换货" → LangGraph 四个类型 Agent 分别回复;FastAPI SSE + Vue3 前端
>
> 状态:**已实施，真实验收通过（2026-12-10，5/5 场景，截图见 `screenshots/`）** · 2026-12-10

## 1. 作业需求与澄清结论

作业原文:

> 基于 jev(阿里云云端)构建如下的对话机器人:
> - 用户可以输入购物相关的提问,如果提问不是购物相关的,则回答不知道。
> - 用户如果是提问购物相关,需要判断为售前/售后/物流/退换货 类型
> - 为每个购物提问的类型单独定义Agent 进行回复
>
> https://platform.qianwenai.com/docs/api-reference/decision-model-api

需求澄清结论(与用户逐项确认):

| 决策点 | 结论 | 理由 |
|---|---|---|
| "jev" 指什么 | 千问AI平台**决策模型** `decision-model`(TypeSafe System One,`POST /compatible-mode/v1/systemone`) | 作业链接即此 API;作业二同名 `JEVClient` 用同一端点、同一环境变量名 |
| "是否购物相关"怎么判 | 同一次 JEV 请求里的 `noul` 问题(返回"是"的概率) | 决策模型一次前向、不生成文本,延迟与成本和输出长度无关 |
| 四分类怎么判 | 同一次 JEV 请求里的 `choice` 问题(presale / aftersale / logistics / return_exchange / other) | 官方支持一次请求携带多个 typed 问题;省一次调用 |
| Agent 框架 | **LangGraph**:router 节点 + 条件边 + 4 个 Agent 节点 + unknown / clarify 两个固定回复节点 | 用户选定;课程主线框架,路由是一张显式图 |
| 回复生成 | `.env` 的 `BASE_URL` / `BASE_MODEL`,OpenAI SDK 流式 | 项目 CLAUDE.md 统一约定;当前解析结果是 qwen3.8-flash(见 §10) |
| 界面 | **FastAPI + SSE + Vue3(Vite + element-plus)** | 用户选定;复用 week13 整壳与 SSE 解析器 |
| 会话 | **单轮**:每条消息独立路由、独立回复;不带对话历史、不用 checkpointer | 作业只要求"分类 → 对应 Agent 回复";按当前消息路由最可解释 |
| 非购物问题 | `unknown` 节点固定话术"不知道",不调 LLM | 需求原文;确定性、零成本 |
| 购物相关但分不清类别 | `clarify` 节点固定话术,请用户说明类别 | 用上决策模型给的置信度,不硬塞给某个 Agent |
| JEV 不可用 | 重试 1 次,仍失败则发 `error`;**不用 LLM 兜底分类** | 与作业二同一原则:决策模型的判断不由语言模型替代 |
| 开发与测试 | **全程离线**:假 JEV / LLM 客户端 + `MOCK_MODE`;真实运行与截图由用户执行 | 用户要求开发测试不发真实请求(按量计费) |
| 流程 | brainstorming → 本文档 → writing-plans → 实施 | 用户选定 |

## 2. 已验证事实(2026-12-09)

经用户同意,用环境里的 key 做了 4 次真实探测(此后开发测试不再发真实请求):

| 提问 | is_shopping | category | 置信度 | input token | 耗时 |
|---|---|---|---|---|---|
| 我上周买的耳机什么时候能到? | 1.000 | logistics | 1.00 | 270 | 91 ms |
| 这个充电宝用了三天就坏了,怎么申请退货? | 1.000 | return_exchange | 0.91 | 276 | 93 ms |
| 今天天气怎么样? | 0.000 | other | 1.00 | 262 | 137 ms |
| 帮我写一首关于秋天的诗 | 0.000 | other | 1.00 | 266 | 139 ms |

| 事实 | 结论 |
|---|---|
| key | 环境变量 `DASHSCOPE_API_KEY` 与 `.env` 的 `API_KEY` 是同一把 key,可直接调 JEV |
| 端点 | `POST https://maas.qianwenaiapi.com/compatible-mode/v1/systemone` 调通,路由 4/4 正确 |
| 成本与延迟 | 每次约 270 input token、90–140 ms |
| 模型版本 | `decision-model-preview` 2026-12-14 下线 → 固定用 `decision-model` |
| 运行环境 | py312 已装 openai 2.50 / langgraph 1.2.10(`get_stream_writer` 可用)/ fastapi 0.140 / sse-starlette 3.4.10 / python-dotenv / pytest / ruff;node 20.12 + pnpm 10.26 可用 |

## 3. 技术栈(py312 全部已装,零新依赖)

| 组件 | 选型 | 版本 | 备注 |
|---|---|---|---|
| JEV 客户端 | `urllib` 直连 `JEV_URL`,pydantic 校验响应 | — | 与作业二 `agent/base/jev_client.py` 同构 |
| LLM | openai SDK,`AsyncOpenAI` + `stream=True` | 2.50.0 | 项目 CLAUDE.md 约定的 `.env` 读法 |
| 编排 | langgraph `StateGraph`,`get_stream_writer()` 推 custom 事件 | 1.2.10 | week13 / week15 用过 |
| Web | FastAPI + uvicorn + sse-starlette `EventSourceResponse` | 0.140 / 0.40 / 3.4.10 | week13 同款 |
| 配置 | python-dotenv:从 `backend/` 逐级向上合并每级 `.env`(近的覆盖远的),进程环境变量最高(见 §10) | 1.2.2 | 项目 CLAUDE.md 约定的向上查找 + 作业二 `config.py` 的合并规则 |
| 测试 | pytest + ruff | 9.1.1 / 0.17.3 | 假客户端,零真实请求 |
| 前端 | Vue 3.5 + element-plus + Vite 6 | — | week13 整壳再次复用;回复是纯文本,不引入 marked |
| 包管理 | 后端 pip / 前端 pnpm(需 `PATH=~/.nvs/default/bin:$PATH` 用 node 20) | — | 沿用 week14/15 习惯 |

## 4. 架构总览

```
前端 5173(Vue3 + element-plus)
   │ POST /api/chat(SSE;vite proxy 转发到 8001)
   ▼
FastAPI 8001 ──▶ LangGraph(异步 astream,stream_mode="custom")
                    │
                    ▼
          ┌─ router 节点:JEV 一次前向、两个问题 ─┐
          │   is_shopping(noul)   是否购物相关     │
          │   category(choice)    四分类 + other  │
          └──────────────────┬────────────────────┘
                             │ 条件边 route_by_decision
     ┌──────────┬────────────┼────────────┬──────────────┬─────────────┐
     ▼          ▼            ▼            ▼              ▼             ▼
 presale     aftersale   logistics   return_exchange    clarify       unknown
 Agent       Agent       Agent       Agent           (固定话术,     (固定话术
 节点        节点        节点        节点              不调 LLM)      "不知道")
     └──────────┴────────────┴────────────┘
              每个 Agent:自己的 system prompt → `BASE_MODEL` 流式
                             │
                             ▼
                           END
```

时序:前端提交问题 → router 节点调 JEV,写入 `route` 事件 → 条件边选节点 → Agent 节点写入 `agent` 事件,逐 token 写入 `token` 事件(clarify / unknown 节点把固定话术一次性写成 `token`)→ FastAPI 把 custom 事件原样转成 SSE → 流结束发 `done`。

JEV 只做判断不生成文本;**唯一生成文本的地方是四个 Agent 节点**。

## 5. JEV 路由设计

### 5.1 请求(一次前向、两个问题)

```json
{
  "model": "decision-model",
  "state": {"user_question": "我上周买的耳机什么时候能到?"},
  "questions": {
    "is_shopping": {
      "type": "noul",
      "instructions": "用户的问题是否与购物相关?购物相关指:购买前的商品咨询、下单后的售后支持、物流配送、退换货。闲聊、写作、编程、天气、新闻等与购物无关的问题算不相关。"
    },
    "category": {
      "type": "choice",
      "instructions": "若与购物相关,用户的问题属于哪一类?按问题的主要意图判断。",
      "criteria": {
        "presale": "售前:商品推荐、参数对比、价格优惠、下单前的咨询",
        "aftersale": "售后:商品质量问题、使用故障、维修、投诉",
        "logistics": "物流:发货进度、快递到哪了、配送时间、收货",
        "return_exchange": "退换货:退货、换货、退款进度与政策",
        "other": "其他或无法判断"
      }
    }
  }
}
```

### 5.2 响应解析

`schemas.py` 定义:

```python
class RoutingDecision(BaseModel):
    is_shopping: float        # answers.is_shopping.noul,0–1
    category: str             # answers.category.choice,五个选项名之一
    confidence: float         # answers.category.confidence
    probabilities: dict[str, float]   # answers.category.probabilities
    latency_ms: float         # 服务端耗时
    input_tokens: int
```

`category` 不在五个选项名之内时视为协议错误(`JEVError`),不猜测。

### 5.3 路由规则

| 条件(按顺序判断) | 去向节点 |
|---|---|
| `is_shopping < SHOPPING_THRESHOLD`(0.5) | `unknown` |
| `category == "other"` 或 `confidence < CATEGORY_CONFIDENCE_THRESHOLD`(0.5) | `clarify` |
| `category` 为四类之一 | 同名 Agent 节点 |

两个阈值是 `graph.py` 的模块常量。固定话术:

- `unknown`:"抱歉,这个问题我不知道。我只处理购物相关的问题:售前咨询、售后、物流和退换货,您可以问问这些方面的内容。"
- `clarify`:"您的问题看起来和购物有关,但我不太确定属于售前、售后、物流还是退换货,能再具体说一下吗?"

### 5.4 错误处理

- 超时 10 s;网络错误 / 超时 / 5xx 重试 1 次,4xx 不重试
- 重试后仍失败 → `JEVError` → router 节点写入 `error` 事件并直接结束,不发 `agent` / `token`
- 不以 LLM 分类兜底;前端把错误显示在当前气泡下方

## 6. LangGraph 图

- **State**(`TypedDict`):`question: str`、`decision: RoutingDecision | None`、`node: str`(命中的回复节点名)、`reply: str`(累计回复)
- **节点**:`router`、`presale_agent`、`aftersale_agent`、`logistics_agent`、`return_exchange_agent`、`clarify`、`unknown`,全部 async
- **边**:`START → router`;`router` 经条件边 `route_by_decision` 指向六个回复节点之一(四个 Agent / clarify / unknown);六个回复节点各自 `→ END`。JEV 失败时 router 节点把 `decision` 置为 `None`,条件边直接 `→ END`
- **依赖注入**:`build_graph(jev, llm)` 接收两个客户端。生产传 `JEVClient` + `LLMClient`,`MOCK_MODE` 与测试传 `FakeJEVClient` + `FakeLLMClient`。图本身不读环境变量,这是"开发测试零真实请求"的结构保证
- **流式**:`graph.astream(state, stream_mode="custom")`,节点内用 `langgraph.config.get_stream_writer()` 写事件:
  - router 成功:`{"type": "route", ...RoutingDecision 字段, "target": 节点名}`
  - 回复节点入口:`{"type": "agent", "node": 节点名, "name": 显示名, "category": 类别}`
  - Agent 节点每个增量:`{"type": "token", "text": 增量}`;clarify / unknown 把整段固定话术写成一条 `token`
  - 失败:`{"type": "error", "message": "..."}`
- **同步客户端的接入**:JEV 客户端是同步 urllib(与作业二同构),router 节点内 `await asyncio.to_thread(jev.decide, question)`,不阻塞事件循环;LLM 客户端是 `AsyncOpenAI` 原生异步
- 不挂 checkpointer;图无状态,可并发调用
- README 内嵌 `graph.get_graph().draw_mermaid()` 的输出(GitHub 直接渲染),作为结构图

## 7. 四个 Agent

每个 Agent 是一个独立的 `AgentSpec(key, name, instructions)`;节点函数由 `_agent_node(spec, llm)` 按 spec 生成——四个 Agent 各有各的职责说明,共用同一套调用管道。

| key | 节点 | 显示名 | 职责 |
|---|---|---|---|
| `presale` | `presale_agent` | 售前客服 Agent | 推荐、参数对比、价格优惠、规格选择、下单流程 |
| `aftersale` | `aftersale_agent` | 售后客服 Agent | 质量问题、故障排查、维修保修、使用方法、投诉安抚 |
| `logistics` | `logistics_agent` | 物流客服 Agent | 发货时间、快递进度查询方式、配送时效、收货签收、改地址 |
| `return_exchange` | `return_exchange_agent` | 退换货客服 Agent | 退货 / 换货 / 退款的政策、条件、步骤、时效、进度查询方式 |

instructions 首版(角色段各不相同 + 同一段通用规则):

```text
【售前客服 Agent】
你是电商平台的售前客服 Agent,负责用户下单前的咨询:商品推荐、参数对比、价格与优惠活动、规格选择、下单流程。

【售后客服 Agent】
你是电商平台的售后客服 Agent,负责商品购买后的使用支持:质量问题、故障排查、维修与保修政策、使用方法、投诉安抚。

【物流客服 Agent】
你是电商平台的物流客服 Agent,负责发货与配送相关咨询:发货时间、快递进度的查询方式、配送时效、收货与签收问题、收货地址修改。

【退换货客服 Agent】
你是电商平台的退换货客服 Agent,负责退货、换货、退款的政策与流程:申请条件、操作步骤、时效、退款进度的查询方式。

【通用规则】(追加在每个 Agent 的 instructions 末尾)
回答规则:
1. 只回答本职责范围内的问题;如果用户的问题其实属于售前咨询、售后支持、物流配送、退换货中的其他类别,用一句话说明并建议用户转对应渠道。
2. 你不掌握订单、库存、物流单号等实时数据;涉及具体订单状态时,请用户准备好订单号并联系人工客服,不要编造。
3. 用中文、纯文本(不要 Markdown 标记)回答,礼貌简洁,150 字以内;说明步骤时用「1. 2. 3.」分行。
```

调用签名:`LLMClient.stream_reply(spec: AgentSpec, question: str) -> AsyncIterator[str]`(`AgentSpec` 定义在 `schemas.py`;真实客户端用 `spec.instructions`,假客户端据 `spec.key` 取话术)。

LLM 调用:`system` = instructions,`user` = 用户问题(不带历史);`temperature=0.3`、`max_tokens=800`、`stream=True`;客户端超时 `OPENAI_TIMEOUT_SECONDS = 60`(SDK 默认 600 秒,卡住的流会拖住前端);只取 `delta.content`,为空则跳过,`reasoning_content`(若有)一律忽略。LLM 失败时节点写服务端日志(只含 Agent 键与异常)并发 `error` 事件。

clarify / unknown 节点的显示名统一为"购物客服助手",`category` 分别为 `other` / `none`。

## 8. 后端 API 与 SSE 协议

```
POST /api/chat
  请求: {"question": "我上周买的耳机什么时候能到?"}     1–500 字,首尾空白裁剪,超长 / 空白 → 422
  响应: text/event-stream(事件见下表)
GET /api/health → {"status": "ok", "mock": true|false}
GET /           → frontend/dist 静态页(dist 存在才挂载)
```

| event | data | 时机 |
|---|---|---|
| `route` | `{is_shopping, category, confidence, probabilities, latency_ms, input_tokens, target}` | router 节点返回后,一定早于 `agent` |
| `agent` | `{node, name, category}` | 进入回复节点 |
| `token` | `{text}` | 回复增量;clarify / unknown 为一整条 |
| `done` | `{}` | 流结束。无论成功失败都发,前端据此收尾 |
| `error` | `{message}` | JEV 重试后仍失败 / LLM 失败 / 未预期异常;之后仍发 `done` |

- 未预期异常在 SSE 生成器里兜底为 `error` + `done`,不让连接悬着
- `MOCK_MODE=1`:`build_graph(FakeJEVClient(), FakeLLMClient())`,任何情况都不触网;前端据 `health.mock` 在顶部显示"演示模式"标记
- CORS:保留 week13 的 `CORSMiddleware`(仅放行 5173);vite proxy 下本就同源,属双保险

假客户端(`backend/fakes.py`,离线联调与测试共用,方法签名与真实客户端一致):

- `FakeJEVClient.decide(question)`:关键词规则。四组类别词——`presale`{推荐, 买, 价格, 优惠, 参数}、`aftersale`{坏, 故障, 维修, 保修, 失灵}、`logistics`{发货, 快递, 物流, 配送, 到货, 什么时候到}、`return_exchange`{退货, 换货, 退款};另有购物意图词{订单, 下单, 商品, 店铺}。判定:命中任一类别词或购物意图词 → `is_shopping=0.99`,否则 `0.02`、`category=other`。多组类别词同时命中时按 退换货 > 售后 > 物流 > 售前 的固定优先级取第一组(买 / 价格 这类售前词最泛,常与其他类别共现),此时 `confidence=0.95`;只命中购物意图词 → `other`(走 clarify)。`latency_ms=88.0`、`input_tokens=260`,概率分布按判定结果合成(命中项 0.95,其余平分;`other` 时五项各 0.2)
- `FakeLLMClient.stream_reply(spec, question)`:按 `spec.key` 返回一段固定话术,每 4 字一个增量;记录调用次数,供测试断言 unknown / clarify 不调 LLM

§9 的五条示例问题在该规则下的结果:售前、售后(买 + 失灵 → 售后优先)、物流、退换货、unknown;"我的订单有问题"只命中购物意图词 → clarify。

## 9. 前端

沿用 week13 整壳:`package.json`(vue / element-plus / vite / @vitejs/plugin-vue)、`vite.config.js`(5173,proxy `/api` → `http://127.0.0.1:8001`)、`index.html`、`src/main.js`。回复是纯文本,**不引入 marked**。

| 文件 | 职责 |
|---|---|
| `src/api.js` | `chatStream(question, onEvent, signal)`:week13 的 fetch + ReadableStream SSE 解析器,去掉 threadId;`fetchHealth()` |
| `src/components/ChatMessage.vue` | 单条消息:用户气泡(右)/ 助手气泡(左),助手气泡含标题(Agent 显示名)、类别标签、正文、路由脚注、概率 tooltip |
| `src/App.vue` | 页面布局、消息列表、输入区、示例问题、打字机与发送状态 |

消息模型:`{role: 'user' | 'assistant', text, pending, agentName, category, route, error, done}`。

交互流程:

1. 输入框 `maxlength=500`;回车或点击发送:追加用户消息和一条空的助手消息,`sending = true`,禁用输入与按钮
2. `chatStream` 的回调按事件写入这条助手消息:`route` → `route`;`agent` → `agentName` / `category`;`token` → 追加到 `pending`;`error` → `error`;`done` → `done = true`
3. 打字机:一个 30 ms 定时器,每次从最后一条助手消息的 `pending` 取 2 个字移入 `text`;`pending` 为空且 `done` 时停
4. `finally`:`sending = false`;网络异常(非 2xx / 断流)写入当前消息的 `error`

类别标签:

| category | 标签 | el-tag |
|---|---|---|
| `presale` | 售前 | primary |
| `aftersale` | 售后 | warning |
| `logistics` | 物流 | success |
| `return_exchange` | 退换货 | 自定义紫色 `#8b5cf6` |
| `other`(clarify) | 待澄清 | info |
| `none`(unknown) | 非购物 | info |

路由脚注(气泡底部小字,鼠标悬停显示全部概率):命中 Agent → `路由:物流 · 置信度 1.00 · 91 ms`;unknown → `路由:非购物(相关度 0.00) · 137 ms`;clarify → `路由:待澄清 · 92 ms`。

示例问题(输入框上方的 chip,点击即发送):

| 类别 | 文案 |
|---|---|
| 售前 | 想买一款 500 元以内的蓝牙耳机,有什么推荐? |
| 售后 | 刚买的电饭煲按键失灵了,怎么办? |
| 物流 | 我昨天下单的鞋子什么时候能发货? |
| 退换货 | 买了七天的外套想退货,怎么申请? |
| 无关 | 今天天气怎么样? |

构建:`pnpm build` 产物 `dist/` 不入库(仓库没有全局忽略 `dist/`,由 `作业一/.gitignore` 忽略);构建后只起后端也能打开完整页面,README 写明两种运行方式。

## 10. 配置

| 变量 | 必填 | 默认 | 说明 |
|---|---|---|---|
| `API_KEY` / `BASE_URL` / `BASE_MODEL` | 是 | — | Agent 回复用;`邓帅/.env` 已有 |
| `DASHSCOPE_API_KEY` | 否 | 回退 `API_KEY` | JEV 用 |
| `JEV_URL` | 否 | `https://maas.qianwenaiapi.com/compatible-mode/v1/systemone` | 与作业二同名 |
| `JEV_MODEL` | 否 | `decision-model` | |
| `MOCK_MODE` | 否 | `0` | `1` = 演示模式,不调任何模型 |

端口不设环境变量:启动命令固定写 `--port 8001`(8000 常被占)。

`.env.example` 列出以上变量(不含真实值)。密钥只在 `config.py` 读取,不进日志、不进 SSE。

`.env` 查找与合并:`config.py` 从 `backend/` 逐级向上找出每一级 `.env`,从最远的开始读、近的覆盖远的,进程环境变量优先级最高——与作业二 `config.py` 的规则一致(不用只认第一个文件的裸 `load_dotenv()`,否则在 `作业一/.env` 里写一行覆盖会把上级的 `API_KEY` 挡掉)。当前涉及两级:项目根 `.env` 与 `邓帅/.env`,两者 `API_KEY` 相同,且与环境变量 `DASHSCOPE_API_KEY` 是同一把 key(2026-12-09 比对哈希一致);上级 `邓帅/.env` 的 `BASE_MODEL` 是 `qwen3.8-Flash`(项目根 `.env` 是 `qwen3.8-max`)。要换回复模型,在 `作业一/.env` 只写一行 `BASE_MODEL=...` 即可覆盖,代码里不写模型名。真实验收(2026-12-10)发现 `qwen3.8-Flash` 是大小写笔误,端点返回 `404 Model not exist`(正确 ID 是小写 `qwen3.8-flash`),已按上述机制在 `作业一/.env`(不入库)覆盖为 `qwen3.8-flash`;端点上实际存在的模型 ID 可用 `GET {BASE_URL}/models` 查询。

## 11. 目录结构

```
邓帅/week17/作业一/
├── design.md                   # 本文档
├── plan.md                     # 实施计划(writing-plans 产出)
├── README.md                   # 运行方式、架构图、路由规则、SSE 协议、测试、截图
├── .gitignore                  # node_modules/、dist/、.ruff_cache/、.env、__pycache__/、.pytest_cache/
├── .env.example
├── requirements.txt
├── backend/
│   ├── config.py               # 逐级合并 .env、端口
│   ├── schemas.py              # RoutingDecision、AgentSpec 与事件 payload
│   ├── jev_client.py           # JEVClient(urllib + pydantic,重试 1 次)
│   ├── llm_client.py           # LLMClient(AsyncOpenAI 流式)
│   ├── fakes.py                # FakeJEVClient / FakeLLMClient
│   ├── graph.py                # StateGraph、阈值、route_by_decision、四个 AgentSpec
│   ├── main.py                 # FastAPI、/api/chat SSE、/api/health、静态挂载
│   └── tests/
│       ├── conftest.py         # 注入假客户端
│       ├── test_config.py      # .env 逐级合并与取值优先级
│       ├── test_jev_client.py  # 文档示例响应解析、HTTP 错误 → JEVError
│       ├── test_llm_client.py  # 只取 content、忽略 reasoning_content
│       ├── test_graph.py       # 六条分支 + JEV 失败 + LLM 失败
│       └── test_api.py         # SSE 事件序列、422、health
├── frontend/
│   ├── package.json / pnpm-lock.yaml / vite.config.js / index.html
│   ├── src/{main.js, App.vue, api.js}
│   ├── src/components/ChatMessage.vue
│   └── dist/                   # 构建产物,不入库
└── screenshots/                # 真实运行截图
```

## 12. 测试与验收

离线(实施时全部完成,零真实请求):

- `pytest -q`:
  - `test_config.py`:`.env` 逐级合并(近的覆盖远的、空值不遮蔽)与取值优先级
  - `test_jev_client.py`:用官方文档的响应样例解析出 `RoutingDecision`;HTTP 4xx / 5xx / 超时 → `JEVError`;5xx 重试一次后成功
  - `test_llm_client.py`:只取 `delta.content`,忽略 `reasoning_content` 与空块(OpenAI 客户端用桩替换)
  - `test_graph.py`:六个去向各一条(四类 Agent、clarify、unknown);四类类别但置信度低于阈值 → clarify;unknown / clarify 不调 LLM(假 LLM 记录调用次数);JEV 失败只产生 `error` 事件、没有 `agent` / `token`;LLM 失败产生 `agent` 后 `error`;`route` 事件早于 `agent`
  - `test_api.py`:`POST /api/chat` 的事件序列 `route → agent → token… → done`;空白问题 422;`/api/health` 返回 `mock`;非演示模式且缺凭据 → 建应用即 `RuntimeError`(不触网)
- `ruff check backend`
- `pnpm run build`
- `MOCK_MODE=1` 起服务,浏览器走五类示例,核对气泡标题、类别标签、路由脚注、打字机、"演示模式"标记

真实验收(用户执行,或用户明确授权后执行):

- 关 `MOCK_MODE`,五类示例各一张截图放入 `screenshots/`:售前、售后、物流、退换货、不知道;`clarify` 分支真实模型未必能触发,不强求
- 核对:四类回复内容与其 Agent 职责相符;无关问题回答"不知道";回复中没有思考过程等杂文本
- 结果(2026-12-10,经用户授权执行,回复模型 `qwen3.8-flash`):5/5 通过——四类示例各路由到对应 Agent(置信度 1.00,86–154 ms),回复由对应 Agent 生成且无思考文本,物流 Agent 未编造订单状态;无关问题回答"不知道"且未调用 LLM;`temperature` / `max_tokens` 被端点接受

验收标准:

1. 非购物问题回复"不知道",`route.is_shopping < 0.5`,该分支不调用 LLM(测试断言)
2. 四类购物问题各路由到对应 Agent,回复由该 Agent 的 instructions 生成,气泡标题为 Agent 显示名
3. 代码中四个 Agent 各自单独定义(`AgentSpec`),README 图与 `draw_mermaid()` 一致
4. `pytest -q`、`ruff check backend`、`pnpm run build` 通过,且整个过程无真实请求
5. `README.md`、`.env.example`、`requirements.txt`、`frontend/pnpm-lock.yaml` 齐全,且 `pnpm build` 能生成 `frontend/dist/`

## 13. 风险清单

| 风险 | 应对 |
|---|---|
| `BASE_MODEL`(当前 qwen3.8-flash)把思考过程混进 `content`,或回复质量不足;模型 ID 写错导致 404 | 只取 `delta.content`、忽略 `reasoning_content`;真实验收时看回复是否干净,不满意就在 `作业一/.env` 换模型,不改代码;模型 ID 大小写敏感,以 `GET {BASE_URL}/models` 为准 |
| 边界问题被 JEV 判成高置信度的错误类别 | 阈值与 criteria 文案集中在 `graph.py` / `jev_client.py`;真实验收用边界样例检查后调文案,不改结构 |
| `get_stream_writer` + `astream(custom)` 写法出错 | week15 langgraph 套有现成用法;实施时先让只含 router + unknown 的最小图跑通事件序列,再加 Agent |
| SSE 经 vite proxy 被缓冲 | week13 同款配置已验证;uvicorn 不开压缩 |
| 开发时误发真实请求 | 图只接收注入的客户端;测试固定注入假客户端;本地起服务一律 `MOCK_MODE=1` |
| 提交范围误带其他未跟踪内容 | 只 `git add 邓帅/week17/作业一 邓帅/week17/readme.md`(作业二已单独提交 `ceac0e4`,原嵌套 `.git` 已移除) |

## 14. 实施顺序(供 writing-plans 拆任务)

1. **后端基础**:`config.py`、`schemas.py`、`jev_client.py`、`fakes.py` 的 `FakeJEVClient`、`test_jev_client.py`
2. **图**:`graph.py`(先 router + unknown + clarify,再加四个 `AgentSpec`、`llm_client.py`、`FakeLLMClient`)、`test_graph.py`
3. **服务**:`main.py`(SSE、health、静态挂载、`MOCK_MODE`)、`test_api.py`
4. **前端**:Vite 壳 → `api.js` → `ChatMessage.vue` → `App.vue` → `MOCK_MODE=1` 联调 → `pnpm build`
5. **收尾**:`README.md`、`.env.example`、`requirements.txt`;pytest / ruff / build 全过
6. **交付**:用户真实验收 → 截图入 `screenshots/` → 提交 `feat:week17 作业一 …`(范围:`邓帅/week17/作业一` 与 `week17/readme.md`;作业二已单独提交 `ceac0e4`;时机由用户定)

## 15. 非目标

- 多轮上下文、会话持久化(thread_id / checkpointer)
- Agent 工具调用(查订单、查物流)
- Docker、鉴权、部署
- 前端 Markdown 渲染
- 用 LLM 做分类兜底
