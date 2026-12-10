# 购物客服路由 Demo

在 Python 3.12 命令行中使用购物客服。千问判断意图，四个独立的 LangChain Agent 共用 DeepSeek 官方模型，处理售前、售后、物流与退换货。下方命令均在本项目目录的 PowerShell 执行。

## 开始使用

本机已准备项目虚拟环境 `.venv`。在另一台机器上，先进入 Python 3.12 环境，运行 `python -m venv .venv`，再运行 `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`。

1. 打开本项目的 `.env`。新检出项目时，请先运行 `Copy-Item .env.example .env`。
2. 在 `DASHSCOPE_API_KEY` 填入千问 AI 开放平台的密钥，在 `DEEPSEEK_API_KEY` 填入 DeepSeek 官方密钥。模板中的 `DECISION_API_URL` 对应[千问决策接口文档](https://platform.qianwenai.com/docs/api-reference/decision-model-api)的 System One 地址；仅填写以 `/compatible-mode/v1` 结尾的基地址时，程序会自动补齐 `/systemone`。其他平台签发的密钥请与其文档提供的地址配套使用。
3. 启动聊天，输入 `exit` 退出。每次启动都会创建新的对话历史。

```powershell
.\.venv\Scripts\python.exe main.py
```

## 测试

离线测试无需密钥，模拟两个服务的 HTTP 响应，经实际 LangChain 组件验证分流、订单查询、上下文和错误处理。

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

填好密钥后可运行单轮云端测试。第一条预期只输出“不知道”；第二条预期显示售前 Agent、路由概率和基于蓝牙 5.3 的答复。

```powershell
.\.venv\Scripts\python.exe main.py --ask "明天北京下雨吗？"
.\.venv\Scripts\python.exe main.py --ask "这款耳机支持蓝牙吗？"
```

## 用 Conda 的 py312 复测六轮云端对话

[2026-12-09 云端验收记录](docs/cloud-test-2026-12-09.md)包含六条输入、实际分流、概率和完整回复。以下 PowerShell 命令复用本机已有依赖，由 Conda 环境的解释器运行。先确认项目 `.env` 已配置好千问和 DeepSeek 的密钥。

```powershell
Set-Location 'E:\4.嵌入式AI学习\test_demo\project--05'
$py312 = 'D:\ProgramData\anaconda3\envs\py312\python.exe'
$env:PYTHONPATH = (Resolve-Path '.venv\Lib\site-packages').Path
& $py312 -c "import sys, langchain; print(sys.executable, sys.version)"
```

在其他机器上，若依赖已经安装到 Conda 环境，可用 `conda activate py312` 后的 `python` 替代下面的 `& $py312`，省略上面的 `PYTHONPATH` 设置。首次安装可在已激活的环境中运行 `python -m pip install -r requirements.txt`。

在同一个 PowerShell 窗口执行下面的命令。六条输入共用一次进程，保留售后转换货、物流追问单号所需的上下文。这会实际调用两家云端服务。

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
@(
    '这款耳机支持蓝牙吗？'
    '我买的耳机左耳没声音，怎么排查？'
    '那我想换一副，怎么申请？'
    '我的包裹到哪了？'
    'DEMO001'
    '明天会下雨吗？'
    'exit'
) | & $py312 -X utf8 main.py
```

预期顺序为 **售前 → 售后 → 退换货 → 物流 → 物流 → 非购物**。重点核对第 5 轮是否回答“运输中、已到杭州转运中心”，第 6 轮是否只回复“不知道”。其他轮次按事实和分流判断，措辞和概率允许波动。只跑离线回归可执行 `& $py312 -m unittest discover -s tests -v`。

## 一轮对话怎样处理

1. 用户输入中文问题。程序把当前问题和最近三轮问答交给阿里云千问 `decision-model`，用一个 `choice` 问题按用户当前最想办的事，从「非购物、售前、售后、物流、退换货」中选一类。历史用于理解“那它呢”等指代，当前明确的新话题优先。
2. 非购物问题在终端只回复“不知道”。购物问题只交给一个 Agent。四个 Agent 各自选择资料、加载同名提示词，通过共享客户端调用 DeepSeek 官方 API。购物分支在终端显示 Agent 名称、所选意图的概率和回复；概率仅供观察，路由直接采用所选类别。
3. 对话历史只保存在当前进程。输入 `exit` 退出。接口调用失败时提示出错环节，让用户重新提问；失败不算作“非购物”，也不写入对话历史。

| Agent | 职责 | 验收用例及预期 |
|---|---|---|
| 售前 | 根据演示商品资料介绍规格、功能和选购要点 | “这款耳机支持蓝牙吗？” → 售前，根据商品资料回答 |
| 售后 | 协助已购商品的使用、故障排查和保修咨询 | “耳机左耳没声音，怎么排查？” → 售后，给出排查步骤 |
| 物流 | 根据模拟订单查询发货和运输状态，包括换货后的配送 | “订单 DEMO001 的包裹到哪了？” → 物流，回答该订单的模拟状态；未知单号说明查不到 |
| 退换货 | 根据演示规则解释退货、退款、换货的条件与申请步骤 | 紧接故障排查追问“那能换一副吗？” → 转到退换货，结合前文解释换货流程 |

补充验收：购物对话后改问“明天会下雨吗？”，仍应只回复“不知道”，不调用 DeepSeek。所有商品、订单、物流和政策均为演示资料；回答申请步骤不会实际创建退货单或执行退款。

## 路由边界与订单查询

- “我买的耳机有问题”属于售后，由售后 Agent 追问具体症状。“我想退货，不过先看看怎么修”也归售后，按当前优先诉求处理。
- 用户问“我的包裹到哪了？”且未提供单号时，物流 Agent 询问单号。下一轮仅输入 `DEMO001`，路由器应结合上文仍选物流。物流 Agent 用 Python 按单号精确查询本地 JSON；命中时只将该笔物流记录交给 DeepSeek 组织答复，未知单号则明确回复查不到。

## LangChain 接入

- **意图识别**：在 `router.py` 用 LangChain 的 `RunnableLambda` 封装千问决策 API 请求。入口调用 `router.invoke(...)`，适配函数将留言和上下文组装为 `state`，将五类意图组装为 `questions` 中的一个 `choice` 问题，从响应中取出选中类别及其概率。
- **对话模型**：在 `deepseek_client.py` 用 `langchain-deepseek` 的 `ChatDeepSeek` 连接 DeepSeek 官方 API。启动时从项目的 `.env` 读取配置，创建一个模型实例供四个 Agent 共用。
- **独立 Agent**：四个 Agent 模块分别读取 `prompts/` 下的同名文件，将其作为 `system_prompt`，通过 `langchain.agents.create_agent` 创建各自的 Agent。购物请求分发给选中的 Agent，通过 `invoke` 传入对话消息和该角色所需资料。物流分支先在 Python 中精确查询单号，再把命中记录提供给 Agent。

## 项目目录

```text
project--05/
├── README.md             # 项目说明、方案和验收用例
├── main.py               # 命令行入口、最近三轮历史、按类别分发
├── router.py             # LangChain Runnable，适配千问决策 API
├── deepseek_client.py    # 初始化四个 Agent 共用的 ChatDeepSeek
├── agents/
│   ├── presales.py       # 售前
│   ├── aftersales.py     # 售后
│   ├── logistics.py      # 物流及单号精确查询
│   └── returns.py        # 退换货
├── prompts/
│   ├── presales.md       # 售前提示词
│   ├── aftersales.md     # 售后提示词
│   ├── logistics.md      # 物流提示词
│   └── returns.md        # 退换货提示词
├── demo_data.json        # 商品、订单、物流记录和退换货规则
├── tests/test_chat.py    # 离线路由与对话流程测试
├── .env.example          # 配置模板
├── .env                  # 运行者从模板复制，填写两方服务配置
├── .gitignore            # 忽略本地 .env
└── requirements.txt      # Python 3.12 运行依赖
```

## 配置项

| 服务 | 同一份 `.env` 中的配置项 |
|---|---|
| 阿里云意图识别 | `DASHSCOPE_API_KEY`、`DECISION_API_URL`、`DECISION_MODEL=decision-model` |
| DeepSeek 官方 API 对话 | `DEEPSEEK_API_KEY`、`DEEPSEEK_BASE_URL`、`DEEPSEEK_MODEL` |

千问请求默认直连，正常验证 TLS 证书。如果网络必须使用系统代理或环境指定的证书，可在 `.env` 添加 `DECISION_TRUST_ENV=true`。连接超时表示尚未收到鉴权结果；需结合实际 HTTP 状态判断密钥问题。

两套调用分别读取自己的地址、模型名与密钥。DeepSeek 沿用已有项目的配置命名，具体模型名由运行者填写。
