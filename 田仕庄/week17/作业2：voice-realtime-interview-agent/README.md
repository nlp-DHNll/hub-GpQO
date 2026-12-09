# 语音模拟面试机器人

基于 **豆包 Seeduplex 实时语音模型** 的中文模拟面试应用。候选人提供岗位信息与简历，系统生成定制化面试题（含私有参考要点），通过语音完成一场实时模拟面试，结束后用 **阿里云 JEV 决策模型** 给出有证据支撑的结构化评分报告。

> 功能归属说明：**基础版（v1）** 为原有能力；**二次开发** 为本次新增内容，区分为「已完成」与「规划中（尚未实现）」两类，详见 [功能范围](#功能范围) 与 [二次开发说明](#二次开发说明)。

---

## 目录

- [功能范围](#功能范围)
- [模型分工](#模型分工)
- [快速开始](#快速开始)
- [使用流程](#使用流程)
- [二次开发说明](#二次开发说明)
- [项目结构](#项目结构)
- [主要 API](#主要-api)
- [数据归档](#数据归档)
- [配置项](#配置项)
- [评分口径](#评分口径)
- [设计约束](#设计约束)
- [开发说明](#开发说明)

---

## 功能范围

### 基础版（v1，已实现）

- **定制化准备**：支持岗位文字 / 截图、简历文本 / 文件（TXT、MD、DOCX、PDF）/ 图片，自动生成岗位摘要与 1–20 道技术 / 非技术面试题，每道题附带考察点与私有参考要点。
- **实时语音面试**：浏览器采集 16 kHz 单声道 PCM，20 ms / 640 字节定长帧上行；面试官口语化、可追问、会回应候选人反问，支持静音提醒与超时兜底。
- **面试后评分**：基于完整转写先判断每道题的回答状态（已回答 / 部分回答 / 未回答 / 未提问 / 证据不足），再对五个能力维度与每道题打分，并给出五维加权总分。
- **本地归档与历史**：每场面试独立目录，保存岗位、简历、方案、转写、报告与可下载的 Markdown 总结；前端可浏览历史记录并下载归档文件。
- **隐私边界**：不保存原始麦克风音频，只保存语音识别文本与相关文档；简历与岗位信息不写入浏览器 localStorage。

### 二次开发（本次）

**已完成：工程化与结构调整**

- 目录按职责重组：出站模型客户端统一到 `providers/`，报告渲染收拢到 `service/reporting/`，业务 Agent 按面试阶段分组。功能行为不变。
- 新增 `pyproject.toml`：依赖、`dev` 可选依赖与 pytest 配置。
- 新增 `tests/`：96 个无网络测试，含一条端到端链路（准备 → 建会话 → 转写与过程分 → 评分 → 建议 → 历史 → Skill 脚本），模型与语音上游用桩替代；另含通过完整 ASGI 应用的集成测试，覆盖访问口令、WebSocket 握手、请求体积、错误脱敏、过程分窗口、归档锁与历史缓存。
- 新增 `scripts/`：归档列表与归档校验脚本，以及无需任何外部密钥的 Mock 全流程演示。
  - `python3 scripts/mock_e2e.py` — 用假模型跑通「准备 → 转写 → 过程分 → 评分 → 建议」，写入临时目录并自检。
  - `python3 scripts/mock_e2e.py --data-dir data --serve` — 写入 `data/` 并启动页面，可在「历史记录」查看过程分趋势与建议。

**已完成：面试中每分钟过程分**

- 面试期间由服务端每 60 秒用最近 30 轮转写做五维评分（新增 `agent/live_scoring.py`、`models/live.py`），只追加到归档 `live_scores.jsonl`；通话中不展示、不进入面试官提示词，JEV 失败只记录错误，不中断通话。
- 面试结束后在报告与历史中展示「过程分趋势」，`summary.md` 同步输出趋势表格；最终总分仍由结束后的完整评估产生，过程分不参与计算。

**已完成：面试后建议 Agent**

- 评分完成后自动在后台生成建议（总结、亮点、重点改进、逐题诊断与参考说法、下一步练习），写入 `advice.json`；前端先展示分数，再轮询 `GET /api/advice/{session_id}` 自动补齐，失败只提示、不影响评分与报告。
- 建议不重新打分、不修改回答状态，也不虚构简历事实；简历只有图片时只依据转写内容。

**已完成：可复用 Skill 包**

- `skills/voice-interview/`：`SKILL.md` + 3 个脚本（校验归档、只读查看报告、重新生成建议）+ 3 份参考文档（归档格式、评分口径、反馈方法论）。
- 脚本可在仓库根目录直接运行；校验与查看不需要网络，重新生成建议需要 `OPENAI_*` 配置。

**已完成：安全与性能加固**

- 访问控制：设置 `ACCESS_SIGN` 后，所有 `/api`（含 `/voice-interview/api`）请求与音频 WebSocket 都需校验口令；页面带 `?sign=` 访问会写入 HttpOnly cookie，接口也接受 `X-Access-Sign`。口令为空时启动告警。
- 请求体积：POST 缺少 `Content-Length` 返回 411，长度非法返回 400，超过 32 MB 返回 413。
- 错误脱敏：未处理异常只返回通用 500 与 `request_id`，细节写入服务端日志；JEV 上游响应体不再回传到接口。
- 过程分窗口：每次只发送最近 `LIVE_SCORE_MAX_TURNS`（默认 30）轮转写，`turn_count` 仍按全量统计。
- 评估并发：JEV 网络调用移出归档锁，写回前二次加锁双检，避免长评估阻塞同场归档的其它操作。
- 历史缓存：历史列表按 `(目录名, metadata mtime)` 签名缓存，归档变化才重新扫描。
- 结构整理：归档文件名集中到 `storage/names.py`；API 出口统一用 `FlexibleModel.api_dump()` 保留默认值；Mock 与测试共用 `devtools/fakes.py`。

## 模型分工

| 阶段 | 模型 | 作用 |
| --- | --- | --- |
| 面试准备 | OpenAI Agents SDK（或兼容的 `OPENAI_*` 配置，默认 DeepSeek） | 生成 `InterviewPlan`：岗位摘要、题目、考察点、参考要点、评价维度 |
| 实时通话 | 豆包 Seeduplex | 双工语音对话，负责提问、回应、追问与收尾 |
| 面试后评分 | 阿里云 JEV `decision-model` | 两阶段结构化决策：先 `choice` 判断回答状态，再 `score` 五档评分；**不生成文本** |

> JEV 不可用时保持评分不可用，不会回退到语言模型生成评分。

## 快速开始

### 1. 环境要求

- Python 3.10+
- 可访问豆包语音服务、`OPENAI_BASE_URL` 与 JEV 端点的网络

### 2. 安装依赖

```bash
python3 -m pip install -r requirements.txt
```

### 3. 配置环境变量

复制 `.env.example` 为 `.env` 并填写：

```dotenv
# 大模型（面试准备）
OPENAI_API_KEY=xxx
OPENAI_BASE_URL=https://api.deepseek.com
OPENAI_MODEL=deepseek-flash

# 豆包实时语音
DOUBAO_API_KEY=xxx
UPSTREAM_HOST=openspeech.bytedance.com
UPSTREAM_PATH=/api/v3/duplex/realtime/dialogue
UPSTREAM_MODEL=1.2.6.1
DEFAULT_VOICE=zh_female_vv_jupiter_bigtts

# 阿里云 JEV（面试后评分）
DASHSCOPE_API_KEY=xxx
JEV_URL=https://maas.qianwenaiapi.com/compatible-mode/v1/systemone
JEV_MODEL=decision-model

# 可选：访问口令与归档目录
ACCESS_SIGN=
DATA_DIR=./data
```

`.env` 与 `data/` 均不应提交到版本库；密钥只在服务端进程与当前内存会话中使用。

### 4. 启动

```bash
python3 main_server.py --host 127.0.0.1 --port 8790
```

浏览器打开 `http://127.0.0.1:8790`（会跳转到 `/voice-interview/`）。

可选参数：`--static-dir` 指定静态资源目录。

## 使用流程

1. **填写准备信息**：岗位信息（文字或最多 4 张截图）、简历（文本 / 文件 / 最多 4 张图片）、技术题与非技术题数量、难度。
2. **生成面试方案**：点击「开始模拟面试」，系统生成题目列表与评价维度；题目可人工调整。
3. **语音面试**：浏览器请求麦克风权限后开始通话；可随时静音、强制判停或挂断。面试按「自我介绍 → 简历项目 → 岗位问题 → 候选人反问」推进。
4. **结束与评分**：挂断后前端调用 `/api/extract`，JEV 分两阶段完成状态判断与评分，报告在通话页右侧渲染；随后自动轮询并补齐面试建议。
5. **复盘与下载**：历史记录中可查看评分、过程分趋势、面试建议、逐题结果与完整转写，也可下载 `summary.md` 等归档文件。

## 二次开发说明

### 1. 范围划分

| 类别 | 内容 | 状态 |
| --- | --- | --- |
| 基础版（v1） | 准备、实时语音通话、JEV 两阶段评分、本地归档与历史 | 已实现 |
| 二次开发 · 结构 | 目录重组、`pyproject.toml`、`tests/`、`scripts/` | 已完成，功能行为不变 |
| 二次开发 · 过程分 | 面试中每分钟后台评分、结束后报告与历史趋势展示 | 已实现 |
| 二次开发 · 建议 | 评分后异步生成改进建议，报告页与历史补齐展示 | 已实现 |
| 二次开发 · Skill | 归档校验、报告查看、建议重生成的脚本与参考文档 | 已实现 |
| 二次开发 · 加固 | 访问口令、请求体积限制、错误脱敏、过程分窗口、锁外评估、历史缓存 | 已完成 |

### 2. 目录重组对照（已完成）

| 原位置 | 新位置 | 说明 |
| --- | --- | --- |
| `api/doubao.py` | `providers/doubao.py` | 出站协议适配，避免与入站 `router/` 混淆 |
| `agent/base/llm_client.py` | `providers/llm.py` | 三个模型客户端并列 |
| `agent/base/jev_client.py` | `providers/jev.py` | 同上 |
| `service/report.py`、`service/summary.py` | `service/reporting/report.py`、`service/reporting/summary.py` | 产出物渲染单独成目录 |
| `service/session.py` | `service/session_registry.py` | 与 `router/session.py` 区分 |
| `agent/interview_preparation.py` | `agent/preparation.py` | 按面试阶段分组 |
| `agent/realtime_interviewer*.py` | `agent/realtime/interviewer.py`、`agent/realtime/prompt.py` | 同上 |
| `agent/post_interview_*.py` | `agent/post_interview/evaluator.py`、`status.py`、`scoring.py` | 同上 |
| `models/session.py`（上游协议部分） | `models/protocol.py` | 上游协议与业务配置分离 |
| `storage/archive.py` 中的 `list_archives` | `storage/history.py` | 历史索引与归档读写分离 |

兼容性：HTTP 接口、WebSocket 协议、归档文件格式与前端页面均未变化，`data/` 下的旧归档可直接读取。

### 3. 已实现的二次开发功能

| 功能 | 行为 | 主要文件 |
| --- | --- | --- |
| 面试中每分钟过程分 | 通话期间每 60 秒用最近 30 轮转写评五维与 overall，追加 `live_scores.jsonl`；无新转写则跳过，JEV 失败只记录错误；通话中不展示、不写入面试官提示词 | `agent/live_scoring.py`、`models/live.py`、`agent/realtime/interviewer.py`、`config.py` |
| 过程分趋势展示 | 面试结束后把有效过程分组装为 `report.live_trend`，在报告页与历史详情展示趋势条，`summary.md` 输出趋势表 | `service/evaluation.py`、`service/reporting/report.py`、`service/reporting/summary.py`、`static/js/report.js`、`static/js/history.js` |
| 面试后建议 Agent | 评分完成后后台生成建议并写入 `advice.json`；前端轮询 `GET /api/advice/{session_id}`，先展示分数再补齐建议；同一场面试只生成一次，失败记录错误且不影响评分 | `agent/post_interview/advisor.py`、`agent/post_interview/advice_prompt.py`、`service/advice.py`、`models/advice.py`、`storage/archive.py`、`static/js/app.js` |
| 归档复盘 Skill | `SKILL.md` 说明使用时机与脚本；脚本分别负责校验归档、只读查看报告、重新生成建议；参考文档沉淀归档格式、评分口径与反馈方法论 | `skills/voice-interview/SKILL.md`、`skills/voice-interview/scripts/`、`skills/voice-interview/references/` |

过程分与最终报告的关系：两者使用同一套五维标准，但过程分只反映当时已出现的证据，不会参与最终总分计算；已写入 `report.json` 的旧报告会在下次评估时自动补上趋势。

### 4. 规划中的新功能（尚未实现）

暂无。后续功能会先在此登记设计与涉及文件，再进入实现。

## 项目结构

```text
main_server.py                 # 服务入口（uvicorn）
config.py                      # 环境变量读取与默认值
pyproject.toml                 # 二次开发新增：依赖与工具配置
router/                        # 入站 HTTP / WebSocket
  app.py                       # FastAPI 装配、中间件、异常处理、静态挂载
  access.py                    # 访问口令校验（HTTP 中间件与 WebSocket 共用）
  interview.py                 # /document /prepare /extract
  session.py                   # 会话、音频 WebSocket、SSE 事件流
  history.py                   # 历史列表、详情、归档文件下载
  dependencies.py              # 路由依赖（会话 / 归档校验）
service/                       # 应用编排
  preparation.py               # 准备阶段编排与输入归档
  session_creation.py          # 创建语音会话、写入归档配置
  session_registry.py          # 活动会话注册表
  documents.py                 # TXT/MD/DOCX/PDF 解析
  evaluation.py                # 面试后评估编排（幂等）
  advice.py                    # 二次开发新增：建议生成编排（幂等、后台）
  reporting/                   # 二次开发：产出物渲染
    report.py                  # 由 JEV 结果组装报告
    summary.py                 # 生成 Markdown 总结
agent/                         # 业务角色（不能改名为 agents/）
  preparation.py               # 出题 Agent
  live_scoring.py              # 二次开发新增：面试中每分钟过程分
  realtime/                    # 二次开发：按面试阶段分组
    interviewer.py             # 实时会话：上游事件、转写、超时兜底
    prompt.py                  # 面试官提示词
  post_interview/              # 二次开发：按面试阶段分组
    evaluator.py               # 两阶段评估 Agent
    status.py                  # 回答状态判定（无状态策略）
    scoring.py                 # 五维与逐题评分（无状态策略）
    advisor.py                 # 二次开发新增：面试后建议 Agent
    advice_prompt.py           # 二次开发新增：建议提示词与输入构造
providers/                     # 二次开发新增：出站模型客户端
  doubao.py                    # 豆包 Seeduplex WebSocket 协议适配
  llm.py                       # Agents SDK 结构化输出客户端
  jev.py                       # JEV HTTP 客户端与响应校验
models/                        # Pydantic 模型
  protocol.py                  # 二次开发新增：上游语音协议与事件信封
  session.py                   # 会话配置与转写条目
  live.py                      # 二次开发新增：过程分记录与趋势点
  advice.py                    # 二次开发新增：面试建议结构
  interview.py                 # 面试方案与题目
  jev.py                       # JEV 请求 / 响应 / 归一化结果
  report.py                    # 评估报告
  archive.py                   # 归档元数据与历史详情
  http.py                      # HTTP 请求与响应
storage/
  archive.py                   # 单场归档读写
  history.py                   # 二次开发新增：历史列表索引（按目录签名缓存）
  names.py                     # 归档文件名常量
utils/time.py                  # UTC 时间格式化
static/                        # 前端：准备页、通话页、评价面板、历史弹窗
scripts/                       # 二次开发新增：归档列表与校验脚本
devtools/                      # 二次开发新增：Mock 脚本与测试共用的确定性替身
tests/                         # 二次开发新增：无网络单元测试与 ASGI 集成测试
skills/voice-interview/        # 二次开发新增：归档复盘 Skill（SKILL.md + scripts + references）
docs/                          # 协议与历史调研文档
data/                          # 本地面试归档（不入库）
```

请求链路：`router → service → agent`；`providers/` 只放可复用的模型客户端，业务策略留在角色 Agent 中。

## 主要 API

所有接口同时挂载在 `/api` 与 `/voice-interview/api` 前缀下。设置 `ACCESS_SIGN` 后，所有 API 请求与音频 WebSocket 都需携带口令；未携带或口令错误时 HTTP 返回 403，WebSocket 以 4401 关闭握手。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/document` | 解析简历文档（TXT / MD / DOCX / PDF）为文本 |
| POST | `/api/prepare` | 生成面试方案，返回 `preparation_id` 与题目计划 |
| POST | `/api/session` | 创建语音会话 |
| WS | `/api/audio/ws?session_id=...` | 音频上行：640 字节 PCM 帧 + `flush` / `audio_commit` / `mute` 控制消息 |
| POST | `/api/audio`、`/api/audio_commit`、`/api/mute` | 兼容旧客户端的音频控制接口 |
| POST | `/api/prompt` | 播报固定提示（静音提醒 / 告别 / 超时） |
| POST | `/api/close` | 结束会话 |
| GET | `/api/events?session_id=...` | SSE 事件流（上游事件 + 本地状态） |
| POST | `/api/extract` | 执行并缓存面试后评估 |
| GET | `/api/advice/{session_id}` | 查询面试建议；未生成时触发一次后台生成并返回 `pending` |
| GET | `/api/history` | 历史面试列表 |
| GET | `/api/history/{session_id}` | 历史详情（元数据、转写、报告、文件列表） |
| GET | `/api/history/{session_id}/file?name=...` | 下载归档文件 |

## 数据归档

每场面试对应 `DATA_DIR/<session-id>/`（默认 `./data/<32 位十六进制 ID>/`），可能包含：

| 文件 | 说明 |
| --- | --- |
| `metadata.json` | 状态、时间、题量、时长、用量、总分等元数据 |
| `job_description.txt` / `role_summary.txt` | 岗位原始信息与岗位摘要 |
| `resume.txt` / `resume_original.*` / `resume_image_*.jpg` | 简历文本与原始上传文件 |
| `job_screenshot_*.png` | 岗位截图原始文件 |
| `preparation_request.json` | 准备请求参数与素材来源 |
| `plan.json` | 生成的面试方案 |
| `evaluation_criteria.txt` | 评价维度 |
| `session_config.json` | 会话配置（标题、题目、评价维度，不含密钥） |
| `transcript.json` / `transcript.txt` | 带时间戳的转写（结构化 / 可读） |
| `live_scores.jsonl` | 面试中每分钟过程分（含失败记录，趋势只使用有效记录） |
| `report.json` | 最终评分报告（缓存，只生成一次） |
| `advice.json` | 面试后建议（含失败状态；失败后可删除该文件并重新调用接口再生成） |
| `summary.md` | 可下载的 Markdown 面试总结 |

归档状态流转：`preparing → prepared → starting → active → completed / failed`，其中准备失败为 `preparation_failed`。

## 配置项

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `OPENAI_API_KEY` / `OPENAI_BASE_URL` / `OPENAI_MODEL` | 是 | 面试准备阶段的出题模型 |
| `DOUBAO_API_KEY` | 是 | 实时语音会话密钥；也兼容 `SEEDUPLEX_API_KEY`、`ARK_API_KEY`、`VOLC_API_KEY` |
| `UPSTREAM_HOST` / `UPSTREAM_PATH` / `UPSTREAM_MODEL` | 是 | Seeduplex 上游端点与模型版本 |
| `DEFAULT_VOICE` | 否 | 默认音色 |
| `DASHSCOPE_API_KEY` | 是（评分） | JEV 评分密钥；缺失时报告只显示不可用 |
| `JEV_URL` / `JEV_MODEL` | 是（评分） | JEV 端点与模型 |
| `ACCESS_SIGN` | 否 | 访问口令；设置后所有 `/api` 请求与音频 WebSocket 需带口令。页面带 `?sign=` 打开会自动写入 cookie，接口也接受 `X-Access-Sign` 请求头 |
| `DATA_DIR` | 否 | 归档根目录，默认 `./data` |
| `MAX_CALL_SECONDS` | 否 | 单场最长通话秒数，默认 1200 |
| `MAX_CALL_GRACE_SECONDS` | 否 | 超时宽限秒数，默认 30 |
| `AUDIO_IDLE_SECONDS` | 否 | 无音频判定超时秒数，默认 10 |
| `LIVE_SCORE_ENABLED` | 否 | 是否在面试中记录过程分，默认 `true` |
| `LIVE_SCORE_INTERVAL_SECONDS` | 否 | 过程分间隔秒数，默认 60（最小 30） |
| `LIVE_SCORE_MAX_TURNS` | 否 | 每次过程分只发送最近 N 轮转写，默认 30 |

读取顺序：进程环境变量 → 根目录 `.env` → 代码默认值。

## 评分口径

- **五维等权**：岗位匹配度、专业能力、项目事实证据、回答结构、表达清晰度。缺失维度会被剔除并按剩余维度重新归一。
- **五档标准**：每个维度有独立的分档描述，JEV `score` 返回 0–4 的期望档位，程序归一化为 0–100（保留一位小数）。
- **两阶段**：先判断逐题回答状态（`not_asked` 与 `unanswered` 不参与回答质量评分），再评分；`insufficient_evidence` 表示尝试回答但证据不足。
- **交叉验证**：JEV 的独立 `overall` 综合分只用于与五维加权分对照，不替代加权分。
- **过程分**：面试中每 60 秒按当时已出现的证据评一次五维，标准与最终评分一致，但不参与最终总分计算；每次只发送最近 30 轮转写，失败记录单独保存，不进入趋势。
- **限制**：单次 JEV 请求最多 16 个 typed 问题；`decision-model` 上下文 268k token；不支持流式、联网与文本生成。

## 设计约束

- 只评估与岗位相关的证据，不推断年龄、性别、婚育、健康等敏感个人属性，也不把练习分表述为录用结论。
- 面试建议不重新打分、不修改回答状态，不虚构简历或转写中不存在的事实；建议生成失败不影响报告与评分。
- 实时面试官提示词中不包含参考要点与评分标准，也不在通话中暗示分数。
- 评分失败时保持「不可用」，不以语言模型结果替代 JEV。
- 设置 `ACCESS_SIGN` 时，API 与音频 WebSocket 必须校验口令；口令只通过 cookie、请求头或 query 传递，不写入归档或日志。
- POST 必须带合法 `Content-Length`，避免未知体积的大请求进入内存；超限请求在读取前拒绝。
- 未处理异常只向客户端返回通用错误与 `request_id`，内部异常与上游响应体只写服务端日志。
- 评估进行 JEV 网络调用期间不得持有归档锁；历史列表依赖目录签名缓存，归档变化后必须失效。
- 浏览器音频保持 16 kHz 单声道、20 ms / 640 字节定长帧的上行节奏；静音期间不上传静音帧。
- 姓名冲突提醒：`agent/` 不能改名为 `agents/`，会与 OpenAI Agents SDK 包名冲突。

## 开发说明

- 安装依赖（任选其一）：`python3 -m pip install -r requirements.txt`，或安装为可编辑包并带开发依赖 `python3 -m pip install -e ".[dev]"`。
- 运行测试（不访问网络）：`python3 -m pytest -q`，覆盖评分组装、过程分调度与趋势、建议生成与状态流转、Skill 脚本与仓库定位、摘要渲染、提示词边界与文档解析，以及访问口令、请求体积、错误脱敏、过程分窗口、锁外评估与历史缓存等加固项。`tests/test_integration_hardening.py` 通过真实 ASGI 应用与归档做集成验证，`tests/test_security.py`、`tests/test_hardening.py` 保留细粒度回归。
- 真实通话验收：按 [docs/真实通话验收清单.md](docs/真实通话验收清单.md) 执行，覆盖过程分落盘、评分、建议补齐、历史与 Skill 脚本。
- 测试数据：`tests/fixtures/` 存放 JEV 部分成功、失败重试、过程分失败/恢复、建议失败/成功等 JSON 夹具，用例通过 `model_validate` 加载，同时校验夹具结构；`devtools/fakes.py` 提供 Mock 脚本与测试共用的确定性语言模型 / JEV 替身。
- 开发脚本：
  - `python3 scripts/list_sessions.py` — 按更新时间列出本地面试归档。
  - `python3 scripts/check_archive.py <session_id>` — 校验归档文件与关键 JSON 结构。
  - `python3 scripts/mock_e2e.py --data-dir data --serve` — 用假模型跑通全流程并在页面查看，无需任何密钥。
- 归档复盘 Skill：`skills/voice-interview/` 提供 `check_archive.py`、`show_report.py`、`run_advice.py`，用法见该目录 `SKILL.md`。
- 仓库当前没有 linter 配置，涉及通话链路的改动仍需手动验证：准备 → 短时通话 → 结束评分 → 历史查看。
- 本地 `data/` 中的历史归档可用于离线验证（含 `plan.json`、`session_config.json`、`transcript.json`、`report.json`）。
- `docs/豆包实时语音模型API.md` 是上游事件处理的协议依据，修改 `providers/doubao.py` 前应先阅读。
- 产品与架构约定详见 `CLAUDE.md`；`docs/语音Agent调研.md` 为早期版本背景资料，`docs/阿里云Jev.md` 是 JEV 接口依据。
