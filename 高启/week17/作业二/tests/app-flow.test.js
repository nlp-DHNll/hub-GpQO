"use strict";
// 在浏览器边界使用轻量替身，执行真实页面调度，检查请求顺序和失败后的操作。
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

class Element {
  constructor(tag = "div") {
    this.tagName = tag; this.children = []; this.handlers = {}; this.value = "";
    this.style = {}; this.dataset = {}; this.disabled = false; this.hidden = true;
    this.classList = { add() {}, remove() {}, toggle() {} };
  }
  set innerHTML(value) { this.children = []; }
  append(...items) { this.children.push(...items); }
  appendChild(item) { this.children.push(item); return item; }
  replaceChildren(...items) { this.children = items; }
  setAttribute() {}
  scrollIntoView() {}
  closest() { return null; }
  addEventListener(name, callback) { (this.handlers[name] ||= []).push(callback); }
  async click() { for (const handler of this.handlers.click || []) await handler({}); }
  async change() { for (const handler of this.handlers.change || []) await handler({}); }
  async input() { for (const handler of this.handlers.input || []) await handler({}); }
  querySelectorAll(selector) { return this.children.filter(child => child.className === selector.slice(1)); }
  querySelector(selector) { return this.querySelectorAll(selector)[0]; }
}

function setup({ deny = false, failPrepare = false, failSession = false, onRequest = () => {} } = {}) {
  const elements = new Map();
  const get = id => { if (!elements.has(id)) elements.set(id, new Element()); return elements.get(id); };
  const requests = [];
  const snapshot = { version: 1, status: "ready", job_description: "统一岗位正文", resume: "统一简历正文" };
  const plan = { version: 1, role_title: "测试岗位", evaluation_criteria: ["专业能力"], match_analysis: [],
    questions: [{ id: "q1", question: "如何实现串口？", category: "technical", focus: "串口", expected_points: ["中断"] }] };
  let prepareFailed = false, sessionFailed = false;
  const document = { getElementById: get, createElement: tag => new Element(tag),
    createTextNode: text => ({ textContent: text }), addEventListener() {}, body: { classList: { add() {}, remove() {} } } };
  const states = {};
  const callState = Object.fromEntries(["setStatus", "setHeroState", "setCallBubble", "setDurationStatus",
    "showCallPage", "hideCallPage", "stopDuration"].map(name => [name, (...args) => { states[name] = args; }]));
  const sandbox = { document, location: { pathname: "/voice-interview/" },
    localStorage: { getItem() { return ""; }, setItem() {} },
    navigator: {}, setTimeout, clearTimeout, setInterval, clearInterval, performance,
    window: { addEventListener() {}, InterviewDom: { makeNode: (tag, className, textContent) => Object.assign(new Element(tag), { className, textContent }) },
      InterviewAudio: { bytesToBase64: bytes => Buffer.from(bytes).toString("base64"), base64ToBytes() {},
        create: () => ({ isRecording: () => false, isMuted: () => false, isPlayerBusy: () => false, isPlayerPlaying: () => false,
          async stopRecording() {}, closeUplink() {}, async stopPlayback() {} }) },
      InterviewCallState: { create: () => callState }, InterviewHistory: { create: () => ({ loadHistory() {} }) },
      InterviewReport: { render() {} }, InterviewPreflight: { async checkDevices() { if (deny) throw new Error("麦克风被拒绝"); return { peak: 0.2 }; } },
    }, EventSource: class { constructor() { this.readyState = 1; } close() {} },
    async fetch(url, options = {}) {
      const body = options.body ? JSON.parse(options.body) : null;
      requests.push({ url, body });
      onRequest(url, body, get);
      let result = {}, ok = true;
      if (url.includes("preflight")) result = { ready: true };
      else if (url.endsWith("/materials")) result = { ok: true, preparation_id: "archive", materials: snapshot };
      else if (url.endsWith("/plan/confirm")) {
        plan.version++;
        if (body.questions) plan.questions = body.questions;
        result = { ok: true, plan };
      }
      else if (url.endsWith("/confirm")) result = { materials: { ...snapshot, version: 2, confirmed: true,
        job_description: body.job_description, resume: body.resume } };
      else if (url.endsWith("/prepare")) {
        if (failPrepare && !prepareFailed) { prepareFailed = true; result = { ok: false, preparation_revision: 1, error: "模拟出题超时" }; }
        else result = { ok: true, plan };
      } else if (url.endsWith("/session")) {
        if (failSession && !sessionFailed) { sessionFailed = true; ok = false; result = { error: "模拟连接失败" }; }
        else result = { session_id: "voice-session" };
      }
      return { ok, async json() { return result; } };
    },
  };
  get("technicalQuestionCount").value = "1";
  get("nontechnicalQuestionCount").value = "0";
  get("difficulty").value = "medium";
  get("interviewMode").value = "simulation";
  get("maxFollowups").value = "2";
  const context = vm.createContext(sandbox);
  for (const script of ["preparation", "progress"]) {
    const file = path.join(__dirname, `../static/js/${script}.js`);
    if (fs.existsSync(file)) vm.runInContext(fs.readFileSync(file, "utf8"), context);
  }
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/js/app.js"), "utf8"), context);
  vm.runInContext("resumeSourceFile = { name: 'resume.txt', size: 10, arrayBuffer: async () => new ArrayBuffer(10) }; resumeText = '简历'; els.jobDescription.value = '岗位';", context);
  return { get, requests, context, states };
}

