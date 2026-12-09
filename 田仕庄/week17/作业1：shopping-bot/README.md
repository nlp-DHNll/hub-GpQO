# Shopping Bot

基于阿里云百炼**决策模型（decision-model）** 构建的购物客服对话机器人。它能先判断用户提问是否与购物相关，再将购物问题路由到**售前 / 售后 / 物流 / 退换货**四类 Agent 分别回复。

> **v1 范围**：本地 CLI 单会话演示（`python -m shopbot`），无 HTTP API、流式输出与会话持久化；接入网页或 IM 需在 `main.py` 外围自行封装。

---

## 功能概览

- **购物相关性判断**：判为无关的问题不进入子 Agent，直接回复"不知道"。
- **主导意图路由**：一次决策模型请求同时完成"是否购物相关"与"四类意图"两层判断，Router 只选一个主导意图。
- **置信度兜底**：置信度低于阈值时按 fallback 处理（重判 / 接受 / 回复"不知道"）；阈值与动作可按预设、显式配置、按意图、环境变量分层覆盖。
- **四类专用 Agent**：售前 / 售后 / 物流 / 退换货，能力、工具与 FAQ 见「四类 Agent 能力」。
- **多轮上下文**：Router 与子 Agent 共享对话历史，子 Agent 各自保留完整工具调用链。
- **FAQ 兜底**：无真实数据源的工具返回 `data_source_unavailable`，Agent 按「工具 → 章节」映射回退到静态知识库回复（见四类 Agent 能力）。

---

## 架构

```
用户输入
   ↓
[ConversationContext] 维护共享历史（最近 max_turns 轮 + 工具调用链；Router 只读文本视图）
   ↓
[DecisionRouter] 一次 decision-model 请求：
        is_shopping (noul) + intent_type (choice: presale/aftersale/logistics/return)
   ↓
   ├─ is_shopping P(yes) 低于阈值 → qwen-flash 重判 / 判定为 unknown
   ├─ intent_type 置信度 ≥ 阈值 → 直接路由
   └─ intent_type 置信度 < 阈值 → 按 fallback 动作处理（accept / rejudge / unknown）
   ↓
[对应子 Agent] qwen-flash + function calling + 静态 FAQ
   ↓
返回回复，并将本轮消息与工具调用历史写回 Context
```

**设计要点**

- 决策模型无状态、不生成文本，只返回 `choice` / `noul` 用于路由（`choice` 附带 `confidence` / `probabilities`，`noul` 只返回 P(yes)）；正式版上下文上限远大于历史预算（数字见「决策模型调用契约」与「运行时默认值」），不构成瓶颈。
- 一次请求携带两个问题（`is_shopping` + `intent_type`），避免二次调用增加延迟；`is_shopping` 为否时忽略意图结果。
- 路由键保持为 `return`（与决策模型 criteria 一致），模块/类名为 `ReturnExchangeAgent`，避免配置与分类标签被联动改名。

---

## 决策模型调用契约

决策模型走百炼 **TypeSafe System One** 协议，用 DashScope Python SDK（`>=2.0.1`）的 `client.decision.create` 调用，SDK 按 `workspace` + `region` 自动拼接端点：

- 端点：`https://{WorkspaceId}.{region}.maas.aliyuncs.com/compatible-mode/v1/systemone`
- Header：`Authorization: Bearer $DASHSCOPE_API_KEY`、`Content-Type: application/json`

SDK 调用（本项目只发两个问题：`noul` + `choice`）：

```python
client = dashscope.Client(
    api_key=os.getenv("DASHSCOPE_API_KEY"),
    workspace=os.getenv("DASHSCOPE_WORKSPACE_ID"),
    region=os.getenv("DASHSCOPE_REGION"),          # cn-beijing
)
result = client.decision.create(
    model="decision-model",
    state={"history": recent_turns, "user_input": user_input},   # 只放文本历史，不含工具调用链
    questions={
        "is_shopping": {
            "type": "noul",
            "instructions": "用户这句话是否在咨询、购买、使用、维修或退换某件商品，或查询该商品的订单/物流/售后？",
            "criteria": {
                "true": "涉及具体商品或订单的售前咨询、故障排查、保修售后、物流查询（含发货地、配送时效）、退换货，包括商品功能或异常的使用求助",
                "false": "与具体商品和订单无关的通用知识、编程、天气、新闻、闲聊等",
            },
        },
        "intent_type": {
            "type": "choice",
            "instructions": "该购物问题的首要意图是什么？",
            "criteria": {
                "presale":   "商品推荐、参数、库存与补货",
                "aftersale": "订单付款/发货状态、商品故障排查、保修、售后工单",
                "logistics": "包裹轨迹、派送进度、发货地与配送时效；问包裹走到哪一步或何时送达归此类",
                "return":    "退换货规则与流程",
            },
        },
    },
)
```

等价 HTTP 请求体（`conftest.py` 的 mock 与抓包排查以此为准）：

