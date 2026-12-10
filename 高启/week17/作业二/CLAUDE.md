# CLAUDE.md

This file provides guidance for coding agents working in this repository. Treat product/design documents as reference material; follow the current user request when it changes the product direction.

## Repository purpose

This project is a Chinese voice mock-interview assistant. A candidate supplies a job description and résumé, receives a tailored interview plan with private answer points, completes a spoken interview with the Doubao Seeduplex realtime model, and gets one evidence-based report after the call.

The product uses separate model roles at each stage:

- OpenAI Agents SDK (or a compatible configured model) is used during preparation to generate interview questions and private answer points.
- F01 first extracts images with an explicitly configured visual model, archives the original sources, and requires confirmation of a versioned job/résumé text snapshot. Plan generation, live voice instructions, and JEV read the same confirmed text.
- Doubao Seeduplex conducts the live voice conversation.
- Alibaba Cloud JEV `decision-model` runs after the interview: it classifies each generated question as answered / partial / unanswered / not asked / insufficient evidence, then scores five dimensions and each answer with five-level criteria. Each dimension has its own criteria, and each question's criteria include that question's focus and expected points. JEV's `score` is the probability-weighted expected criterion index (0–4), normalized to 0–100. The report computes its overall score as an equal-weighted average of the five dimension scores; JEV's independent overall assessment is retained only as a cross-check. JEV does not generate prose; it remains the source of structured statuses and scores.
- F06 在报告展示后独立调用文本模型，将题目与转写原文关联，服务端核验引用 ID、角色和原文子串。
- F07 仅在用户点击时生成教练建议，复用有效 F06 证据与 JEV 报告；示例正文由可验证原文事实和待补充项拼接。两者均不改写或重跑 JEV，也不能将引用校验当作语义正确性的保证。
- F08 用 `assessment_scope=single_question` 区分专项练习，保持 `mode=practice`。`practice.json` 保存来源；题目/资料固定，重连复制来源，只做本题状态与评分，不请求整场五维/总分。
- F10 在评分时保存比较条件摘要及规则版本；旧报告不回填为已知条件，不同条件仅并列参考。F11 支持本地历史管理及可编辑脱敏分享，不上传或生成公开链接。

Use the configured JEV endpoint/model and API keys from process environment variables or the root `.env`. Never print, commit, or expose API keys. The candidate résumé and job description are not persisted in browser local storage.

The older `docs/语音Agent产品设计.md` and `docs/语音Agent调研.md` describe the prior interview/research product and remain background references; they are not the current product specification.

## Code layout

- `main_server.py` — starts the FastAPI/ASGI application.
- `router/app.py` — FastAPI app assembly, middleware, exception handling, and static mounting. `router/interview.py`, `router/session.py`, and `router/history.py` define inbound routes by product area.
- `service/` — application workflows for preparation, document parsing, session lifecycle, evaluation, and report assembly. `service/session.py` owns the live-session registry.
- `service/review.py` 负责 F06/F07 快照、缓存、恢复和总结刷新，`service/review_validation.py` 校验引用与示例事实；`agent/answer_review.py` 和 `agent/interview_coach.py` 分别生成结构化关联与建议。
- `agent/` — flat business-role modules: `interview_preparation.py` exposes `InterviewQuestionAgent.generate_plan()`, `realtime_interviewer.py` runs a `RealtimeInterviewerAgent` session, and `post_interview_evaluator.py` exposes `PostInterviewEvaluator.evaluate()` for final JEV evaluation. `post_interview_status.py` and `post_interview_scoring.py` contain stateless stage functions used by the evaluator.
- `agent/base/` — reusable model-provider clients. `llm_client.py` runs structured Agents SDK tasks; `jev_client.py` handles JEV HTTP requests and response validation.
- `api/doubao.py` — outbound Doubao Seeduplex WebSocket transport and protocol adapter. This package is for the Doubao integration; OpenAI and JEV clients belong under `agent/base/`.
- `storage/archive.py` — per-interview local archive under `DATA_DIR/<session-id>/`; validates IDs and filenames and writes metadata, text, JSON, and JSONL records.
- `service/documents.py` — dispatches TXT/Markdown, DOCX, and optional `pypdf` parsing.
- `utils/time.py` — shared UTC timestamp formatting.
- `models/` — project-wide Pydantic models, split into interview, session/protocol, HTTP, archive/report, and JEV modules. Import shared models from `models` and define cross-package data structures in the relevant submodule.
- `agent/realtime_interviewer_prompt.py` — builds the live mock-interviewer prompt and silence nudges. Do not include `expected_points` in the live prompt; those are private coaching/evaluation hints.
- `static/index.html`, `static/style.css`, `static/js/` — preparation, live call, history, and evaluation UI; JavaScript is split into audio utilities, call state, history, report rendering, and page orchestration.
- `docs/web_duplex_demo/` — vendor demo for protocol reference. Read `docs/豆包实时语音模型API.md` before changing upstream event handling.

