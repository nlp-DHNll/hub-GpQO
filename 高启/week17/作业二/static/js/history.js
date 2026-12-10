"use strict";

(() => {
  const makeNode = (...args) => window.InterviewDom.makeNode(...args);

  function createHistory({ apiBase, elements, onResume, onPractice }) {
    let detailSequence=0,listSequence=0;
    const selected=new Set();
    function statusLabel(status) {
      return ({
        preparing: "准备中", prepared: "待面试", starting: "连接中", active: "进行中",
        completed: "已完成", preparation_failed: "准备失败", failed: "异常结束",
        materials_pending: "读取资料中", materials_failed: "资料读取失败", materials_ready: "待确认 / 出题",
      })[status] || "已归档";
    }

    function dateLabel(value) {
      if (!value) return "时间未知";
      const date = new Date(value);
      return Number.isNaN(date.getTime()) ? value : date.toLocaleString("zh-CN", { hour12: false });
    }

    async function loadHistory() {
      const sequence=++listSequence;
      ++detailSequence;selected.clear();
      if(elements.historyCompareBtn)elements.historyCompareBtn.disabled=true;
      elements.historyList.replaceChildren(makeNode("p", "history-placeholder", "正在读取本地记录…"));
      try {
        const filters=[['query',elements.historySearch?.value],['status',elements.historyStatus?.value],
          ['date_from',elements.historyFrom?.value],['date_to',elements.historyTo?.value]].filter(([,value])=>value);
        const query=filters.map(([key,value])=>key+'='+encodeURIComponent(value)).join('&');
        const response = await fetch(apiBase + "/api/history"+(query?'?'+query:''));
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || "HTTP " + response.status);
        if(sequence!==listSequence)return;
        const items = data.items || [];
        elements.historyList.replaceChildren();
        if (!items.length) {
          elements.historyList.appendChild(makeNode("p", "history-placeholder", "还没有保存的面试记录。"));
          elements.historyDetail.replaceChildren(makeNode("p", "history-placeholder", "准备面试后，记录会保存在本机 data 文件夹中。"));
          return;
        }
        items.forEach((item, index) => {
          const button = makeNode("button", "history-item");
          button.type = "button";
          button.dataset.sessionId = item.session_id;
          button.append(
            makeNode("strong", "", item.title || item.role_summary || "模拟面试"),
            makeNode("span", "", dateLabel(item.updated_at || item.created_at)),
            makeNode("small", "", `${statusLabel(item.status)} · ${item.question_count || 0} 道题`),
          );
          button.addEventListener("click", () => loadHistoryDetail(item.session_id));
          elements.historyList.appendChild(button);
          if(elements.historyCompareBtn && ['completed','failed'].includes(item.status)){
            const label=makeNode('label','history-compare-select','加入两场比较');const check=makeNode('input');check.type='checkbox';
            check.addEventListener('change',()=>{
              if(check.checked && selected.size>=2){check.checked=false;return;}
              check.checked?selected.add(item.session_id):selected.delete(item.session_id);
              elements.historyCompareBtn.disabled=selected.size!==2;
            });label.appendChild(check);elements.historyList.appendChild(label);
          }
          if (index === 0) loadHistoryDetail(item.session_id);
        });
      } catch (error) {
        if(sequence!==listSequence)return;
        elements.historyList.replaceChildren(makeNode("p", "history-error", "读取失败：" + error.message));
      }
    }

    async function loadHistoryDetail(sessionId, transcriptId) {
      const sequence=++detailSequence;
      elements.historyList.querySelectorAll(".history-item").forEach(button => {
        button.classList.toggle("active", button.dataset.sessionId === sessionId);
      });
      elements.historyDetail.replaceChildren(makeNode("p", "history-placeholder", "正在读取对话和评价…"));
      try {
        const response = await fetch(apiBase + "/api/history/" + encodeURIComponent(sessionId));
        const data = await response.json().catch(() => ({}));
        if (!response.ok) throw new Error(data.error || "HTTP " + response.status);
        if(sequence!==detailSequence)return;
        renderHistoryDetail(data);
        if(transcriptId){
          const row=Array.from(elements.historyDetail.querySelectorAll('.history-turn')).find(node=>node.dataset.transcriptId===transcriptId);
          row?.scrollIntoView({block:'center'});row?.focus();
        }
      } catch (error) {
        if(sequence!==detailSequence)return;
        elements.historyDetail.replaceChildren(makeNode("p", "history-error", "读取失败：" + error.message));
      }
    }

    async function showComparison(left,right){
      const sequence=++detailSequence;
      elements.historyDetail.replaceChildren(makeNode('p','','正在比较…'));
      try{
        const response=await fetch(apiBase+'/api/history/compare?left='+encodeURIComponent(left)+'&right='+encodeURIComponent(right));
        const data=await response.json();if(!response.ok)throw new Error(data.error||'比较失败');
        if(sequence===detailSequence)elements.historyDetail.replaceChildren(window.InterviewComparison.render(data,{onOpen:loadHistoryDetail}));
      }catch(error){if(sequence===detailSequence)elements.historyDetail.replaceChildren(makeNode('p','history-error',error.message));}
    }

    function renderHistoryDetail(data) {
      const metadata = data.metadata || {};
      const root = makeNode("div", "history-record");
      const header = makeNode("header", "history-record-head");
      header.append(
        makeNode("h3", "", metadata.title || metadata.role_summary || "模拟面试"),
        makeNode("p", "", `${statusLabel(metadata.status)} · ${dateLabel(metadata.created_at)}`),
      );
      root.appendChild(header);
      window.InterviewArchiveTools?.mount({root,data,apiBase,onReload:loadHistory,onCompare:showComparison});
      const mode = data.plan_confirmation?.mode || metadata.mode || "simulation";
      const finished = ["completed", "failed"].includes(metadata.status);
      const reveal = window.InterviewPreparation.canReveal(mode, finished);
      root.appendChild(makeNode("p", "", `${mode === "practice" ? "练习模式" : "模拟模式"} · 方案版本 ${data.plan?.version || "旧档案未记录"}`));
      if(metadata.practice_source)root.appendChild(makeNode('p','field-note',`单题重练 · 来源题目 ${metadata.practice_source.source_question_id} · 来源方案版本 ${metadata.practice_source.source_plan_version}`));
      if (data.plan) {
        const match = makeNode("section", "history-section");
        match.appendChild(makeNode("h4", "", "岗位与简历匹配分析"));
        const content = makeNode("div");
        window.InterviewPreparation.renderMatch(content, data.plan, reveal);
        match.appendChild(content); root.appendChild(match);
        if (reveal) {
          const plan = makeNode("section", "history-section");
          plan.appendChild(makeNode("h4", "", "题目与参考要点"));
          for (const [index, q] of (data.plan.questions || []).entries()) {
            plan.append(makeNode("strong", "", `第 ${index + 1} 题：${q.question}`), makeNode("p", "", (q.expected_points || []).join("；")));
          }
          root.appendChild(plan);
        } else root.appendChild(makeNode("p", "field-note", "模拟模式：本场结束前隐藏计划题目和参考要点。"));
      }
      if (data.progress) {
        const progress = makeNode("section", "history-section");
        progress.appendChild(makeNode("h4", "", "显式流程记录（不代表回答质量）"));
        const labels = { pending: "待问", current: "最后定位", asked: "已指令提问", skipped: "用户跳过" };
        (data.progress.questions || []).forEach((q, i) => progress.appendChild(makeNode("p", "", `第 ${i + 1} 题 · ${labels[q.status] || q.status} · 已记录追问 ${q.followups}`)));
        if (data.progress.error) progress.appendChild(makeNode("p", "history-error", data.progress.error));
        root.appendChild(progress);
      }
      if (onResume && data.materials && ["materials_failed", "materials_ready", "preparation_failed", "preparing", "prepared", "failed"].includes(metadata.status)) {
        const resume = makeNode("button", "recovery-button", metadata.status === "failed" ? "复用资料重新连接" : "恢复资料与面试准备");
        resume.type = "button";
        resume.addEventListener("click", () => {
          if (onResume(data) !== false) closeHistory();
        });
        root.appendChild(resume);
      }
      if (["completed", "failed"].includes(metadata.status) && (data.transcript || []).length) {
        const report = data.report;
        const incomplete = !report?.jev?.available || report?.jev?.partial;
        if (!report || incomplete) {
          const retry = makeNode("button", "recovery-button", report ? "重试失败评估" : "生成面试报告");
          retry.type = "button";
          retry.addEventListener("click", async () => {
            retry.disabled = true;
            try {
              const payload = { session_id: metadata.session_id };
              if (report) Object.assign(payload, { retry_failed: true, expected_revision: report.revision || 0 });
              const response = await fetch(apiBase + "/api/extract", {
                method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
              });
              const result = await response.json();
              if (!response.ok || result.ok === false) throw new Error(result.error || "报告生成失败");
              await loadHistoryDetail(metadata.session_id);
            } catch (error) {
              root.appendChild(makeNode("p", "history-error", error.message));
            } finally { retry.disabled = false; }
          });
          root.append(retry, makeNode("p", "jev-meta", "超时结果可能不确定，主动重试可能再次计费；成功阶段会复用。"));
        }
      }

      const files = (data.files || []).filter(name => reveal || !(/^(plan.*\.json|session_config\.json|summary\.md|report\.json)$/.test(name)));
      if (files.length) {
        const section = makeNode("section", "history-section");
        section.appendChild(makeNode("h4", "", "档案文件"));
        const fileList = makeNode("div", "history-files");
        files.forEach(name => {
          const link = makeNode("a", "", name);
          link.href = apiBase + "/api/history/" + encodeURIComponent(metadata.session_id) + "/file?name=" + encodeURIComponent(name);
          link.download = name;
          fileList.appendChild(link);
        });
        section.appendChild(fileList);
        root.appendChild(section);
      }

      const report = data.report;
      if (report) {
        const section = makeNode("section", "history-section history-report");
        section.appendChild(makeNode("h4", "", "最终评价"));
        const stages = { status: "回答状态", score: "评分" };
        const labels = { processing: "处理中", succeeded: "完成", partial: "部分成功", failed: "失败" };
        for (const [stage, value] of Object.entries(report.stages || metadata.evaluation_stages || {})) {
          section.appendChild(makeNode("p", "stage-status", `${stages[stage] || stage}：${labels[value] || value}`));
        }
        if (report.overall_score != null) section.appendChild(makeNode("strong", "history-overall-score", `五维加权分 ${report.overall_score} / 100`));
        const modelOverallScore = report.model_overall_score ?? report.jev?.scores?.overall?.score;
        if (modelOverallScore != null) {
          section.appendChild(makeNode("p", "jev-meta", `JEV 独立综合评分 ${modelOverallScore} 分，用于与五维加权分交叉验证。`));
        }
        (report.question_results || []).forEach((item, index) => {
          const category = item.category === "technical" ? "技术" : (item.category === "non_technical" ? "非技术" : "面试题");
          const statusLabels = {
            answered: "已回答", partial: "部分回答", unanswered: "已提问未回答",
            not_asked: "未提问", insufficient_evidence: "证据不足", unknown: "状态待确认",
          };
          const status = statusLabels[item.status] || "状态待确认";
          const row = makeNode("article", "history-question");
          row.append(
            makeNode("strong", "", `Q${index + 1} · ${category} · ${status} · ${item.score ?? "—"} 分`),
            makeNode("p", "", item.question || ""),
          );
          if(finished && onPractice && window.InterviewArchiveTools)row.appendChild(window.InterviewArchiveTools.practiceButton(metadata.session_id,item.question_id||`q${index+1}`,onPractice));
          section.appendChild(row);
        });
        if (report.jev?.error) section.appendChild(makeNode("p", "jev-meta warning", report.jev.error));
        root.appendChild(section);
      }

      const transcript = data.transcript || [];
      if (finished && window.InterviewReview) {
        const review = window.InterviewReview.create({apiBase, sessionId:metadata.session_id, initial:data});
        root.appendChild(review.root);
      }
      const transcriptSection = makeNode("section", "history-section");
      transcriptSection.appendChild(makeNode("h4", "", `语音对话记录（${transcript.length}）`));
      if (!transcript.length) transcriptSection.appendChild(makeNode("p", "history-placeholder", "还没有语音转写记录。"));
      transcript.forEach(entry => {
        const turn = makeNode("article", "history-turn " + (entry.role === "user" ? "candidate" : "interviewer"));
        turn.dataset.transcriptId=entry.id;turn.tabIndex=-1;
        const speaker = entry.role === "user" ? "候选人" : "面试官";
        turn.append(makeNode("div", "history-turn-meta", `${speaker} · ${dateLabel(entry.ts)}`), makeNode("p", "", entry.text || ""));
        transcriptSection.appendChild(turn);
      });
      root.appendChild(transcriptSection);
      elements.historyDetail.replaceChildren(root);
    }

    function openHistory() {
      elements.historyModal.hidden = false;
      document.body.classList.add("history-open");
      loadHistory();
    }

    function closeHistory() {
      elements.historyModal.hidden = true;
      document.body.classList.remove("history-open");
    }

    elements.historyBtn.addEventListener("click", openHistory);
    elements.historyRefreshBtn.addEventListener("click", loadHistory);
    elements.historyFilterBtn?.addEventListener('click',loadHistory);
    elements.historyCompareBtn?.addEventListener('click',()=>showComparison(...selected));
    elements.historyCloseBtn.addEventListener("click", closeHistory);
    elements.historyModal.addEventListener("click", event => {
      if (event.target === elements.historyModal) closeHistory();
    });
    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && !elements.historyModal.hidden) closeHistory();
    });
    return { loadHistory, openHistory, closeHistory };
  }

  window.InterviewHistory = { create: createHistory };
})();