```json
{
  "model": "decision-model",
  "state": {"history": ["..."], "user_input": "帮我查下订单 20241201001 的物流"},
  "questions": {
    "is_shopping": {"type": "noul", "instructions": "是否与购物相关？",
                    "criteria": {"true": "相关", "false": "无关"}},
    "intent_type": {"type": "choice", "instructions": "首要购物意图？",
                    "criteria": {"presale": "...", "aftersale": "...",
                                 "logistics": "...", "return": "..."}}
  }
}
```

**响应字段（本项目用到的子集）**

| 字段 | 类型 | 用途 |
|---|---|---|
| `request_id` | string | 异常日志必带；调用失败无响应时以本地 `call_id` 关联（见「日志契约」） |
| `model` | string | 回显，校验请求落到正式版 |
| `answers.is_shopping.noul` | float, 0–1 | P(购物相关)。`noul` **不返回 `confidence`**，is_shopping 阈值直接与 P(yes) 比较 |
| `answers.intent_type.choice` | string | 命中意图，取值必属 criteria 键 |
| `answers.intent_type.confidence` | float, 0–1 | 意图置信度，阈值只认这个字段 |
| `answers.intent_type.probabilities` | object | 各意图概率，仅日志/评估 |
| `usage.input_tokens` / `latency_ms` | int / float | 写入日志 |

> `confidence ≠ probabilities[choice]`：官方示例中选中项概率 0.94、`confidence` 0.88。路由只比较 `confidence`，概率分布留给 `eval_router.py`。

**判定语义（写死，避免实现分歧）**

- `is_shopping`：P(yes) ≥ 阈值 → 购物相关，继续看意图；P(yes) < 阈值 → 一律按"非购物/不可判定"走 fallback。即"确信非购物"与"拿不准"共用一条路径：`unknown` 预设偏保守；`rejudge`（lenient）把低分样本交给重判，以覆盖率优先。
- `intent_type`：`confidence` ≥ 阈值 → 用 `choice` 直接路由；否则按 fallback：`accept` 仍用 `choice`，`rejudge` 交 qwen-flash 重判，`unknown` 回复"不知道"。
- 任一问题缺失、类型不符或取值越界 → 该问题按"不可用"处理并走 fallback，不向用户抛异常。

**错误、超时与重试**

- SDK 失败抛 `DashScopeError`；可重试信号为 `REQUEST_TIMEOUT`（HTTP 500 / `ResponseTimeout`）与 5xx。
- 单次超时 **15s**（官方整请求上限 30s），重试 **1 次**、退避 1s；仍失败 → `is_shopping` 视为不可用，按该问题的 fallback 处理（`unknown` → 回复"不知道"；`rejudge` → 由 qwen-flash 重判，重判失败再回复"不知道"）。
- qwen-flash 同样有界重试：`llm.max_retries` 默认 **1**，只重试 429/5xx/连接超时；每次重试仍取 `min(llm.timeout_s, 剩余预算)`，不增加工具轮数，预算耗尽立即中断。
- 不超过官方硬限制：单请求 ≤ 16 题（本项目 2 题）、`choice` ≤ 255 项（本项目 4 项）、`state` ≤ 268,288 tokens（正式版）。

**重判（rejudge）契约**——走 `qwen-flash`，不是决策模型

- 输入：原始输入 + 最近 `max_turns` 轮文本历史 + 待判问题（"是否购物相关"或"四类意图选一"）。
- 输出必须为严格 JSON：`{"label": "<合法标签>", "confidence": 0.0-1.0}`，调用时用 `response_format={"type": "json_object"}` 约束。
- 合法标签按问题区分：判"是否购物"只接受 `shopping` / `not_shopping`；判"意图"只接受 `presale` / `aftersale` / `logistics` / `return`。标签与问题不匹配同样视为越界。
- is_shopping 重判为 `shopping` 后回到主流程，按本轮 `intent_type.confidence` 继续（≥ 阈值直接路由，< 阈值再走 intent fallback）；重判为 `not_shopping` → 回复"不知道"。
- 解析失败、超时（15s）或标签越界 → 视为重判失败 → `unknown`；`rejudge.max_retries` 默认 1，不做无限重试。

---

## 目录结构