The request flow is `router → service → agent`; services also use `storage/` for persistence, and the realtime interviewer uses `api/doubao.py` for Seeduplex transport. Role agents own interview behavior and evaluation policy; `agent/base/` owns reusable model clients. Keep JEV request transport separate from post-interview status and scoring policy.

## Configuration

The root `.env` contains credentials and non-secret runtime settings. Keep it out of version control and do not print its contents. `.env.example` lists the supported names.

- `DOUBAO_API_KEY` — Seeduplex speech session.
- `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL` — interview-plan generation.
- F06 复用上述文本配置；F07 的可选 `COACH_MODEL` 留空时复用 `OPENAI_MODEL`，地址和密钥仍复用文本配置。
- `VISION_MODEL` — explicitly chosen image extraction model. `VISION_API_KEY` and `VISION_BASE_URL` may reuse text credentials/endpoint when blank. Pure text flows do not require vision settings. The existing client uses the Agents SDK Responses mode; validate provider compatibility before live use.
- `DASHSCOPE_API_KEY` — Alibaba Cloud JEV scores.
- `JEV_URL`, `JEV_MODEL` — JEV endpoint and model.
- `UPSTREAM_HOST`, `UPSTREAM_PATH`, `UPSTREAM_MODEL`, `DEFAULT_VOICE` — Seeduplex endpoint/model/voice.
- `ACCESS_SIGN` — optional access gate.
- `DATA_DIR` — local per-interview archive root; defaults to `./data`.

`config.py` reads process environment variables first, then `.env`. Host, path, model, voice, and JEV endpoint settings are configured there; do not hard-code these values in application code.

Install Python dependencies with `python3 -m pip install -r requirements.txt`. DOCX and text-file extraction use the standard library; `pypdf` enables PDF text extraction.

## Run

```bash
python3 main_server.py --host 127.0.0.1 --port 8790
```

Open `http://127.0.0.1:8790`. See `README.md` for the current workflow and test commands. Run `python -m unittest discover -s tests -v` and `node --test tests/*.test.js`; fixtures use temporary archives and mock provider calls. No linter configuration is provided.

## Main API flow

