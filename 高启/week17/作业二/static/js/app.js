"use strict";

// 从页面地址推导应用挂载前缀，使 /api/* 在带路径前缀的部署环境下也能正常访问。
// 例如页面位于 /voice-interview/ 时，API_BASE 为 /voice-interview。
const API_BASE = location.pathname.replace(/\/[^/]*$/, "");
const TITLE_STORAGE = "mock_interview_title";
const CRITERIA_STORAGE = "mock_interview_criteria";
const DEFAULT_OPENING = "你好，欢迎参加「{title}」模拟面试。我们先从自我介绍开始，请重点谈谈与你应聘岗位相关的经历。接下来会聊聊你做过的项目和岗位相关问题，最后也会留时间给你提问。";
const DEFAULT_CLOSING = "好的，今天的模拟面试就到这里。感谢你参加，祝你求职顺利，再见！";

let sessionId = "";
let evtSource  = null;
let activeUserMessage = null;
let activeAssistantMessage = null;
let assistantAudioStarted = false;
let assistantAudioDone = false;
let assistantResponseDone = false;
let assistantTextRevealTimer = null;
let autoCloseAfterAudio = false;
let interviewPlan = [];
let planSnapshot = null;
let planReady = false;
let planFinished = false;
let confirmedOptions = "";
let jobScreenshots = [];
let preparationId = "";
let preparationRevision = 0;
let materialSnapshot = null;
let voiceRetryId = "";
let planSettingsKey = "";
let preparationBusy = false;
let practiceSource = null;
let resumeSourceFile = null;
let resumeImageFiles = [];
let resumeText = "";
let resumeLoading = false;
let resumeLoadSequence = 0;
let jobInfoLoading = false;
let openingPending = false;
let openingPlaybackTimer = null;
let closeRequested = false;
let closingText = "";
let openingText = "";

const $ = id => document.getElementById(id);
const els = {
  prepareBtn: $("prepareBtn"), planPanel: $("planPanel"), planStatus: $("planStatus"),
  interviewMode: $("interviewMode"), maxFollowups: $("maxFollowups"), matchPanel: $("matchPanel"), matchContent: $("matchContent"),
  progressPanel: $("progressPanel"), progressStatus: $("progressStatus"), progressList: $("progressList"),
  nextQuestionBtn: $("nextQuestionBtn"), skipQuestionBtn: $("skipQuestionBtn"), followupBtn: $("followupBtn"),
  questionSelect: $("questionSelect"), selectQuestionBtn: $("selectQuestionBtn"),
  materialsBtn: $("materialsBtn"), materialsPanel: $("materialsPanel"),
  confirmedJob: $("confirmedJob"), confirmedResume: $("confirmedResume"), materialStatus: $("materialStatus"),
  preflightBtn: $("preflightBtn"), preflightStatus: $("preflightStatus"), preflightMeter: $("preflightMeter"),
  title: $("title"), jobDescription: $("jobDescription"),
  jobInfoFiles: $("jobInfoFiles"), jobInfoDropzone: $("jobInfoDropzone"),
  jobScreenshotList: $("jobScreenshotList"), resumeFile: $("resumeFile"),
  resumeDropzone: $("resumeDropzone"), resumeFileSelection: $("resumeFileSelection"),
  resumeFileName: $("resumeFileName"), removeResumeFile: $("removeResumeFile"),
  technicalQuestionCount: $("technicalQuestionCount"), nontechnicalQuestionCount: $("nontechnicalQuestionCount"),
  difficulty: $("difficulty"), prepStatus: $("prepStatus"),
  evaluationCriteria: $("evaluationCriteria"), evaluationStatus: $("evaluationStatus"), evaluationContent: $("evaluationContent"),
  questionsList: $("questionsList"),
  connectBtn: $("connectBtn"), closeBtn: $("closeBtn"),
  meterFill2: $("meterFill2"),
  recordHint: $("recordHint"),
  status: $("status"), heroCallState: $("heroCallState"),
  callHero: $("callHero"), callPage: $("callPage"),
  callStateBubble: $("callStateBubble"), callDuration: $("callDuration"),
  recordBtn: $("recordBtn"), forceCommitBtn: $("forceCommitBtn"), callCloseBtn: $("callCloseBtn"),
  messages: $("messages"), clearMessagesBtn: $("clearMessagesBtn"),
  events: $("events"), clearEventsBtn: $("clearEventsBtn"),
  errorToast: $("errorToast"), errorToastTitle: $("errorToastTitle"),
  errorToastMessage: $("errorToastMessage"), errorToastCloseBtn: $("errorToastCloseBtn"),
  historyBtn: $("historyBtn"), historyModal: $("historyModal"), historyCloseBtn: $("historyCloseBtn"),
  historyRefreshBtn: $("historyRefreshBtn"), historyList: $("historyList"), historyDetail: $("historyDetail"),
  historySearch:$("historySearch"),historyStatus:$("historyStatus"),historyFrom:$("historyFrom"),historyTo:$("historyTo"),
  historyFilterBtn:$("historyFilterBtn"),historyCompareBtn:$("historyCompareBtn"),
};

const makeNode = (...args) => window.InterviewDom.makeNode(...args);
const { bytesToBase64, base64ToBytes } = window.InterviewAudio;
const { setStatus, setHeroState, setCallBubble, setDurationStatus, showCallPage, hideCallPage, stopDuration } = window.InterviewCallState.create(els);
const historyUI = window.InterviewHistory.create({ apiBase: API_BASE, elements: els, onResume: resumeArchive, onPractice: beginPractice });
const { loadHistory } = historyUI;
const progressUI = window.InterviewProgress.create({ elements: els, apiBase: API_BASE, getSessionId: () => sessionId });
const renderFinalReport = (report, sid) => window.InterviewReport.render(report, els, {
  sessionId: sid, apiBase: API_BASE, onPractice: beginPractice,
  onRetry: () => runExtraction(sid, true, report.revision || 0),
});
const audio = window.InterviewAudio.create({
  elements: els,
  getSessionId: () => sessionId,
  apiBase: API_BASE,
  onUplinkError: error => {
    if (!sessionId) return;
    showError("音频连接中断", error.message);
    addSystemMsg("音频上行连接中断，正在结束通话…");
    closeUpstream(sessionId, "audio_uplink_disconnect");
  },
  onUserVoice: () => {
    markUserActivity();
    if (sessionId && !activeUserMessage) {
      activeUserMessage = addMessage("user");
      activeUserMessage.content.textContent = "说话中…";
      setCallBubble("用户说话中…");
    }
  },
  setHeroState,
  setCallBubble,
  showCallPage,
});

els.jobDescription.value = "";
els.title.value = localStorage.getItem(TITLE_STORAGE) || "";
els.evaluationCriteria.value = localStorage.getItem(CRITERIA_STORAGE) || els.evaluationCriteria.value;
// ── 开场白与结束语 ────────────────────────────────────────────────────────────
function formatToday() {
  const d = new Date();
  return d.getFullYear() + "年" + (d.getMonth() + 1) + "月" + d.getDate() + "日";
}
function renderOpening(tpl, title) {
  return tpl.replace(/\{now\}/g, formatToday()).replace(/\{title\}/g, title);
}
// 忽略标点和空白，避免面试官只改了结束语的标点就无法识别。
function normText(s) {
  return String(s).replace(/[\s\p{P}\p{S}]/gu, "");
}
function isClosing(text) {
  const t = normText(text);
  if (!t) return false;
  if (/感谢你参加/.test(t) && /模拟面试/.test(t)) return true;
  const c = normText(closingText);
  if (!c) return false;
  // 面试官可能改写开头，因此优先匹配结束语尾部；短语则匹配全文。
  return t.includes(c.length > 8 ? c.slice(-8) : c);
}