for (const outcome of ["success", "partial", "failure"]) {
  test(`结束评价的等待提示在${outcome}后更新，失败可重试`, async () => {
    const { get, context, states } = setup();
    // 执行真实报告渲染；只替代不属于本用例的云端证据复盘入口。
    context.window.InterviewReview = { create: () => ({ root: new Element(), load() {} }) };
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/js/report.js"), "utf8"), context);
    await get("materialsBtn").click();
    await get("prepareBtn").click();
    let resolve;
    context.fetch = () => new Promise(done => { resolve = done; });
    const finishing = vm.runInContext("finishCall('finished-test', 'client')", context);
    await new Promise(setImmediate);
    const waiting = get("messages").children.find(node => /正在整理评价/.test(node.textContent));
    assert.ok(waiting);
    resolve({ ok: outcome !== "failure", json: async () => outcome === "failure" ? { error: "模拟请求失败" } :
      { answers: { jev: { available: true, partial: outcome === "partial" } } } });
    await finishing;
    await new Promise(setImmediate);
    assert.equal(get("messages").children.some(node => /正在整理评价/.test(node.textContent)), false);
    assert.match(waiting.textContent, outcome === "success" ? /报告已生成/ : outcome === "partial" ? /部分评估未完成/ : /评价生成失败/);
    assert.equal(states.setDurationStatus[0], outcome === "success" ? "已完成" : outcome === "partial" ? "评估待恢复" : "评价失败");
    assert.match(get("evaluationStatus").textContent, outcome === "success" ? /报告已生成/ : outcome === "partial" ? /尚未完整完成/ : /生成失败/);
    if (outcome === "failure") {
      context.fetch = async () => ({ ok: true, json: async () => ({ answers: { jev: { available: true } } }) });
      await get("evaluationContent").children.at(-1).click();
      assert.equal(states.setStatus[0], "已完成");
      assert.equal(get("messages").children.some(node => /正在整理评价/.test(node.textContent)), false);
    }
  });
}

test("识别本次结束语后等待播放器播完再挂断，重复关闭不重复发送", async () => {
  const { context, requests } = setup();
  const timers = [];
  context.setTimeout = (callback, delay) => { timers.push({ callback, delay }); return timers.length; };
  context.clearTimeout = () => {};
  vm.runInContext(`sessionId = 'closing-test'; evtSource = new EventSource();
    audio.isPlayerBusy = () => true; audio.finishPlayback = async () => {};
    handleUpstream({type: 'response.output_text.done', text: '好的，今天的模拟面试就到这里。感谢你参加，祝你求职顺利，再见！'});
    handleUpstream({type: 'response.output_audio.done'});`, context);
  assert.equal(requests.some(r => r.url.endsWith('/close')), false);
  const checkPlayback = timers.find(timer => timer.delay === 300);
  assert.ok(checkPlayback);
  vm.runInContext('audio.isPlayerBusy = () => false', context);
  checkPlayback.callback();
  assert.equal(requests.some(r => r.url.endsWith('/close')), false);
  const close = timers.find(timer => timer.delay === 500);
  assert.ok(close);
  close.callback();
  await new Promise(setImmediate);
  await vm.runInContext('doClose()', context);
  assert.equal(requests.filter(r => r.url.endsWith('/close')).length, 1);
  assert.equal(requests.find(r => r.url.endsWith('/close')).body.session_id, 'closing-test');
});

test("麦克风拒绝时不发送资料识别、出题或语音创建请求", async () => {
  const { get, requests } = setup({ deny: true });
  await get("materialsBtn").click();
  assert.deepEqual(requests.map(request => request.url.split("?")[0]), ["/voice-interview/api/preflight"]);
  assert.match(get("preflightStatus").textContent, /拒绝/);
});

