# AGENTS.md

购物客服机器人：决策模型（decision-model）判定购物相关性与意图，路由到售前 / 售后 / 物流 / 退换货四类 qwen-flash 子 Agent。**README.md 是规格唯一来源**，本文件只提炼执行口径；两者冲突时以 README 为准并同步修正。

## 当前状态

v1 已实现：`shopbot/` 全部模块落地，`tests/` 11 个测试文件覆盖路由、上下文、工具、客户端、日志、评估指标与端到端流程；README 中的契约均有对应代码与回归测试，不再处于规格阶段。新增行为先改 README，再改代码与测试。

## 环境与依赖

- Python 3.12（`requires-python = "==3.12.*"`），本机默认 `python` 即可，必要时 `conda activate py312`。
- `pyproject.toml` 是依赖与打包的唯一来源；`requirements*.txt` 是 `pip-compile` 生成的锁定文件，**勿手改**。
- 改完 `pyproject.toml` 后重新生成锁定：
  `uv pip compile pyproject.toml -o requirements.txt`、`uv pip compile pyproject.toml --extra dev -o requirements-dev.txt`。
- 安装：`pip install -r requirements.txt` + `pip install -e . --no-deps`；测试依赖 `pip install -r requirements-dev.txt`。
- `wiring.build_router_bundle` 启动时预检 `dashscope.Client` 与 `openai.OpenAI`；缺能力直接抛 `ConfigError`，不得退化为首轮“不知道”。
- `.env` 从 `.env.example` 复制，**禁止提交**。

## 常用命令

```bash
# 运行 CLI（从仓库根）
python -m shopbot

# 单元测试 + 覆盖率门槛（≥80%）
pytest tests/ --cov=shopbot --cov-fail-under=80

# 路由策略专项
pytest tests/test_router_policy.py -v

# FAQ 格式校验
python -m scripts.check_faq --check

# 样本集评估（真实调用决策模型，需 DASHSCOPE_API_KEY）
python -m scripts.eval_router --samples tests/fixtures/dialogue_samples.json --presets strict balanced lenient
```

脚本统一用 `python -m scripts.<name>` 从仓库根运行；直接 `python scripts/x.py` 会因 `sys.path` 首位是 `scripts/` 而导入失败。

## 目录约定

- `shopbot/`：可安装包（flat 布局），入口 `__main__.py` → `main.py`；`wiring.py` 是 CLI 与评估脚本共用的 Router/客户端装配，不得各自重复构造。
- `resources/`：运行时数据，`settings.yaml`、`router_policy.yaml`、`faq/*.md`；不得把代码放这里。
- `tests/`：11 个测试文件 + `fixtures/`；所有测试用 mock，不得依赖真实 API Key。
- `scripts/`：CLI 辅助脚本，不做业务逻辑。

## 不可破坏的契约

