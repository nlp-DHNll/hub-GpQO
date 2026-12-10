"use strict";
const test=require('node:test'), assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm'), path=require('node:path');
class Element {
  constructor(tag,className,textContent=''){Object.assign(this,{tag,className,textContent,children:[],handlers:{},value:'',checked:false,disabled:false});}
  append(...items){this.children.push(...items);} appendChild(item){this.append(item);return item;}
  replaceChildren(...items){this.children=items;} setAttribute(){} remove(){} focus(){} scrollIntoView(){}
  addEventListener(event,fn){this.handlers[event]=fn;} async click(){if(!this.disabled) await this.handlers.click?.();}
}
const flat=n=>[n,...n.children.flatMap(flat)], texts=n=>flat(n).map(x=>x.textContent).join(' ');
function load(name,extras={}) {
  const sandbox={window:{InterviewDom:{makeNode:(...args)=>new Element(...args)}},document:{getElementById:()=>null},...extras};
  vm.createContext(sandbox);
  const file=path.join(__dirname,'../static/js/'+name+'.js');
  if(fs.existsSync(file))vm.runInContext(fs.readFileSync(file,'utf8'),sandbox);
  return sandbox;
}
test('历史删除取消不发送请求，确认后带场次确认值，重命名失败保留提示',async()=>{
  const calls=[];let confirmed=false,reloaded=0;
  const s=load('history-tools',{fetch:async(url,options)=>{calls.push({url,body:JSON.parse(options.body)});return {ok:!url.endsWith('rename'),json:async()=>({error:'模拟失败'})};}});
  assert.ok(s.window.InterviewArchiveTools,'需要历史管理组件');
  s.window.confirm=()=>confirmed;
  const root=new Element('section');
  s.window.InterviewArchiveTools.mount({root,apiBase:'',data:{metadata:{session_id:'test',status:'completed',title:'原标题'}},onReload:async()=>reloaded++});
  const button=label=>flat(root).find(n=>n.tag==='button'&&n.textContent===label);
  await button('删除整场档案').click();assert.equal(calls.length,0);
  confirmed=true;await button('删除整场档案').click();
  assert.equal(calls[0].body.confirm_session_id,'test');assert.equal(reloaded,1);
  await button('保存名称').click();assert.match(texts(root),/模拟失败/);
});
test('比较面板保留缺失值及不可比原因，原文链接指向正确场次',async()=>{
  const s=load('comparison');assert.ok(s.window.InterviewComparison);
  const opened=[];
  const root=s.window.InterviewComparison.render({left:{session_id:'a',title:'原场',scope:'full'},right:{session_id:'b',title:'重练',scope:'single_question'},
    comparable:false,reasons:['类型不同'],overall_delta:null,dimensions:[{dimension:'专业能力',left:75,right:null,delta:null}],
    questions:[{question:'串口',left:{score:75,status:'answered',answer_refs:[{quote:'原文',transcript_id:'t1'}],covered_points:[],missing_points:[]},
      right:{score:null,status:'unknown',answer_refs:[],covered_points:[],missing_points:[]}}],repeated_missing:[],notice:'仅供参考'},
    {onOpen:(...args)=>opened.push(args)});
  assert.match(texts(root),/类型不同/);assert.match(texts(root),/缺失/);assert.doesNotMatch(texts(root),/提升/);
  await flat(root).find(n=>n.tag==='button'&&n.textContent.includes('原文')).click();
  assert.deepEqual(opened,[['a','t1']]);
});
test('分享默认脱敏且不含正文，打印使用手动修正后的纯文本',async()=>{
  const calls=[];
  const s=load('export',{fetch:async(url,options)=>{calls.push(JSON.parse(options.body));return{ok:true,json:async()=>({content:'原预览',notice:'检查'})};}});
  assert.ok(s.window.InterviewExport);
  let printed=0;s.window.print=()=>printed++;
  const elements=Object.fromEntries(['editor','preview','redact','resume','transcript','refresh','markdown','json','print','status'].map(n=>[n,new Element('div')]));
  const ui=s.window.InterviewExport.create({apiBase:'',sessionId:'test',elements});await ui.load();
  assert.deepEqual(JSON.parse(JSON.stringify(calls[0])),{redact:true,include_resume:false,include_transcript:false});
  elements.editor.value='<script>手动修正的纯文本</script>';elements.editor.handlers.input();
  await elements.print.click();assert.equal(printed,1);assert.equal(elements.preview.textContent,elements.editor.value);
  elements.resume.checked=true;elements.resume.handlers.change();assert.equal(elements.print.disabled,true);
});
test('分享选项变化后丢弃迟到的未脱敏响应',async()=>{
  let resolve;
  const s=load('export',{fetch:()=>new Promise(done=>{resolve=done;})});
  const elements=Object.fromEntries(['editor','preview','redact','resume','transcript','refresh','markdown','json','print','status'].map(n=>[n,new Element('div')]));
  const ui=s.window.InterviewExport.create({apiBase:'',sessionId:'test',elements});
  elements.redact.checked=false;
  const pending=ui.load();
  elements.redact.checked=true;elements.redact.handlers.change();
  resolve({ok:true,json:async()=>({content:'姓名：张三 13812345678',notice:'未脱敏'})});
  await pending;
  assert.equal(elements.markdown.disabled,true);
  assert.equal(elements.print.disabled,true);
  assert.doesNotMatch(elements.editor.value,/13812345678/);
  assert.match(elements.status.textContent,/重新生成/);
});
test('两种下载格式均保留手动编辑的中文与换行',async()=>{
  const blobs=[],links=[];
  const s=load('export',{Blob,URL:{createObjectURL:blob=>{blobs.push(blob);return 'blob:test';},revokeObjectURL:()=>{}},
    setTimeout:fn=>fn(),document:{getElementById:()=>null,createElement:()=>{const link={click(){links.push(this.download);}};return link;}},
    fetch:async()=>({ok:true,json:async()=>({content:'原文'})})});
  const elements=Object.fromEntries(['editor','preview','redact','resume','transcript','refresh','markdown','json','print','status'].map(n=>[n,new Element('div')]));
  const ui=s.window.InterviewExport.create({apiBase:'',sessionId:'test',elements});await ui.load();
  const content='手动修正中文\n第二行保留';elements.editor.value=content;
  await elements.markdown.click();await elements.json.click();
  assert.deepEqual(links,['interview-share.md','interview-share.json']);
  assert.equal(await blobs[0].text(),content);
  assert.deepEqual(JSON.parse(await blobs[1].text()),{content});
});
