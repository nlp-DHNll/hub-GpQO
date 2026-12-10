"use strict";
// 只显示后端已归档的显式控制结果，不从转写文本猜测当前题或完成情况。
(() => {
  function create({ elements: e, apiBase, getSessionId }) {
    let progress = null, busy = false, localError = "";
    const buttons = [e.nextQuestionBtn, e.skipQuestionBtn, e.followupBtn, e.selectQuestionBtn];
    function render(value) {
      if (value && progress && value.revision < progress.revision) return;
      progress = value;
      localError = "";
      e.progressPanel.hidden = !value;
      if (!value) return;
      const rows = value.questions || [];
      const index = rows.findIndex(q => q.id === value.current_question_id);
      const phase = index >= 0 ? `当前记录：第 ${index + 1} / ${rows.length} 题` :
        (value.phase === "finished" ? "单题练习已结束" : value.phase === "candidate_questions" ? "预设题流程已结束 · 候选人反问" : `自我介绍 · 预设 ${rows.length} 题`);
      e.progressStatus.textContent = phase + (value.error ? " · " + value.error : "");
      e.progressList.replaceChildren(); e.questionSelect.replaceChildren();
      const labels = { pending: "待问", current: "当前定位", asked: "已指令提问", skipped: "用户跳过" };
      rows.forEach((row, i) => {
        e.progressList.appendChild(window.InterviewDom.makeNode("p", "", `第 ${i + 1} 题 · ${labels[row.status] || row.status} · 已记录追问 ${row.followups}/${value.max_followups}`));
        const option = window.InterviewDom.makeNode("option", "", `第 ${i + 1} 题`);
        option.value = row.id; e.questionSelect.appendChild(option);
      });
      if (index >= 0) e.questionSelect.value = value.current_question_id;
      buttons.forEach(button => { button.disabled = busy || !getSessionId(); });
      e.nextQuestionBtn.disabled ||= ["candidate_questions", "finished"].includes(value.phase);
      e.nextQuestionBtn.textContent = value.assessment_scope === "single_question" ? "结束本题" : "进入第一题 / 下一题";
      e.skipQuestionBtn.disabled ||= index < 0;
      e.followupBtn.disabled ||= index < 0 || rows[index].followups >= value.max_followups;
    }
    async function refresh() {
      const sid = getSessionId();
      if (!sid) return;
      try {
        const response = await fetch(apiBase + "/api/progress?session_id=" + encodeURIComponent(sid));
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "流程读取失败");
        if (sid === getSessionId()) render(data.progress);
      } catch (error) { e.progressStatus.textContent = error.message; }
    }
    async function control(action) {
      const sid = getSessionId();
      if (busy || !sid || !progress) return;
      busy = true; buttons.forEach(button => { button.disabled = true; });
      try {
        const response = await fetch(apiBase + "/api/progress", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ session_id: sid, action, expected_revision: progress.revision,
            question_id: action === "select" ? e.questionSelect.value : progress.current_question_id }) });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "控制失败");
        if (sid === getSessionId()) render(data.progress);
      } catch (error) { localError = error.message; }
      finally {
        busy = false;
        if (sid === getSessionId() && progress) {
          const message = localError;
          render(progress);
          if (message) e.progressStatus.textContent += " · " + message;
        }
      }
    }
    e.nextQuestionBtn.addEventListener("click", () => control("next"));
    e.skipQuestionBtn.addEventListener("click", () => control("skip"));
    e.followupBtn.addEventListener("click", () => control("followup"));
    e.selectQuestionBtn.addEventListener("click", () => control("select"));
    return { render, refresh, stop() { buttons.forEach(button => { button.disabled = true; }); } };
  }
  window.InterviewProgress = { create };
})();
