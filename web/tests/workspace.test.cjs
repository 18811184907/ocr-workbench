'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function harness(doc,overrides,environment){
 const nodes={},calls=[];
 class Node{constructor(){this.children=[];this.value='';this.style={};this.dataset={};this.attributes={};this.classList={toggle(){}};}set textContent(s){this.text=s;this.children=[];}get textContent(){return this.text||'';}get childNodes(){return this.children;}append(...ns){this.children.push(...ns);}after(...ns){for(const n of ns)if(n.id)nodes[n.id]=n;}setAttribute(k,v){this.attributes[k]=v;}focus(){}showModal(){this.open=true;}close(){this.open=false;}get firstElementChild(){return this.children[0];}}
 const $=id=>nodes[id]||(nodes[id]=new Node()),el=(tag,text,cls)=>{const n=new Node();n.tagName=tag;n.className=cls||'';if(text!==undefined)n.textContent=text;return n;},button=(text,handler,cls)=>{const n=el('button',text,cls);n.onclick=handler;return n;};
 const api={getDocument:async()=>{calls.push('get');return {document:doc};},listDocuments:async()=>{calls.push('list');return {items:[],total:0};},registerExport:async()=>calls.push('export')};
 Object.assign(api,overrides);
 let clock=Date.now();
 const context={window:{},document:{addEventListener(){},querySelectorAll:()=>[],activeElement:null,createElementNS:(ns,tag)=>el(tag)},OCRCore:require('../core.js'),OCREditor:require('../editor.js'),OCRMerge:require('../merge.js'),OCRSamples:[{name:'示例.pdf',title:'样张',category:'合同',pages:['全文']}],OCRUI:{$,el,button,guard:f=>f,time:()=>'',toast(){},download(){},save:async()=>'downloaded',copy:async()=>{},confirm:async()=>false},Blob,Map,Set,setTimeout,clearTimeout,setInterval(){},
  // 轮询有时间门槛；测试直接调定时器回调，时钟每次读取前进一分钟，保证每次调用都会真的查询。
  Date:class extends Date{static now(){return clock+=60000;}}};
 context.marked=require('../vendor/marked/marked.umd.js');
 context.DOMPurify={sanitize:()=>el('div')};
 Object.assign(context,environment);delete context.workOptions;
 vm.runInNewContext(fs.readFileSync(require.resolve('../workspace.js'),'utf8'),context);let work;work=context.window.OCRWorkspace.create(Object.assign({api,user:()=>({id:1,role:'operator'}),route:async()=>work.show()},environment&&environment.workOptions));return {work,nodes,calls};
}
function action(h,index,label){return h.nodes['document-list'].children[index].children[1].children.find(n=>n.attributes['aria-label']===label);}

test('核验提示逐条展开和收起，取消确认时不导出',async()=>{
 const warnings=['一','二','三','四'].map(message=>({code:'check_balance',message}));
 const doc={id:37,name:'check.png',editable:true,pages:[
  {page_no:1,status:'done',version:1,text:'正文',model_text:'正文',image_url:'/p/1',warnings}]};
 const h=harness(doc);await h.work.open(37);
 const [toggle,rows]=h.nodes['page-hint'].children[0].children;
 assert.equal(toggle.textContent,'自动核对发现 4 处疑点，请对照原件确认 · 展开 ▾');
 assert.equal(rows.hidden,true);
 toggle.onclick();assert.equal(rows.hidden,false);
 assert.equal(toggle.textContent,'自动核对发现 4 处疑点，请对照原件确认 · 收起 ▴');
 assert.deepEqual(rows.children.map(n=>n.children.map(c=>c.textContent)),
  [['余额','一'],['余额','二'],['余额','三'],['余额','四']]);
 toggle.onclick();assert.equal(rows.hidden,true);
 await h.nodes['export-txt'].onclick();assert.equal(h.calls.includes('export'),false);
});

