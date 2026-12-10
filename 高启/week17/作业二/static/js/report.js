"use strict";

(() => {
  const makeNode = (...args) => window.InterviewDom.makeNode(...args);

  function render(report, elements, { onRetry, sessionId, apiBase = "", onPractice } = {}) {
    const root = makeNode("div", "final-report");
    const score = makeNode("div", "final-score");
    const single=report.assessment_scope==='single_question';
    score.append(makeNode("strong", "", String((single?report.question_results?.[0]?.score:report.overall_score) ?? "—")), makeNode("span", "", single?"/ 100 本题得分":"/ 100 五维加权分"));
    root.append(score);
    const stageLabels = { status: "回答状态判断", score: "评分" };
    const stateLabels = { processing: "处理中", succeeded: "完成", partial: "部分成功", failed: "失败" };
    for (const [stage, status] of Object.entries(report.stages || {})) {
      root.appendChild(makeNode("p", "stage-status", `${stageLabels[stage] || stage}：${stateLabels[status] || status}`));
    }
    if (onRetry && (!report.jev?.available || report.jev?.partial)) {
      const retry = makeNode("button", "recovery-button", "重试失败的评估阶段");
      retry.type = "button";
      retry.addEventListener("click", async () => {
        retry.disabled = true;
        try { await onRetry(); } finally { retry.disabled = false; }
      });
      root.append(retry, makeNode("p", "jev-meta", "超时请求可能已经由服务商处理；主动重试可能再次计费。已完成阶段会复用。"));
    }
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
      section.appendChild(makeNode("h3", "", "JEV 逐题状态与分数"));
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
        if(onPractice&&window.InterviewArchiveTools)row.appendChild(window.InterviewArchiveTools.practiceButton(sessionId,item.question_id||`q${index+1}`,onPractice));
        section.appendChild(row);
      });
      root.appendChild(section);
    }
    if (sessionId) {
      const review = window.InterviewReview.create({apiBase, sessionId});
      root.appendChild(review.root);
      review.load(true);
      const share=makeNode('a','recovery-button','分享预览 / 导出 / PDF');share.href=apiBase+'/export.html?session_id='+encodeURIComponent(sessionId);share.target='_blank';share.rel='noopener';root.appendChild(share);
    }
    root.appendChild(makeNode("p", "report-caveat", "评价仅基于本次转写证据，用于练习复盘。"));
    elements.evaluationContent.replaceChildren(root);
    elements.evaluationStatus.textContent = report.jev?.available && !report.jev?.partial ? "面试后报告已生成" : "评估尚未完整完成，可重试失败阶段";
  }

  window.InterviewReport = { render };
})();
