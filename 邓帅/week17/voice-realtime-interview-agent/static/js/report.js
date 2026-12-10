"use strict";

(() => {
  const makeNode = (...args) => window.InterviewDom.makeNode(...args);
  const SVG_NS = "http://www.w3.org/2000/svg";
  // 通话期间的实时评分快照，按到达顺序累积；连接建立时由 resetLiveScore 清空。
  let liveTicks = [];

  function clock(seconds) {
    const total = Math.max(0, Math.floor(Number(seconds) || 0));
    return String(Math.floor(total / 60)).padStart(2, "0") + ":" + String(total % 60).padStart(2, "0");
  }

  function buildTrend(ticks) {
    const values = ticks.filter(item => item.available && item.overall != null).map(item => Number(item.overall));
    const svg = document.createElementNS(SVG_NS, "svg");
    svg.setAttribute("class", "live-score-trend");
    svg.setAttribute("viewBox", "0 0 100 28");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("aria-hidden", "true");
    const polyline = document.createElementNS(SVG_NS, "polyline");
    let points = "";
    if (values.length === 1) {
      const y = (28 - values[0] * 0.28).toFixed(2);
      points = `0,${y} 100,${y}`;
    } else if (values.length > 1) {
      points = values
        .map((value, index) => `${(index * 100 / (values.length - 1)).toFixed(2)},${(28 - value * 0.28).toFixed(2)}`)
        .join(" ");
    }
    polyline.setAttribute("points", points);
    svg.appendChild(polyline);
    return svg;
  }

  function buildTickList(ticks) {
    const list = makeNode("ol", "live-score-ticks");
    ticks.forEach(item => {
      const label = item.available && item.overall != null ? `${item.overall} 分` : "不可用";
      list.appendChild(makeNode("li", "live-score-tick", `${clock(item.elapsed_seconds)} · ${label}`));
    });
    return list;
  }

  // 实时评分主体：最近一次可用分数 + 维度、累计趋势、逐次记录；最新一次失败时附原因。
  function buildLiveScoreBody(ticks) {
    const body = makeNode("div", "live-score-body");
    const latest = [...ticks].reverse().find(item => item.available && item.overall != null);
    const last = ticks[ticks.length - 1];
    if (latest) {
      const overall = makeNode("div", "live-score-overall");
      overall.append(makeNode("strong", "", String(latest.overall)), makeNode("span", "", "/ 100 · 截至目前"));
      body.appendChild(overall);
      const chips = makeNode("div", "dimension-chips");
      (latest.dimensions || []).forEach(item => chips.appendChild(makeNode("span", "dimension-chip", `${item.label} ${item.score}`)));
      body.appendChild(chips);
    }
    body.appendChild(buildTrend(ticks));
    if (last && !last.available && last.error) body.appendChild(makeNode("p", "jev-meta warning", last.error));
    body.appendChild(buildTickList(ticks));
    return body;
  }

  function resetLiveScore(elements) {
    liveTicks = [];
    const root = makeNode("div", "live-score");
    const head = makeNode("div", "live-score-head");
    head.append(makeNode("strong", "", "实时评分"), makeNode("span", "live-score-meta", "等待第一次评分…"));
    root.appendChild(head);
    root.appendChild(makeNode("p", "evaluation-note", "候选人发言后，每分钟对截至目前的表现评分一次，标准与最终报告一致。"));
    elements.evaluationContent.replaceChildren(root);
  }

  function renderLiveScore(tick, elements) {
    liveTicks.push(tick);
    const root = makeNode("div", "live-score");
    const head = makeNode("div", "live-score-head");
    head.append(
      makeNode("strong", "", "实时评分"),
      makeNode("span", "live-score-meta", `${clock(tick.elapsed_seconds)} · ${tick.turn_count || 0} 条对话`),
    );
    root.appendChild(head);
    root.appendChild(buildLiveScoreBody(liveTicks));
    elements.evaluationContent.replaceChildren(root);
  }

  function appendEvaluationList(parent, heading, items) {
    if (!items || !items.length) return;
    const section = makeNode("section", "evaluation-section");
    section.appendChild(makeNode("h3", "", heading));
    const list = makeNode("ul", "evaluation-list");
    items.forEach(item => list.appendChild(makeNode("li", "", item)));
    section.appendChild(list);
    parent.appendChild(section);
  }

  function render(report, elements) {
    const root = makeNode("div", "final-report");
    const score = makeNode("div", "final-score");
    score.append(makeNode("strong", "", String(report.overall_score ?? "—")), makeNode("span", "", "/ 100 五维加权分"));
    root.append(score);
    if (report.jev?.available) {
      const confidence = report.jev.scores?.overall?.confidence || 0;
      const partial = report.jev.partial ? " · 部分状态或评分项暂不可用" : "";
      root.appendChild(makeNode("p", "jev-meta", `JEV ${report.jev.model || "模型"} · 置信度 ${Math.round(confidence * 100)}%${partial}`));
    } else {
      root.appendChild(makeNode("p", "jev-meta warning", report.jev?.error || "JEV 未返回评分，题目状态待确认"));
    }
    const modelOverallScore = report.model_overall_score ?? report.jev?.scores?.overall?.score;
    if (modelOverallScore != null) {
      const delta = report.overall_score == null ? "" : `；与五维加权分相差 ${Math.abs(Number(report.overall_score) - Number(modelOverallScore)).toFixed(1)} 分`;
      root.appendChild(makeNode("p", "jev-meta", `五维加权分按各维度等权计算；JEV 独立综合评分 ${modelOverallScore} 分，用于交叉验证${delta}。`));
    }
    if (report.summary) root.appendChild(makeNode("p", "report-summary", report.summary));
    if (report.advice_error) root.appendChild(makeNode("p", "jev-meta warning", report.advice_error));
    appendEvaluationList(root, "表现亮点", report.strengths || []);
    appendEvaluationList(root, "提升建议", report.improvements || []);

    const dimensions = report.dimension_scores || [];
    if (dimensions.length) {
      const section = makeNode("section", "evaluation-section");
      section.appendChild(makeNode("h3", "", "能力维度"));
      dimensions.forEach(item => {
        const row = makeNode("div", "dimension-row");
        const label = makeNode("div", "dimension-label");
        label.append(makeNode("strong", "", item.dimension || "能力"), makeNode("span", "", String(item.score ?? "—")));
        const meter = makeNode("div", "dimension-meter");
        const fill = makeNode("i", "");
        fill.style.width = Math.max(0, Math.min(100, Number(item.score) || 0)) + "%";
        meter.appendChild(fill);
        row.append(label, meter);
        if (item.comment) row.appendChild(makeNode("p", "dimension-comment", item.comment));
        section.appendChild(row);
      });
      root.appendChild(section);
    }

    const results = report.question_results || [];
    if (results.length) {
      const section = makeNode("section", "evaluation-section question-results");
      section.appendChild(makeNode("h3", "", "逐题复盘"));
      results.forEach((item, index) => {
        const row = makeNode("article", "question-result");
        const category = item.category === "technical" ? "技术" : (item.category === "non_technical" ? "非技术" : "面试题");
        const statusLabels = {
          answered: "已回答", partial: "部分回答", unanswered: "已提问未回答",
          not_asked: "未提问", insufficient_evidence: "证据不足", unknown: "状态待确认",
        };
        const statusLabel = statusLabels[item.status] || "状态待确认";
        row.append(
          makeNode("strong", "", `Q${index + 1} · ${category} · ${statusLabel} · ${item.score ?? "—"} 分`),
          makeNode("p", "", item.question || ""),
        );
        if (item.answer_summary) row.appendChild(makeNode("p", "result-answer", item.answer_summary));
        if (item.evidence) row.appendChild(makeNode("blockquote", "evaluation-evidence", "“" + item.evidence + "”"));
        if (item.missing_points?.length) row.appendChild(makeNode("p", "result-missing", "可补充：" + item.missing_points.join("、")));
        if (item.advice) row.appendChild(makeNode("p", "result-advice", "建议：" + item.advice));
        section.appendChild(row);
      });
      root.appendChild(section);
    }
    if (report.recommendation) root.appendChild(makeNode("p", "report-recommendation", report.recommendation));

    const liveScores = report.live_scores || [];
    if (liveScores.length) {
      const section = makeNode("section", "evaluation-section live-score-section");
      section.appendChild(makeNode("h3", "", "实时评分趋势"));
      section.appendChild(buildLiveScoreBody(liveScores));
      root.appendChild(section);
    }
    root.appendChild(makeNode("p", "report-caveat", "评价仅基于本次转写证据，用于练习复盘。"));
    elements.evaluationContent.replaceChildren(root);
    elements.evaluationStatus.textContent = "面试后报告已生成";
  }

  // buildLiveScoreBody 供 history.js 在历史详情中复用同一套趋势渲染。
  window.InterviewReport = { render, renderLiveScore, resetLiveScore, buildLiveScoreBody };
})();
