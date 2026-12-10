"use strict";
// 准备页与历史页共用安全的纯文本渲染，模拟模式不展示具体追问建议。
(() => {
  const make = (...args) => window.InterviewDom.makeNode(...args);
  function renderMatch(root, plan, showFollowups) {
    root.replaceChildren();
    for (const item of plan?.match_analysis || []) {
      const card = make("article", "match-item");
      card.append(make("strong", "", item.requirement), make("p", "", "岗位原文：" + item.job_quote),
        make("p", "", item.resume_quote ? "简历原文：" + item.resume_quote : "简历证据：未找到，待确认（不代表不具备能力）"),
        make("p", "", "待确认：" + (item.pending || "可在面试中核实具体职责与结果")));
      if (showFollowups && item.possible_followup) card.appendChild(make("p", "", "可能追问：" + item.possible_followup));
      root.appendChild(card);
    }
    root.appendChild(make("p", "field-note", plan?.match_note || "此档案尚未生成匹配分析；准备信息不替代面试评分。"));
  }
  function canReveal(mode, finished = false) { return mode === "practice" || finished; }
  window.InterviewPreparation = { renderMatch, canReveal };
})();
