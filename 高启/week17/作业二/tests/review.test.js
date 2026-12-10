"use strict";
// 执行真实复盘组件，模型/HTTP 与浏览器 DOM 在边界替换。
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

class Element {
  constructor(tag, className, textContent = "") { Object.assign(this, { tag, className, textContent, children: [], handlers: {}, disabled: false }); }
  append(...items) { this.children.push(...items); }
  appendChild(item) { this.append(item); return item; }
  replaceChildren(...items) { this.children = items; }
  setAttribute() {}
  addEventListener(name, callback) { this.handlers[name] = callback; }
  async click() { if (!this.disabled) await this.handlers.click?.(); }
  scrollIntoView() { this.scrolled = true; }
  focus() { this.focused = true; }
}
const flat = node => [node, ...node.children.flatMap(flat)];
const text = node => flat(node).map(n => n.textContent).join(" ");
const evidence = {transcript_id:"t2", quote:"<img>候选人原文", role:"user", ts:"2026-12-09T01:00:00Z"};
const state = () => ({review:{status:"succeeded", revision:1, data:{questions:[{question_id:"q1", question:"问题一",
  evidence_state:"available", jev_status:"answered", asked_refs:[], answer_refs:[evidence],
  covered_points:[{point:"要点一", evidence:[evidence]}], missing_points:["要点二"]}]}},
  coach:{status:"not_generated",revision:0,data:null}, transcript:[{id:"t2", role:"user", text:evidence.quote, ts:evidence.ts}]});
function setup(initial = state(), fail = false) {
  const calls = [];
  const sandbox = {window:{InterviewDom:{makeNode:(...args)=>new Element(...args)}},
    fetch:async (url, options = {}) => {
      calls.push({url, body:options.body && JSON.parse(options.body)});
      if (fail && options.method === "POST") throw new Error("模拟网络断开");
      const result = options.method === "POST" ? state() : initial;
      if (url.endsWith('/coach')) result.coach = {status:"succeeded", revision:1, data:{strengths:[], improvements:["建议"], practice_focus:[], answers:[]}};
      return {ok:true,json:async()=>result};
    }};
  vm.createContext(sandbox);
  const file = path.join(__dirname,"../static/js/review.js");
  if (fs.existsSync(file)) vm.runInContext(fs.readFileSync(file,"utf8"),sandbox);
  assert.ok(sandbox.window.InterviewReview, "需要复盘组件");
  const ui = sandbox.window.InterviewReview.create({apiBase:"/voice-interview", sessionId:"session-a", initial});
  return {ui,calls};
}
test("复盘引用按纯文本显示并能定位完整原文，初始渲染不生成点评", async()=>{
  const {ui,calls} = setup();
  assert.match(text(ui.root), /候选人原文/);
  assert.match(text(ui.root), /未找到覆盖证据.*要点二/);
  assert.equal(calls.length,0);
  const button = flat(ui.root).find(n=>n.tag==='button' && n.textContent.includes('定位原文'));
  await button.click();
  assert.ok(flat(ui.root).some(n=>n.focused && n.textContent.includes('候选人原文')));
  assert.ok(flat(ui.root).some(n=>n.textContent.includes('<img>')));
});
test("教练点评只有主动点击才请求且不会触发 JEV", async()=>{
  const {ui,calls} = setup();
  await flat(ui.root).find(n=>n.tag==='button' && n.textContent==='生成教练点评').click();
  assert.deepEqual(calls.map(c=>c.url), ['/voice-interview/api/coach']);
  assert.match(text(ui.root), /建议/);
});
test("失败复盘按修订号单独重试，网络异常保留分数外的错误提示", async()=>{
  const initial = state(); initial.review={status:'failed',revision:4,data:null,error:'上次失败'};
  const {ui,calls} = setup(initial,true);
  await flat(ui.root).find(n=>n.tag==='button' && n.textContent==='重试证据复盘').click();
  assert.equal(calls[0].body.expected_revision,4);
  assert.equal(calls[0].body.retry_failed,true);
  assert.match(text(ui.root), /模拟网络断开/);
  assert.equal(flat(ui.root).find(n=>n.tag==='button' && n.textContent==='生成教练点评').disabled,true);
});
test("加载自动生成缺失复盘但不生成点评", async()=>{
  const initial=state(); initial.review={status:'not_generated',revision:0,data:null};
  const {ui,calls} = setup(initial);
  await ui.load(true);
  assert.deepEqual(calls.map(c=>[c.url,c.body?.session_id]), [
    ['/voice-interview/api/review?session_id=session-a',undefined], ['/voice-interview/api/review','session-a']]);
  assert.equal(calls.some(c=>c.url.endsWith('/coach')),false);
});

test("处理中可以只读刷新并显示后台完成结果，不重复生成", async()=>{
  const initial=state(); initial.review={status:'processing',revision:1,data:null};
  const {ui,calls} = setup(initial);
  await ui.load(true);
  const refresh = flat(ui.root).find(n=>n.tag==='button' && n.textContent==='刷新生成状态');
  assert.ok(refresh, '处理中的面板需要只读恢复入口');
  initial.review = state().review;
  await refresh.click();
  assert.equal(calls.length,2);
  assert.ok(calls.every(c=>c.body === undefined));
  assert.match(text(ui.root), /候选人原文/);
});

test("旧面板的迟到读取不会替换新场次的内容", async()=>{
  let finish;
  const sandbox={window:{InterviewDom:{makeNode:(...args)=>new Element(...args)}},
    fetch:()=>new Promise(resolve=>{finish=resolve;})};
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../static/js/review.js'),'utf8'),sandbox);
  const old=sandbox.window.InterviewReview.create({apiBase:'',sessionId:'old'});
  const pending=old.load();
  const initial=state(); initial.review.data.questions[0].question='新场次题目';
  const current=sandbox.window.InterviewReview.create({apiBase:'',sessionId:'new',initial});
  finish({ok:true,json:async()=>state()});
  await pending;
  assert.match(text(current.root), /新场次题目/);
  assert.doesNotMatch(text(current.root), /问题一/);
});
