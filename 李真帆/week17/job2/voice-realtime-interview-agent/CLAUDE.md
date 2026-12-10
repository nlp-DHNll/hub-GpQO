# CLAUDE.md

This file provides guidance for coding agents working in this repository. Treat product/design documents as reference material; follow the current user request when it changes the product direction.

## Repository purpose

This project is a Chinese voice mock-interview assistant. A candidate supplies a job description and résumé, receives a tailored interview plan with private answer points, completes a spoken interview with the Doubao Seeduplex realtime model, and gets one evidence-based report after the call.

The product uses four model roles at separate stages:

- OpenAI Agents SDK (or a compatible configured model) is used during preparation to generate interview questions and private answer points.
- Doubao Seeduplex conducts the live voice conversation.
- The same compatible text model scores every user turn during the interview (`agent/turn_scorer.py`): one structured call per completed user utterance matches the answer to a planned question (or marks it uncored small talk), scores it 0–100, and adds one short comment. Scores are pushed to the browser as `turn.score` events and appended to `live_evaluations.jsonl`. Per-turn scores are process feedback only; the final JEV report remains the definitive evaluation.
- Alibaba Cloud JEV `decision-model` runs after the interview: it classifies each generated question as answered / partial / unanswered / not asked / insufficient evidence, then scores five dimensions and each answer with five-level criteria. Each dimension has its own criteria, and each question's criteria include that question's focus and expected points. JEV's `score` is the probability-weighted expected criterion index (0–4), normalized to 0–100. The report computes its overall score as an equal-weighted average of the five dimension scores; JEV's independent overall assessment is retained only as a cross-check. JEV does not generate prose; the final report contains its structured statuses and scores.
- After the JEV report is assembled, a post-interview advice agent (`agent/post_interview_advisor.py`) generates structured coaching advice for the candidate from the transcript, the report, and the per-turn scores. The advice is cached as `advice.json`/`advice.md` in the interview archive and rendered in the report and history UI. If the text model is unavailable, the report stays usable and the advice is shown as unavailable.

Use the configured JEV endpoint/model and API keys from process environment variables or the root `.env`. Never print, commit, or expose API keys. The candidate résumé and job description are not persisted in browser local storage.

The older `docs/语音Agent产品设计.md` and `docs/语音Agent调研.md` describe the prior interview/research product and remain background references; they are not the current product specification.

## Code layout

- `main_server.py` — starts the FastAPI/ASGI application.
- `router/app.py` — FastAPI app assembly, middleware, exception handling, and static mounting. `router/interview.py`, `router/session.py`, and `router/history.py` define inbound routes by product area.
- `service/` — application workflows for preparation, document parsing, session lifecycle, evaluation, and report assembly. `service/session.py` owns the live-session registry.
- `agent/` — flat business-role modules: `interview_preparation.py` exposes `InterviewQuestionAgent.generate_plan()`, `realtime_interviewer.py` runs a `RealtimeInterviewerAgent` session, `turn_scorer.py` exposes `TurnScorerAgent.score()` for per-turn live scoring, `post_interview_evaluator.py` exposes `PostInterviewEvaluator.evaluate()` for final JEV evaluation, and `post_interview_advisor.py` exposes `PostInterviewAdvisor.advise()` for the post-interview coaching advice. `post_interview_status.py` and `post_interview_scoring.py` contain stateless stage functions used by the evaluator.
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
- `OPENAI_API_KEY`, `OPENAI_BASE_URL`, `OPENAI_MODEL` — interview-plan generation only.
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

Open `http://127.0.0.1:8790`. There is no checked-in automated test suite or linter configuration.

## Main API flow

- `POST /api/document` — parse an uploaded résumé TXT/MD/DOCX/PDF file to text.
- `POST /api/prepare` — use job description text or up to four job screenshots, résumé text/document or up to four résumé images, technical/non-technical question counts, and difficulty to generate the interview plan. Image uploads are capped at 8 MB each and 10 MB total per group.
- `POST /api/session` — create a voice session. Questions include category, focus, and private answer points; the live interviewer receives the category, question, and focus but not answer points.
- `WebSocket /api/audio/ws?session_id=...` — persistent browser audio uplink. Send 640-byte binary PCM frames and JSON `flush`, `audio_commit`, or `mute` control messages.
- `POST /api/audio`, `/api/audio_commit`, `/api/mute` — compatibility endpoints for older clients; the browser uses the WebSocket uplink.
- `POST /api/prompt`, `/api/close` — voice session controls.
- `POST /api/extract` — run and cache the final JEV status-and-score stage from the complete transcript, then generate and cache the coaching advice; both are returned in the response.
- `GET /api/events?session_id=...` — upstream SSE stream plus local session events, including one `turn.score` per scored user turn.
- `GET /api/history` and `GET /api/history/<session-id>` — browse locally archived interviews and their details; the detail includes per-turn scores (`live_evaluations`) and the cached advice. `GET /api/history/<session-id>/file?name=...` downloads an archived source or result file.

## Important implementation details

- The browser resamples microphone input to 16 kHz mono PCM and sends uniform 20 ms binary frames (640 bytes) over the persistent `/api/audio/ws` WebSocket. Audio commit and mute controls use the same connection to preserve frame ordering. Preserve this cadence unless muted.
- Every interview gets a folder at `DATA_DIR/<session-id>/` (default `./data/<session-id>/`). Keep the résumé/job text and uploaded source files, preparation request, generated `plan.json`, session configuration, timestamped `transcript.json`/`transcript.txt`, per-turn scores in `live_evaluations.jsonl`, and final `report.json`, `summary.md`, `advice.json`, `advice.md` together. The default `data/` directory is ignored by Git because it contains personal interview data.
- Per-turn scoring runs on one background worker thread per session so audio handling never blocks. Each recorded user turn produces exactly one `live_evaluations.jsonl` record and one `turn.score` event with status `scored`, `not_answer` (small talk, uncored), or `failed` (model error or unconfigured — shown as unavailable, never silently dropped). Results are matched back to browser bubbles by upstream `item_id`. Per-turn scores use the same 0–100 scale as the report but are single-turn snapshots, so they can diverge from the final JEV question scores.
- `RealtimeInterviewerAgent.transcript` is the in-memory working copy and `transcript.json`/`transcript.txt` are the durable transcript. Keep final JEV evaluation idempotent and save its structured report in the same interview archive. Coaching advice generation is idempotent the same way: `advice.json` is written once per interview, and a failed generation is retried on the next `/api/extract` call without blocking the report.
- The application stores recognized dialogue text and related documents/results; it does not record raw microphone audio.
- JEV status judgments use `choice` over the complete transcript. The next JEV phase uses `score` with five ordered criteria levels; its expected score can be fractional and is normalized from 0–4 to 0–100. If JEV is unavailable, leave statuses and scores unavailable; do not call a language model as a fallback.
- The JEV API supports at most 16 typed questions per request. The UI allows up to 20 interview questions; status judgment takes up to two calls, followed by up to two score calls for the overall result, five dimensions, and every question. Keep JEV failures visible and show scores/statuses as unavailable rather than substituting language-model judgments.
- The interview should assess only job-related evidence. Do not infer or score protected or sensitive personal traits. Do not present a practice score as a hiring decision.
- Silence timing depends on browser audio playback completion (`output_audio.done` arrives before playback ends). Keep automatic call close behavior aligned with the existing playback watcher.
- `agent/` must not be renamed to `agents/`; that name conflicts with the OpenAI Agents SDK package.