```
shopping-bot/
├── shopbot/                          # 可安装包（pyproject: packages.find where = ["."]）
│   ├── __init__.py
│   ├── __main__.py                   # python -m shopbot 入口
│   ├── main.py                       # 主循环：输入 → router → agent → 输出；输入上限、终端清洗、预热
│   ├── wiring.py                     # CLI 与评估脚本共用 Router/客户端装配（RouterBundle）
│   │
│   ├── config/
│   │   ├── __init__.py
│   │   ├── schema.py                 # Pydantic 模型：Settings / RouterPolicy / IntentRule / RejudgeConfig
│   │   └── loader.py                 # 读取 resources/*.yaml + .env（load_dotenv），环境变量覆盖后合并校验
│   │
│   ├── clients/
│   │   ├── __init__.py
│   │   ├── decision_client.py        # 决策模型封装（decision-model）
│   │   └── llm_client.py             # qwen-flash OpenAI 兼容客户端（单例）
│   │
│   ├── context.py                    # ConversationContext：轮次存储、只读快照、增量合并、Router 文本历史
│   │
│   ├── router/
│   │   ├── __init__.py
│   │   ├── decision_router.py        # DecisionRouter：两层判断 + 策略应用
│   │   ├── rejudge.py                # qwen-flash 重判（含重试）
│   │   └── prompts.py                # Router 的 instructions / criteria 常量
│   │
│   ├── agents/
│   │   ├── __init__.py
│   │   ├── base.py                   # BaseAgent：tool-calling 循环 + FAQ 兜底 + 标识/语言约束
│   │   ├── registry.py               # AgentRegistry / build_registry：intent → Agent 实例，启动校验全覆盖
│   │   ├── presale.py                # 售前：库存/补货工具 + 推荐原则
│   │   ├── aftersale.py              # 售后：订单/工单/保修工具
│   │   ├── logistics.py              # 物流：轨迹查询 + 政策解释
│   │   └── return_exchange.py        # 退换货：仅 FAQ（类名 ReturnExchangeAgent）
│   │
│   ├── tools/
│   │   ├── __init__.py
│   │   ├── registry.py               # ToolSpec/ToolRegistry、会话订单授权、按意图装配
│   │   ├── inventory.py              # check_inventory / check_restock
│   │   ├── order.py                  # query_order
│   │   ├── ticket.py                 # create_ticket
│   │   ├── warranty.py               # check_warranty
│   │   └── logistics.py              # query_logistics
│   │
│   └── utils/
│       ├── __init__.py
│       ├── log.py                    # 日志初始化（避免与标准库 logging 同名）
│       └── faq_loader.py             # 解析/校验 FAQ（front-matter），注入 system prompt
│
├── resources/                        # 运行时数据（配置 + 知识库），与代码分离
│   ├── settings.yaml                 # 全局非敏感配置：模型名、地域、workspace_id、超时/上下文/会话授权参数（不含密钥）
│   ├── router_policy.yaml            # 阈值策略（预设 + 显式覆盖 + overrides）
│   └── faq/                          # 各 Agent 静态知识库
│       ├── presale.md
│       ├── aftersale.md
│       ├── logistics.md
│       └── return_exchange.md
│
├── tests/
│   ├── conftest.py                   # fixture：mock 决策模型 / qwen-flash / 工具实现
│   ├── test_router_policy.py         # 预设/覆盖/环境变量优先级 + 非法值校验
│   ├── test_decision_router.py       # 各 fallback 分支 + 问题缺失/越界
│   ├── test_rejudge.py               # JSON 解析失败 / 超时 / label 越界 → unknown
│   ├── test_agents.py                # 工具失败补 tool 响应 → FAQ 映射回退；缺标识先追问；简体中文约束
│   ├── test_context.py               # 只写回新增 + 轮数/完整消息字符/Router 历史预算
│   ├── test_main.py                  # 端到端：路由、无关拒答、输入上限、终端清洗、预热、SDK 预检
│   ├── test_tools.py                 # 工具 schema/execute、未命中与失败归因
│   ├── test_clients.py               # 决策/LLM 客户端解析、重试与预算
│   ├── test_eval_router.py           # 混淆矩阵、拒答/意图指标、p95 与超时口径
│   ├── test_log.py                   # JSON 日志、三层 ID、启动错误与超时取小
│   ├── test_faq_loader.py            # front-matter 校验与启动失败
│   └── fixtures/
│       ├── decision_responses.json   # 决策模型响应快照（noul / choice）
│       └── dialogue_samples.json     # 评估样本集（expect_is_shopping / expect_intent）
│
├── scripts/
│   ├── eval_router.py                # 样本集评估：真实调用决策模型，对比各 preset
│   └── check_faq.py                  # FAQ 格式校验（--check），本地与 CI 复用
│
├── .env.example
├── .gitignore                        # .env / .venv/ / __pycache__/ / .pytest_cache/ / .coverage / htmlcov/
├── pyproject.toml                    # 依赖与打包唯一来源：runtime + dev extra
├── requirements.txt                  # pip-compile 生成的运行时锁定（勿手改）
├── requirements-dev.txt              # pip-compile --extra dev 生成（含 runtime + dev）
└── README.md
```

---

## 快速开始

目标：从仓库根目录安装依赖、配置密钥并启动 CLI。

### 1. 准备环境

- Python **3.12.x**（`requires-python = "==3.12.*"`）
- 百炼 `DASHSCOPE_API_KEY`、`DASHSCOPE_WORKSPACE_ID`、`DASHSCOPE_REGION`

