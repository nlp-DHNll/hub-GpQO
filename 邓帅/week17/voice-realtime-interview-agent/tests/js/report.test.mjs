import { test } from "node:test";
import assert from "node:assert/strict";

import { allByClass, findByClass, evaluationElements, loadScripts, textOf } from "./dom-stub.mjs";

const loadReport = () => loadScripts("static/js/dom.js", "static/js/report.js").window.InterviewReport;
const tick = (overrides = {}) => ({
  type: "local.score", ts: 1700000000, elapsed_seconds: 60, turn_count: 4, available: true, partial: false,
  overall: 35, dimensions: [
    { key: "job_match", label: "岗位匹配度", score: 30, confidence: 0.8 },
    { key: "structure", label: "回答结构", score: 40, confidence: 0.7 },
  ],
  error: "", ...overrides,
});

test("resetLiveScore 渲染等待区并清空之前的实时评分", () => {
  const report = loadReport();
  const els = evaluationElements();
  report.renderLiveScore(tick(), els);

  report.resetLiveScore(els);

  const root = els.evaluationContent.children[0];
  assert.equal(root.className, "live-score");
  assert.match(textOf(findByClass(root, "live-score-meta")), /等待第一次评分/);
  assert.equal(findByClass(root, "live-score-overall"), null);
  report.renderLiveScore(tick({ elapsed_seconds: 120, overall: 50 }), els);
  // 重置后只包含新 tick，不残留旧的 35 分。
  const chips = allByClass(els.evaluationContent.children[0], "live-score-tick");
  assert.equal(chips.length, 1);
  assert.doesNotMatch(textOf(els.evaluationContent), /35/);
});

test("renderLiveScore 展示最新综合分、维度与累计趋势", () => {
  const report = loadReport();
  const els = evaluationElements();
  report.resetLiveScore(els);

  report.renderLiveScore(tick(), els);
  report.renderLiveScore(tick({ elapsed_seconds: 125, turn_count: 7, overall: 48, dimensions: [
    { key: "job_match", label: "岗位匹配度", score: 45, confidence: 0.9 },
    { key: "structure", label: "回答结构", score: 51, confidence: 0.9 },
  ] }), els);

  const root = els.evaluationContent.children[0];
  assert.equal(textOf(findByClass(root, "live-score-overall").children[0]), "48");
  assert.match(textOf(findByClass(root, "live-score-meta")), /02:05.*7 条对话/);
  const chips = allByClass(findByClass(root, "dimension-chips"), "dimension-chip");
  assert.deepEqual(chips.map(textOf), ["岗位匹配度 45", "回答结构 51"]);
  const polyline = root.querySelector("polyline");
  assert.ok(polyline, "应绘制趋势折线");
  assert.equal(polyline.getAttribute("points").split(" ").length, 2);
  assert.deepEqual(allByClass(root, "live-score-tick").map(textOf), ["01:00 · 35 分", "02:05 · 48 分"]);
});

test("单次评分时趋势线画成水平线，不可用的 tick 显示原因且保留已有分数", () => {
  const report = loadReport();
  const els = evaluationElements();
  report.resetLiveScore(els);

  report.renderLiveScore(tick(), els);
  const points = els.evaluationContent.children[0].querySelector("polyline").getAttribute("points");
  assert.equal(points.split(" ").length, 2, "单点也应有起止两点");
  report.renderLiveScore(tick({ elapsed_seconds: 120, available: false, overall: null, dimensions: [], error: "JEV 请求失败（HTTP 500）" }), els);

  const root = els.evaluationContent.children[0];
  assert.equal(textOf(findByClass(root, "live-score-overall").children[0]), "35", "最新一次不可用时沿用上一次分数");
  assert.match(textOf(findByClass(root, "jev-meta")), /JEV 请求失败/);
  assert.deepEqual(allByClass(root, "live-score-tick").map(textOf), ["01:00 · 35 分", "02:00 · 不可用"]);
});

test("配置缺失的 tick 只显示原因，不显示分数", () => {
  const report = loadReport();
  const els = evaluationElements();
  report.resetLiveScore(els);

  report.renderLiveScore(tick({ elapsed_seconds: 0, available: false, overall: null, dimensions: [], error: "未配置 DASHSCOPE_API_KEY，实时评分不可用" }), els);

  const root = els.evaluationContent.children[0];
  assert.equal(findByClass(root, "live-score-overall"), null);
  assert.match(textOf(findByClass(root, "jev-meta")), /未配置 DASHSCOPE_API_KEY/);
});

test("最终报告渲染亮点、改进建议、逐题建议与失败提示", () => {
  const report = loadReport();
  const els = evaluationElements();
  report.render({
    overall_score: 42,
    jev: { available: true, scores: {} },
    summary: "整体有相关经验，细节不足。",
    strengths: ["讲清了检索链路"],
    improvements: ["补充量化结果"],
    recommendation: "用 STAR 结构练习。",
    advice_error: null,
    question_results: [
      { question: "说说你的项目", category: "technical", status: "partial", score: 25, answer_summary: "介绍了检索链路", evidence: "我负责检索链路", missing_points: ["效果数据"], advice: "补上召回率提升的具体数字" },
      { question: "为什么选混合检索", category: "technical", status: "answered", score: 50 },
    ],
    live_scores: [
      { elapsed_seconds: 60, available: true, overall: 20 },
      { elapsed_seconds: 120, available: true, overall: 30 },
    ],
  }, els);

  const root = els.evaluationContent.children[0];
  const sections = allByClass(root, "evaluation-section").map(section => textOf(section.children[0]));
  assert.ok(sections.includes("表现亮点") && sections.includes("提升建议") && sections.includes("实时评分趋势"));
  assert.match(textOf(root), /讲清了检索链路/);
  assert.match(textOf(root), /用 STAR 结构练习。/);
  const results = allByClass(root, "question-result");
  assert.match(textOf(results[0]), /建议：补上召回率提升的具体数字/);
  assert.match(textOf(results[0]), /可补充：效果数据/);
  assert.equal(findByClass(results[1], "result-advice"), null, "没有建议的题不渲染空行");
  const trend = findByClass(root, "live-score-trend");
  assert.ok(trend && trend.querySelector("polyline"), "报告应包含实时趋势折线");
  assert.equal(allByClass(root, "live-score-tick").length, 2);
  assert.equal(findByClass(root, "jev-meta.warning"), null, "没有失败时不显示警告");
  assert.equal(els.evaluationStatus.textContent, "面试后报告已生成");
});

test("建议生成失败时报告保留 JEV 分数并显示原因", () => {
  const report = loadReport();
  const els = evaluationElements();
  report.render({ overall_score: 42, jev: { available: true, scores: {} }, advice_error: "建议生成失败：LLM down" }, els);

  const root = els.evaluationContent.children[0];
  assert.equal(textOf(findByClass(root, "final-score").children[0]), "42");
  assert.match(textOf(findByClass(root, "jev-meta.warning")), /建议生成失败：LLM down/);
  const sections = allByClass(root, "evaluation-section").map(section => textOf(section.children[0]));
  assert.ok(!sections.includes("实时评分趋势"), "没有实时评分时不渲染空趋势节");
});
