"use strict";
// 独立面板只更新自身；切换历史或场次后，迟到响应不会替换新的报告。
(() => {
  const make = (...args) => window.InterviewDom.makeNode(...args);
  const statusLabels = {not_generated:"尚未生成", processing:"生成中", succeeded:"已生成", partial:"部分证据无效", failed:"生成失败", stale:"结果已过期"};
  const evidenceLabels = {available:"已关联候选人回答", insufficient_evidence:"关联证据不足", no_transcript:"无转写记录", skipped:"用户显式跳过"};
  const jevLabels = {answered:"已回答", partial:"部分回答", unanswered:"已提问未回答", not_asked:"未提问", insufficient_evidence:"证据不足", unknown:"待确认"};

  function create({apiBase, sessionId, initial}) {
    const root = make("section", "review-panel");
    let state = initial || {}, busy = false, error = "", transcriptNodes = new Map(), transcriptPanel;
    function reference(parent, ref) {
      const block = make("blockquote", "review-evidence", ref.quote);
      const label = ref.source === "resume" ? "简历原文" : `${ref.role === "assistant" ? "面试官" : "候选人"} · ${ref.ts || "时间未记录"} · ${ref.transcript_id}`;
      block.appendChild(make("small", "", label));
      if (ref.source !== "resume") {
        const jump = make("button", "review-reference", "定位原文");
        jump.type = "button";
        jump.addEventListener("click", () => {
          const target = transcriptNodes.get(ref.transcript_id);
          if (target) { transcriptPanel.open = true; target.scrollIntoView({block:"center"}); target.focus(); }
        });
        block.appendChild(jump);
      }
      parent.appendChild(block);
    }
    function list(parent, title, values) {
      if (!values?.length) return;
      parent.appendChild(make("p", "review-label", title));
      const ul = make("ul");
      values.forEach(value => ul.appendChild(make("li", "", value)));
      parent.appendChild(ul);
    }
    function control(parent, stage, title, allowed) {
      const current = state[stage] || {status:"not_generated"};
      parent.appendChild(make("p", "stage-status", `${title}：${statusLabels[current.status] || current.status}`));
      if (current.error) parent.appendChild(make("p", "history-error", current.error));
      if (current.status === "succeeded") return;
      const retry = ["failed", "partial"].includes(current.status);
      const button = make("button", "recovery-button", (retry ? "重试" : "生成") + title);
      button.type = "button";
      button.disabled = busy || current.status === "processing" || !allowed;
      button.addEventListener("click", () => generate(stage));
      parent.appendChild(button);
    }
    function render(value) {
      state = value;
      root.replaceChildren(); transcriptNodes = new Map();
      root.appendChild(make("h3", "", "逐题证据复盘"));
      if (busy) root.appendChild(make("p", "stage-status", "正在生成，请稍候…"));
      if ([state.review, state.coach].some(stage => stage?.status === "processing")) {
        const refresh = make("button", "recovery-button", "刷新生成状态");
        refresh.type = "button";
        refresh.disabled = busy;
        refresh.addEventListener("click", () => load());
        root.appendChild(refresh);
      }
      root.appendChild(make("p", "field-note", "引用经过原文及角色校验；关联和覆盖判断仍可能有误。缺少证据不等于缺少能力，以下内容不改写 JEV 分数。"));
      control(root, "review", "证据复盘", true);
      const review = state.review;
      const validReview = ["succeeded", "partial"].includes(review?.status) && review?.data;
      for (const question of validReview ? review.data.questions : []) {
        const card = make("details", "review-question");
        card.appendChild(make("summary", "", question.question));
        card.appendChild(make("p", "", `${evidenceLabels[question.evidence_state] || question.evidence_state} · JEV：${jevLabels[question.jev_status] || "待确认"}`));
        card.appendChild(make("h4", "", "实际提问"));
        if (!question.asked_refs.length) card.appendChild(make("p", "", "未找到可验证的面试官提问片段"));
        question.asked_refs.forEach(ref => reference(card, ref));
        card.appendChild(make("h4", "", "候选人相关回答（可跨轮）"));
        if (!question.answer_refs.length) card.appendChild(make("p", "", "未找到可验证的候选人回答，不判断要点是否缺失"));
        question.answer_refs.forEach(ref => reference(card, ref));
        for (const covered of question.covered_points) {
          card.appendChild(make("p", "review-label", "有证据覆盖：" + covered.point));
          covered.evidence.forEach(ref => reference(card, ref));
        }
        list(card, "未找到覆盖证据的参考要点", question.missing_points);
        root.appendChild(card);
      }
      const coachSection = make("section", "coach-panel");
      coachSection.appendChild(make("h3", "", "可选教练点评"));
      coachSection.appendChild(make("p", "field-note", "仅点击生成时调用文本模型。示例采用原文事实，缺失信息以待补充项表示；建议用于练习，不能作为招聘结论。"));
      control(coachSection, "coach", "教练点评", validReview && review.data.questions.some(q => q.answer_refs.length));
      const coach = state.coach;
      if (["succeeded", "partial"].includes(coach?.status) && coach.data) {
        for (const strength of coach.data.strengths) {
          coachSection.appendChild(make("p", "review-label", "亮点：" + strength.text));
          strength.evidence.forEach(ref => reference(coachSection, ref));
        }
        list(coachSection, "改进建议", coach.data.improvements);
        list(coachSection, "下次练习重点", coach.data.practice_focus);
        for (const answer of coach.data.answers) {
          const question = review?.data?.questions.find(q => q.question_id === answer.question_id);
          const example = make("details", "review-question");
          example.appendChild(make("summary", "", "回答组织示例：" + (question?.question || answer.question_id)));
          example.appendChild(make("p", "coach-example", answer.example));
          answer.parts.forEach(part => part.facts.forEach(ref => reference(example, ref)));
          coachSection.appendChild(example);
        }
      }
      root.appendChild(coachSection);
      transcriptPanel = make("details", "review-transcript");
      transcriptPanel.appendChild(make("summary", "", "查看完整原文与时间"));
      for (const entry of state.transcript || []) {
        const row = make("p", "review-turn", entry.text);
        row.tabIndex = -1;
        row.appendChild(make("small", "", `${entry.role === "user" ? "候选人" : "面试官"} · ${entry.ts || "时间未记录"} · ${entry.id}`));
        transcriptNodes.set(entry.id, row); transcriptPanel.appendChild(row);
      }
      root.appendChild(transcriptPanel);
      if (error) root.appendChild(make("p", "history-error", error));
      root.appendChild(make("p", "field-note", "失败不会重算 JEV；超时可能已经计费，主动重试可能再次计费。"));
    }
    async function request(url, options) {
      const response = await fetch(apiBase + url, options);
      const data = await response.json();
      if (!response.ok || data.ok === false) throw new Error(data.error || "读取失败");
      return data;
    }
    async function generate(stage) {
      if (busy) return;
      const current = state[stage] || {};
      const retry = ["failed", "partial"].includes(current.status);
      busy = true; error = ""; render(state);
      try {
        const body = {session_id:sessionId, retry_failed:retry};
        if (retry) body.expected_revision = current.revision;
        state = await request("/api/" + stage, {method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
      } catch (err) { error = err.message; }
      finally { busy = false; render(state); }
    }
    async function load(autoReview = false) {
      error = "";
      try {
        state = await request("/api/review?session_id=" + encodeURIComponent(sessionId));
        render(state);
        if (autoReview && ["not_generated", "stale"].includes(state.review?.status)) await generate("review");
      } catch (err) {
        error = err.message; render(state);
        const retry = make("button", "recovery-button", "重新读取复盘状态");
        retry.addEventListener("click", () => load(autoReview)); root.appendChild(retry);
      }
    }
    render(state);
    return {root, load, render};
  }
  window.InterviewReview = {create};
})();