```bash
cd week17_hw1           # 若已在仓库根目录可跳过
python --version        # 必须输出 Python 3.12.x
```

### 2. 安装依赖

```bash
# 创建并激活虚拟环境；已有 Python 3.12 环境（如 conda py312）可跳过创建与激活，但仍需执行下面的安装命令
python -m venv .venv
source .venv/Scripts/activate   # Windows Git Bash
# Windows CMD: .venv\Scripts\activate
# Windows PowerShell: .venv\Scripts\Activate.ps1
# macOS / Linux: source .venv/bin/activate

python -m pip install -r requirements-dev.txt
python -m pip install -e . --no-deps
```

只运行系统、不跑测试时，把 `requirements-dev.txt` 换成 `requirements.txt`。

> 只激活 conda 环境不会自动安装或升级项目依赖。`dashscope` 必须是 `>=2.0.1`；旧版 1.x 没有 `dashscope.Client`，启动预检会直接提示升级，避免首轮请求后统一回答“不知道”。也可用 `python -c "from dashscope import Client; import dashscope; print(dashscope.__version__)"` 检查。

### 3. 配置密钥

把 `.env.example` 复制为 `.env`（Windows 也可直接在资源管理器复制改名），至少填写：

```bash
DASHSCOPE_API_KEY=sk-xxxxxxxx
DASHSCOPE_WORKSPACE_ID=your_workspace_id
DASHSCOPE_REGION=cn-beijing
```

可选的路由与日志参数见「配置说明 → 环境变量覆盖」。`.env` 已被 `.gitignore` 忽略，禁止提交；系统环境变量优先于 `.env`。

### 4. 启动

```bash
python -m shopbot
```

启动后输入问题即可对话，输入 `exit` 退出。首次启动会预热模型客户端，可能需要等待数秒；若决策模型或 qwen-flash 预热失败，终端会明确打印警告，提示后续可能统一回答“不知道”或回答失败，详细错误仍在 stderr 日志中。

示例对话：

```
用户：这个手机支持5G吗？
机器人：[售前 Agent] 这款手机支持 5G ...

用户：帮我查下订单 20241201001 的物流到哪了
机器人：[物流 Agent] 您的订单当前在 ...

用户：帮我写一段 Python 代码
机器人：不知道。
```

历史轮数、超时等默认值见「运行时默认值」。

### 5. 可选：验证安装

```bash
pytest tests/ --cov=shopbot --cov-fail-under=80
python -m scripts.check_faq --check
```

<details>
<summary>依赖与打包说明（维护者）</summary>

- [pyproject.toml](pyproject.toml) 是依赖与打包的唯一来源；`requirements*.txt` 是 `pip-compile` 生成的锁定文件，**不要手改**。
- `requirements.txt` 仅运行时；`requirements-dev.txt` 额外包含 `pytest` / `pytest-cov`，已包含运行时依赖。
- 修改 `pyproject.toml` 后重新生成锁定：
  `uv pip compile pyproject.toml -o requirements.txt`、
  `uv pip compile pyproject.toml --extra dev -o requirements-dev.txt`（等价可用 `pip-compile`）。
- `pip install -e . --no-deps` 把仓库注册为可安装包；只从仓库根运行时可省略，但推荐保留以支持 IDE、CI 与跨目录运行。
- SDK 分工：`openai` 只调 qwen-flash，`dashscope` 只调 decision-model，互不复用。

</details>

---

## 配置说明

### `resources/settings.yaml`

全局运行配置，随仓库提交，**不含任何密钥**：`api_key` 只从 `DASHSCOPE_API_KEY` 读取，YAML 中不应出现。

| settings 键 | 含义 | 同名环境变量（优先） |
|---|---|---|
| `workspace_id` | 百炼业务空间 ID（拼端点用） | `DASHSCOPE_WORKSPACE_ID` |
| `region` | 模型服务地域 | `DASHSCOPE_REGION` |
| `model` | 子 Agent 使用的 qwen 模型名 | — |
| `context.*` / `session.*` / `decision.*` / `llm.*` / `agent.*` | 超时、重试、轮数与字符预算、会话订单白名单，默认值见「运行时默认值」 | 不支持 |
| 日志级别 | 默认 INFO | `LOG_LEVEL` |

同名环境变量与 YAML 冲突时环境变量胜出（加载规则见「快速开始 → 3. 配置密钥」）；Router 重判模型单独由 `router_policy.yaml → rejudge.model` 指定，与 `model` 无关。键名即 YAML 结构：`context.max_turns` 对应 `context: { max_turns: 10 }`，各键均可省略取默认。

### `resources/router_policy.yaml`

阈值策略，支持**预设切换**、**显式覆盖**与**按意图覆盖**：

