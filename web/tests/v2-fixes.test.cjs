'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const W=require('../workbench.js'),S=require('../sync.js'),C=require('../core.js'),Api=require('../api.js'),Admin=require('../admin.js');
const {controllerHarness}=require('./v2-harness.cjs');
test('dirty material retains edits but always takes latest material version',()=>{
 const d=W.normalize({id:1,version:9,name:'remote',pages:[]},{name:'local',version:2,fields:[1]},()=>true);
 assert.equal(d.version,9);assert.equal(d.name,'local');assert.deepEqual(d.fields,[1]);
});
test('material conflict replays editable properties once, repeated conflict remains visible',async t=>{
 const h=controllerHarness();t.after(()=>h.stop());await h.import('fictional',1);await h.complete();await h.controller.load();
 const d=h.doc(),calls=[];h.server.api.updateDocument=async(id,p)=>{calls.push(p);if(calls.length===1)throw Object.assign(new Error('conflict'),{status:409,document:{version:99}});return {ok:true};};
 d.category='合同';h.controller.scheduleDoc(d);await h.controller.flush();assert.equal(calls.length,2);assert.equal(calls[1].version,99);assert.equal(calls[1].category,'合同');assert.equal('pages' in calls[1],false);
 h.server.api.updateDocument=async()=>{throw Object.assign(new Error('conflict'),{status:409,document:{version:100}});};h.controller.scheduleDoc(d);await assert.rejects(h.controller.flush(),/conflict/);
});
test('waiting without browser image stops polling and explains reimport',()=>{
 const d=W.normalize({id:1,recognition:'running',pages:[{id:11,page_no:1,status:'waiting'}]});
 assert.match(d.pages[0].error,/上传未完成.*重新导入.*取消/);assert.equal(S.hasRunning([d]),false);
 assert.equal(S.hasRunning([{recognition:'running',pages:[{status:'queued'}]}]),true);
});
test('warning review derives eligibility from server text after refresh',()=>{
 for(const status of ['空结果','可能截断']){assert.equal(C.canConfirm({pages:[{status,text:'人工补全'}]}).ok,true);assert.equal(C.canConfirm({supplemented:true,pages:[{status,text:'  '}]}).ok,false);}
 for(const status of ['失败','已取消','待识别','排队中','识别中'])assert.equal(C.canConfirm({pages:[{status,text:'有字'}]}).ok,false);
});
test('successful uploads release page blobs',async t=>{const h=controllerHarness();t.after(()=>h.stop());await h.import('fictional',1);await h.complete();assert.equal(h.doc().pages[0].blob,null);assert.match(h.doc().pages[0].url,/\/api\/pages\//);});
test('new errors have fixed Chinese hints',()=>{for(const [code,message] of Object.entries({QUOTA_EXCEEDED:'本次作业材料或页数已达上限，请先结束作业',DISK_FULL:'服务器存储空间不足，请联系管理员',TOO_MANY_ATTEMPTS:'尝试过于频繁，请稍后再试'}))assert.equal(Api.apiError(400,{error:{code}}).message,message);}); // plain-writing:quote 用户指定的错误提示原文
test('audit summaries and model error use readable local strings',()=>{
 assert.equal(Admin.formatDetail('text_edit',{before_chars:10,after_chars:12,added_lines:2,removed_lines:1}),'字符 10→12，增 2 行、删 1 行');
 assert.equal(Admin.formatDetail('export',{format:'txt',masked:true}),'格式 TXT，已脱敏');
 assert.equal(Admin.formatDetail('login_failed',{}),'密码错误');assert.equal(Admin.formatDetail('image_purge',{pages:3}),'清理原件 3 页');
 assert.match(Admin.formatDetail('fields_update',{changes:[{label:'付款账号',old:'6222…',new:'6228…'}]}),/付款账号：6222…→6228…/);
 assert.ok(!Admin.formatDetail('future',{nested:{a:1}}).includes('{'));assert.match(Admin.formatModelError({code:'DISK_FULL',time:'2026-11-14T00:00:00Z'}),/存储空间不足/); // plain-writing:quote 校验用户指定的错误提示
});
test('cancel clears failed jobs, marks upload totals settled and retry restores waiting blobs',async t=>{
 const h=controllerHarness();t.after(()=>h.stop());h.server.setFailure('upload');await h.import('fictional',1);await h.complete();
 h.server.api.cancelDocument=async()=>{h.server.documents[0].pages[0].status='cancelled';return {ok:true};};
 await h.controller.cancel(h.doc());assert.equal(h.doc().uploadTotal,h.doc().uploaded);
 h.server.api.retryPage=async()=>{const p=h.server.documents[0].pages[0];p.status='waiting';return {ok:true,page:{...p}};};
 h.server.setFailure(null);await h.controller.retry(h.doc(),[0]);assert.equal(h.server.uploads().length,2);await h.complete();assert.equal(h.doc().pages[0].blob,null);
 await h.controller.cancel(h.doc());await h.controller.retry(h.doc(),[0]);assert.ok(h.messages.includes('需重新导入'));assert.equal(h.server.uploads().length,2);
});
test('upload 409 is cancellation without failure or failure notification',async t=>{
 const h=controllerHarness();t.after(()=>h.stop());h.server.api.uploadPage=async()=>{throw Object.assign(new Error('cancelled'),{status:409});};
 await h.import('fictional',1);await h.controller.uploads.idle();assert.equal(h.doc().pages[0].status,'已取消');assert.equal(h.doc().pages[0].uploadError,'');assert.deepEqual(h.messages,[]);
});
test('completed template without saved fields is recovered once on initial load',async t=>{
 const {fakeServer}=require('./v2-harness.cjs'),remote=fakeServer();await remote.api.createDocument({name:'fictional',category:'合同',page_count:1});remote.documents[0].pages[0].status='done';let docs=[],count=0,controller;
 controller=W.createController({docs:()=>docs,setDocs:d=>docs=d,message(){},hasTemplate:d=>d.category==='合同',recognized(d){count++;d.fields=[{key:'name',value:'虚构'}];controller.scheduleDoc(d);}},{api:remote.api,sync:S});t.after(()=>{controller.stop();controller.saves.dispose();});
 await controller.load();await controller.flush();assert.equal(count,1);assert.equal(remote.documents[0].fields[0].value,'虚构');await controller.load();assert.equal(count,1);
});
test('keepalive emits current pending text and material data immediately with CSRF',async t=>{
 const h=controllerHarness();t.after(()=>h.stop());await h.import('fictional',1);await h.complete();await h.controller.load();const calls=[];
 h.server.api.request=Api.create({fetch:async(url,init)=>{calls.push([url,init]);return {ok:true,status:200,json:async()=>({ok:true})};}}).request;
 const d=h.doc();d.pages[0].text='最后编辑';d.category='合同';h.controller.scheduleText(d,d.pages[0]);h.controller.scheduleDoc(d);h.controller.flushOnLeave();
 assert.equal(calls.length,2);for(const [,init] of calls){assert.equal(init.keepalive,true);assert.equal(init.headers['X-OCR-Request'],'1');}
 assert.ok(calls.some(([,init])=>JSON.parse(init.body).text==='最后编辑'));
});
test('polling failures deduplicate, back off to 30 seconds, recover and reset',async()=>{
 const tasks=new Map(),delays=[],messages=[];let next=0,fail=true;
 const poll=S.createPoller({load:async()=>{if(fail)throw Object.assign(new Error('offline'),{code:'NETWORK'});return [{recognition:'running'}];},setTimeout(fn,delay){delays.push(delay);tasks.set(++next,fn);return next;},clearTimeout:id=>tasks.delete(id),onError:()=>messages.push('error'),onRecovered:()=>messages.push('recovered')});
 async function tick(){const [id,fn]=tasks.entries().next().value;tasks.delete(id);await fn();}
 poll.update([{recognition:'running'}]);for(let i=0;i<6;i++)await tick();assert.deepEqual(delays,[1500,3000,6000,12000,24000,30000,30000]);assert.deepEqual(messages,['error']);fail=false;await tick();assert.equal(delays.at(-1),1500);assert.deepEqual(messages,['error','recovered']);poll.stop();
});
test('CSV contains the same Chinese detail and raw JSON at the end, handles commas and quotes',()=>{
 const csv=Admin.formatAuditCSV('action,username,detail_json\r\nexport,"虚构,账号","{""format"":""txt"",""masked"":false}"\r\n');
 assert.match(csv,/中文说明","原始 JSON/);assert.match(csv,/格式 TXT，未脱敏/);assert.match(csv,/虚构,账号/);assert.match(csv,/""format""/);
 assert.match(Admin.formatAuditCSV('action,detail_json\nlogin_failed,{}'),/密码错误/);
});
test('message list deduplicates and retains at most five; hidden and pagehide save immediately',async t=>{
 const {appHarness,tick}=require('./v2-harness.cjs');let ui;const h=appHarness(A=>{ui=A;return {render(){},log(){},recognized(){},commitFields(){}};});t.after(()=>h.stop());await tick();
 ui.message('重复');ui.message('重复');assert.equal(h.$('messages').children.length,1);for(let i=0;i<7;i++)ui.message('消息'+i);assert.equal(h.$('messages').children.length,5);assert.equal(h.$('messages').children[0].textContent,'消息6');
 let saves=0;h.controller().flushOnLeave=()=>saves++;h.windowListeners.pagehide();assert.equal(saves,1);h.document.visibilityState='visible';h.listeners.visibilitychange();assert.equal(saves,1);h.document.visibilityState='hidden';h.listeners.visibilitychange();assert.equal(saves,2);
});
test('PDF renders one page only after the previous upload consumer finishes and frees canvases',async()=>{
 const fs=require('node:fs'),vm=require('node:vm'),events=[],canvases=[];let release,finished=false;
 const pdf={numPages:3,async getPage(n){events.push('render'+n);return {getViewport:()=>({width:100,height:100}),render:()=>({promise:Promise.resolve()}),cleanup(){events.push('clean'+n);}};}};
 const ctx={window:{},OCRCore:C,Uint8Array,createImageBitmap:async()=>{},pdfjsLib:{GlobalWorkerOptions:{},getDocument:()=>({promise:Promise.resolve(pdf),destroy:async()=>events.push('destroy')})},document:{createElement(){const c={width:0,height:0,getContext:()=>({}),toBlob(fn){fn(new Blob(['page'],{type:'image/jpeg'}));}};canvases.push(c);return c;}}};
 vm.runInNewContext(fs.readFileSync(require.resolve('../media.js'),'utf8'),ctx);
 const file=new Blob(['%PDF-1.7 fictional']);file.name='fictional.pdf';
 const work=ctx.window.OCRMedia.stream(file,{max_file_bytes:100,max_pages:3,max_image_bytes:100},async(count,produce)=>{assert.equal(count,3);await produce(async(blob,i)=>{events.push('upload'+(i+1));if(i===0)await new Promise(r=>release=r);});finished=true;});
 for(let i=0;i<12;i++)await new Promise(setImmediate);assert.deepEqual(events,['render1','upload1']);assert.equal(finished,false);release();await work;
 assert.deepEqual(events,['render1','upload1','clean1','render2','upload2','clean2','render3','upload3','clean3','destroy']);assert.ok(canvases.every(c=>c.width===0&&c.height===0));
});
test('stream controller keeps one local page blob as server state refreshes',async t=>{
 const h=controllerHarness();t.after(()=>h.stop());let peak=0;
 await h.controller.addStream('fictional.pdf',3,async emit=>{for(let i=0;i<3;i++){setImmediate(()=>h.server.complete());const upload=emit(new Blob(['page']),i);peak=Math.max(peak,h.doc().pages.filter(p=>p.blob).length);await upload;}},{mode:'mock'});
 assert.equal(peak,1);assert.equal(h.server.uploads().length,3);assert.equal(h.doc().uploaded,3);assert.ok(h.doc().pages.every(p=>p.blob===null));
});
test('controlled regressions are detected for cancellation, blob cleanup and material replay',async()=>{
 const fs=require('node:fs'),vm=require('node:vm');const source=fs.readFileSync(require.resolve('../workbench.js'),'utf8');
 function moduleFrom(text){const ctx={module:{exports:{}},URL,setTimeout,clearTimeout};vm.runInNewContext(text,ctx);return ctx.module.exports;}
 async function check(api,kind){let docs=[],calls=0;const remote={id:1,version:1,name:'fictional',editable:true,pages:[{id:11,page_no:1,status:'waiting',version:1}]};const controller=api.createController({docs:()=>docs,setDocs:d=>docs=d,message(){}},{sync:S,api:{createDocument:async()=>({document:remote}),uploadPage:async()=>({page:{image_url:'/api/pages/11/image'}}),currentBatch:async()=>({batch:{id:1},documents:[]}),updateDocument:async()=>{calls++;if(calls===1)throw Object.assign(new Error('conflict'),{status:409,document:{version:2}});},getDocument:async()=>({document:remote}),cancelDocument:async()=>{}}});
  try{controller.pause(true);const d=await controller.add('fictional',[new Blob(['page'])],{});if(kind==='cancel'){await controller.cancel(d);assert.equal(d.uploadTotal,0);}else if(kind==='replay'){controller.scheduleDoc(d);await controller.flush();assert.equal(calls,2);}else{controller.pause(false);await controller.uploads.idle();assert.equal(d.pages[0].blob,null);}}finally{controller.stop();controller.saves.dispose();}
 }
 for(const [before,after,kind] of [["d.uploadTotal=d.uploaded||0;","d.uploadTotal=99;",'cancel'],['p.blob=null;release(p.url);','p.blob=job.blob;release(p.url);','blob'],['await api.updateDocument(d.id,{version:d.version,...fields});}}','throw error;}}','replay']]){const changed=source.replace(before,after);assert.notEqual(changed,source);await assert.rejects(check(moduleFrom(changed),kind));await check(W,kind);}
});
