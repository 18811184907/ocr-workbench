'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const W=require('../workbench.js');
const {controllerHarness}=require('./v2-harness.cjs');

test('原件清理后不继续显示旧缓存图片，错误变异可检出',()=>{
 const remote={id:1,pages:[{id:11,page_no:1,status:'done',text:'文本保留',image_purged:true,image_url:null}]},local={id:1,pages:[{id:11,page_no:1,blob:'旧图片',url:'blob:stale'}]};
 function check(api){const d=api.normalize(remote,local);assert.equal(d.pages[0].blob,null);assert.equal(d.pages[0].url,'');assert.equal(d.pages[0].text,'文本保留');}
 check(W);
 const fs=require('node:fs'),vm=require('node:vm'),context={module:{exports:{}}};
 const source=fs.readFileSync(require.resolve('../workbench.js'),'utf8').replace('blob:p.image_purged?null:old&&old.blob||null', 'blob:old&&old.blob||null');
 vm.runInNewContext(source,context);assert.throws(()=>check(context.module.exports),assert.AssertionError);
});
test('页序保存提交完整 id 排列和最新版本，原文恢复后刷新仍保留模型文本',async t=>{
 const h=controllerHarness();t.after(()=>h.stop());await h.import('合并材料',2);await h.complete();await h.controller.load();
 const d=h.doc(),ids=d.pages.map(p=>p.id);h.server.api.reorderPages=async(id,data)=>{assert.equal(id,d.id);assert.equal(data.version,h.server.documents[0].version);assert.deepEqual(data.page_ids,ids.slice().reverse());const remote=h.server.documents[0];remote.pages.reverse().forEach((p,i)=>p.page_no=i+1);remote.version++;remote.review_status='pending';return {ok:true,document:remote};};
 await h.controller.reorder(d,ids.slice().reverse());assert.deepEqual(d.pages.map(p=>p.id),ids.slice().reverse());
 h.server.documents[0].pages[0].model_text='模型原文';h.server.documents[0].pages[0].text='人工修改';await h.controller.load();assert.equal(d.pages[0].original,'模型原文');
 h.server.api.restorePage=async(id,n)=>{const remote=h.server.documents[0];remote.pages[n-1].text=remote.pages[n-1].model_text;remote.version++;return {ok:true};};
 await h.controller.restore(d,d.pages[0]);assert.equal(d.pages[0].text,'模型原文');
 d.editable=false;let calls=0;h.server.api.reorderPages=async()=>calls++;await h.controller.reorder(d,ids);assert.equal(calls,0);
});
test('页序归并按页 id 保留原件与旋转，模型原文覆盖旧缓存',()=>{
 const local={id:1,pages:[{id:11,page_no:1,rotation:90,blob:'first',original:'旧原文'},{id:12,page_no:2,rotation:180,blob:'second'}]};
 const remote={id:1,pages:[{id:12,page_no:1,status:'done',text:'修改',model_text:'第二页原文'},{id:11,page_no:2,status:'done',text:'第一',model_text:'第一原文'}]};
 const d=W.normalize(remote,local);assert.equal(d.pages[0].blob,'second');assert.equal(d.pages[0].rotation,180);assert.equal(d.pages[0].original,'第二页原文');assert.equal(d.pages[1].original,'第一原文');
});
test('服务器状态归并、清理原件和脏文本保护',()=>{
 const remote={id:1,name:'测试',version:3,editable:true,review_status:'pending',export_count:2,pages:[{id:8,page_no:1,status:'done',text:'服务器',version:4,image_url:null,image_purged:true,model_text_changed:true}]};
 const d=W.normalize(remote);assert.equal(d.pages[0].status,'完成');assert.equal(d.reviewed,false);assert.equal(d.exported,true);assert.equal(d.pages[0].original,null);assert.equal(d.pages[0].image_purged,true);
 const local=W.normalize({...remote,pages:[{...remote.pages[0],text:'本地',version:2}]});
 const merged=W.normalize(remote,local,key=>key==='p:1:1');assert.equal(merged.pages[0].text,'本地');assert.equal(merged.pages[0].version,2);assert.equal(merged.version,3);
});
test('上传并发二、暂停只停止派发、失败可重试',async()=>{
 let live=0,peak=0;const sent=[],pending=[];
 const q=W.createUploadQueue({upload:job=>{sent.push(job);live++;peak=Math.max(peak,live);return new Promise((resolve,reject)=>pending.push({resolve:()=>{live--;resolve();},reject}));}});
 q.add([1,2,3,4]);assert.equal(sent.length,2);q.pause(true);pending.splice(0).forEach(p=>p.resolve());await new Promise(setImmediate);assert.equal(sent.length,2);q.pause(false);assert.equal(sent.length,4);pending.splice(0).forEach(p=>p.resolve());await q.idle();assert.equal(peak,2);
 const errors=[];let fails=true;const retry=W.createUploadQueue({upload:async()=>{if(fails)throw new Error('断网');},onError:(e,job)=>errors.push(job)});retry.add([5]);await retry.idle();assert.deepEqual(errors,[5]);fails=false;retry.add(errors);await retry.idle();assert.equal(retry.size(),0);
});