test("准备只生成方案，单独开始时才确认最终版本和创建语音", async () => {
  const { get, requests } = setup();
  await get("materialsBtn").click();
  assert.equal(get("confirmedResume").value, "统一简历正文");
  assert.equal(requests.some(request => request.url.endsWith("/prepare")), false);
  get("confirmedResume").value = "已纠正的简历";
  await get("prepareBtn").click();
  assert.equal(requests.some(request => request.url.endsWith("/session")), false);
  assert.equal(requests.some(request => request.url.endsWith("/prepare")), true);
  await get("connectBtn").click();
  const posts = requests.filter(request => request.body);
  assert.deepEqual(posts.map(request => request.url.split("/").pop()), ["materials", "confirm", "prepare", "confirm", "session"]);
  assert.equal(posts.at(-1).body.resume, "已纠正的简历");
  assert.equal(posts.at(-1).body.material_version, 2);
});

test("出题失败后可直接重试且不重新上传资料", async () => {
  const { get, requests } = setup({ failPrepare: true });
  await get("materialsBtn").click();
  await get("prepareBtn").click();
  assert.match(get("errorToastMessage").textContent, /出题超时/);
  assert.equal(get("prepareBtn").disabled, false);
  await get("prepareBtn").click();
  assert.equal(requests.filter(request => request.url.endsWith("/materials")).length, 1);
  assert.equal(requests.filter(request => request.url.endsWith("/session")).length, 0);
  assert.equal(requests.filter(request => request.url.endsWith("/prepare"))[1].body.preparation_revision, 1);
});

test("异步资料读取和出题期间锁定输入，结束失败后释放", async () => {
  const observed = [];
  const { get } = setup({ failPrepare: true, onRequest(url, body, get) {
    if (url.endsWith("/materials") || url.endsWith("/prepare")) {
      observed.push(["jobDescription", "confirmedResume", "difficulty", "resumeFile"].map(id => get(id).disabled));
    }
  } });
  await get("materialsBtn").click();
  await get("prepareBtn").click();
  assert.deepEqual(observed, [[true, true, true, true], [true, true, true, true]]);
  assert.equal(get("confirmedResume").disabled, false);
});

test("历史失败档案校正后可创建新资料，无需重新选择原文件", async () => {
  const { get, context, requests } = setup();
  vm.runInContext(`resumeSourceFile = null; resumeText = ''; els.jobDescription.value = '';
    resumeArchive({ metadata: { session_id: 'old', status: 'failed' }, preparation_settings: { technical_question_count: 1, nontechnical_question_count: 0 },
      materials: { status: 'ready', version: 2, confirmed: true, job_description: '历史岗位', resume: '历史简历' } });`, context);
  get("confirmedResume").value = "校正后的历史简历";
  await get("materialsBtn").click();
  assert.equal(requests.find(request => request.url.endsWith("/materials"))?.body.resume, "校正后的历史简历");
});

test("音频和 SSE 异常结束保留复用方案入口", async () => {
  for (const reason of ["audio_uplink_error", "audio_uplink_disconnect", "sse_error", "sse_disconnect", "control_error"]) {
    const { get, context } = setup();
    await get("materialsBtn").click();
    await get("prepareBtn").click();
    await get("connectBtn").click();
    await vm.runInContext(`finishCall('voice-session', '${reason}')`, context);
    assert.equal(vm.runInContext("voiceRetryId", context), "voice-session");
    assert.match(get("connectBtn").textContent, /复用/);
  }
});

test("连接创建失败后复用已经生成的方案，不重新调用准备接口", async () => {
  const { get, requests } = setup({ failSession: true });
  await get("materialsBtn").click();
  await get("prepareBtn").click();
  await get("connectBtn").click();
  await get("connectBtn").click();
  assert.equal(requests.filter(request => request.url.endsWith("/prepare")).length, 1);
  assert.equal(requests.filter(request => request.url.endsWith("/session")).length, 2);
});

test("模拟隐藏题目，练习编辑后会提交稳定 ID 与新题目", async () => {
  const { get, requests } = setup();
  await get("materialsBtn").click();
  await get("prepareBtn").click();
  assert.equal(get("questionsList").children.length, 0);
  get("interviewMode").value = "practice";
  await get("interviewMode").change();
  assert.equal(get("questionsList").children.length, 1);
  get("questionsList").children[0].querySelector(".plan-question").value = "解释 DMA";
  await get("connectBtn").click();
  const confirmation = requests.find(r => r.url.endsWith("/plan/confirm"));
  assert.equal(confirmation.body.questions[0].id, "q1");
  assert.equal(confirmation.body.questions[0].question, "解释 DMA");
  assert.equal(requests.find(r => r.url.endsWith("/session")).body.plan_version, 2);
});

