"use strict";
// 编辑后的文本只保留在当前页面；导出和打印均使用预览值，绝不写回归档。
(() => {
  function create({apiBase,sessionId,elements:e}) {
    let busy=false,optionVersion=0;
    const actions=[e.markdown,e.json,e.print];
    e.redact.checked=true;e.resume.checked=false;e.transcript.checked=false;
    const disable=value=>actions.forEach(button=>{button.disabled=value;});disable(true);
    function sync(){e.preview.textContent=e.editor.value;}
    async function load(){
      if(busy)return;busy=true;disable(true);e.refresh.disabled=true;e.status.textContent='正在生成分享预览…';
      const version=optionVersion;
      try{
        const response=await fetch(`${apiBase}/api/history/${encodeURIComponent(sessionId)}/export`,{method:'POST',headers:{'Content-Type':'application/json'},
          body:JSON.stringify({redact:e.redact.checked,include_resume:e.resume.checked,include_transcript:e.transcript.checked})});
        const data=await response.json();
        // 选项变化后旧响应不能恢复下载，尤其不能把未脱敏结果冒充脱敏预览。
        if(version!==optionVersion)return;
        if(!response.ok||data.ok===false)throw new Error(data.error||'读取失败');
        e.editor.value=data.content;sync();e.status.textContent=data.notice;disable(false);
      }catch(error){if(version===optionVersion)e.status.textContent=error.message;}finally{busy=false;e.refresh.disabled=false;}
    }
    function download(format){
      const text=format==='json'?JSON.stringify({content:e.editor.value},null,2):e.editor.value;
      const url=URL.createObjectURL(new Blob([text],{type:format==='json'?'application/json;charset=utf-8':'text/markdown;charset=utf-8'}));
      const link=document.createElement('a');link.href=url;link.download='interview-share.'+format;link.click();
      setTimeout(()=>URL.revokeObjectURL(url),1000);
    }
    e.editor.addEventListener('input',sync);
    for(const input of [e.redact,e.resume,e.transcript])input.addEventListener('change',()=>{optionVersion++;disable(true);e.status.textContent='选项已变化，请重新生成预览；将替换当前编辑内容。';});
    e.refresh.addEventListener('click',load);
    e.markdown.addEventListener('click',()=>download('md'));e.json.addEventListener('click',()=>download('json'));
    e.print.addEventListener('click',()=>{sync();window.print();});
    return {load};
  }
  window.InterviewExport={create};
  if(document.getElementById('shareEditor')){
    const elements={};for(const [key,id] of Object.entries({editor:'shareEditor',preview:'sharePreview',redact:'shareRedact',resume:'shareResume',transcript:'shareTranscript',
      refresh:'shareRefresh',markdown:'shareMarkdown',json:'shareJson',print:'sharePrint',status:'shareStatus'}))elements[key]=document.getElementById(id);
    create({apiBase:location.pathname.startsWith('/voice-interview')?'/voice-interview':'',sessionId:new URLSearchParams(location.search).get('session_id')||'',elements}).load();
  }
})();