// ── 生成题目展示与编辑 ────────────────────────────────────────────────────────
function renderPlan(questions) {
  interviewPlan = Array.isArray(questions) ? questions : [];
  els.questionsList.innerHTML = "";
  const reveal = window.InterviewPreparation.canReveal(els.interviewMode.value, planFinished);
  els.planPanel.hidden = !reveal || !interviewPlan.length;
  els.matchPanel.hidden = !planSnapshot;
  window.InterviewPreparation.renderMatch(els.matchContent, planSnapshot, reveal);
  if (!reveal) return;
  interviewPlan.forEach((item, index) => {
    const card = document.createElement("article");
    card.className = "plan-item";
    const title = document.createElement("div");
    title.className = "plan-item-title";
    const category = item.category === "non_technical" ? "非技术" : "技术";
    title.textContent = "Q" + (index + 1) + " · " + category;
    const question = document.createElement("input");
    question.className = "plan-question";
    question.value = item.question || "";
    question.disabled = !!sessionId || !!voiceRetryId || !!practiceSource || planFinished || preparationBusy;
    question.setAttribute("aria-label", "面试问题 " + (index + 1));
    const focus = document.createElement("p");
    focus.className = "plan-focus";
    focus.textContent = item.focus ? "考察：" + item.focus : "岗位相关问题";
    const points = document.createElement("textarea");
    points.className = "plan-points";
    points.rows = Math.min(5, Math.max(2, (item.expected_points || []).length));
    points.value = (item.expected_points || []).join("\n");
    points.disabled = !!sessionId || !!voiceRetryId || !!practiceSource || planFinished || preparationBusy;
    points.setAttribute("aria-label", "回答要点 " + (index + 1));
    const hint = document.createElement("span");
    hint.className = "plan-points-label";
    hint.textContent = "回答可提到的要点（每行一项）";
    card.append(title, question, focus, hint, points);
    els.questionsList.appendChild(card);
  });
}
function getQuestions() {
  if (els.planPanel.hidden) return interviewPlan;
  // 读取当前页面中的题目编辑值，提交前去掉空题并保留内部评估字段。
  return Array.from(els.questionsList.querySelectorAll(".plan-item")).map((card, index) => ({
    id: interviewPlan[index]?.id || "",
    question: card.querySelector(".plan-question").value.trim(),
    category: interviewPlan[index]?.category || "technical",
    focus: interviewPlan[index]?.focus || "",
    expected_points: card.querySelector(".plan-points").value.split(/\r?\n/).map(x => x.trim()).filter(Boolean),
  })).filter(item => item.question);
}

// ── 实时对话与通话事件 ────────────────────────────────────────────────────────
function addMessage(speaker, itemId) {
  const el = document.createElement("div");
  el.className = "msg-turn";
  const meta = document.createElement("span");
  meta.className = "q";
  meta.style.display = "inline";
  const role = speaker === "user" ? "用户" : "面试官";
  const time = new Date().toLocaleTimeString("zh-CN", { hour12: false });
  meta.textContent = role + "（" + time + "）：";
  const content = document.createElement("span");
  content.className = "a pending";
  content.style.display = "inline";
  content.style.marginLeft = "4px";
  content.textContent = speaker === "user" ? "说话中…" : "…";
  el.append(meta, content);
  els.messages.appendChild(el);
  el.scrollIntoView({ block: "end", behavior: "smooth" });
  return { speaker, text: "", visibleChars: 0, revealCredit: 0, lastRevealAt: 0, textDone: false, pacedSpeech: false, el, content, itemId: itemId || null };
}
function scrollMessagesIfPinned() {
  const distanceFromBottom = els.messages.scrollHeight - els.messages.scrollTop - els.messages.clientHeight;
  if (distanceFromBottom < 80) els.messages.scrollTop = els.messages.scrollHeight;
}
function setQuestion(text, itemId) {
  let message = activeUserMessage;
  if (!message || (itemId && message.itemId && itemId !== message.itemId)) {
    message = addMessage("user", itemId);
    activeUserMessage = message;
  }
  if (itemId && !message.itemId) message.itemId = itemId;
  message.text = text;
  message.content.classList.remove("pending");
  message.content.textContent = text || "（未识别到语音）";
  scrollMessagesIfPinned();
  if (activeUserMessage === message) activeUserMessage = null;
}
function assistantCharacterDelay(character) {
  if (/[\u2e80-\u9fff\uf900-\ufaff]/.test(character)) return 185;
  if (/[，。！？、；：,.!?;…]/.test(character)) return 135;
  if (/\s/.test(character)) return 30;
  if (/[A-Za-z0-9]/.test(character)) return 55;
  return 100;
}
function clearAssistantTextReveal() {
  clearTimeout(assistantTextRevealTimer);
  assistantTextRevealTimer = null;
}
function showAssistantPrefix(message, count) {
  const characters = Array.from(message.text);
  const visible = Math.max(message.visibleChars, Math.min(count, characters.length));
  if (visible === message.visibleChars) return;
  message.visibleChars = visible;
  message.content.classList.remove("pending");
  message.content.textContent = characters.slice(0, visible).join("");
  scrollMessagesIfPinned();
}
function finalizeAssistantMessage(message) {
  if (message !== activeAssistantMessage) return;
  clearAssistantTextReveal();
  message.content.classList.remove("pending");
  message.content.textContent = message.text || "（本轮无文本回复）";
  const full = message.text || "";
  activeAssistantMessage = null;
  if (sessionId && isClosing(full)) autoCloseAfterAudio = true;
}
function revealAssistantText() {
  assistantTextRevealTimer = null;
  const message = activeAssistantMessage;
  if (!message) return;

  const now = performance.now();
  if (message.pacedSpeech || audio.isPlayerPlaying()) {
    if (message.lastRevealAt) message.revealCredit += Math.min(100, now - message.lastRevealAt);
    const characters = Array.from(message.text);
    let visible = message.visibleChars;
    while (visible < characters.length) {
      const delay = assistantCharacterDelay(characters[visible]);
      if (message.revealCredit < delay) break;
      message.revealCredit -= delay;
      visible += 1;
    }
    showAssistantPrefix(message, visible);
    message.lastRevealAt = now;
  } else {
    message.lastRevealAt = 0;
  }

  if (!message.pacedSpeech && message.textDone && (assistantResponseDone || assistantAudioDone) && !audio.isPlayerBusy()) {
    finalizeAssistantMessage(message);
    return;
  }
  if (message.pacedSpeech && message.textDone && message.visibleChars >= Array.from(message.text).length) {
    finalizeAssistantMessage(message);
    return;
  }
  if (message.pacedSpeech) {
    assistantTextRevealTimer = setTimeout(revealAssistantText, 40);
    return;
  }
  if (assistantAudioStarted && (assistantSpeaking || audio.isPlayerBusy())) {
    assistantTextRevealTimer = setTimeout(revealAssistantText, 40);
  }
}
function scheduleAssistantTextReveal() {
  if (assistantTextRevealTimer || !activeAssistantMessage) return;
  assistantTextRevealTimer = setTimeout(revealAssistantText, 40);
}
function appendAnswer(text) {
  if (!activeAssistantMessage) activeAssistantMessage = addMessage("assistant");
  activeAssistantMessage.text += text;
  scheduleAssistantTextReveal();
}
function finishAnswer(text) {
  if (text && !activeAssistantMessage) activeAssistantMessage = addMessage("assistant");
  const message = activeAssistantMessage;
  if (!message) return;
  if (text && text.length > message.text.length) message.text = text;
  message.textDone = true;
  const full = message.text || text || "";
  if (sessionId && isClosing(full)) {
    autoCloseAfterAudio = true;
    if (assistantAudioDone && !audio.isPlayerBusy()) {
      autoCloseAfterAudio = false;
      closeAfterPlayback();
    }
  }
  if (!message.pacedSpeech && assistantResponseDone && !audio.isPlayerBusy()) finalizeAssistantMessage(message);
  else scheduleAssistantTextReveal();
}
function addHostLine(text) {
  activeAssistantMessage = addMessage("assistant");
  activeAssistantMessage.text = text || "";
  activeAssistantMessage.textDone = true;
  activeAssistantMessage.pacedSpeech = true;
  activeAssistantMessage.lastRevealAt = performance.now();
  if (sessionId && isClosing(activeAssistantMessage.text)) {
    if (assistantAudioDone && !audio.isPlayerBusy()) closeAfterPlayback();
    else autoCloseAfterAudio = true;
  }
  scheduleAssistantTextReveal();
}
function addSystemMsg(text) {
  const el = document.createElement("div");
  el.className = "msg-system";
  el.textContent = text;
  els.messages.appendChild(el);
  el.scrollIntoView({ block: "end", behavior: "smooth" });
  return el;
}
const MAX_EVENT_LOG_LINES = 300;
const eventLogNodes = [];
let eventLogScrollQueued = false;
function logEvent(text) {
  if (!els.events) return;
  const ts = new Date().toLocaleTimeString("zh-CN", { hour12: false });
  const line = document.createTextNode("[" + ts + "] " + text + "\n");
  els.events.appendChild(line);
  eventLogNodes.push(line);
  while (eventLogNodes.length > MAX_EVENT_LOG_LINES) {
    const oldest = eventLogNodes.shift();
    if (oldest.parentNode === els.events) els.events.removeChild(oldest);
  }

  const logDetails = els.events.closest("details");
  if (!logDetails?.open || eventLogScrollQueued) return;
  eventLogScrollQueued = true;
  requestAnimationFrame(() => {
    eventLogScrollQueued = false;
    if (logDetails.open) els.events.scrollTop = els.events.scrollHeight;
  });
}
function clearEventLog() {
  els.events.replaceChildren();
  eventLogNodes.length = 0;
}
function showError(title, msg) {
  els.errorToastTitle.textContent = title;
  els.errorToastMessage.textContent = typeof msg === "object"
    ? (msg.message || JSON.stringify(msg)) : msg;
  els.errorToast.hidden = false;
}