```yaml
presets:
  strict:            # 误放代价高：阈值高，低置信一律重判
    is_shopping: { threshold: 0.7, fallback: unknown }
    intent:      { threshold: 0.9, fallback: rejudge }
  balanced:          # 默认
    is_shopping: { threshold: 0.5, fallback: unknown }
    intent:      { threshold: 0.8, fallback: rejudge }
  lenient:           # 追求覆盖率：阈值低
    is_shopping: { threshold: 0.3, fallback: rejudge }
    intent:      { threshold: 0.6, fallback: accept }

active_preset: balanced

# 显式配置层（可选）：在预设基础上覆盖全局值
is_shopping:
  threshold: 0.6          # 覆盖预设的 is_shopping.threshold（fallback 同样可写）
intent:
  threshold: 0.85         # 覆盖预设的 intent.threshold
  fallback: rejudge       # 覆盖预设的 intent.fallback

overrides:           # 按意图单独覆盖（可选，仅作用于 intent）
  return:
    threshold: 0.9
    fallback: rejudge
  presale:
    threshold: 0.75
    fallback: rejudge

rejudge:
  model: qwen-flash
  max_retries: 1
  temperature: 0
  timeout_s: 15          # 单次重判超时
```

**配置优先级**（从低到高）：代码默认值 → `active_preset` 指向的预设 → YAML 显式配置（顶层 `is_shopping` / `intent`，再叠加 `overrides.<intent>`）→ 环境变量。同一键后者胜出。

- `overrides` 只作用于 `intent`：`is_shopping` 是路由前的单一判断，不存在"按意图覆盖"的语境；键必须是四类意图之一，写 `overrides.is_shopping` 会报 `ValidationError`。
- `is_shopping.fallback` 的 `unknown` 与 `accept` 等价（都回复"不知道"），只有 `rejudge` 会触发 qwen-flash 重判；预设中只使用 `unknown` / `rejudge`。

### 环境变量覆盖

支持免改 YAML 的调参、灰度与 A/B（进程启动时由 `loader.py` 读取一次，改后需重启）：

| 环境变量 | 覆盖项 | 取值 | 示例 |
|---|---|---|---|
| `ROUTER_PRESET` | `active_preset` | `strict` / `balanced` / `lenient` | `ROUTER_PRESET=strict` |
| `ROUTER_IS_SHOPPING_THRESHOLD` | `is_shopping.threshold` | 0.0–1.0 | `=0.6` |
| `ROUTER_IS_SHOPPING_FALLBACK` | `is_shopping.fallback` | `unknown` / `rejudge`（`accept` 等价 `unknown`） | `=rejudge` |
| `ROUTER_INTENT_THRESHOLD` | `intent.threshold` | 0.0–1.0 | `=0.85` |
| `ROUTER_INTENT_FALLBACK` | `intent.fallback` | `accept` / `rejudge` / `unknown` | `=accept` |
| `ROUTER_OVERRIDE_<INTENT>_THRESHOLD` | `overrides.<intent>.threshold` | 0.0–1.0 | `ROUTER_OVERRIDE_RETURN_THRESHOLD=0.95` |
| `ROUTER_OVERRIDE_<INTENT>_FALLBACK` | `overrides.<intent>.fallback` | `accept` / `rejudge` / `unknown` | `ROUTER_OVERRIDE_PRESALE_FALLBACK=unknown` |
| `ROUTER_REJUDGE_MODEL` | `rejudge.model` | 模型名 | `=qwen-plus` |
| `ROUTER_REJUDGE_MAX_RETRIES` | `rejudge.max_retries` | 0–3 整数 | `=1` |

`<INTENT>` 取 `PRESALE` / `AFTERSALE` / `LOGISTICS` / `RETURN`；环境变量表未列出的 `ROUTER_*` 变量（含拼错的 `<INTENT>` 后缀）在启动时报错。

**校验保障**：配置模型基于 Pydantic，`threshold` 限定在 `0.0–1.0`，`fallback` 限定为 `accept / rejudge / unknown`，`rejudge.max_retries` 限定 0–3 的整数，`overrides` 的键必须是四类意图之一；`extra="forbid"` 拒绝拼错的键，`validate_assignment=True` 保证环境变量覆盖同样走校验。非法值在加载阶段即抛出 `ValidationError`，避免 Router 静默失效。

---

## 运行时默认值

以下值都有代码默认值，`settings.yaml` 中可省略，省略即取默认；**除 `LOG_LEVEL` 外不提供环境变量覆盖**（`DASHSCOPE_*` / `ROUTER_*` 见前文）。