test('疑似缺表页保留版面警告，不自动分段覆盖',async()=>{
 const doc=splitDoc(), requests=[], storage=new Map();
 doc.pages.forEach(p=>{p.finish_reason='table_sparse';});
 const api={request:async(route)=>{requests.push(route);return {settings:{limits:{}}};}};
 const h=harness(doc,api,{sessionStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},
  OCRMedia:{split:async()=>['image','image']}});
 await h.work.open(18);await new Promise(r=>setTimeout(r,30));
 assert.equal(requests.filter(r=>r.includes('/split')).length,0);
});
test('表格重试仍缺行时显示核对提示',async()=>{
 const message='表格内容疑似缺失，请对照原件核对或重新识别';
 const doc={id:38,name:'table.png',editable:true,pages:[{page_no:1,status:'truncated',
  version:1,text:'表头',model_text:'表头',image_url:'/p/1',warnings:[{code:'table_sparse',message}]}]};
 const h=harness(doc);await h.work.open(38);
 assert.equal(h.nodes['page-hint'].textContent,message);
 assert.equal(h.nodes['page-hint'].hidden,false);
});
test('修订 26：页状态行显示空合并单元格提示，截断类提示不重复显示',async()=>{
 const hint={code:'empty_merged_cell',message:'表格有空的合并单元格，请对照原件核对'};
 const doc={id:31,name:'t.pdf',editable:true,pages:[
  {page_no:1,status:'done',version:1,text:'a',model_text:'a',image_url:'/p/1',warnings:[hint]},
  {page_no:2,status:'truncated',finish_reason:'split',version:1,text:'b',model_text:'b',image_url:'/p/2',
   warnings:[{code:'length',message:'x'}]}]};
 const h=harness(doc);await h.work.open(31);
 assert.equal(h.nodes['page-hint'].hidden,false);assert.equal(h.nodes['page-hint'].textContent,hint.message);
 h.nodes['page-input'].value='2';await h.nodes['page-input'].onkeydown({key:'Enter',preventDefault(){}});
 assert.equal(h.nodes['page-hint'].hidden,true);
});
test('修改上页余额后翻页，重新读取接续页提示',async()=>{
 const doc={id:55,name:'balance.pdf',editable:true,pages:[1,2].map(n=>({page_no:n,
  status:'done',version:1,text:'page '+n,model_text:'page '+n,image_url:'/page/'+n}))};
 let saved=false;
 const h=harness(doc,{saveText:async()=>{saved=true;return {page:{version:2}};},
  getDocument:async()=>({document:{...doc,pages:doc.pages.map(page=>({...page,
   warnings:saved&&page.page_no===2?[{code:'check_balance',message:'余额不连续'}]:[]}))}})});
 await h.work.open(55);
 h.nodes['text-editor'].oninput({target:{value:'新余额'}});
 h.nodes['page-input'].value='2';
 await h.nodes['page-input'].onkeydown({key:'Enter',preventDefault(){}});
 assert.equal(h.nodes['page-hint'].hidden,false);
 assert.equal(h.nodes['page-hint'].children[0].children[1].children[0].children[1].textContent,'余额不连续');
});