test("题量和正文变化使已准备方案不可直接开始", async () => {
  for (const name of ["technicalQuestionCount", "confirmedResume"]) {
    const { get, requests } = setup();
    await get("materialsBtn").click();
    await get("prepareBtn").click();
    get(name).value = name === "technicalQuestionCount" ? "2" : "新的简历";
    await get(name).input();
    assert.equal(get("connectBtn").disabled, true);
    await get("connectBtn").click();
    assert.equal(requests.some(r => r.url.endsWith("/session")), false);
  }
});

test("练习失败重连锁定已确认题目，意外改值不会静默丢弃", async () => {
  const { get, requests } = setup({ failSession: true });
  get("interviewMode").value = "practice";
  await get("materialsBtn").click();
  await get("prepareBtn").click();
  await get("connectBtn").click();
  const input = get("questionsList").children[0].querySelector(".plan-question");
  assert.equal(input.disabled, true);
  input.value = "未确认的新题目";
  await get("connectBtn").click();
  assert.equal(requests.filter(r => r.url.endsWith("/session")).length, 1);
  assert.match(get("errorToastMessage").textContent, /题目.*重新/);
});

test("流程请求失败保留提示，旧事件不能回退修订号，结束后禁用控制", async () => {
  const { get, context } = setup();
  vm.runInContext(`sessionId = 'test'; progressUI.render({ revision: 2, phase: 'introduction', questions: [], max_followups: 2 });
    progressUI.render({ revision: 1, phase: 'introduction', questions: [], max_followups: 2 });
    fetch = async (_, options) => {
      if (JSON.parse(options.body).expected_revision !== 2) throw new Error('旧修订号');
      return { ok: false, json: async () => ({ error: '控制连接失败' }) };
    };`, context);
  await get("nextQuestionBtn").click();
  assert.match(get("progressStatus").textContent, /控制连接失败/);
  vm.runInContext("sessionId = ''; progressUI.stop()", context);
  assert.equal(get("nextQuestionBtn").disabled, true);
});

test("历史按模式与结束状态隐藏题目、要点及追问，匹配内容只作文本", async () => {
  const texts = node => [node.textContent || "", ...node.children.map(texts)].join(" ");
  for (const [mode, status, reveal] of [["simulation", "prepared", false], ["simulation", "completed", true], ["practice", "prepared", true]]) {
    const { get, context } = setup();
    vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/js/history.js"), "utf8"), context);
    vm.runInContext(`fetch = async url => ({ok: true, json: async () => url.endsWith('/api/history') ?
      {items: [{session_id: 'sample'}]} : { metadata: {session_id: 'sample', status: '${status}'},
        plan_confirmation: {mode: '${mode}'}, plan: {version: 2,
          questions: [{question: '隐藏题干', expected_points: ['隐藏要点']}],
          match_analysis: [{requirement: '<img onerror=alert(1)>', job_quote: '岗位原文', possible_followup: '隐藏追问'}]},
        files: ['plan_v2.json', 'session_config.json', 'summary.md', 'transcript.txt'] } });
      var realHistory = window.InterviewHistory.create({apiBase: '', elements: els});`, context);
    await vm.runInContext("realHistory.loadHistory()", context);
    await get("historyList").children[0].click();
    const content = texts(get("historyDetail"));
    for (const secret of ["隐藏题干", "隐藏要点", "隐藏追问", "plan_v2.json", "session_config.json", "summary.md"]) {
      assert.equal(content.includes(secret), reveal, `${mode}/${status}: ${secret}`);
    }
    assert.match(content, /<img onerror=alert\(1\)>/);
    assert.match(content, /未找到.*不代表不具备能力/);
  }
});

test("恢复单题重练锁定原题，设备检查后使用专用开场直接开始", async()=>{
  const {get,context,requests}=setup();
  vm.runInContext(`resumeArchive({metadata:{session_id:'practice',status:'prepared',practice_source:{source_session_id:'source'}},
    preparation_settings:{technical_question_count:1,nontechnical_question_count:0,difficulty:'medium'},
    materials:{status:'ready',version:1,confirmed:true,job_description:'岗位',resume:'简历'},
    plan_confirmation:{mode:'practice',max_followups:2,plan_version:1},
    plan:{version:1,role_title:'岗位',questions:[{id:'q1',question:'原题',category:'technical',focus:'串口',expected_points:['中断']}]}});`,context);
  assert.equal(get('questionsList').children[0].querySelector('.plan-question').disabled,true);
  assert.equal(get('confirmedResume').disabled,true);
  await get('connectBtn').click();
  assert.equal(requests.some(r=>r.url.endsWith('/plan/confirm')),false);
  const session=requests.find(r=>r.url.endsWith('/session'));
  assert.ok(session);
  assert.match(session.body.opening,/单题|只练习一道/);
  assert.doesNotMatch(session.body.opening,/自我介绍/);
  assert.match(session.body.closing,/本题/);
});