| 项 | 默认值 | 配置键 | 行为 |
|---|---|---|---|
| Python | 3.12 | `pyproject.toml → requires-python`（`==3.12.*`） | 见快速开始 §1 |
| 入口 | 仅 CLI：`python -m shopbot` | — | 见文首「v1 范围」 |
| 共享历史轮数 | 10 轮 | `settings.yaml → context.max_turns` | 一问一答计 1 轮；快照/合并规则见「注意事项 3、4」 |
| 共享历史字符预算 | 24,000 字符 | `context.max_chars` | 按完整消息序列化长度计（含 `tool_calls` 参数），与轮数上限取先到者，超限从最旧轮次整轮丢弃 |
| Router 历史字符预算 | 4,000 字符 | `context.router_history_max_chars` | 只裁剪决策/重判输入，Agent 快照仍用 `max_chars` |
| 会话订单白名单 | 空集（仓库示例配置含演示订单 `20241201001`） | `session.order_ids` | 订单/物流工具只允许查询白名单内订单，越权统一返回 `order_not_found` |
| 单条输入长度 | 2,000 字符 | 代码常量 `MAX_INPUT_CHARS` | 超限直接拒绝，不进入路由与模型调用 |
| 决策模型超时/重试 | 15s / 1 次（退避 1s） | `decision.timeout_s` / `decision.max_retries` | 失败按「决策模型调用契约」的降级处理 |
| qwen-flash 单次超时 | 30s | `llm.timeout_s` | SDK 自动重试关闭（`max_retries=0`），重试由 `llm.max_retries` 控制 |
| qwen-flash 重试 | 1 次（0–3） | `llm.max_retries` | 只重试 429/5xx/连接超时；每次仍受 `min(llm.timeout_s, 剩余预算)` 约束，不增加工具轮数 |
| 子 Agent 工具循环 | 5 轮 | `agent.max_tool_rounds` | 每轮 = 1 次工具调用 + 1 次模型回复；超限停止调用工具，用已有信息作答并说明查询未完成 |
| 单轮端到端预算 | 60s | `agent.max_turn_seconds` | 本轮硬上限（含路由与工具调用）：每次调用超时取 `min(llm.timeout_s, 剩余预算)`，到点即中断并回复"这次查询超时了，请稍后再试。" |
| 日志 | INFO | 环境变量 `LOG_LEVEL` | 每轮一条 `turn_summary`（判定依据、路由结果、耗时、token）；关联 ID 与错误字段见「日志契约」 |

### 日志契约（审计与定位）

日志是审计与排障的唯一依据，以下字段为固定契约，实现时不得删减。

**关联 ID（三层）**

| 字段 | 作用域 | 说明 |
|---|---|---|
| `conversation_id` | 会话 | CLI 启动时生成一次，同一会话多轮共用 |
| `turn_id` | 轮次 | 会话内自增，从 1 开始 |
| `call_id` | 单跳调用 | 每次决策 / 重判 / qwen-flash / 工具调用各生成一个本地 UUID |
| `request_id` | 单跳调用 | 模型响应返回时记录；调用失败或无响应时为 `null`，用 `call_id` 关联 |

所有日志行必带 `conversation_id` + `turn_id`；每跳日志必带 `call_id`；`request_id` 有则带。启动阶段（`stage=config` / `faq` / `warmup`）尚无会话，前两者为 `null`，以 `call_id` 关联。

**每轮汇总 `turn_summary`（INFO，每轮结束打一条）**

必备字段：`preset`、`thresholds.is_shopping`、`thresholds.intent`、`is_shopping.p_yes`（调用失败时为 `null`）、`intent.choice`、`intent.confidence`、`fallback_stage`（`none` / `is_shopping` / `intent`）、`rejudge.used` / `reason` / `label` / `outcome`、`final_intent`（`presale` / `aftersale` / `logistics` / `return` / `unknown`）、`answer_source`（`agent` / `faq_fallback` / `unknown`）、`latency_ms`、`total_input_tokens`（本轮所有模型调用之和）。字段缺失视为实现缺陷。

**错误事件（ERROR，每次失败打一条）**

必备字段：`stage`（`decision` / `rejudge` / `llm` / `tool` / `faq` / `config` / `warmup`）、`exception_type`、`error_code`（有则带，如 `REQUEST_TIMEOUT`）、`retryable`、`attempt`、`call_id`、`turn_id`；`request_id` 有则带。调用失败后即使已进入兜底（回复"不知道"或 `data_source_unavailable`）也必须留一条错误日志，不允许静默降级。

---

## 四类 Agent 能力

| Agent | 工具（function calling） | 静态 FAQ |
|---|---|---|
| **售前** `PresaleAgent` | `check_inventory(sku)`、`check_restock(sku)` | 商品推荐原则、参数解读模板、库存与补货说明 |
| **售后** `AftersaleAgent` | `query_order(order_id)`、`create_ticket(...)`、`check_warranty(sku)` | 订单状态说明、故障排查步骤、保修政策、工单流程 |
| **物流** `LogisticsAgent` | `query_logistics(order_id)` | 物流时效说明、异常处理流程 |
| **退换货** `ReturnExchangeAgent` | 无（仅解释规则） | 退换货条件、流程、时限、运费规则 |

工具执行失败时返回 `{"error": "data_source_unavailable"}`。FAQ 兜底不是自由文本，按下面的契约执行。

