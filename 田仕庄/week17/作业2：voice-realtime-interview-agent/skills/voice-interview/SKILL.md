---
name: voice-interview
description: 复盘本仓库的语音模拟面试归档：校验归档完整性、只读查看评分与过程分趋势、离线生成面试改进建议。当用户给出会话 ID 想看某场面试记录、检查归档、或重新生成建议时使用。
---

# 语音面试归档复盘

## 何时使用

- 用户给出会话 ID（32 位十六进制），想查看评分、过程分、转写或建议。
- 需要确认归档文件是否完整、关键 JSON 能否解析。
- 建议缺失或生成失败，需要离线重新生成。

不要在实时通话进行中运行这些脚本；它们只读写 `DATA_DIR` 下的归档，不会操作上游会话。

## 前置条件

- 在仓库根目录执行；脚本会从当前目录向上查找仓库根（含 `main_server.py`），也可以用 `VOICE_INTERVIEW_REPO` 显式指定。
- 安装到全局技能目录后，必须在目标仓库内运行，或先设置 `VOICE_INTERVIEW_REPO=<仓库路径>`。
- Python 3.10+，依赖见 `pyproject.toml`。
- 配置读取顺序：进程环境变量 → 根目录 `.env` → 代码默认值。
  - 评分需要 `DASHSCOPE_API_KEY`、`JEV_URL`、`JEV_MODEL`。
  - 建议需要 `OPENAI_API_KEY`、`OPENAI_BASE_URL`、`OPENAI_MODEL`。
- `DATA_DIR` 默认 `./data`。

## 脚本

| 脚本 | 用途 | 需要网络 |
| --- | --- | --- |
| `python skills/voice-interview/scripts/check_archive.py <session_id>` | 校验必需文件与关键 JSON 结构 | 否 |
| `python skills/voice-interview/scripts/show_report.py <session_id> [--json]` | 只读输出评分、五维、逐题状态、过程分与建议状态 | 否 |
| `python skills/voice-interview/scripts/run_advice.py <session_id> [--json]` | 生成或复用 `advice.json`；失败返回非零 | 是 |

会话 ID 不是 32 位十六进制时脚本会直接报错，不要用目录名猜测。

## 归档结构

详见 [references/archive-format.md](references/archive-format.md)。核心文件：`metadata.json`、`session_config.json`、`transcript.json`、`report.json`、`live_scores.jsonl`、`advice.json`、`summary.md`。

## 评分口径

详见 [references/scoring-rubric.md](references/scoring-rubric.md)。五维等权、0–100、先判断回答状态再评分；过程分每分钟记录一次，只作趋势参考，不参与最终总分。

## 建议生成规则

- 同一场面试只生成一次；已有可用 `advice.json` 时脚本直接复用。
- 失败会写入 `available=false` 与 `error`，不会自动重试；修复配置后删除 `advice.json` 再运行脚本。
- 不得重新打分、改写回答状态，或虚构简历与转写中不存在的事实。

## 回答用户时的组织方式

- 先给结论（总分与最该改的两点），再给逐题证据，最后给练习动作。
- 引用转写时加引号并标 `Qn`；不要粘贴整段转写。
- 使用 [references/coaching-playbook.md](references/coaching-playbook.md) 中的“证据 → 影响 → 判断 → 下一步”结构。