function invalidateMaterials() {
  if (sessionId || preparationBusy) return;
  preparationId = "";
  practiceSource = null;
  preparationRevision = 0;
  materialSnapshot = null;
  voiceRetryId = "";
  planSettingsKey = "";
  planReady = false; planSnapshot = null; planFinished = false; confirmedOptions = "";
  renderPlan([]);
  els.materialsPanel.hidden = true;
  els.connectBtn.disabled = true;
  els.prepareBtn.disabled = true;
}

function invalidatePlan() {
  if (sessionId || preparationBusy) return;
  planReady = false;
  els.connectBtn.disabled = true;
  els.planStatus.textContent = "资料或出题设置已变化，请重新准备面试。";
}

function settingsKey() {
  return JSON.stringify({ technical_question_count: Number(els.technicalQuestionCount.value),
    nontechnical_question_count: Number(els.nontechnicalQuestionCount.value), difficulty: els.difficulty.value });
}

function optionsKey() { return JSON.stringify([els.interviewMode.value, Number(els.maxFollowups.value)]); }

function planIsCurrent() {
  return planReady && planSnapshot && planSettingsKey === settingsKey() && materialSnapshot &&
    materialSnapshot.job_description === els.confirmedJob.value.trim() && materialSnapshot.resume === els.confirmedResume.value.trim();
}

function setPreparationBusy(busy) {
  preparationBusy = busy;
  const locked = busy || Boolean(sessionId);
  for (const name of ["title", "jobDescription", "jobInfoFiles", "resumeFile", "removeResumeFile",
    "technicalQuestionCount", "nontechnicalQuestionCount", "difficulty", "confirmedJob", "confirmedResume", "interviewMode", "maxFollowups"]) {
    els[name].disabled = locked;
  }
  if (practiceSource) {
    for (const name of ["technicalQuestionCount", "nontechnicalQuestionCount", "difficulty", "confirmedJob", "confirmedResume", "interviewMode", "maxFollowups"]) els[name].disabled = true;
  }
  els.prepareBtn.disabled = locked || !materialSnapshot || !!practiceSource;
  for (const card of els.questionsList.querySelectorAll(".plan-item")) {
    card.querySelector(".plan-question").disabled = locked || planFinished || !!voiceRetryId || !!practiceSource;
    card.querySelector(".plan-points").disabled = locked || planFinished || !!voiceRetryId || !!practiceSource;
  }
}

function resumeArchive(data) {
  if (sessionId || preparationBusy) {
    showError("暂时无法恢复", "请先结束当前操作。");
    return false;
  }
  const settings = data.preparation_settings || {};
  practiceSource = data.metadata.practice_source || null;
  preparationRevision = data.metadata.preparation_revision || 0;
  // 历史正文已在确认区展示，清除浏览器残留的其他场次上传，避免混入新资料。
  jobScreenshots = []; resumeImageFiles = []; resumeSourceFile = null; resumeText = "";
  els.jobDescription.value = "";
  els.resumeFileSelection.hidden = true;
  renderJobScreenshotList();
  els.title.value = data.metadata.title || "";
  els.technicalQuestionCount.value = settings.technical_question_count ?? 5;
  els.nontechnicalQuestionCount.value = settings.nontechnical_question_count ?? 3;
  els.difficulty.value = settings.difficulty || "medium";
  displayMaterials({ preparation_id: data.metadata.session_id, materials: data.materials,
                     ok: data.materials.status === "ready", error: data.materials.error });
  planSnapshot = data.plan || null;
  planFinished = false;
  els.interviewMode.value = data.plan_confirmation?.mode || data.metadata.mode || "simulation";
  els.maxFollowups.value = data.plan_confirmation?.max_followups ?? data.metadata.max_followups ?? 2;
  planReady = !!planSnapshot && ["prepared", "failed"].includes(data.metadata.status);
  confirmedOptions = data.plan_confirmation?.plan_version ? optionsKey() : "";
  renderPlan(planSnapshot?.questions || []);
  planSettingsKey = JSON.stringify({ technical_question_count: Number(els.technicalQuestionCount.value),
    nontechnical_question_count: Number(els.nontechnicalQuestionCount.value), difficulty: els.difficulty.value });
  voiceRetryId = data.metadata.status === "failed" ? data.metadata.session_id : "";
  setPreparationBusy(false);
  els.connectBtn.disabled = !planReady;
  els.prepareBtn.disabled = !!practiceSource;
  els.connectBtn.textContent = voiceRetryId ? "复用方案重新连接" : "确认方案并开始面试";
  hideCallPage();
  if (practiceSource) els.planStatus.textContent = "单题重练：原题、参考标准和来源资料已固定。完成设备检查后直接开始。";
  return true;
}

async function beginPractice(sourceSessionId, questionId) {
  if (sessionId || preparationBusy) throw new Error("请先结束当前通话或准备操作");
  setPreparationBusy(true);
  let data;
  try { data = await postJSON("/api/practice", {source_session_id:sourceSessionId, question_id:questionId}); }
  finally { setPreparationBusy(false); }
  resumeArchive(data);
  historyUI.closeHistory?.();
}

function micError(error) {
  return error.name === "NotAllowedError" ? "麦克风权限被拒绝，允许后点击麦克风按钮重试。" : "麦克风开启失败：" + error.message;
}

async function runPreflight(playTone = false, requiresVision = false) {
  els.preflightBtn.disabled = true;
  els.preflightStatus.textContent = "正在检查配置并申请麦克风，请允许访问；设备就绪后开始 8 秒拾音检测…";
  try {
    const response = await fetch(API_BASE + "/api/preflight?requires_vision=" + requiresVision);
    const result = await response.json();
    if (!response.ok || !result.ready) throw new Error(result.error || "缺少配置：" + (result.missing || []).join("、"));
    const device = await window.InterviewPreflight.checkDevices({ playTone,
      onLevel: level => { els.preflightMeter.value = level; },
      onProgress: seconds => {
        els.preflightStatus.textContent = seconds > 0
          ? `麦克风已就绪，请说“你好，这是麦克风测试”，观察音量条；剩余 ${seconds} 秒。提示音只播放一次，检测期间会继续拾音。`
          : "拾音检测结束，正在整理结果…";
      },
    });
    els.preflightStatus.textContent = "配置齐全，设备权限和音频能力检查通过。" +
      (device.peak > 0.01 ? "已检测到输入音量。" : "暂未检测到明显声音，请确认输入设备。") +
      "云端鉴权、额度和网络尚未验证。";
    return true;
  } catch (error) {
    els.preflightStatus.textContent = "检查未通过：" + error.message;
    return false;
  } finally {
    els.preflightBtn.disabled = false;
    els.preflightMeter.value = 0;
  }
}

els.preflightBtn.addEventListener("click", () => runPreflight(true, !!(jobScreenshots.length || resumeImageFiles.length)));
els.jobDescription.addEventListener("input", invalidateMaterials);
for (const name of ["confirmedJob", "confirmedResume", "technicalQuestionCount", "nontechnicalQuestionCount", "difficulty"]) {
  els[name].addEventListener("input", invalidatePlan);
  els[name].addEventListener("change", invalidatePlan);
}
els.interviewMode.addEventListener("change", () => {
  if (sessionId || preparationBusy) return;
  // 模式切换时丢弃未确认编辑，使用服务端最后方案，防止隐藏编辑值悄悄生效。
  renderPlan(planSnapshot?.questions || []);
  els.planStatus.textContent = els.interviewMode.value === "practice" ? "练习模式：可修改题目与参考要点，开始时保存最终版本。" : "模拟模式：题目和参考要点在面试结束后开放；这是界面约定，并非防作弊考试。";
});