**FAQ 文件格式**：每个意图一个 `resources/faq/<intent>.md`，YAML front-matter 声明章节与工具映射，正文用 `## <id>` 定义章节（路由键 `return` 的文件名为 `return_exchange.md`）：

```markdown
---
intent: presale                  # 必须属于四类意图
sections:                        # 章节 id → 标题，键必须与正文 ## id 一一对应
  recommend: 商品推荐原则
  spec: 参数解读模板
  stock: 库存与补货说明
tool_fallback:                   # 工具名 → 失败时引用的章节 id
  check_inventory: stock
  check_restock: stock
---
## recommend
...
## spec
...
## stock
...
```

**工具 → 兜底章节映射**：

| Agent | 工具 | 失败兜底章节 |
|---|---|---|
| `PresaleAgent` | `check_inventory` / `check_restock` | `presale.md#stock` |
| `AftersaleAgent` | `query_order` | `aftersale.md#order_status` |
| `AftersaleAgent` | `create_ticket` | `aftersale.md#ticket` |
| `AftersaleAgent` | `check_warranty` | `aftersale.md#warranty` |
| `LogisticsAgent` | `query_logistics` | `logistics.md#exception` |

`ReturnExchangeAgent` 没有工具，`return_exchange.md` 全文注入 system prompt，不涉及工具失败映射；其 front-matter 中 `tool_fallback: {}` 为空映射。

**行为约定**：

- 工具返回 `data_source_unavailable` 时，Agent 只用映射章节的内容回答，并显式说明"该项查询暂不可用"，不得编造查询结果——这条规则只写进有工具的 Agent 的 system prompt；无工具 Agent（退换货）不注入该规则，避免模型把兜底话术当正常回答输出。
- 需要订单号或 SKU 的工具只能查询用户已明确提供的值；本轮输入与历史都没有该标识时，Agent 必须先追问，禁止调用工具或自行生成、猜测、补全标识（如编造订单号后再回复"未找到"）。
- 所有 Agent 一律使用简体中文回答，不得中英混杂；商品型号、SKU、订单号、品牌名等专有名词可保留原文，`soon` / `okay` / `please` 这类英文填充词必须改为中文。
- 加载期校验（`faq_loader.py` 在进程启动时执行，失败即退出）：front-matter 必填、`intent` 合法、`sections` 键与正文 `## id` 一一对应、`tool_fallback` 的键属于该 Agent 的工具集且章节存在、每个工具都有兜底章节；无工具 Agent 的 `tool_fallback` 必须为空映射 `{}`。
- 运行期若映射章节缺失（理论上已被启动校验拦截），回复固定话术"该项查询暂不可用，请稍后再试。"，不再调用 LLM 重试。
- `python -m scripts.check_faq --check` 复跑同一套校验，供本地与 CI 使用；v1 不提供"导入"，FAQ 不做向量化/落库。改 FAQ 只需改 md + 跑一次校验，无需改代码。
- 单条用户输入超过 2,000 字符直接拒绝，不进入路由与模型调用，避免超长输入放大 token 成本。
- 回答打印到终端前剥离 ANSI/OSC 转义与控制字符，防止模型输出操纵终端；换行与制表符保留。CLI 启动时将标准流统一为 UTF-8，避免 Windows 管道/重定向按 GBK 解码导致乱码或崩溃。
- 订单/物流工具在注册表层做会话授权：只允许查询 `session.order_ids` 中的订单，越权与不存在统一返回 `order_not_found`，不泄露订单是否存在。真实部署的白名单必须来自登录态，不能只依赖配置文件。

---

## 测试与评估

```bash
# 单元测试（含覆盖率门槛 ≥80%）
pytest tests/ --cov=shopbot --cov-fail-under=80

# 路由策略测试：验证预设/覆盖/环境变量优先级与非法值拒绝
pytest tests/test_router_policy.py -v

# FAQ 格式校验：front-matter、章节与工具映射
python -m scripts.check_faq --check

# 样本集评估：真实调用决策模型（需 DASHSCOPE_API_KEY），对比不同 preset 的混淆矩阵与误判率
python -m scripts.eval_router --samples tests/fixtures/dialogue_samples.json --presets strict balanced lenient
```

脚本统一从仓库根用 `python -m scripts.<name>` 运行：直接 `python scripts/x.py` 会把 `scripts/` 放进 `sys.path` 首位，未做 editable 安装的环境下 `import shopbot` 会报 `ModuleNotFoundError`。

**样本集格式**（`tests/fixtures/dialogue_samples.json`，`eval_router.py` 启动先校验，不合规直接退出）：

```json
[
  {
    "id": "s001",
    "history": [],
    "user": "这个手机支持5G吗？",
    "expect_is_shopping": true,
    "expect_intent": "presale"
  },
  {
    "id": "s002",
    "history": [
      {"role": "user", "content": "我想退货"},
      {"role": "assistant", "content": "好的，请提供订单号"}
    ],
    "user": "那运费谁出？",
    "expect_is_shopping": true,
    "expect_intent": "return"
  },
  {
    "id": "s003",
    "history": [],
    "user": "帮我写一段 Python 代码",
    "expect_is_shopping": false,
    "expect_intent": null
  }
]
```

