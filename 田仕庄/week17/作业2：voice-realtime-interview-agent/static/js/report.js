"use strict";

(() => {
  const makeNode = (...args) => window.InterviewDom.makeNode(...args);

  const DIMENSION_LABELS = {
    job_match: "岗位匹配",
    professional_skill: "专业能力",
    evidence: "事实证据",
    structure: "回答结构",
    communication: "表达清晰",
  };

  function formatElapsed(seconds) {
    const total = Math.max(0, Math.round(Number(seconds) || 0));
    const minutes = String(Math.floor(total / 60)).padStart(2, "0");
    return minutes + ":" + String(total % 60).padStart(2, "0");
  }

  function renderTrend(trend) {
    if (!Array.isArray(trend) || !trend.length) return null;
    const section = makeNode("section", "evaluation-section live-trend-section");
    section.appendChild(makeNode("h3", "", "过程分趋势"));
    section.appendChild(makeNode("p", "jev-meta", "每分钟按当时已出现的证据计算，仅作过程参考，不等于最终评分。"));
    trend.forEach(point => {
      const row = makeNode("div", "live-trend-row");
      const score = Number(point?.average);
      const bar = makeNode("div", "live-trend-bar");
      const fill = makeNode("i", "");
      fill.style.width = Math.max(0, Math.min(100, Number.isFinite(score) ? score : 0)) + "%";
      bar.appendChild(fill);
      const detail = Object.keys(DIMENSION_LABELS)
        .filter(key => point?.scores && point.scores[key] != null)
        .map(key => DIMENSION_LABELS[key] + " " + Math.round(Number(point.scores[key])))
        .join(" · ");
      row.append(
        makeNode("span", "live-trend-time", formatElapsed(point?.elapsed_seconds)),
        bar,
        makeNode("strong", "", Number.isFinite(score) ? score.toFixed(1) : "—"),
      );
      if (detail) row.appendChild(makeNode("p", "live-trend-detail", detail));
      section.appendChild(row);
    });
    return section;
  }

  function buildAdviceSection(advice) {
    const section = makeNode("section", "evaluation-section advice-section");
    section.appendChild(makeNode("h3", "", "面试建议"));
    if (!advice || !advice.available) {
      section.appendChild(makeNode("p", "jev-meta warning", advice?.error || "建议暂不可用"));
      return section;
    }
    if (advice.summary) section.appendChild(makeNode("p", "report-summary", advice.summary));

    const strengths = advice.strengths || [];
    if (strengths.length) {
      section.appendChild(makeNode("h4", "", "做得好的地方"));
      const list = makeNode("ul", "evaluation-list");
      strengths.forEach(item => list.appendChild(makeNode("li", "", item)));
      section.appendChild(list);
    }

    const improvements = advice.improvements || [];
    if (improvements.length) {
      section.appendChild(makeNode("h4", "", "重点改进"));
      improvements.forEach(item => {
        const row = makeNode("article", "advice-card");
        row.appendChild(makeNode("strong", "", item.dimension || "能力"));
        if (item.issue) row.appendChild(makeNode("p", "", item.issue));
        if (item.action) row.appendChild(makeNode("p", "advice-action", "怎么做：" + item.action));
        if (item.example) row.appendChild(makeNode("p", "advice-example", "示范：" + item.example));
        section.appendChild(row);
      });
    }

    const questions = advice.question_advices || [];
    if (questions.length) {
      section.appendChild(makeNode("h4", "", "逐题改进"));
      questions.forEach(item => {
        const row = makeNode("article", "advice-card");
        row.appendChild(makeNode("strong", "", `Q${item.index} ${item.question || ""}`.trim()));
        if (item.diagnosis) row.appendChild(makeNode("p", "", item.diagnosis));
        if (item.missing_points?.length) {
          row.appendChild(makeNode("p", "result-missing", "可补充：" + item.missing_points.join("、")));
        }
        if (item.suggested_answer) {
          const details = makeNode("details", "advice-answer");
          details.appendChild(makeNode("summary", "", "参考说法"));
          details.appendChild(makeNode("p", "", item.suggested_answer));
          row.appendChild(details);
        }
        if (item.improvement) row.appendChild(makeNode("p", "advice-action", "下一步：" + item.improvement));
        section.appendChild(row);
      });
    }

    const plan = advice.action_plan || [];
    if (plan.length) {
      section.appendChild(makeNode("h4", "", "下一步练习"));
      const priorityLabels = { high: "优先", medium: "其次", low: "可选" };
      plan.forEach(item => {
        const row = makeNode("article", "advice-card");
        row.appendChild(makeNode("strong", "", `${priorityLabels[item.priority] || "建议"} · ${item.title || ""}`));
        if (item.detail) row.appendChild(makeNode("p", "", item.detail));
        if (item.practice) row.appendChild(makeNode("p", "advice-practice", "练习：" + item.practice));
        section.appendChild(row);
      });
    }

    if (advice.disclaimer) section.appendChild(makeNode("p", "report-caveat", advice.disclaimer));
    return section;
  }

  function renderAdvice(advice, elements) {
    const container = elements?.evaluationContent;
    if (!container || !advice) return null;
    const target = container.querySelector(".final-report") || container;
    target.querySelector(".advice-section")?.remove();
    const section = buildAdviceSection(advice);
    target.appendChild(section);
    return section;
  }

  function appendEvaluationList(parent, heading, items) {    if (!items || !items.length) return;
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

    const trendSection = renderTrend(report.live_trend);
    if (trendSection) root.appendChild(trendSection);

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
        section.appendChild(row);
      });
      root.appendChild(section);
    }
    if (report.recommendation) root.appendChild(makeNode("p", "report-recommendation", report.recommendation));
    root.appendChild(makeNode("p", "report-caveat", "评价仅基于本次转写证据，用于练习复盘。"));
    elements.evaluationContent.replaceChildren(root);
    elements.evaluationStatus.textContent = "面试后报告已生成";
  }

  window.InterviewReport = { render, renderAdvice, renderTrend };
})();
