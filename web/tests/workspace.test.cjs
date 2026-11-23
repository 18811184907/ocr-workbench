'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function harness(doc,overrides,environment){
 const nodes={},calls=[];
 class Node{constructor(){this.children=[];this.value='';this.style={};this.dataset={};this.attributes={};this.classList={toggle(){}};}set textContent(s){this.text=s;this.children=[];}get textContent(){return this.text||'';}get childNodes(){return this.children;}append(...ns){this.children.push(...ns);}after(...ns){for(const n of ns)if(n.id)nodes[n.id]=n;}setAttribute(k,v){this.attributes[k]=v;}focus(){}showModal(){this.open=true;}close(){this.open=false;}get firstElementChild(){return this.children[0];}}
 const $=id=>nodes[id]||(nodes[id]=new Node()),el=(tag,text,cls)=>{const n=new Node();n.tagName=tag;n.className=cls||'';if(text!==undefined)n.textContent=text;return n;},button=(text,handler,cls)=>{const n=el('button',text,cls);n.onclick=handler;return n;};
 const api={getDocument:async()=>{calls.push('get');return {document:doc};},listDocuments:async()=>{calls.push('list');return {items:[],total:0};},registerExport:async()=>calls.push('export')};
 Object.assign(api,overrides);
 const context={window:{},document:{querySelectorAll:()=>[],activeElement:null,createElementNS:(ns,tag)=>el(tag)},OCRCore:require('../core.js'),OCREditor:require('../editor.js'),OCRSamples:[{name:'示例.pdf',title:'样张',category:'合同',pages:['全文']}],OCRUI:{$,el,button,guard:f=>f,time:()=>'',toast(){},download(){},copy:async()=>{},confirm:async()=>false},Blob,Map,Set,setTimeout,clearTimeout,setInterval(){}};
 Object.assign(context,environment);
 vm.runInNewContext(fs.readFileSync(require.resolve('../workspace.js'),'utf8'),context);let work;work=context.window.OCRWorkspace.create({api,user:()=>({id:1,role:'operator'}),route:async()=>work.show()});return {work,nodes,calls};
}
function action(h,index,label){return h.nodes['document-list'].children[index].children[1].children.find(n=>n.attributes['aria-label']===label);}
test('材料行使用独立打开按钮及两个操作按钮，收藏不打开材料并同步标题',async()=>{
 const doc={id:1,name:'测试.png',editable:true,category:'图片',pages:[{page_no:1,status:'done',text:'内容',model_text:'内容'}]};
 const h=harness(doc,{listDocuments:async()=>({items:[doc],total:1}),request:async(route,options)=>{assert.equal(route,'/documents/1/favorite');assert.equal(options.method,'PUT');return {favorite:options.body.favorite};}});
 await h.work.show();const row=h.nodes['document-list'].children[0];
 assert.equal(row.tagName,'div');assert.equal(row.children[0].tagName,'button');
 assert.equal(row.children[1].children.length,2);
 await action(h,0,'收藏').onclick();assert.equal(h.work.current(),null);assert.deepEqual(h.calls,[]);
 assert.equal(action(h,0,'取消收藏').textContent,'★');
 await row.children[0].onclick();assert.match(h.nodes['favorite-current'].textContent,/已收藏/);
 await action(h,0,'取消收藏').onclick();assert.match(h.nodes['favorite-current'].textContent,/☆/);
});
test('示例材料删除先确认，取消不删除，确认仅改本地并回到空状态',async()=>{
 const h=harness(null,{deleteDocument:async()=>assert.fail('示例不能请求删除接口')});await h.work.addSample(0);
 await action(h,0,'删除').onclick();assert.equal(h.nodes['delete-dialog'].open,true);
 assert.match(h.nodes['delete-message'].textContent,/示例.pdf/);assert.ok(h.work.current());
 h.nodes['cancel-delete'].onclick();assert.ok(h.work.current());
 await action(h,0,'删除').onclick();await h.nodes['apply-delete'].onclick();
 assert.equal(h.work.current(),null);assert.equal(h.nodes['work-empty'].hidden,false);
 assert.equal(h.nodes['document-list'].children[0].textContent,'未找到匹配材料');assert.deepEqual(h.calls,['list']);
});
test('只读材料没有删除按钮，收藏失败保留状态',async()=>{
 const doc={id:2,name:'只读.png',editable:false};const h=harness(doc,{listDocuments:async()=>({items:[doc],total:1}),request:async()=>{throw new Error('收藏失败');}});
 await h.work.show();assert.equal(action(h,0,'删除'),undefined);
 await assert.rejects(action(h,0,'收藏').onclick(),/收藏失败/);assert.equal(action(h,0,'取消收藏'),undefined);
});
test('删除当前材料先保存，保存或删除失败均保留材料及确认框，可重试',async()=>{
 const doc={id:3,name:'待删.png',editable:true,category:'图片',pages:[{page_no:1,version:1,status:'done',text:'原文',model_text:'原文'}]};
 const order=[];let saveFail=true,deleteFail=true,removed=false;
 const h=harness(doc,{listDocuments:async()=>({items:removed?[]:[doc],total:removed?0:1}),saveText:async(id,page,body)=>{order.push('save');if(saveFail)throw new Error('保存失败');assert.equal(body.text,'修改');return {page:{version:2}};},deleteDocument:async(id)=>{assert.equal(id,3);order.push('delete');if(deleteFail)throw new Error('删除失败');removed=true;}});
 await h.work.open(3);h.nodes['text-editor'].oninput({target:{value:'修改'}});
 await action(h,0,'删除').onclick();await assert.rejects(h.nodes['apply-delete'].onclick(),/保存失败/);
 assert.deepEqual(order,['save']);assert.equal(h.work.current().id,3);assert.equal(h.nodes['delete-dialog'].open,true);
 saveFail=false;await assert.rejects(h.nodes['apply-delete'].onclick(),/删除失败/);assert.equal(h.work.current().id,3);
 assert.equal(h.nodes['apply-delete'].disabled,false);deleteFail=false;await h.nodes['apply-delete'].onclick();
 assert.deepEqual(order,['save','save','delete','delete']);assert.equal(h.work.current(),null);
});
test('示例收藏在我的收藏中出现，标题区取消收藏使行移除',async()=>{
 const h=harness();await h.work.addSample(0);await action(h,0,'收藏').onclick();
 await h.nodes['favorite-tab'].onclick();assert.equal(h.nodes['document-list'].children.length,1);
 await h.nodes['favorite-current'].onclick();assert.equal(h.nodes['document-list'].children[0].textContent,'未找到匹配材料');
 assert.match(h.nodes['favorite-current'].textContent,/☆/);
});
test('示例只读取服务器列表，核对和导出不请求示例材料接口',async()=>{const h=harness();await h.work.addSample(0);assert.deepEqual(h.calls,['list']);assert.match(h.nodes['current-meta'].textContent,/示例，不保存/);await h.nodes['confirm-review'].onclick();await h.nodes['export-txt'].onclick();assert.deepEqual(h.calls,['list']);assert.equal(h.work.current().review_status,'reviewed');});

