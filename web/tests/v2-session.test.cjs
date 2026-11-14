'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const Workbench=require('../workbench.js'),Sync=require('../sync.js');
function deferred(){let resolve;const promise=new Promise(done=>{resolve=done;});return {promise,resolve};}
function detail(id,name){return {id,batch_id:id,name:name||'虚构材料',category:'未分类',page_count:1,version:1,recognition:'done',review_status:'pending',editable:true,fields:[],checklist:[],pages:[{id:id*10,page_no:1,status:'done',version:1,text:'虚构测试文本',model_text:'虚构测试文本',image_url:null,image_purged:true}]};}
function batch(document){return {ok:true,batch:{id:document.batch_id,status:'open'},documents:[document]};}
function harness(api){let documents=[];const changes=[];const controller=Workbench.createController({docs:()=>documents,setDocs:value=>{documents=value;},message(){},changed:()=>changes.push(documents.map(document=>document.id))},{api,sync:Sync});return {controller,changes,docs:()=>documents,clear:()=>{documents=[];}};}
test('stop 后到达的旧作业响应不查询或回填原账号材料',async()=>{
  const pending=deferred(),old=detail(1,'原账号材料');let detailCalls=0;
  const h=harness({currentBatch:()=>pending.promise,getDocument:async()=>{detailCalls++;return {ok:true,document:old};}});
  const loading=h.controller.load();h.controller.stop();h.clear();pending.resolve(batch(old));
  try{await loading;assert.deepEqual(h.docs(),[],'停止后旧响应不得重建材料列表');assert.equal(detailCalls,0,'停止后不得继续发出旧材料详情请求');assert.deepEqual(h.changes,[],'停止后不得触发旧界面刷新');}
  finally{h.controller.stop();}
});
test('reset 后到达的旧详情响应不回填原账号材料',async()=>{
  const pending=deferred(),entered=deferred(),old=detail(1,'原账号材料');
  const h=harness({currentBatch:async()=>batch(old),getDocument:()=>{entered.resolve();return pending.promise;}});
  const loading=h.controller.load();await entered.promise;h.controller.reset();h.clear();pending.resolve({ok:true,document:old});
  try{await loading;assert.deepEqual(h.docs(),[],'重置后旧材料详情不得写回');assert.deepEqual(h.changes,[]);}
  finally{h.controller.stop();}
});
test('reset 后 resume 可独立加载新账号，旧请求稍后完成也不能覆盖新作业',async()=>{
  const pending=deferred(),entered=deferred(),old=detail(1,'原账号材料'),next=detail(2,'新账号材料');let batchCalls=0;
  const h=harness({currentBatch:async()=>batch(++batchCalls===1?old:next),getDocument:async id=>{if(id===old.id){entered.resolve();return pending.promise;}return {ok:true,document:next};}});
  const oldLoad=h.controller.load();await entered.promise;h.controller.reset();h.clear();h.controller.resume();
  try{
    await h.controller.load();assert.deepEqual(h.docs().map(document=>document.id),[next.id],'旧请求未结束也必须能加载新账号');assert.equal(h.controller.batch().id,next.batch_id);
    pending.resolve({ok:true,document:old});await oldLoad;
    assert.deepEqual(h.docs().map(document=>document.id),[next.id],'旧账号响应不得追加到新作业');assert.equal(h.controller.batch().id,next.batch_id,'旧请求不能覆盖新账号作业标识');
  }finally{pending.resolve({ok:true,document:old});await oldLoad;h.controller.stop();}
});