// ── 静音监测与自动结束 ────────────────────────────────────────────────────────
// 用户持续 SILENCE_TIMEOUT_MS 无语音：第一次 TTS 提醒，再次超时则播结束语并挂断。
// 计时从主持人播放完毕后开始；用户开口清零提醒次数，模型主动说话只重置计时。
const SILENCE_TIMEOUT_MS = 10000;
const MAX_CALL_MS = 20 * 60 * 1000;  // 服务端 MAX_CALL_SECONDS 另留 30s 宽限兜底
let callStartedAt = 0;
let silenceTimer = null;
let silenceStrikes = 0;
let lastActivityAt = 0;
let assistantSpeaking = false;

function markActivity() { lastActivityAt = Date.now(); }
function markUserActivity() { silenceStrikes = 0; markActivity(); }
function assistantBusy() { return assistantSpeaking || audio.isPlayerBusy(); }
function clearOpeningPlaybackWatch() {
  clearTimeout(openingPlaybackTimer);
  openingPlaybackTimer = null;
}
function showOpeningStatus() {
  setCallBubble("正在播报开场白…");
}
function waitForOpeningPlayback() {
  clearOpeningPlaybackWatch();
  const earliestFinishAt = Date.now() + 500;
  const check = () => {
    if (!sessionId || !openingPending) return;
    if (Date.now() < earliestFinishAt || assistantBusy()) {
      openingPlaybackTimer = setTimeout(check, 120);
      return;
    }
    openingPending = false;
    openingPlaybackTimer = null;
    setCallBubble(audio.isMuted() ? "麦克风已关" : "正在听…");
  };
  check();
}

function startSilenceWatch() {
  stopSilenceWatch();
  silenceStrikes = 0;
  assistantSpeaking = false;
  callStartedAt = Date.now();
  markActivity();
  silenceTimer = setInterval(checkSilence, 500);
}
function stopSilenceWatch() { clearInterval(silenceTimer); silenceTimer = null; }

function checkSilence() {
  if (!sessionId || autoCloseAfterAudio) return;
  if (assistantBusy()) { markActivity(); return; }
  if (Date.now() - callStartedAt >= MAX_CALL_MS) {
    endWithPrompt("timeout", "已达到最长通话时长 20 分钟，结束访谈");
    return;
  }
  if (Date.now() - lastActivityAt < SILENCE_TIMEOUT_MS) return;
  markActivity();
  silenceStrikes++;
  if (silenceStrikes > 1) {
    endWithPrompt("goodbye", "用户再次 10 秒无输入，结束访谈");
    return;
  }
  addSystemMsg("用户 10 秒无输入，语音提醒一次");
  postJSON("/api/prompt", { session_id: sessionId, kind: "nudge" })
    .then(data => addHostLine(data.text))
    .catch(err => addSystemMsg("提醒播报失败：" + err.message));
}
// 提醒或超时结束语播报完毕后，等待本地音频播放结束再挂断。
function endWithPrompt(kind, note) {
  stopSilenceWatch();
  addSystemMsg(note);
  postJSON("/api/prompt", { session_id: sessionId, kind })
    .then(data => {
      addHostLine(data.text);
      // 若 TTS 音频迟迟未到，使用定时兜底关闭通话。
      setTimeout(() => { if (sessionId) doClose(); }, 20000);
    })
    .catch(err => {
      addSystemMsg("结束语播报失败：" + err.message);
      doClose();
    });
}

// 等当前回复在浏览器播放完成后再关闭通话，避免截断尾音。
function closeAfterPlayback() {
  const deadline = Date.now() + 20000;
  const tick = () => {
    if (!sessionId) return;
    if (assistantBusy() && Date.now() < deadline) { setTimeout(tick, 300); return; }
    setTimeout(() => { if (sessionId) doClose(); }, 500);
  };
  tick();
}

// ── 上游事件分发：更新转写、播放语音并同步通话状态 ─────────────────────────────
function summarizeEvent(event) {
  const type = event.type || "";
  const parts = [type];
  if (event.item_id) parts.push("item=" + event.item_id);
  if (event.event_id) parts.push("event_id=" + event.event_id);
  if (event.text) parts.push("text=" + JSON.stringify(event.text).slice(0, 300));
  if (event.transcript) parts.push("transcript=" + JSON.stringify(event.transcript).slice(0, 300));
  if (event.delta && typeof event.delta === "object" && event.delta.text) {
    parts.push("delta.text=" + JSON.stringify(event.delta.text).slice(0, 300));
  }
  if (event.delta && typeof event.delta === "string") {
    parts.push("delta=" + JSON.stringify(event.delta).slice(0, 200));
  }
  if (event.audio) parts.push("audio=" + String(event.audio).length + "b");
  if (event.message) parts.push("message=" + JSON.stringify(event.message).slice(0, 300));
  if (event.status) parts.push("status=" + event.status);
  if (event.response) parts.push("response=" + JSON.stringify(event.response).slice(0, 500));
  if (event.session) parts.push("session=" + JSON.stringify(event.session).slice(0, 500));
  if (event.error) parts.push("error=" + JSON.stringify(event.error).slice(0, 500));
  return parts.join(" ");
}
// 高频增量事件（尤其是音频帧）不写入调试面板，避免长通话持续堆积 DOM。
const NOISY_UPSTREAM_EVENT_TYPES = new Set([
  "response.output_audio.delta",
  "response.output_text.delta",
  "conversation.item.input_audio_transcription.delta",
]);
function handleUpstream(event) {
  if (!NOISY_UPSTREAM_EVENT_TYPES.has(event.type)) logEvent("↓ " + summarizeEvent(event));
  switch (event.type) {
    case "response.created":
      assistantAudioStarted = false;
      assistantAudioDone = false;
      assistantResponseDone = false;
      break;
    case "session.created":
      if (openingText) {
        addHostLine(openingText);
        openingPending = true;
        showOpeningStatus();
      }
      break;
    case "conversation.item.input_audio_transcription.started":
      markUserActivity();
      openingPending = false;
      clearOpeningPlaybackWatch();
      assistantSpeaking = false;
      audio.stopPlayback().catch(() => {});
      // 本地检测到用户说话时可能已先创建记录行，此处复用并补上上游 item_id。
      if (!activeUserMessage || (event.item_id && activeUserMessage.itemId && activeUserMessage.itemId !== event.item_id)) {
        activeUserMessage = addMessage("user", event.item_id);
      }
      if (!activeUserMessage.itemId) activeUserMessage.itemId = event.item_id || null;
      activeUserMessage.content.textContent = "说话中…";
      setCallBubble("用户说话中…");
      break;
    case "conversation.item.input_audio_transcription.delta":
      markUserActivity();
      break;
    case "conversation.item.input_audio_transcription.completed":
      markUserActivity();
      {
        const answer = event.text || event.transcript || "";
        setQuestion(answer, event.item_id);
      }
      break;
    case "response.output_audio.started":
      assistantSpeaking = true;
      assistantAudioStarted = true;
      assistantAudioDone = false;
      assistantResponseDone = false;
      audio.startPlayback().catch(() => {});
      scheduleAssistantTextReveal();
      setCallBubble(openingPending ? "正在播报开场白…" : "回复中…");
      break;
    case "response.output_audio.delta": {
      const audioDelta = event.audio || event.delta || "";
      if (audioDelta) {
        audio.enqueuePlayback(base64ToBytes(audioDelta)).catch(() => {});
        scheduleAssistantTextReveal();
      }
      break;
    }
    case "response.output_audio.done":
      assistantSpeaking = false;
      assistantAudioDone = true;
      markActivity();
      audio.finishPlayback().then(scheduleAssistantTextReveal).catch(() => {});
      if (autoCloseAfterAudio && sessionId) {
        autoCloseAfterAudio = false;
        addSystemMsg("检测到结束语，播放完毕后自动挂断…");
        closeAfterPlayback();
      }
      break;
    case "response.output_text.delta":
      appendAnswer(event.text || (event.delta && event.delta.text) || "");
      break;
    case "response.output_text.done":
      finishAnswer(event.text || (event.delta && event.delta.text) || "");
      break;
    case "response.done":
      assistantResponseDone = true;
      if (activeAssistantMessage) finishAnswer("");
      else clearAssistantTextReveal();
      if (openingPending) {
        showOpeningStatus();
        waitForOpeningPlayback();
      } else {
        setCallBubble("正在听…");
      }
      break;
    case "conversation.item.input_audio_transcription.failed":
      setQuestion("（识别失败）");
      break;
    case "error":
      showError("上游错误", event.message || JSON.stringify(event));
      break;
  }
}