test('从首页打开示例仍显示服务器材料，示例排在最前',async()=>{
 const queries=[];
 const h=harness(null,{listDocuments:async q=>{queries.push(q);return {items:[{id:7,name:'已上传.png',kind:'image',page_count:1,recognition:'done'}],total:1};}});
 await h.work.addSample(0);
 const rows=h.nodes['document-list'].children;
 assert.equal(rows.length,2);
 assert.equal(rows[0].children[0].children[1].children[0].textContent,'示例.pdf');
 assert.equal(rows[1].children[0].children[1].children[0].textContent,'已上传.png');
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

async function settled(check) {
 for(let i=0;i<100;i++) { if(check()) return; await new Promise(r=>setTimeout(r,5)); }
 assert.fail('split queue did not settle');
}
function splitDoc() {
 return {id:18,name:'long.png',editable:true,category:'图片',version:1,pages:[
  {id:181,page_no:1,status:'truncated',finish_reason:'length',version:1,image_url:'/api/pages/181/image'},
  {id:182,page_no:2,status:'truncated',finish_reason:'near_limit',version:1,image_url:'/api/pages/182/image'}]};
}
test('自动分段逐页排队，length 三段、near_limit 两段，本会话重开不重复',async()=>{
 const doc=splitDoc(),parts=[],requests=[],storage=new Map();let running=0,maximum=0;
 const environment={sessionStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},
  OCRMedia:{split:async(url,count)=>{parts.push(count);return ['image','image'];}}};
 const api={request:async(route,options)=>{
  if(route==='/auth/me') return {settings:{limits:{max_image_bytes:1024}}};
  requests.push(route);running++;maximum=Math.max(maximum,running);
  await new Promise(r=>setTimeout(r,5));running--;
  const page=doc.pages.find(p=>route.includes('/pages/'+p.page_no+'/'));
  Object.assign(page,{status:'done',finish_reason:'split',version:2,text:'新文本',model_text:'新文本'});
  return {page:{...page}};
 }};
 const h=harness(doc,api,environment);await h.work.open(18);
 await settled(()=>requests.length===2&&running===0);
 assert.deepEqual(parts,[3,2]);assert.equal(maximum,1);
 await h.work.refresh();await h.work.open(18);assert.equal(requests.length,2);
 doc.pages.forEach(p=>{p.status='truncated';p.finish_reason='near_limit';});
 const reopened=harness(doc,api,environment);await reopened.work.open(18);
 await new Promise(r=>setTimeout(r,20));assert.equal(requests.length,2);
});
test('自动分段失败后本会话不重试，只读、示例和 split 原因不会自动提交',async()=>{
 const doc=splitDoc();doc.pages=doc.pages.slice(0,1);let requests=0;
 const h=harness(doc,{request:async route=>{
  if(route==='/auth/me') return {settings:{limits:{max_image_bytes:1024}}};
  requests++;throw new Error('模拟失败');
 }},{OCRMedia:{split:async()=>['image','image']}});
 await h.work.open(18);await settled(()=>requests===1);
 await h.work.refresh();await new Promise(r=>setTimeout(r,20));assert.equal(requests,1);
 for(const patch of [{editable:false},{sample:true},{pages:[{...doc.pages[0],finish_reason:'split'}]}]) {
  const skip=harness({...doc,...patch},{request:async()=>assert.fail('不应自动切片')});
  await skip.work.open(18);
 }
});
test('手动分段按两段执行，显示处理中，结束后可以重复点击',async()=>{
 const doc=splitDoc();doc.pages=[{...doc.pages[0],finish_reason:'split'}];
 const parts=[];let requests=0,release;
 const h=harness(doc,{request:async route=>{
  if(route==='/auth/me') return {settings:{limits:{max_image_bytes:1024}}};
  requests++;await new Promise(r=>{release=r;});
  const page={...doc.pages[0],status:'truncated',finish_reason:'near_limit',version:1+requests};
  doc.pages[0]=page;return {page};
 }},{OCRMedia:{split:async(url,count)=>{parts.push(count);return ['image','image'];}}});
 await h.work.open(18);const button=h.nodes['split-recognize'];
 assert.equal(button.hidden,false);
 for(let n=1;n<=2;n++) {
  await button.onclick();await settled(()=>requests===n);
  assert.equal(button.disabled,true);
  assert.match(h.nodes['page-status'].textContent,/分段重识别中/);
  release();await settled(()=>!button.disabled);
 }
 assert.deepEqual(parts,[2,2]);
});
test('轮询从识别中变为截断后触发自动分段',async()=>{
 const doc=splitDoc();doc.pages=[{...doc.pages[0],status:'recognizing'}];
 const timers=[];let requests=0;
 const h=harness(doc,{getDocument:async()=>({document:JSON.parse(JSON.stringify(doc))}),request:async route=>{
  if(route==='/auth/me') return {settings:{limits:{max_image_bytes:1024}}};
  requests++;const page={...doc.pages[0],status:'done',finish_reason:'split',version:2};
  doc.pages[0]=page;return {page};
 }},{setInterval:f=>timers.push(f),OCRMedia:{split:async()=>['image','image']}});
 await h.work.open(18);assert.equal(requests,0);
 doc.pages[0].status='truncated';await timers[0]();
 await settled(()=>requests===1);await settled(()=>h.nodes['split-recognize'].hidden===true);
 assert.match(h.nodes['page-status'].textContent,/识别完成/);
});
