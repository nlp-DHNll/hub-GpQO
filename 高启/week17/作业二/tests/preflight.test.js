"use strict";
// 验证实际设备检测逻辑的资源释放，不调用真实麦克风。
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

function setup({ deny = false, contextFails = false, manualClock = false } = {}) {
  let stopped = 0, closed = 0, tones = 0;
  let now = 0, deadline = 0, finish, sample;
  const listeners = {};
  class Context {
    constructor() { if (contextFails) throw new Error("audio init failed"); this.state = "running"; }
    createMediaStreamSource() { return { connect() {}, disconnect() {} }; }
    createAnalyser() { return { fftSize: 256, getByteTimeDomainData(buffer) { buffer.fill(140); }, disconnect() {} }; }
    createOscillator() { return { frequency: { value: 0 }, connect() {}, start() { tones++; }, stop() {}, disconnect() {} }; }
    createGain() { return { gain: { value: 0 }, connect() {}, disconnect() {} }; }
    async resume() {}
    async close() { closed++; }
  }
  const sandbox = { window: { isSecureContext: true, AudioContext: Context, addEventListener(type, cb) { listeners[type] = cb; } },
    navigator: { mediaDevices: { async getUserMedia() {
      if (deny) { const error = new Error("denied"); error.name = "NotAllowedError"; throw error; }
      return { getTracks() { return [{ stop() { stopped++; } }]; } };
    } } }, Audio: class { canPlayType() { return "probably"; } },
    Uint8Array, Date, setTimeout, clearTimeout, setInterval, clearInterval };
  if (manualClock) Object.assign(sandbox, {
    Date: { now: () => now },
    setTimeout(callback, delay) { finish = callback; deadline = now + delay; },
    setInterval(callback) { sample = callback; },
    clearInterval() { sample = null; },
  });
  const file = path.join(__dirname, "../static/js/preflight.js");
  if (fs.existsSync(file)) vm.runInNewContext(fs.readFileSync(file, "utf8"), sandbox);
  return { api: sandbox.window.InterviewPreflight, stats: () => ({ stopped, closed, tones }), listeners,
    advance(ms) { now += ms; sample?.(); if (now >= deadline) finish?.(); } };
}

test("默认留出八秒拾音并显示倒计时，不在用户刚准备说话时释放麦克风", async () => {
  const { api, stats, advance } = setup({ manualClock: true });
  const countdown = [];
  const pending = api.checkDevices({ playTone: true, onProgress: seconds => countdown.push(seconds) });
  await new Promise(setImmediate);
  advance(2000);
  await new Promise(setImmediate);
  assert.equal(stats().stopped, 0, "两秒后仍应等待用户说话");
  assert.deepEqual(countdown, [8, 6]);
  advance(5000);
  await new Promise(setImmediate);
  assert.equal(stats().stopped, 0, "八秒窗口结束前不能关闭麦克风");
  assert.equal(countdown.at(-1), 1);
  advance(1000);
  const result = await pending;
  assert.ok(result.peak > 0);
  assert.equal(countdown.at(-1), 0);
  assert.deepEqual(stats(), { stopped: 1, closed: 1, tones: 1 });
});

test("检测完成释放麦克风、音频上下文并播放测试音", async () => {
  const { api, stats } = setup();
  assert.ok(api, "缺少设备预检模块");
  const result = await api.checkDevices({ durationMs: 1, playTone: true });
  assert.ok(result.peak > 0);
  assert.deepEqual(stats(), { stopped: 1, closed: 1, tones: 1 });
});

test("拒绝麦克风权限必须失败，不能继续后续准备", async () => {
  const { api, stats } = setup({ deny: true });
  assert.ok(api, "缺少设备预检模块");
  await assert.rejects(api.checkDevices({ durationMs: 1 }), /麦克风|denied/);
  assert.equal(stats().stopped, 0);
});

test("音频初始化失败仍释放已经取得的音轨", async () => {
  const { api, stats } = setup({ contextFails: true });
  assert.ok(api, "缺少设备预检模块");
  await assert.rejects(api.checkDevices({ durationMs: 1 }), /audio init failed/);
  assert.equal(stats().stopped, 1);
});