规则：`id` 唯一；`expect_is_shopping=false` 时 `expect_intent` 必须为 `null`；非空时必须属于四类意图。评估报告的 p95 只统计成功单跳且未触发 rejudge 的样本；rejudge 与超时样本单独计数，不混入延迟分位数。

**验收线**（`balanced` 预设、全量样本一次跑完；未达标先调 `overrides` 或 prompt，再重跑同一命令对比）：

| 指标 | 口径 | 达标线 |
|---|---|---|
| 无关问题拒答率 | `expect_is_shopping=false` 中回复"不知道"的比例 | ≥ 95% |
| 主导意图准确率 | `expect_is_shopping=true` 中路由结果等于 `expect_intent` 的比例 | ≥ 90% |
| rejudge 触发率 | 走 rejudge 分支的样本占比 | ≤ 15% |
| p95 端到端延迟 | CLI 实测，只统计单跳且无工具调用的样本（真实模型、mock 工具） | ≤ 3s |

**测试矩阵**：

| 文件 | 覆盖点 |
|---|---|
| `test_router_policy.py` | 预设/覆盖/环境变量优先级、非法值拒绝 |
| `test_decision_router.py` | 各 fallback 分支、问题缺失/越界 |
| `test_rejudge.py` | JSON 解析失败、超时、`label` 越界 → `unknown` |
| `test_agents.py` | 工具失败补齐所有 `tool_call_id` 的 `tool` 响应、映射章节回退、禁止编造；缺订单号/SKU 先追问；简体中文与禁止中英混杂约束 |
| `test_context.py` | 只写回本轮新增、轮数/完整消息字符截断、Router 历史独立预算、工具链不进 Router state |
| `test_main.py` | 端到端（mock 模型与工具）：无关问题回"不知道"、正常路由、输入上限、终端转义剥离、预热并发与失败告警、SDK 预检、装配复用 |
| `test_tools.py` | 注册表 schema/execute、参数校验、数据源失败归因、各工具未命中、会话订单白名单、标识字段须由用户明确提供 |
| `test_clients.py` | 决策/LLM 客户端响应解析、LLM 瞬时错误重试、预算截断、错误透传 |
| `test_eval_router.py` | 混淆矩阵、拒答/意图准确率、误判样本、rejudge/超时计数与 p95 样本口径 |
| `test_log.py` | JSON 日志字段、启动错误 ID 为空、TurnLog 累加、超时取小 |
| `test_faq_loader.py` | front-matter 缺失、章节不匹配、工具无兜底 → 启动失败 |

覆盖率门槛已内置在上方命令（`--cov-fail-under=80`）。

---

## 注意事项

1. **决策模型版本**：使用正式版 `decision-model`；预览版将于 2026-12-14 下线。
2. **地域选择**：建议固定在**华北2（北京）** 部署（与官方文档示例一致、网络延迟更低）；其余能力以该地域模型服务开通情况为准。
3. **Router 的 `state` 只放文本历史**，不放工具调用链，避免意图判断被冗余信息干扰；完整工具链留给子 Agent 的 `messages`。
4. **共享历史按快照传递、按增量合并**：每轮开始时子 Agent 拿到 Context 的只读快照，轮结束只按顺序追加本轮新增消息（user / assistant / tool），不重写旧消息，以轮次边界去重，避免重复追加导致上下文膨胀。
5. **路由键 `return` 与模块名解耦**：`criteria`、YAML `overrides.return`、决策模型返回的 `choice` 均保持 `return`，仅模块/类名使用 `ReturnExchangeAgent`。
6. **安全边界**：单条输入上限 2,000 字符；终端输出前的 ANSI/OSC 与控制字符剥离；订单/物流工具按 `session.order_ids` 做会话授权，越权统一返回 `order_not_found`。输入过滤不能替代工具授权，部署时白名单必须绑定登录身份。
7. **单轮调用预算**：1 次决策模型（+ 至多 1 次重判）+ 至多 6 次 qwen-flash 逻辑调用（5 轮工具循环 + 1 次收尾）；每次逻辑调用最多按 `llm.max_retries` 做瞬时错误重试，重试不增加工具轮数。各次超时取 `min(llm.timeout_s, 剩余预算)`，整体受单轮 60s 硬预算截断，实际可达轮数取决于响应速度；每轮 `input_tokens` 记入日志，v1 不设全局费用上限。启动时预检 SDK 能力并各发一次最小决策/LLM 请求预热，把 TLS 与模型冷启动移出首轮，预热不计入单轮预算。

---

## 许可与范围

本仓库为课程作业，著作权归作者所有，暂未声明开源许可（All rights reserved）；复用代码请先联系作者。单人项目，不接受外部贡献。

---