1. **决策模型字段**：`noul` 只有 P(yes)，**没有 `confidence`**；`choice`/`score` 才有 `confidence`，且 `confidence ≠ probabilities[choice]`。路由阈值只比较 `confidence` 或 P(yes)，不比较概率分布。
2. **fallback 语义**：`is_shopping` 低于阈值走 fallback（`unknown` / `rejudge`，`accept` ≡ `unknown`）；`intent` 支持 `accept` / `rejudge` / `unknown`。rejudge 的合法 label 按问题限定（是否购物 → `shopping`/`not_shopping`；意图 → 四类）；`is_shopping` 重判为 `shopping` 后按原 `intent_type.confidence` 继续。
3. **路由键解耦**：`criteria`、YAML、`choice` 一律使用 `return`；仅模块/类名为 `ReturnExchangeAgent`、FAQ 文件为 `return_exchange.md`。
4. **历史规则**：Router 的 `state` 只放文本历史，不含工具调用链；共享历史按只读快照传递、按增量合并（README 注意事项 3、4）。
5. **调用预算**：单轮 = 1 次决策（+ 至多 1 次重判）+ 至多 6 次 qwen-flash 逻辑调用（5 轮工具循环 + 1 次收尾）；每次逻辑调用最多按 `llm.max_retries` 做瞬时错误重试，重试不增加工具轮数，每次超时取 `min(llm.timeout_s, 剩余预算)`，整体受 60s 硬预算截断；启动预热不计入单轮预算。预热失败必须在终端显式告警，详细异常仍写入 `stage=warmup` 错误日志，不得静默。
6. **FAQ 兜底**：工具失败返回 `{"error": "data_source_unavailable"}`，Agent 只用映射章节回答并说明"该项查询暂不可用"，禁止编造；无工具 Agent 的 `tool_fallback: {}`，且不注入该兜底规则。
7. **配置优先级**：代码默认值 → 预设 → YAML 显式配置 → 环境变量；加载时系统环境变量 > `.env` > YAML。
8. **安全与输出边界**：单条输入超过 2,000 字符直接拒绝；回答输出前剥离 ANSI/OSC 与控制字符；订单/物流工具按 `session.order_ids` 做会话授权，越权统一返回 `order_not_found`；CLI 标准流统一为 UTF-8。
9. **标识与语言**：订单号/SKU 只能使用用户已明确提供的值，缺失时先追问，禁止调用工具或编造；所有 Agent 一律使用简体中文，不得中英混杂，专有名词可保留原文。
10. **装配与意图来源**：意图清单统一来自 `INTENT_NAMES`，Agent 与工具注册表启动时校验四类意图全覆盖；`shopbot/wiring.py` 是 CLI 与评估脚本构造 Router/客户端的唯一入口。

## 编码约定

- 类型标注齐全。
- **优先使用 Pydantic**：配置、决策/重判响应、工具参数与返回值、评估样本、LLM JSON 输出等结构化数据一律用 Pydantic v2 模型，避免裸 `dict`；模型默认 `extra="forbid"`，配置模型另加 `validate_assignment=True`。
- 两个 SDK 严格分工：`dashscope` 只调 decision-model，`openai` 只调 qwen-flash，不交叉复用。
- 密钥只从环境变量读取，不得写入 YAML、代码、日志或提交历史。
- 日志统一经 `shopbot/utils/log.py`，字段契约见 README「日志契约」：所有日志带 `conversation_id` + `turn_id`，每跳带 `call_id`，`request_id` 有则带；每轮结束打一条 `turn_summary`（`preset`、阈值、`is_shopping.p_yes`、`intent.choice/confidence`、`fallback_stage`、`rejudge` 结果、`final_intent`、`answer_source`、`latency_ms`、`total_input_tokens`）；失败事件必带 `stage`、`exception_type`、`error_code`、`retryable`、`attempt`、`call_id`，进入兜底也不得静默降级。
- **每个 `.py` 文件末尾都要有 `main()` 演示入口**，并以 `if __name__ == "__main__": main()` 调用；包内模块演示最小用法，脚本演示真实调用，测试文件演示如何单独运行。
- 中文注释仅用于解释非显而易见的约束，不复述代码。

## 提交约定

- **写完代码自动提交**：代码改动在测试通过后直接本地提交，无需等待用户点名；提交信息说明"为什么"，一次提交一个逻辑变更。
- **文档单独提交**：README / AGENTS 的改动留在工作区，等用户明确要求"提交文档"后再单独提交。
- 提交前用 `git status` 确认不含 `.env`、密钥、临时文件与未预期的依赖变更。

## 完成标准

- `pytest tests/ --cov=shopbot --cov-fail-under=80` 全绿。
- `python -m scripts.check_faq --check` 通过。
- 行为或契约变更同步 README（契约、默认值表、目录树、测试矩阵至少一处）。
- 提交前 `git status` 确认不含 `.env` 与密钥；不提交锁定文件以外的手工依赖变更。
