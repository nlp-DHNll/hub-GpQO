"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

test("正式录音初始化失败也释放音轨，允许用户重新申请", async () => {
  let stopped = 0;
  const sandbox = { window: {}, navigator: { mediaDevices: { async getUserMedia() {
    return { getTracks: () => [{ stop() { stopped++; } }] };
  } } }, AudioContext: class { constructor() { throw new Error("设备初始化失败"); } },
    setTimeout, clearTimeout, setInterval, clearInterval };
  vm.runInNewContext(fs.readFileSync(path.join(__dirname, "../static/js/audio.js"), "utf8"), sandbox);
  const button = { classList: { toggle() {} }, setAttribute() {} };
  const audio = sandbox.window.InterviewAudio.create({
    elements: { meterFill2: { style: {} }, recordBtn: button }, getSessionId: () => "sid", apiBase: "",
    onUplinkError() {}, onUserVoice() {}, setHeroState() {}, setCallBubble() {}, showCallPage() {},
  });
  await assert.rejects(audio.startRecording(), /设备初始化失败/);
  assert.equal(stopped, 1);
  assert.equal(audio.isRecording(), false);
  await assert.rejects(audio.startRecording(), /设备初始化失败/);
  assert.equal(stopped, 2);
});