// ── HTTP 请求、文件读取与面试准备 ─────────────────────────────────────────────
async function postJSON(url, payload) {
  const resp = await fetch(API_BASE + url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) throw new Error(data.error || "HTTP " + resp.status);
  return data;
}

const RESUME_EXTENSIONS = new Set(["txt", "md", "text", "docx", "pdf"]);
const JOB_DESCRIPTION_EXTENSIONS = new Set(["txt", "md", "text"]);
const IMAGE_MIME_BY_EXTENSION = { png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp" };
function fileExtension(filename) {
  const name = String(filename || "");
  const dot = name.lastIndexOf(".");
  return dot < 0 ? "" : name.slice(dot + 1).toLowerCase();
}
function screenshotMimeType(file) {
  if (["image/png", "image/jpeg", "image/webp"].includes(file.type)) return file.type;
  if (file.type && file.type !== "application/octet-stream") return "";
  return IMAGE_MIME_BY_EXTENSION[fileExtension(file.name)] || "";
}

async function parseInterviewFile(file, label, allowedExtensions, supportedFormats) {
  if (!allowedExtensions.has(fileExtension(file.name))) {
    throw new Error(label + "文件仅支持 " + supportedFormats + " 格式。");
  }
  if (file.size > 8 * 1024 * 1024) {
    throw new Error(label + "不能超过 8 MB。");
  }
  const bytes = new Uint8Array(await file.arrayBuffer());
  const result = await postJSON("/api/document", { filename: file.name, content_base64: bytesToBase64(bytes) });
  return result.text || "";
}

function renderJobScreenshotList() {
  els.jobScreenshotList.replaceChildren();
  jobScreenshots.forEach((file, index) => {
    const item = document.createElement("div");
    item.className = "upload-preview";
    const image = document.createElement("img");
    image.src = URL.createObjectURL(file);
    image.alt = "岗位截图 " + (index + 1);
    image.onload = () => URL.revokeObjectURL(image.src);
    image.onerror = () => URL.revokeObjectURL(image.src);
    const name = document.createElement("span");
    name.textContent = file.name;
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "remove-upload-btn";
    remove.setAttribute("aria-label", "移除 " + file.name);
    remove.textContent = "×";
    remove.addEventListener("click", () => {
      if (preparationBusy || sessionId) return;
      invalidateMaterials();
      jobScreenshots.splice(index, 1);
      renderJobScreenshotList();
    });
    item.append(image, name, remove);
    els.jobScreenshotList.appendChild(item);
  });
}

async function addJobInfoFiles(files) {
  if (preparationBusy || sessionId) return;
  const selected = Array.from(files || []);
  if (!selected.length) return;
  invalidateMaterials();
  if (jobInfoLoading) {
    els.prepStatus.textContent = "岗位文件正在读取，请稍后再添加。";
    return;
  }

  const textFiles = [];
  const imageFiles = [];
  for (const file of selected) {
    if (screenshotMimeType(file)) imageFiles.push(file);
    else if (JOB_DESCRIPTION_EXTENSIONS.has(fileExtension(file.name))) textFiles.push(file);
    else {
      els.prepStatus.textContent = "岗位资料仅支持 TXT、MD、TEXT、PNG、JPG 或 WebP 文件。";
      return;
    }
  }
  const combinedScreenshots = [...jobScreenshots, ...imageFiles];
  if (combinedScreenshots.length > 4) {
    els.prepStatus.textContent = "岗位截图最多上传 4 张。";
    return;
  }
  if (combinedScreenshots.some(file => file.size > 8 * 1024 * 1024) ||
      combinedScreenshots.reduce((sum, file) => sum + file.size, 0) > 10 * 1024 * 1024) {
    els.prepStatus.textContent = "每张截图不超过 8 MB，全部截图合计不超过 10 MB。";
    return;
  }

  jobInfoLoading = true;
  els.jobInfoDropzone.classList.add("is-loading");
  try {
    const importedText = [];
    for (const file of textFiles) {
      const text = await parseInterviewFile(file, "岗位信息", JOB_DESCRIPTION_EXTENSIONS, "TXT、MD 或 TEXT");
      if (text.trim()) importedText.push("【" + file.name + "】\n" + text.trim());
    }
    if (importedText.length) {
      const currentText = els.jobDescription.value.trim();
      els.jobDescription.value = [currentText, ...importedText].filter(Boolean).join("\n\n");
    }
    jobScreenshots = combinedScreenshots;
    renderJobScreenshotList();
    const summary = [];
    if (textFiles.length) summary.push("已导入 " + textFiles.length + " 个岗位文本文件");
    if (imageFiles.length) summary.push("已添加 " + imageFiles.length + " 张岗位截图");
    els.prepStatus.textContent = summary.join("，") || "岗位资料已更新。";
  } catch (err) {
    els.prepStatus.textContent = "岗位文件读取失败：" + err.message;
  } finally {
    jobInfoLoading = false;
    els.jobInfoDropzone.classList.remove("is-loading");
  }
}

async function loadResumeFile(files) {
  if (preparationBusy || sessionId) return;
  const selected = Array.from(files || []);
  const sequence = ++resumeLoadSequence;
  resumeLoading = false;
  els.resumeDropzone.classList.remove("is-loading");
  if (!selected.length) return;
  invalidateMaterials();

  const imageFiles = selected.filter(file => screenshotMimeType(file));
  const documentFiles = selected.filter(file => !screenshotMimeType(file));
  if (imageFiles.length && documentFiles.length) {
    els.prepStatus.textContent = "简历文件和简历图片请分开选择，一次上传一种类型。";
    return;
  }
  if (imageFiles.length) {
    const combinedImages = resumeSourceFile ? imageFiles : [...resumeImageFiles, ...imageFiles];
    if (combinedImages.length > 4) {
      els.prepStatus.textContent = "简历图片最多上传 4 张。";
      return;
    }
    if (combinedImages.some(file => file.size > 8 * 1024 * 1024) ||
        combinedImages.reduce((sum, file) => sum + file.size, 0) > 10 * 1024 * 1024) {
      els.prepStatus.textContent = "每张简历图片不超过 8 MB，全部简历图片合计不超过 10 MB。";
      return;
    }
    resumeSourceFile = null;
    resumeText = "";
    resumeImageFiles = combinedImages;
    els.resumeFileName.textContent = "简历图片（" + combinedImages.length + " 张）：" + combinedImages.map(file => file.name).join("、");
    els.resumeFileSelection.hidden = false;
    els.prepStatus.textContent = "简历图片已添加。";
    return;
  }

  if (documentFiles.length !== 1) {
    els.prepStatus.textContent = "简历文档一次只能上传一个；图片简历可上传最多 4 张。";
    return;
  }
  const file = documentFiles[0];
  if (!RESUME_EXTENSIONS.has(fileExtension(file.name))) {
    els.prepStatus.textContent = "简历仅支持 TXT、MD、TEXT、DOCX、PDF，或 PNG、JPG、WebP 图片。";
    return;
  }
  if (file.size > 8 * 1024 * 1024) {
    els.prepStatus.textContent = "简历文件不能超过 8 MB。";
    return;
  }

  resumeLoading = true;
  els.resumeDropzone.classList.add("is-loading");
  els.prepStatus.textContent = "正在读取简历文件…";
  try {
    const text = await parseInterviewFile(file, "简历", RESUME_EXTENSIONS, "TXT、MD、TEXT、DOCX 或 PDF");
    if (sequence !== resumeLoadSequence) return;
    if (!text.trim()) throw new Error("未能从文件中提取到简历文本");
    resumeText = text;
    resumeSourceFile = file;
    resumeImageFiles = [];
    els.resumeFileName.textContent = file.name;
    els.resumeFileSelection.hidden = false;
    els.prepStatus.textContent = "简历已读取。";
  } catch (err) {
    if (sequence === resumeLoadSequence) els.prepStatus.textContent = "简历读取失败：" + err.message;
  } finally {
    if (sequence === resumeLoadSequence) {
      resumeLoading = false;
      els.resumeDropzone.classList.remove("is-loading");
    }
  }
}

function bindFileDropzone(dropzone, input, onFiles) {
  input.addEventListener("change", () => {
    const files = Array.from(input.files || []);
    input.value = "";
    onFiles(files);
  });
  dropzone.addEventListener("keydown", event => {
    if (event.key !== "Enter" && event.key !== " ") return;
    event.preventDefault();
    input.click();
  });
  dropzone.addEventListener("dragover", event => {
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    dropzone.classList.add("is-dragging");
  });
  dropzone.addEventListener("dragleave", event => {
    if (!dropzone.contains(event.relatedTarget)) dropzone.classList.remove("is-dragging");
  });
  dropzone.addEventListener("drop", event => {
    event.preventDefault();
    dropzone.classList.remove("is-dragging");
    onFiles(Array.from(event.dataTransfer.files || []));
  });
}

bindFileDropzone(els.jobInfoDropzone, els.jobInfoFiles, addJobInfoFiles);
bindFileDropzone(els.resumeDropzone, els.resumeFile, loadResumeFile);
els.removeResumeFile.addEventListener("click", () => {
  if (preparationBusy || sessionId) return;
  invalidateMaterials();
  resumeLoadSequence++;
  resumeLoading = false;
  resumeSourceFile = null;
  resumeImageFiles = [];
  resumeText = "";
  els.resumeFileSelection.hidden = true;
  els.resumeFileName.textContent = "";
  els.resumeDropzone.classList.remove("is-loading");
  els.prepStatus.textContent = "简历文件已移除。";
});

function displayMaterials(data) {
  preparationId = data.preparation_id;
  materialSnapshot = data.materials;
  els.confirmedJob.value = materialSnapshot.job_description || "";
  els.confirmedResume.value = materialSnapshot.resume || "";
  els.materialsPanel.hidden = false;
  els.materialStatus.textContent = data.ok ? "请核对正文，确认后开始面试。" : data.error;
  els.prepStatus.textContent = data.ok ? "资料已读取，尚未调用出题和语音模型。" : "识别失败，原文件已保存。可重试读取，或手动补全正文后开始。";
  planReady = false; planSnapshot = null; planFinished = false; confirmedOptions = "";
  renderPlan([]);
  els.connectBtn.disabled = true;
  els.prepareBtn.disabled = false;
}

async function readMaterials() {
  if (preparationId && materialSnapshot?.status === "failed") {
    const retry = await postJSON("/api/materials", {
      preparation_id: preparationId, material_version: materialSnapshot.version,
      technical_question_count: Number(els.technicalQuestionCount.value),
      nontechnical_question_count: Number(els.nontechnicalQuestionCount.value), difficulty: els.difficulty.value,
    });
    displayMaterials(retry);
    return retry.ok;
  }
  if (materialSnapshot?.status === "ready") {
    const data = await postJSON("/api/materials", {
      job_description: els.confirmedJob.value.trim(), resume: els.confirmedResume.value.trim(),
      title: els.title.value.trim(), technical_question_count: Number(els.technicalQuestionCount.value),
      nontechnical_question_count: Number(els.nontechnicalQuestionCount.value), difficulty: els.difficulty.value,
    });
    preparationRevision = 0;
    voiceRetryId = "";
    practiceSource = null;
    displayMaterials(data);
    return data.ok;
  }
  const jobDescription = els.jobDescription.value.trim();
  const resume = resumeText.trim();
  const technicalQuestionCount = Number(els.technicalQuestionCount.value);
  const nontechnicalQuestionCount = Number(els.nontechnicalQuestionCount.value);
  if (jobInfoLoading || resumeLoading) {
    els.prepStatus.textContent = "文件仍在读取，请完成后再开始面试。";
    return false;
  }
  const hasResume = Boolean((resumeSourceFile && resume) || resumeImageFiles.length);
  if ((!jobDescription && !jobScreenshots.length) || !hasResume) {
    els.prepStatus.textContent = "请提供岗位文字或截图，并上传简历文件或图片。";
    return false;
  }
  if (jobDescription.length > 60000 || resume.length > 60000) {
    els.prepStatus.textContent = "岗位介绍或简历内容过长，请控制在 6 万字以内。";
    return false;
  }
  if (resumeSourceFile && (!RESUME_EXTENSIONS.has(fileExtension(resumeSourceFile.name)) || resumeSourceFile.size > 8 * 1024 * 1024)) {
    els.prepStatus.textContent = "简历文件仅支持 TXT、MD、TEXT、DOCX、PDF，且不能超过 8 MB。";
    return false;
  }
  if (resumeImageFiles.length > 4 || resumeImageFiles.some(file => !screenshotMimeType(file) || file.size > 8 * 1024 * 1024) ||
      resumeImageFiles.reduce((sum, file) => sum + file.size, 0) > 10 * 1024 * 1024) {
    els.prepStatus.textContent = "简历图片需为 PNG、JPG 或 WebP；最多 4 张、单张不超过 8 MB、合计不超过 10 MB。";
    return false;
  }
  if (jobScreenshots.length > 4 || jobScreenshots.some(file => !screenshotMimeType(file) || file.size > 8 * 1024 * 1024) ||
      jobScreenshots.reduce((sum, file) => sum + file.size, 0) > 10 * 1024 * 1024) {
    els.prepStatus.textContent = "岗位截图需为 PNG、JPG 或 WebP；最多 4 张、单张不超过 8 MB、合计不超过 10 MB。";
    return false;
  }
  if (!Number.isInteger(technicalQuestionCount) || !Number.isInteger(nontechnicalQuestionCount) ||
      technicalQuestionCount < 0 || nontechnicalQuestionCount < 0 ||
      technicalQuestionCount > 10 || nontechnicalQuestionCount > 10 ||
      technicalQuestionCount + nontechnicalQuestionCount < 1 ||
      technicalQuestionCount + nontechnicalQuestionCount > 20) {
    els.prepStatus.textContent = "题量请设置为 0–10 道，技术与非技术题合计至少 1 道、最多 20 道。";
    return false;
  }
  if (!["easy", "medium", "hard"].includes(els.difficulty.value)) {
    els.prepStatus.textContent = "请选择有效的面试难度。";
    return false;
  }
  preparationId = "";
  els.prepStatus.textContent = "正在分析岗位资料与简历，准备面试…";
  try {
    const screenshots = await Promise.all(jobScreenshots.map(async file => ({
      filename: file.name,
      mime_type: screenshotMimeType(file),
      content_base64: bytesToBase64(new Uint8Array(await file.arrayBuffer())),
    })));
    const resumeDocument = resumeSourceFile ? {
      filename: resumeSourceFile.name,
      content_base64: bytesToBase64(new Uint8Array(await resumeSourceFile.arrayBuffer())),
    } : null;
    const resumeImages = await Promise.all(resumeImageFiles.map(async file => ({
      filename: file.name,
      mime_type: screenshotMimeType(file),
      content_base64: bytesToBase64(new Uint8Array(await file.arrayBuffer())),
    })));
    // 准备阶段把岗位、简历、截图、题量和难度交给服务端生成面试方案。
    const data = await postJSON("/api/materials", {
      job_description: jobDescription,
      resume,
      title: els.title.value.trim(),
      resume_document: resumeDocument,
      resume_images: resumeImages,
      job_screenshots: screenshots,
      technical_question_count: technicalQuestionCount,
      nontechnical_question_count: nontechnicalQuestionCount,
      difficulty: els.difficulty.value,
    });
    displayMaterials(data);
    setStatus(data.ok ? "待核对资料" : "识别失败", data.ok ? "ok" : "error");
    if (!els.historyModal.hidden) loadHistory();
    return data.ok;
  } catch (err) {
    els.prepStatus.textContent = "准备失败：" + err.message;
    showError("面试准备失败", err.message);
    return false;
  }
}

els.materialsBtn.addEventListener("click", async () => {
  if (preparationBusy || sessionId || jobInfoLoading || resumeLoading) return;
  setPreparationBusy(true);
  els.materialsBtn.disabled = true;
  els.connectBtn.disabled = true;
  try {
    const hasImages = !!(jobScreenshots.length || resumeImageFiles.length ||
      materialSnapshot?.sources?.job_images?.length || materialSnapshot?.sources?.resume_images?.length);
    if (!(await runPreflight(false, hasImages))) return;
    renderPlan([]);
    await readMaterials();
  } catch (error) {
    showError("资料读取失败", error.message);
  } finally {
    setPreparationBusy(false);
    els.materialsBtn.disabled = false;
    els.connectBtn.disabled = !planIsCurrent();
  }
});

async function prepareInterviewPlan() {
  if (!preparationId || !materialSnapshot) {
    els.prepStatus.textContent = "请先读取并核对资料。";
    return false;
  }
  const settings = {
    technical_question_count: Number(els.technicalQuestionCount.value),
    nontechnical_question_count: Number(els.nontechnicalQuestionCount.value), difficulty: els.difficulty.value,
  };
  const currentKey = JSON.stringify(settings);
  const job = els.confirmedJob.value.trim(), resume = els.confirmedResume.value.trim();
  if (voiceRetryId || practiceSource) {
    if (job === materialSnapshot.job_description && resume === materialSnapshot.resume && currentKey === planSettingsKey) return true;
    throw new Error("连接后修改资料或题量，请重新点击“读取并核对资料”创建新方案。");
  }
  if (!materialSnapshot.confirmed || job !== materialSnapshot.job_description || resume !== materialSnapshot.resume) {
    const confirmed = await postJSON("/api/materials/confirm", {
      preparation_id: preparationId, material_version: materialSnapshot.version, job_description: job, resume,
    });
    materialSnapshot = confirmed.materials;
  }
  els.prepStatus.textContent = "正文已确认，正在生成题目…";
  const data = await postJSON("/api/prepare", {
    preparation_id: preparationId, material_version: materialSnapshot.version,
    preparation_revision: preparationRevision, title: els.title.value.trim(), ...settings,
  });
  preparationRevision = data.preparation_revision || 0;
  if (!data.ok) throw new Error(data.error || "出题失败，资料已保留，可再次点击开始重试。");
  planSnapshot = data.plan; planFinished = false; planReady = true;
  renderPlan(data.plan.questions);
  if (!els.title.value.trim()) els.title.value = data.plan.role_title || "模拟面试";
  els.evaluationCriteria.value = (data.plan.evaluation_criteria || []).join("、");
  planSettingsKey = currentKey;
  els.planStatus.textContent = "方案已准备。请确认模式和配置，再点击开始面试。";
  return true;
}

els.prepareBtn.addEventListener("click", async () => {
  if (preparationBusy || sessionId || !materialSnapshot) return;
  setPreparationBusy(true); els.connectBtn.disabled = true; els.materialsBtn.disabled = true;
  try {
    if (await runPreflight(false, false)) await prepareInterviewPlan();
  } catch (error) { showError("准备失败", error.message); els.planStatus.textContent = error.message; }
  finally {
    setPreparationBusy(false); els.materialsBtn.disabled = false; els.connectBtn.disabled = !planIsCurrent();
  }
});

async function confirmCurrentPlan() {
  if (!planIsCurrent()) throw new Error("请先重新准备面试，不能使用过期方案。");
  if (voiceRetryId || practiceSource) {
    if (confirmedOptions && confirmedOptions !== optionsKey()) throw new Error("重连须保持原模式和追问设置；修改配置请重新读取资料并准备。");
    if (JSON.stringify(getQuestions()) !== JSON.stringify(planSnapshot.questions)) throw new Error("重连须使用已确认题目；修改题目请重新读取资料并准备。");
    return;
  }
  const payload = { preparation_id: preparationId, material_version: materialSnapshot.version,
    plan_version: planSnapshot.version, mode: els.interviewMode.value, max_followups: Number(els.maxFollowups.value) };
  if (payload.mode === "practice") payload.questions = getQuestions();
  const data = await postJSON("/api/plan/confirm", payload);
  planSnapshot = data.plan;
  confirmedOptions = optionsKey();
  renderPlan(planSnapshot.questions);
}

// ── JEV 报告渲染由 report.js 负责 ───────────────────────────────────────────
async function runExtraction(sid, retryFailed = false, revision = null) {
  // 保留历史 API 名称；此请求只读取完整转写并由 JEV 分两阶段判断、评分。
  // 同一条临时消息更新为最终结果，避免报告已生成后仍残留“正在整理”。
  const evaluationMessage = addSystemMsg("通话已结束，正在整理评价…");
  els.evaluationStatus.textContent = "正在整理评价…";
  setDurationStatus("评价中");
  setCallBubble("正在整理评价…");
  setStatus("评价中…");
  try {
    const payload = { session_id: sid, retry_failed: retryFailed };
    if (retryFailed) payload.expected_revision = revision;
    const data = await postJSON("/api/extract", payload);
    const report = data.answers || {};
    renderFinalReport(report, sid);
    const complete = report.jev?.available && !report.jev?.partial;
    evaluationMessage.textContent = complete ? "模拟面试结束，评价报告已生成。" : "转写已保存，部分评估未完成，可在报告中重试失败阶段。";
    setStatus(complete ? "已完成" : "评估待恢复", complete ? "ok" : "error");
    setDurationStatus(complete ? "已完成" : "评估待恢复");
    setCallBubble("面试已结束");
    if (!els.historyModal.hidden) loadHistory();
  } catch (err) {
    evaluationMessage.textContent = "面试评价生成失败：" + err.message;
    els.evaluationStatus.textContent = "完整评价生成失败";
    setStatus("评价失败", "error");
    setDurationStatus("评价失败");
    setCallBubble("评价失败");
    const retry = makeNode("button", "recovery-button", "重新读取 / 生成报告");
    retry.type = "button";
    retry.addEventListener("click", async () => { retry.disabled = true; await runExtraction(sid); });
    els.evaluationContent.replaceChildren(makeNode("p", "", err.message), retry);
  }
}

// ── 历史记录列表与详情由 history.js 负责 ────────────────────────────────────
// ── 通话结束与最终评价触发 ────────────────────────────────────────────────────
let finishedSid = "";
const CLOSE_REASONS = {
  audio_idle: "服务端长时间未收到音频，已自动挂断",
  max_duration: "超过最长通话时长，服务端已自动挂断",
  sse_disconnect: "事件流断开，服务端已自动挂断",
  control_error: "题目控制结果不确定，可复用已确认方案重新连接",
  upstream: "上游已结束会话",
};
async function finishCall(sid, reason) {
  if (!sid || finishedSid === sid) return;
  finishedSid = sid;
  if (["upstream_error", "local_error", "audio_uplink_error", "audio_uplink_disconnect", "sse_error", "sse_disconnect", "control_error"].includes(reason)) voiceRetryId = sid;
  planFinished = true;
  const qs = getQuestions();
  // 若有题目待评估，保留通话页以便显示最终报告。
  await teardown(qs.length > 0);
  renderPlan(interviewPlan);
  progressUI.stop();
  if (CLOSE_REASONS[reason]) addSystemMsg(CLOSE_REASONS[reason]);
  if (qs.length) {
    await runExtraction(sid);
  } else {
    setDurationStatus("已结束");
    setCallBubble("面试已结束");
    addSystemMsg("通话已结束");
    setStatus("已结束");
  }
}
// 通知服务端释放上游会话；若会话已经结束，此操作不会产生影响。
function closeUpstream(sid, reason) {
  if (sid) postJSON("/api/close", { session_id: sid, reason }).catch(() => {});
}

// ── 释放浏览器侧音频、播放器和事件流资源 ──────────────────────────────────────
async function teardown(keepPage) {
  openingPending = false;
  clearOpeningPlaybackWatch();
  clearAssistantTextReveal();
  assistantAudioStarted = assistantAudioDone = assistantResponseDone = false;
  stopDuration();
  stopSilenceWatch();
  await audio.stopRecording(false);
  audio.closeUplink();
  audio.stopPlayback().catch(() => {});
  if (evtSource) { evtSource.close(); evtSource = null; }
  activeUserMessage = null;
  activeAssistantMessage = null;
  sessionId = "";
  setPreparationBusy(false);
  if (!keepPage) hideCallPage();
  els.connectBtn.disabled     = false;
  els.materialsBtn.disabled   = false;
  els.confirmedJob.disabled   = !!practiceSource;
  els.confirmedResume.disabled = !!practiceSource;
  els.connectBtn.disabled = !voiceRetryId;
  els.connectBtn.textContent = voiceRetryId ? "复用方案重新连接" : "确认方案并开始面试";
  els.closeBtn.disabled       = true;
  els.recordBtn.disabled      = true;
  els.forceCommitBtn.disabled = true;
  setStatus("未连接");
  setHeroState("未连接");
}

// ── 创建面试会话并订阅服务端 SSE 事件 ─────────────────────────────────────────
els.connectBtn.addEventListener("click", async () => {
  if (preparationBusy || sessionId) return;
  if (!planIsCurrent()) { invalidatePlan(); return; }
  setPreparationBusy(true);
  els.connectBtn.disabled = true;
  els.materialsBtn.disabled = true;
  try {
    if (!(await runPreflight(false, false))) {
      setPreparationBusy(false);
      els.materialsBtn.disabled = false;
      els.connectBtn.disabled = false;
      return;
    }
    await confirmCurrentPlan();
  } catch (error) {
    showError("准备失败", error.message);
    els.prepStatus.textContent = error.message;
    setPreparationBusy(false);
    els.materialsBtn.disabled = false;
    els.connectBtn.disabled = false;
    return;
  }
  const topic     = materialSnapshot.job_description;
  const resume    = materialSnapshot.resume;
  const questions = getQuestions();
  const title     = els.title.value.trim() || "模拟面试";
  const hasResume = Boolean(resume);
  if ((!topic && !jobScreenshots.length) || !hasResume || !questions.length || !preparationId) {
    els.prepStatus.textContent = "面试准备信息不完整，请检查岗位资料和简历后重试。";
    els.connectBtn.disabled = false;
    setPreparationBusy(false);
    els.materialsBtn.disabled = false;
    return;
  }
  const opening   = openingText = practiceSource ? "这次只练习一道题。" + questions[0].question : renderOpening(DEFAULT_OPENING, title);
  openingPending = Boolean(opening);
  clearOpeningPlaybackWatch();
  closingText     = practiceSource ? "本题练习结束，感谢你的回答，再见。" : DEFAULT_CLOSING;
  localStorage.setItem(TITLE_STORAGE, els.title.value.trim());
  localStorage.setItem(CRITERIA_STORAGE, els.evaluationCriteria.value.trim());

  setStatus("连接中…");
  setHeroState("连接中…", "ok");
  els.evaluationStatus.textContent = "等待面试结束后统一评估";

  try {
    const data = await postJSON("/api/session", {
      api_key:    "",
      archive_id: voiceRetryId || preparationId,
      material_version: materialSnapshot.version,
      plan_version: planSnapshot.version || undefined,
      topic,
      title,
      resume,
      evaluation_criteria: els.evaluationCriteria.value.trim(),
      opening,
      closing:  closingText,
      agent_role: "你是一名专业、友善的模拟面试官。",
      questions,
      speed:    0,
      loudness: 0,
    });
    sessionId = data.session_id;
    planFinished = false;
    renderPlan(planSnapshot.questions);
    progressUI.render(null);
    setPreparationBusy(false);
    voiceRetryId = "";
    els.confirmedJob.disabled = true;
    els.confirmedResume.disabled = true;
    closeRequested = false;
    els.callCloseBtn.disabled = false;

    evtSource = new EventSource(API_BASE + "/api/events?session_id=" + encodeURIComponent(sessionId));

    evtSource.onmessage = async evt => {
      const msg = JSON.parse(evt.data);

      if (msg.type === "local.connected") {
        setStatus("通话中", "ok");
        setHeroState("已连接", "ok");
        logEvent("• connected session=" + sessionId);
        addSystemMsg("已连接 · session=" + sessionId);
        els.evaluationStatus.textContent = "面试结束后统一评估";
        els.evaluationContent.replaceChildren(makeNode("div", "evaluation-empty", "面试结束后将基于完整对话判断逐题回答状态，并由 JEV 统一评分。"));
        try {
          await audio.connectUplink(sessionId);
          startSilenceWatch();
          try {
            await audio.startRecording();
            if (openingPending) showOpeningStatus();
          } catch (err) {
            if (!sessionId) return;
            audio.setMutedState(true);
            audio.setUplinkMuted(true).catch(e => addSystemMsg("静音通知失败：" + e.message));
            audio.updateMicUi();
            els.recordBtn.disabled      = false;
            els.forceCommitBtn.disabled = false;
            setHeroState("麦克风已关", "ok");
            setCallBubble("麦克风已关");
            els.recordHint.textContent = micError(err);
            addSystemMsg(micError(err));
            showCallPage();
          }
          if (sessionId) els.closeBtn.disabled = false;
        } catch (err) {
          showError("音频连接失败", err.message);
          closeUpstream(sessionId, "audio_uplink_error");
        }
      }

      if (msg.type === "upstream.event") handleUpstream(msg.event || {});
      if (msg.type === "upstream.event" && msg.event?.type === "session.created") progressUI.refresh();
      if (msg.type === "local.progress") progressUI.render(msg.progress);
      if (msg.type === "local.control_question") addHostLine(msg.text);

      if (msg.type === "local.error") {
        showError("连接错误", msg.message || "未知错误");
        logEvent("• error: " + msg.message);
        closeUpstream(sessionId, "local_error");
        voiceRetryId = sessionId;
      }

      if (msg.type === "local.closed") {
        logEvent("• session closed");
        await finishCall(sessionId, msg.reason);
      }

      if (msg.type === "local.warning") {
        logEvent("• warning: " + msg.message);
        addSystemMsg("warning: " + msg.message);
      }
    };

    evtSource.onerror = () => {
      if (!sessionId) return;
      showError("事件流断开", "SSE connection lost");
      const sid = sessionId;
      closeUpstream(sid, "sse_error");
      finishCall(sid, "sse_error");
    };
  } catch (err) {
    showError("通话创建失败", err.message);
    voiceRetryId = voiceRetryId || preparationId;
    els.connectBtn.textContent = "复用方案重新连接";
    setStatus("错误", "error");
    setHeroState("连接失败");
    els.connectBtn.disabled = false;
    els.materialsBtn.disabled = false;
    setPreparationBusy(false);
  }
});

// ── 麦克风开关 ────────────────────────────────────────────────────────────────
els.recordBtn.addEventListener("click", async () => {
  if (!audio.isRecording()) {
    if (!sessionId) return;
    try {
      await audio.startRecording();
      await audio.setUplinkMuted(false);
    } catch (error) { showError("麦克风开启失败", error.message); }
    return;
  }
  const muted = audio.toggleMuted();
  audio.setUplinkMuted(muted).catch(err => addSystemMsg("静音切换失败：" + err.message));
  if (muted) {
    setHeroState("麦克风已关", "ok");
    setCallBubble("麦克风已关");
    addSystemMsg("麦克风已关闭，已停止上行音频（input_audio_mute.commit）。");
  } else {
    setHeroState("正在听…", "listening");
    setCallBubble("正在听…");
  }
});

// ── 手动提交当前音频缓冲 ──────────────────────────────────────────────────────
els.forceCommitBtn.addEventListener("click", () => {
  if (!sessionId) return;
  logEvent("↑ input_audio_buffer.commit (force)");
  audio.drainAndCommit().then(() => { if (sessionId && !audio.isMuted()) audio.startPump(); }).catch(err => {
    addSystemMsg("提交当前语音失败：" + err.message);
  });
});

// ── 手动结束通话 ──────────────────────────────────────────────────────────────
async function doClose() {
  if (!sessionId || closeRequested) return;
  closeRequested = true;
  els.closeBtn.disabled       = true;
  els.callCloseBtn.disabled   = true;
  els.recordBtn.disabled      = true;
  els.forceCommitBtn.disabled = true;
  setCallBubble("正在关闭…");
  logEvent("↑ session.close");
  const sid = sessionId;
  await audio.stopRecording(true).catch(err => addSystemMsg("等待音频发送完成失败：" + err.message));
  await postJSON("/api/close", { session_id: sid }).catch(() => {});
  // 通常由 local.closed 事件触发最终评价；若 SSE 已断开，则在此直接收尾。
  if (!evtSource || evtSource.readyState === EventSource.CLOSED) await finishCall(sid);
}
els.closeBtn.addEventListener("click", doClose);
els.callCloseBtn.addEventListener("click", doClose);

// ── 页面关闭时用 sendBeacon 尽量通知服务端结束会话 ────────────────────────────
window.addEventListener("pagehide", () => {
  if (!sessionId) return;
  const body = JSON.stringify({ session_id: sessionId, reason: "pagehide" });
  navigator.sendBeacon(API_BASE + "/api/close", new Blob([body], { type: "application/json" }));
});

// ── 其他按钮事件 ──────────────────────────────────────────────────────────────
els.clearMessagesBtn.addEventListener("click", () => {
  els.messages.innerHTML = "";
  activeUserMessage = null;
  activeAssistantMessage = null;
  clearAssistantTextReveal();
});
els.clearEventsBtn.addEventListener("click", clearEventLog);
els.errorToastCloseBtn.addEventListener("click", () => { els.errorToast.hidden = true; });
