'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function harness(doc,overrides){
 const nodes={},calls=[];
 class Node{constructor(){this.children=[];this.value='';this.style={};this.dataset={};this.classList={toggle(){}};}set textContent(s){this.text=s;this.children=[];}get textContent(){return this.text||'';}get childNodes(){return this.children;}append(...ns){this.children.push(...ns);}after(){}setAttribute(){}focus(){}get firstElementChild(){return this.children[0];}}
 const $=id=>nodes[id]||(nodes[id]=new Node()),el=(tag,text)=>{const n=new Node();if(text!==undefined)n.textContent=text;return n;},button=(text,handler)=>{const n=el('button',text);n.onclick=handler;return n;};
 const api={getDocument:async()=>{calls.push('get');return {document:doc};},listDocuments:async()=>{calls.push('list');return {items:[],total:0};},registerExport:async()=>calls.push('export')};
 Object.assign(api,overrides);
 const context={window:{},document:{querySelectorAll:()=>[],activeElement:null},OCRCore:require('../core.js'),OCREditor:require('../editor.js'),OCRSamples:[{name:'示例.pdf',title:'样张',category:'合同',pages:['全文']}],OCRUI:{$,el,button,guard:f=>f,time:()=>'',toast(){},download(){},copy:async()=>{},confirm:async()=>false},Blob,Map,Set,setTimeout,clearTimeout,setInterval(){}};
 vm.runInNewContext(fs.readFileSync(require.resolve('../workspace.js'),'utf8'),context);let work;work=context.window.OCRWorkspace.create({api,user:()=>({role:'operator'}),route:async()=>work.show()});return {work,nodes,calls};
}
test('示例只读取服务器列表，核对和导出不请求示例材料接口',async()=>{const h=harness();await h.work.addSample(0);assert.deepEqual(h.calls,['list']);assert.match(h.nodes['current-meta'].textContent,/示例，不保存/);await h.nodes['confirm-review'].onclick();await h.nodes['export-txt'].onclick();assert.deepEqual(h.calls,['list']);assert.equal(h.work.current().review_status,'reviewed');});

test('从首页打开示例仍显示服务器材料，示例排在最前',async()=>{
 const queries=[];
 const h=harness(null,{listDocuments:async q=>{queries.push(q);return {items:[{id:7,name:'已上传.png',kind:'image',page_count:1,recognition:'done'}],total:1};}});
 await h.work.addSample(0);
 const rows=h.nodes['document-list'].children;
 assert.equal(rows.length,2);
 assert.equal(rows[0].children[1].children[0].textContent,'示例.pdf');
 assert.equal(rows[1].children[1].children[0].textContent,'已上传.png');
 assert.equal(queries[0].mine,1);
});

test('mobile pane selection changes in memory and survives document rendering',async()=>{
 const h=harness();await h.work.addSample(0);
 for(const pane of ['original','text']){
  h.nodes['mobile-pane-switch'].onclick({target:{closest:()=>({dataset:{mobilePane:pane}})}});
  assert.equal(h.nodes['work-detail'].dataset.mobilePane,pane);
  await h.work.show();assert.equal(h.nodes['work-detail'].dataset.mobilePane,pane);
 }
});

test('列表等待返回时显示加载中，空响应后才显示无匹配材料',async()=>{
 let resolve;
 const h=harness(null,{listDocuments:()=>new Promise(done=>{resolve=done;})});
 const pending=h.work.show();
 assert.equal(h.nodes['document-list'].children[0].textContent,'加载中…');
 resolve({items:[],total:0});await pending;
 assert.equal(h.nodes['document-list'].children[0].textContent,'未找到匹配材料');
});

test('列表请求失败不能显示为空结果，重试后可以恢复',async()=>{
 let fail=true;
 const h=harness(null,{listDocuments:async()=>{if(fail)throw new Error('网络中断');return {items:[],total:0};}});
 await assert.rejects(h.work.show(),/网络中断/);
 assert.equal(h.nodes['document-list'].children[0].textContent,'加载失败，请重试');
 fail=false;await h.work.show();
 assert.equal(h.nodes['document-list'].children[0].textContent,'未找到匹配材料');
});
test('只读材料保留原文查看和导出，隐藏所有修改入口',async()=>{const h=harness({id:1,name:'他人材料.png',category:'图片',version:1,editable:false,review_status:'pending',pages:[{page_no:1,status:'done',text:'内容',model_text:'内容',version:1,image_purged:true}]});await h.work.open(1);for(const id of ['edit-toggle','reset-text','recognize','retry','confirm-review'])assert.equal(h.nodes[id].hidden,true,id);assert.match(h.nodes['text-origin'].textContent,/只读/);assert.match(h.nodes['original-stage'].children[0].textContent,/原件已按保留期清理/);});