- `POST /api/document` — parse an uploaded résumé TXT/MD/DOCX/PDF file to text.
- `GET /api/preflight` — configuration presence only, never values or a cloud availability claim. Browser device checks release their tracks/context before proceeding.
- `POST /api/materials` — archive sources and extract unified text; image uploads remain capped at 8 MB each and 10 MB total per group. Failed extraction retries reference the last material version.
- `POST /api/materials/confirm` — confirm/correct text, advance its version, and invalidate outdated plans.
- `POST /api/prepare` — generate from confirmed archive ID/version, question counts and difficulty. `preparation_revision` deduplicates each failed attempt; callers use the returned revision for explicit retries.
- `POST /api/plan/confirm` — 保存最终题目版本、练习/模拟模式和追问上限；新生成方案未确认不得创建语音。匹配分析和题目在同一次生成中产出，引用需在确认正文中存在。
- `GET/POST /api/progress` — 读取或操作显式流程记录，动作 next/skip/select/followup，使用 expected_revision 去重。流程与 JEV 质量判断独立。
- `POST /api/session` — create a voice session. Questions include category, focus, and private answer points; the live interviewer receives the category, question, and focus but not answer points.
- `WebSocket /api/audio/ws?session_id=...` — persistent browser audio uplink. Send 640-byte binary PCM frames and JSON `flush`, `audio_commit`, or `mute` control messages.
- `POST /api/audio`, `/api/audio_commit`, `/api/mute` — compatibility endpoints for older clients; the browser uses the WebSocket uplink.
- `POST /api/prompt`, `/api/close` — voice session controls.
- `POST /api/extract` — cache JEV status/score stages with an input fingerprint. Explicit failed-stage retry requires `retry_failed` and `expected_revision`; interrupted requests are first reconstructed as uncertain results. Changed statuses invalidate scoring in the same persisted snapshot.
- `GET /api/review?session_id=...` — 读取当前复盘、点评和标准化转写，不触发模型；中断状态可在读取时恢复为失败/不确定。
- `POST /api/review`、`POST /api/coach` — 独立生成或读取缓存，沿用 `session_id`、`retry_failed`、`expected_revision`；主动重试只针对对应阶段。点评需有效候选人证据和已有 JEV 报告，可接受部分失败的 JEV 报告。
- `GET /api/events?session_id=...` — upstream SSE stream.
- `GET /api/history` and `GET /api/history/<session-id>` — browse locally archived interviews and their details. `GET /api/history/<session-id>/file?name=...` downloads an archived source or result file.
- `POST /api/practice` — 从已结束档案的最终题目创建独立、已确认的单题准备档案；返回真实 `materials.version`，仍须主动创建语音会话。
- `GET /api/history` 支持 `query/status/date_from/date_to`，日期按 UTC 创建日期筛选。`GET /api/history/compare?left=...&right=...` 比较两场，不触发模型。
- `POST /api/history/<id>/rename`、`/delete`、`/export` — 名称修改、精确 ID 确认删除、生成分享文本；新增 POST 与 practice 均检查 ACCESS_SIGN cookie。

## Important implementation details

- F11 删除共用重连根锁，非阻塞获取目标及复盘/点评锁；有 preparation_id 子记录时禁止删除根，删除末端后清理 latest_session_id。逐层检查重解析点与绝对路径后才递归删除，单题来源关联不级联删除。
- F10 多档案锁必须非阻塞获取并在失败时释放，避免与根→子重连锁形成死锁。比较需完整且一致的岗位、简历、模式、范围、题目标准、难度、评分规则和模型配置；缺失值保持 null。
- 分享页面仅把用户编辑后的纯文本写入 Markdown/JSON Blob 或打印视图；选项版本变化后丢弃迟到响应。原文件下载不脱敏。自动脱敏不保证识别全部个人信息。
- 第四阶段详细验收与未覆盖项见 `../docs/第四阶段测试记录.md`；禁止把模拟测试当成真实云端或 PDF 保存验收。