test('continuous source keeps every page, jumps clamp to bounds and flush before switching',async()=>{
 const doc={id:23,name:'pages.pdf',editable:true,pages:[1,2,3].map(n=>({page_no:n,
  status:'done',version:1,text:'page '+n,model_text:'page '+n,image_url:'/page/'+n}))};
 let fail=true;
 const h=harness(doc,{saveText:async()=>{if(fail)throw new Error('save failed');return {page:{version:2}};}});
 await h.work.open(23);
 const frames=h.nodes['original-stage'].children;
 assert.equal(frames.length,3);
 assert.equal(frames[2].dataset.pageNo,'3');
 h.nodes['text-editor'].oninput({target:{value:'changed'}});
 h.nodes['page-input'].value='3';
 await assert.rejects(h.nodes['page-input'].onkeydown({key:'Enter',preventDefault(){}}),/save failed/);
 assert.match(h.nodes['page-status'].textContent,/第 1 页/);
 fail=false;h.nodes['page-input'].value='3';
 await h.nodes['page-input'].onkeydown({key:'Enter',preventDefault(){}});
 assert.match(h.nodes['page-status'].textContent,/第 3 页/);
 assert.equal(h.nodes['original-stage'].children[0],frames[0]);
 h.nodes['page-input'].value='-5';await h.nodes['page-input'].onkeydown({key:'Enter',preventDefault(){}});
 assert.match(h.nodes['page-status'].textContent,/第 1 页/);
 h.nodes['page-input'].value='999';await h.nodes['page-input'].onkeydown({key:'Enter',preventDefault(){}});
 assert.equal(h.nodes['page-input'].value,'3');
 h.nodes['zoom-in'].onclick();
 assert.ok(frames.every(frame=>frame.style.width==='110%'));
 for(let i=0;i<20;i++)h.nodes['zoom-in'].onclick();
 assert.ok(frames.every(frame=>frame.style.width==='400%'));assert.equal(h.nodes['zoom-in'].disabled,true);
 h.nodes['zoom-out'].onclick();assert.ok(frames.every(frame=>frame.style.width==='300%'));
 h.nodes['zoom-reset'].onclick();assert.ok(frames.every(frame=>frame.style.width==='100%'));
 await h.nodes['original-toggle'].onclick();
 assert.equal(h.nodes['original-toggle'].attributes['aria-pressed'],'true');
 assert.equal(h.nodes['original-toggle'].title,'返回解析');
 await h.nodes['edit-toggle'].onclick();
 assert.equal(h.nodes['edit-toggle'].attributes['aria-pressed'],'true');
 h.nodes['page-input'].value='bad';await h.nodes['page-input'].onkeydown({key:'Enter',preventDefault(){}});
 assert.equal(h.nodes['page-input'].value,'3');
});

test('source observer selects most visible page, lazy loads nearby images and isolates image errors',async()=>{
 const observers=[];
 class Observer {
  constructor(callback,options){this.callback=callback;this.options=options;this.targets=[];observers.push(this);}
  observe(target){this.targets.push(target);}unobserve(){}disconnect(){this.disconnected=true;}
 }
 const doc={id:24,name:'lazy.pdf',editable:true,pages:[1,2,3].map(n=>({page_no:n,status:'done',
  text:'page '+n,model_text:'page '+n,image_url:'/page/'+n}))};
 const h=harness(doc,null,{IntersectionObserver:Observer});await h.work.open(24);
 const stage=h.nodes['original-stage'],frames=stage.children;
 const lazy=observers[0],selection=observers[1];
 assert.equal(lazy.options.root,stage);assert.equal(selection.targets.length,3);
 assert.equal(frames[0].sourceImage.src,undefined);assert.equal(frames[2].sourceImage.src,undefined);
 lazy.callback([{isIntersecting:true,target:frames[0]}]);
 assert.equal(frames[0].sourceImage.src,'/page/1');assert.equal(frames[2].sourceImage.src,undefined);
 Object.assign(frames[0].sourceImage,{naturalWidth:1000,naturalHeight:2000});frames[0].sourceImage.onload();
 assert.equal(frames[2].sourceImage.height,2000);
 stage.getBoundingClientRect=()=>({top:0,bottom:600,left:0,right:500,height:600});
 frames.forEach((frame,index)=>{frame.getBoundingClientRect=()=>({top:index*700-1400,bottom:index*700-700,left:0,right:500});});
 selection.callback();await settled(()=>h.nodes['page-input'].value==='3');
 assert.equal(h.nodes['text-editor'].value,'page 3');
 lazy.callback([{isIntersecting:true,target:frames[2]}]);assert.equal(frames[2].sourceImage.src,'/page/3');
 frames[2].sourceImage.onerror();assert.equal(stage.children.length,3);
 assert.match(frames[2].children[0].textContent,/暂时无法显示/);
 assert.ok(frames[0].sourceImage);
 delete stage.getBoundingClientRect;
 await h.work.open(24);assert.equal(selection.disconnected,true);
 assert.equal(h.nodes['page-input'].value,'1');
});

