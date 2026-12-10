"use strict";
// 条件判断由后端完成，前端不把空分数转换成零或自行推断进步。
(() => {
  const make=(...args)=>window.InterviewDom.makeNode(...args), score=v=>v==null?'缺失':String(v);
  function render(data,{onOpen}={}) {
    const root=make('section','comparison-panel');
    root.append(make('h3','','两场练习比较'),make('p','',`${data.left.title} → ${data.right.title}`));
    const types={full:'整场',single_question:'单题重练'};
    root.appendChild(make('p','',`左侧：${types[data.left.scope]||'类型未知'}；右侧：${types[data.right.scope]||'类型未知'}`));
    root.appendChild(make('p',data.comparable?'stage-status':'history-error',data.comparable?'比较条件一致':'仅并列参考：'+data.reasons.join('；')));
    root.appendChild(make('p','field-note',data.notice));
    for(const [side,label] of [['left','左侧'],['right','右侧']]) {
      const list=data[side].questions||[];
      if(list.length)root.appendChild(make('p','',`${label}题目覆盖（${list.length} 题）：${list.map(q=>q.question).join('；')}`));
    }
    if(data.left.scope!=='single_question' && data.right.scope!=='single_question') {
      const table=make('table','comparison-table'), head=make('tr');
      ['维度','左侧','右侧','差值'].forEach(v=>head.appendChild(make('th','',v)));table.appendChild(head);
      for(const row of data.dimensions){const tr=make('tr');[row.dimension,score(row.left),score(row.right),row.delta==null?'不计算':String(row.delta)].forEach(v=>tr.appendChild(make('td','',v)));table.appendChild(tr);}
      root.append(table,make('p','',`五维加权分差值：${data.overall_delta==null?'不计算（条件不同或分数不完整）':data.overall_delta}`));
    }
    if(!data.questions.length)root.appendChild(make('p','','没有相同题目与参考标准，无法逐题对齐。'));
    for(const q of data.questions){
      const card=make('section','review-question');card.appendChild(make('h4','',q.question));
      for(const [side,label] of [['left','左侧'],['right','右侧']]){
        const value=q[side], block=make('div','comparison-answer');
        const statuses={answered:'已回答',partial:'部分回答',unanswered:'未回答',not_asked:'未提问',insufficient_evidence:'证据不足',unknown:'未知'};
        block.appendChild(make('strong','',`${label} · 本题得分：${score(value.score)} · ${statuses[value.status]||value.status}`));
        for(const ref of value.answer_refs){
          block.appendChild(make('blockquote','review-evidence',ref.quote));
          const jump=make('button','review-reference',`${label}原文 · ${ref.ts||'时间未记录'}`);jump.type='button';
          jump.addEventListener('click',()=>onOpen?.(data[side].session_id,ref.transcript_id));block.appendChild(jump);
        }
        if(!value.answer_refs.length)block.appendChild(make('p','','无当前有效的候选人引用，可回到该记录生成复盘。'));
        block.append(make('p','','有证据覆盖：'+value.covered_points.map(p=>p.point).join('、')),
          make('p','','未找到覆盖证据：'+value.missing_points.join('、')));card.appendChild(block);
      }
      root.appendChild(card);
    }
    root.appendChild(make('h4','','两次均未找到覆盖证据的参考点'));
    for(const item of data.repeated_missing)root.appendChild(make('p','',item.question+'：'+item.points.join('、')));
    if(!data.repeated_missing.length)root.appendChild(make('p','','没有足够的同题证据，不自动推断重复弱点。'));
    return root;
  }
  window.InterviewComparison={render};
})();
