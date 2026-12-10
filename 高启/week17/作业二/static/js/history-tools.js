"use strict";
// 管理操作只修改明确选择的场次，删除先展示完整范围并要求确认。
(() => {
  const make=(...args)=>window.InterviewDom.makeNode(...args);
  function practiceButton(sessionId, questionId, onPractice) {
    const button=make('button','recovery-button','重练本题');button.type='button';
    button.addEventListener('click',async()=>{
      button.disabled=true;
      try { await onPractice(sessionId,questionId); }
      catch(error){ button.textContent='重练失败：'+error.message; }
      finally { button.disabled=false; }
    });
    return button;
  }
  function mount({root,data,apiBase,onReload,onCompare}) {
    const meta=data.metadata, section=make('section','archive-tools');
    const label=make('label','','档案名称'), title=make('input');title.value=meta.title||'';title.maxLength=200;
    label.appendChild(title);section.appendChild(label);
    const message=make('p','history-error');message.setAttribute('role','status');
    async function mutate(action,body,button) {
      button.disabled=true;message.textContent='';
      try {
        const response=await fetch(`${apiBase}/api/history/${encodeURIComponent(meta.session_id)}/${action}`,
          {method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
        const result=await response.json();if(!response.ok||result.ok===false)throw new Error(result.error||'操作失败');
        await onReload();
      }catch(error){message.textContent=error.message;}finally{button.disabled=false;}
    }
    const rename=make('button','secondary-btn','保存名称');rename.type='button';
    rename.addEventListener('click',()=>mutate('rename',{title:title.value},rename));
    const remove=make('button','secondary-btn danger','删除整场档案');remove.type='button';
    remove.disabled=['active','starting','preparing','materials_pending'].includes(meta.status);
    remove.addEventListener('click',()=>{
      if(window.confirm(`确认永久删除“${meta.title||'本场面试'}”？\n将删除本场所有上传资料、简历、转写、评分和点评，无法撤销。关联重练不删除，但来源链接将不可用。`))
        return mutate('delete',{confirm_session_id:meta.session_id},remove);
    });
    section.append(rename,remove,message);
    if(['completed','failed'].includes(meta.status)) {
      const share=make('a','recovery-button','分享预览 / 导出 / PDF');
      share.href=apiBase+'/export.html?session_id='+encodeURIComponent(meta.session_id);share.target='_blank';share.rel='noopener';
      section.appendChild(share);
      if(meta.practice_source && onCompare){
        const compare=make('button','secondary-btn','与来源回答比较');compare.type='button';
        compare.addEventListener('click',()=>onCompare(meta.practice_source.source_session_id,meta.session_id));section.appendChild(compare);
      }
    }
    root.appendChild(section);
  }
  window.InterviewArchiveTools={mount,practiceButton};
})();