test('sample, purged and pending pages retain their place in a continuous list',async()=>{
 const h=harness({id:25,name:'mixed.pdf',editable:false,pages:[
  {page_no:1,status:'done',text:'one',image_purged:true},
  {page_no:2,status:'waiting',text:''},
  {page_no:3,status:'done',text:'three',image_url:'/page/3'}]});
 await h.work.open(25);const frames=h.nodes['original-stage'].children;
 assert.equal(frames.length,3);
 assert.match(frames[0].children[0].textContent,/保留期清理/);
 assert.match(frames[1].children[0].textContent,/尚未上传/);
 assert.equal(frames[2].sourceImage.src,'/page/3');
 await h.work.addSample(0);
 assert.equal(h.nodes['original-stage'].children[0].children[0].className,'document-paper');
});

test('jump aligns page top despite scrollbar width and reserves room after a short last page',async()=>{
 const h=harness({id:26,name:'short.pdf',editable:false,pages:[1,2].map(n=>({page_no:n,status:'done',text:'page '+n}))});
 await h.work.open(26);
 const stage=h.nodes['original-stage'],last=stage.children[1];let top;
 Object.assign(stage,{offsetWidth:500,clientWidth:485,clientHeight:600,scrollTop:0,
  getBoundingClientRect:()=>({top:100,width:500}),scrollTo:value=>{top=value.top;}});
 Object.assign(last,{offsetHeight:300,getBoundingClientRect:()=>({top:900})});
 h.nodes['page-input'].value='2';await h.nodes['page-input'].onkeydown({key:'Enter',preventDefault(){}});
 assert.equal(top,800);
 h.nodes['zoom-reset'].onclick();assert.equal(stage.style.paddingBottom,'300px');
});
test('result cards expose copy and hide block editing on read-only material',async()=>{
 for(const editable of [true,false]){
  const h=harness({id:19,name:'result.png',editable,pages:[{page_no:1,status:'done',text:'标题\n\n正文。'}]});
  await h.work.open(19);
  const cards=h.nodes['parsed-text'].children;
  assert.equal(cards.length,2);
  assert.equal(cards[0].tabIndex,undefined);
  assert.equal(cards[0].onclick,undefined);
  assert.ok(!cards[0].className.includes('source-locatable'));
  const actions=cards[0].children[0].children[1].children;
  assert.equal(actions[0].textContent,'复制');
  assert.equal(actions.length,editable?2:1);
  if(editable)assert.equal(actions[1].textContent,'编辑');
 }
});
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

