import { test } from "node:test";
import assert from "node:assert/strict";

import { allByClass, findByClass, evaluationElements, loadScripts, textOf } from "./dom-stub.mjs";

const loadHistory = () => loadScripts("static/js/dom.js", "static/js/report.js", "static/js/history.js").window.InterviewHistory;

test("历史详情渲染建议、逐题建议与实时评分趋势", () => {
  const history = loadHistory();
  const els = evaluationElements();
  history.renderHistoryDetail({
    metadata: { session_id: "a".repeat(32), title: "算法工程师", status: "completed", created_at: "2026-12-09T00:00:00Z" },
    files: ["report.json"],
    report: {
      overall_score: 42,
      summary: "整体有相关经验，细节不足。",
      strengths: ["讲清了检索链路"],
      improvements: ["补充量化结果"],
      recommendation: "用 STAR 结构练习。",
      question_results: [
        { question: "说说你的项目", category: "technical", status: "partial", score: 25, advice: "补上召回率提升的具体数字" },
        { question: "为什么选混合检索", category: "technical", status: "answered", score: 50 },
      ],
      live_scores: [
        { elapsed_seconds: 60, available: true, overall: 20 },
        { elapsed_seconds: 120, available: false, error: "JEV 请求失败" },
      ],
    },
    transcript: [{ role: "user", text: "我负责检索链路。", ts: "2026-12-09T00:00:10Z" }],
  }, "", els);

  const root = els.historyDetail.children[0];
  assert.equal(root.className, "history-record");
  const reportSection = findByClass(root, "history-report");
  assert.match(textOf(reportSection), /五维加权分 42 \/ 100/);
  assert.match(textOf(reportSection), /讲清了检索链路/);
  assert.match(textOf(reportSection), /补充量化结果/);
  assert.match(textOf(reportSection), /用 STAR 结构练习。/);
  const questions = allByClass(reportSection, "history-question");
  assert.match(textOf(questions[0]), /建议：补上召回率提升的具体数字/);
  assert.equal(findByClass(questions[1], "result-advice"), null);
  assert.ok(findByClass(reportSection, "live-score-trend")?.querySelector("polyline"), "历史详情应显示实时趋势");
  assert.deepEqual(allByClass(reportSection, "live-score-tick").map(textOf), ["01:00 · 20 分", "02:00 · 不可用"]);
  const link = findByClass(root, "history-files").querySelector("a");
  assert.equal(link.href, "/api/history/" + "a".repeat(32) + "/file?name=report.json");
});

test("建议生成失败的历史记录显示原因且不渲染空列表", () => {
  const history = loadHistory();
  const els = evaluationElements();
  history.renderHistoryDetail({
    metadata: { session_id: "b".repeat(32), title: "算法工程师", status: "completed" },
    files: [],
    report: { overall_score: 42, advice_error: "建议生成失败：LLM down", question_results: [] },
    transcript: [],
  }, "", els);

  const reportSection = findByClass(els.historyDetail.children[0], "history-report");
  assert.match(textOf(reportSection), /建议生成失败：LLM down/);
  assert.equal(findByClass(reportSection, "evaluation-list"), null);
  assert.equal(findByClass(reportSection, "live-score-trend"), null);
});