- F06/F07 分别保存 `review.json`、`coach.json`。指纹包含输入、模型、服务地址和规则版本；点评还绑定当前复盘与 JEV 报告。输入变化隐藏旧内容，完成落盘前再次校验；总结下载刷新当前有效内容。
- 转写新记录保存 UUID，旧记录仅在读取视图补 `legacy-N` 并消除重复，不改写原文。新增 ID 不进入 JEV 请求及其缓存指纹，避免无关重算。
- F06 模型输入为每次调用构造 `transcript_id=t1,t2,…`，返回后映射回归档 ID，再执行原有角色、连续原文和本题覆盖校验；不改写转写、不按引文猜测归属。复盘规则版本为 2，旧复盘/点评缓存可能过期，仅主动重新生成，不触发 JEV 重算。
- 覆盖引用必须属于该题已选候选人回答；没有回答证据时不宣称参考要点缺失。教练示例只拼接核验过的候选人回答/简历原文，面试官内容不能成为候选人事实。全空点评失败，缺少示例标记部分成功并可重试。
- 模型调用期间仅持有阶段任务锁，释放档案锁供历史与分数读取。处理中面板可只读刷新；失败/中断不自动重发，显式重试可能再次计费。进程内锁仅支持单服务进程。
- F05 默认模拟模式，结束前隐藏计划题目和要点；练习模式可编辑后确认。稳定题目 ID、最终版本与模式写入档案，失败重连复用确认快照并锁定编辑。
- F04 用 session.update 等待 session.updated 后播报指定题目。控制命令不进入候选人转写，播报文本需通过 agent.speak 保存面试官转写。更新超时后禁止再次控制；结束时标记 control_error，归入可重连失败。2026-12-10 已验证真实云端下一题/跳过/选题和单题结束，以及 Chrome 的音频解码与播放切换。最新人工通话为模拟模式、七题、追问上限 1，保存 25 段对话；本场节奏、七题自主覆盖、反问及结束语已核对，结束约 5 秒后 JEV 落盘，复盘引用缺陷修复后成功。没有显式切题操作记录，未复测零追问；close_reason=client 不能区分手动与自动关闭。没有自动换题识别或自主追问硬限制，详细边界见真实模型联调记录。
- 准备与实时各入口均要求每轮一个核心问题、最多三个相关短子问，问完等待，零追问不追加；不要重新引入把流程、选型、贡献、结果全塞进一个题干的要求。app.js 的评价等待系统消息须在成功、部分失败和请求失败时原位更新；修改脚本后同步 index.html 的内容摘要版本。
- metadata.plan_version 是已有资料版本标记；题目版本使用 question_plan_version，plan.json/session_config.json 内的 plan version 则为题目版本，不可混用。

- The browser resamples microphone input to 16 kHz mono PCM and sends uniform 20 ms binary frames (640 bytes) over the persistent `/api/audio/ws` WebSocket. Audio commit and mute controls use the same connection to preserve frame ordering. Preserve this cadence unless muted.
- Every interview gets a folder at `DATA_DIR/<session-id>/` (default `./data/<session-id>/`). Keep the résumé/job text and uploaded source files, preparation request, generated `plan.json`, session configuration, timestamped `transcript.json`/`transcript.txt`, and final `report.json` together. The default `data/` directory is ignored by Git because it contains personal interview data.
- `RealtimeInterviewerAgent.transcript` is the in-memory working copy and `transcript.json`/`transcript.txt` are the durable transcript. Keep final JEV evaluation idempotent and save its structured report in the same interview archive.
- The application stores recognized dialogue text and related documents/results; it does not record raw microphone audio.
- Archive locks are process-local: run one server process for a shared data directory. Failed voice reconnects share a root archive lock and create new associated archives only after old sessions are released; never overwrite earlier transcripts.
- JEV status judgments use `choice` over the complete transcript. The next JEV phase uses `score` with five ordered criteria levels; its expected score can be fractional and is normalized from 0–4 to 0–100. If JEV is unavailable, leave statuses and scores unavailable; do not call a language model as a fallback.
- The JEV API supports at most 16 typed questions per request. The UI allows up to 20 interview questions; status judgment takes up to two calls, followed by up to two score calls for the overall result, five dimensions, and every question. Keep JEV failures visible and show scores/statuses as unavailable rather than substituting language-model judgments.
- The interview should assess only job-related evidence. Do not infer or score protected or sensitive personal traits. Do not present a practice score as a hiring decision.
- Silence timing depends on browser audio playback completion (`output_audio.done` arrives before playback ends). Keep automatic call close behavior aligned with the existing playback watcher.
- `agent/` must not be renamed to `agents/`; that name conflicts with the OpenAI Agents SDK package.