test('列表勾选合并导出：示例和未完成的不可选，Shift 连选，清空后收起',async()=>{
 const items=[1,2,3,4].map(id=>({id,name:id+'.png',page_count:1,recognition:id===3?'running':'done'})),asked=[];
 const h=harness(null,{listDocuments:async()=>({items,total:4}),checkMerge:async ids=>{asked.push(Array.from(ids));return {merge:{documents:[]}};},
  getMergedWorkbook:async()=>'blob',registerMergedExport:async ids=>asked.push(Array.from(ids))});
 await h.work.addSample(0);const rows=h.nodes['document-list'].children,box=i=>rows[i].children[2];
 assert.equal(box(0),undefined);assert.equal(box(3).disabled,true);
 const tick=(i,shiftKey)=>{box(i).checked=true;box(i).onclick({shiftKey});};
 tick(1,false);assert.equal(h.nodes['merge-bar'].hidden,false);assert.equal(h.nodes['merge-export'].disabled,true);
 tick(4,true);assert.equal(h.nodes['merge-count'].textContent,'已选 3 份');assert.equal(box(2).checked,true);assert.equal(box(3).checked,false);
 h.nodes['merge-clear'].onclick();assert.equal(h.nodes['merge-bar'].hidden,true);assert.equal(box(1).checked,false);
 tick(4,false);tick(1,false);await h.nodes['merge-export'].onclick();
 assert.deepEqual(asked,[[4,1],[4,1]]);assert.equal(h.nodes['merge-bar'].hidden,true);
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
test('只读材料保留原文查看和导出，隐藏所有修改入口',async()=>{const h=harness({id:1,name:'他人材料.png',category:'图片',version:1,editable:false,review_status:'pending',pages:[{page_no:1,status:'done',text:'内容',model_text:'内容',version:1,image_purged:true}]});await h.work.open(1);for(const id of ['edit-toggle','reset-text','recognize','retry','confirm-review'])assert.equal(h.nodes[id].hidden,true,id);assert.match(h.nodes['text-origin'].textContent,/只读/);assert.match(h.nodes['original-stage'].children[0].children[0].textContent,/原件已按保留期清理/);});

async function settled(check) {
 for(let i=0;i<100;i++) { if(check()) return; await new Promise(r=>setTimeout(r,5)); }
 assert.fail('split queue did not settle');
}
function splitDoc() {
 return {id:18,name:'long.png',editable:true,category:'图片',version:1,pages:[
  {id:181,page_no:1,status:'truncated',finish_reason:'length_repetition',version:1,image_url:'/api/pages/181/image'},
  {id:182,page_no:2,status:'truncated',finish_reason:'near_limit',version:1,image_url:'/api/pages/182/image'}]};
}
test('自动分段逐页排队，length（此处用 length_repetition）三段、near_limit 两段，本会话重开不重复',async()=>{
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

test('未出结果时显示识别中插画，轮询更新文字不重建，出结果后消失',async()=>{
 const doc={id:31,name:'wait.pdf',editable:true,pages:[{page_no:1,status:'queued',text:'',model_text:'',version:1}]};
 const timers=[];
 const h=harness(doc,{getDocument:async()=>({document:JSON.parse(JSON.stringify(doc))})},{setInterval:f=>timers.push(f)});
 await h.work.open(31);
 const box=h.nodes['parsed-text'],view=box.children[0];
 assert.equal(box.children.length,1);
 assert.equal(view.attributes['data-testid'],'pending-illustration');
 assert.equal(view.dataset.animated,'true');
 const [svg,label]=view.children;
 assert.equal(svg.tagName,'svg');assert.equal(svg.attributes['aria-hidden'],'true');
 assert.equal(label.attributes.role,'status');assert.equal(label.attributes['aria-live'],'polite');
 assert.equal(label.textContent,'排队中…');
 doc.pages[0].status='recognizing';await timers[0]();
 assert.equal(box.children[0],view,'轮询不重建插画');
 assert.equal(label.textContent,'识别中…');
 doc.pages[0]={...doc.pages[0],status:'done',text:'结果正文',model_text:'结果正文',version:2};await timers[0]();
 assert.ok(box.children.every(n=>n.attributes['data-testid']!=='pending-illustration'));
 assert.match(box.children[0].className,/result-block/);
});

test('异常页无文本时显示静态灰色插画和原提示',async()=>{
 const doc={id:32,name:'bad.pdf',editable:true,pages:[{page_no:1,status:'failed',text:'',model_text:'',version:1}]};
 const h=harness(doc);await h.work.open(32);
 const view=h.nodes['parsed-text'].children[0];
 assert.equal(view.dataset.animated,'false');assert.match(view.className,/is-static/);
 assert.equal(view.children[1].attributes.role,undefined);
 assert.match(view.children[1].textContent,/暂无识别结果/);
});

test('已进入描述页面时轮询保留草稿与焦点，作答后刷新材料并显示来源',async()=>{
 const doc={id:41,name:'cls-ask.png',category:'智能识别',editable:true,
  classification:{status:'awaiting',round:1,question:'请确认类别',candidates:[{category:'开户',p:.62,reason:'标题'}]},
  pages:[{id:4,page_no:1,status:'waiting',text:'',version:1}]};
 const timers=[],submitted=[];
 const h=harness(doc,{getDocument:async()=>({document:JSON.parse(JSON.stringify(doc))}),
  request:async(route,options)=>{
   submitted.push([route,JSON.stringify(options.body)]);
   doc.category='开户';
   doc.classification={status:'routed',source:'model',candidates:[{category:'开户',p:.95}]};
  }},{setInterval:f=>timers.push(f)});
 await h.work.open(41);
 const card=h.nodes['classification-card'];
 const byId=id=>card.children[2].children.find(node=>node.attributes['data-testid']===id);
 await byId('classify-describe').onclick();
 const input=byId('classify-description');
 input.value='这是开户材料';
 input.oninput();
 await timers[0]();
 assert.equal(byId('classify-description'),input,'轮询保留输入节点');
 await byId('classify-resubmit').onclick();
 assert.deepEqual(submitted,[['/documents/41/classification','{"description":"这是开户材料"}']]);
 assert.equal(card.hidden,true);
 assert.equal(h.nodes['category-badge'].textContent,'开户 · 智能 95%');
});

test('PDF 上传中断的材料不显示「正在重新判断」，改为提示重新上传或删除',async()=>{
 const doc={id:52,name:'lost.pdf',category:'智能识别',editable:true,split_status:'uploading',page_count:0,
  classification:{status:'classifying',round:1,candidates:[]},pages:[]};
 const h=harness(doc);await h.work.open(52);
 const card=h.nodes['classification-card'];
 assert.equal(card.hidden,false);
 assert.match(card.children[0].children[0].textContent,/PDF 还没有上传完成/);
 assert.doesNotMatch(JSON.stringify(card.children.map(n=>n.textContent)),/正在重新判断/);
 const byId=id=>card.children[2].children.find(node=>node.attributes['data-testid']===id);
 assert.equal(byId('upload-again').textContent,'重新选择 PDF 上传');
 byId('upload-delete').onclick();
 assert.equal(h.nodes['delete-dialog'].open,true);
 assert.match(h.nodes['delete-message'].textContent,/lost\.pdf/);
 // 本次会话里正在上传时不显示提示；上传失败时提供「重传」。
 h.work.uploadProgress(doc,{done:0,total:1,failed:0,percent:10});
 assert.equal(card.hidden,true);
 h.work.uploadProgress(doc,{done:0,total:1,failed:1,percent:10});
 assert.equal(card.hidden,false);
 assert.equal(byId('upload-again').textContent,'重传');
});

test('重新识别弹窗：本页或整份，可改用版面分析，只在设定变化时发送 layout',async()=>{const bodies=[];const doc={id:5,name:'表.pdf',category:'通用文档',version:1,editable:true,review_status:'pending',layout_mode:false,pages:[{page_no:1,status:'done',text:'甲',model_text:'甲',version:1},{page_no:2,status:'done',text:'乙',model_text:'乙',version:1}]};const h=harness(doc,{request:async(route,options)=>{assert.equal(route,'/documents/5/recognize');bodies.push(options.body);return {document:Object.assign({},doc,{layout_mode:!!options.body.layout})};}},{workOptions:{settings:()=>({capabilities:{layout:true}})}});await h.work.open(5);await h.nodes['recognize'].onclick();assert.equal(h.nodes['recognize-dialog'].open,true);assert.equal(h.nodes['recognize-layout-row'].hidden,false);assert.match(h.nodes['recognize-page-label'].textContent,/第 1 页/);h.nodes['recognize-scope-all'].checked=false;h.nodes['recognize-layout'].checked=true;await h.nodes['apply-recognize'].onclick();assert.equal(h.nodes['recognize-dialog'].open,false);await h.nodes['recognize'].onclick();h.nodes['recognize-scope-all'].checked=true;h.nodes['recognize-layout'].checked=false;await h.nodes['apply-recognize'].onclick();assert.equal(JSON.stringify(bodies),JSON.stringify([{scope:'page',layout:true,page_no:1},{scope:'all',layout:false}]));});
test('未配置版面分析服务时重新识别弹窗不显示版面分析选项',async()=>{const doc={id:6,name:'图.png',category:'图片',version:1,editable:true,review_status:'pending',pages:[{page_no:1,status:'done',text:'甲',model_text:'甲',version:1}]};const h=harness(doc);await h.work.open(6);await h.nodes['recognize'].onclick();assert.equal(h.nodes['recognize-layout-row'].hidden,true);});
test('点类别标签可改类别，默认随后按新类别重新识别整份；不勾选只改类别',async()=>{const calls=[];const doc={id:7,name:'流水.pdf',category:'通用文档',version:3,editable:true,review_status:'pending',classification:{status:'routed',source:'model',candidates:[{category:'通用文档',p:0.9}]},pages:[{page_no:1,status:'done',text:'甲',model_text:'甲',version:1}]};
 const h=harness(doc,{updateDocument:async(id,data)=>{calls.push(['update',id,JSON.stringify(data)]);return {document:Object.assign({},doc,{category:data.category,version:4,classification:{status:'routed',source:'user'}})};},request:async(route,options)=>{calls.push(['recognize',route,JSON.stringify(options.body)]);return {document:doc};}},{workOptions:{categories:()=>[{name:'通用文档'},{name:'银行流水'}]}});
 await h.work.open(7);assert.match(h.nodes['category-badge'].className,/is-editable/);assert.equal(h.nodes['category-edit-hint'].hidden,false);
 await h.nodes['category-badge'].onclick();assert.equal(h.nodes['category-dialog'].open,true);assert.deepEqual(h.nodes['category-select'].children.map(o=>o.textContent),['通用文档','银行流水']);assert.equal(h.nodes['category-recognize'].checked,true);
 h.nodes['category-select'].value='银行流水';await h.nodes['apply-category'].onclick();
 assert.deepEqual(calls,[['update',7,'{"version":3,"category":"银行流水"}'],['recognize','/documents/7/recognize','{"scope":"all"}']]);
 calls.length=0;await h.nodes['category-badge'].onclick();h.nodes['category-select'].value='通用文档';h.nodes['category-recognize'].checked=false;await h.nodes['apply-category'].onclick();assert.equal(calls.length,1);assert.equal(calls[0][0],'update');});
test('待确认类别和只读材料的类别标签不可点击修改',async()=>{for(const extra of [{classification:{status:'awaiting'}},{editable:false}]){const doc=Object.assign({id:8,name:'甲.png',category:'未分类',version:1,editable:true,review_status:'pending',pages:[{page_no:1,status:'done',text:'甲',model_text:'甲',version:1}]},extra);const h=harness(doc);await h.work.open(8);assert.doesNotMatch(h.nodes['category-badge'].className,/is-editable/);assert.equal(h.nodes['category-edit-hint'].hidden,true);await h.nodes['category-badge'].onclick();assert.notEqual((h.nodes['category-dialog']||{}).open,true);}});
test('重复循环页（repetition）不自动分段重识别',async()=>{const doc=splitDoc();doc.pages.forEach(p=>{p.finish_reason='repetition';});const requests=[];const storage=new Map();
 const api={request:async(route)=>{requests.push(route);return {settings:{limits:{}}};}};
 const h=harness(doc,api,{sessionStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},OCRMedia:{split:async()=>['image','image']}});
 await h.work.open(18);await new Promise(r=>setTimeout(r,30));assert.equal(requests.filter(r=>r.includes('/split')).length,0);});
