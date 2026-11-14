'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const Api=require('../api.js'),Sync=require('../sync.js');
function response(status,data){return {ok:status>=200&&status<300,status,json:async()=>data,blob:async()=>new Blob(['csv'])};}
function clock(){let now=0,id=0;const tasks=new Map();return {setTimeout(fn,delay){tasks.set(++id,{fn,time:now+delay});return id;},clearTimeout(i){tasks.delete(i);},async advance(ms){now+=ms;for(const [i,t] of Array.from(tasks))if(t.time<=now){tasks.delete(i);await t.fn();}await Promise.resolve();},size(){return tasks.size;}};}
test('v2 API attaches CSRF and serializes JSON without changing submitted text',async()=>{
 const calls=[];const api=Api.create({fetch:async(url,options)=>{calls.push({url,options});return response(200,{ok:true,document:{id:4}});}});
 assert.deepEqual(await api.createDocument({name:'虚构材料',page_count:1}),{ok:true,document:{id:4}});
 assert.equal(calls[0].url,'/api/documents');assert.equal(calls[0].options.headers['X-OCR-Request'],'1');
 assert.equal(calls[0].options.headers['Content-Type'],'application/json');assert.equal(JSON.parse(calls[0].options.body).name,'虚构材料');
 assert.equal(calls[0].options.credentials,'same-origin');
});
test('concurrent expired requests share one login and replay original bodies once',async()=>{
 let signed=false,logins=0;const calls=[];let release;const gate=new Promise(r=>release=r);
 const api=Api.create({fetch:async(url,o)=>{calls.push([url,o.body]);return signed?response(200,{ok:true}):response(401,{ok:false,error:{code:'UNAUTHORIZED'}});},reauthenticate:async()=>{logins++;await gate;signed=true;}});
 const a=api.saveText(2,1,{version:3,text:'未保存编辑'}),b=api.updateDocument(2,{version:1,category:'合同'});
 await new Promise(r=>setImmediate(r));assert.equal(logins,1);release();await Promise.all([a,b]);
 assert.equal(calls.length,4);assert.equal(calls[0][1],calls[2][1]);assert.equal(calls[1][1],calls[3][1]);
});
test('bad credentials never recurse; repeated unauthorized replay terminates',async()=>{
 let login=0;const api=Api.create({fetch:async()=>response(401,{ok:false,error:{code:'BAD_CREDENTIALS'}}),reauthenticate:async()=>login++});
 await assert.rejects(api.login({username:'fictional',password:'fake'}),e=>e.code==='BAD_CREDENTIALS'&&/用户名/.test(e.message));assert.equal(login,0);
 const expired=Api.create({fetch:async()=>response(401,{ok:false,error:{code:'UNAUTHORIZED'}}),reauthenticate:async()=>login++});
 await assert.rejects(expired.me(),e=>e.code==='UNAUTHORIZED');assert.equal(login,1);
});
test('API preserves conflict detail, lock minutes, Chinese messages and CSV binary',async()=>{
 let result=response(409,{ok:false,error:{code:'CONFLICT'},document:{version:8}});const api=Api.create({fetch:async()=>result});
 await assert.rejects(api.saveText(1,1,{version:1,text:'x'}),e=>e.status===409&&e.code==='CONFLICT'&&/冲突/.test(e.message)&&e.document.version===8);
 result=response(423,{ok:false,error:{code:'LOCKED',message:'账号已锁定，请在 12 分钟后重试'}});
 await assert.rejects(api.login({}),/12 分钟/);
 result=response(200,{ok:true});assert.ok(await api.exportAudit({action:'export'}) instanceof Blob);
});
test('network and invalid response failures are actionable; auth inspection may disable replay',async()=>{
 const offline=Api.create({fetch:async()=>{throw new TypeError('Failed to fetch');}});await assert.rejects(offline.currentBatch(),e=>e.code==='NETWORK'&&e.retryable&&/网络/.test(e.message));
 const malformed=Api.create({fetch:async()=>response(200,null)});await assert.rejects(malformed.currentBatch(),e=>e.code==='INVALID_RESPONSE');
 let logins=0;const api=Api.create({fetch:async()=>response(401,{ok:false,error:{code:'UNAUTHORIZED'}}),reauthenticate:async()=>logins++});await assert.rejects(api.me({reauth:false}),e=>e.code==='UNAUTHORIZED');assert.equal(logins,0);
});
test('every contract endpoint uses its own method and encoded path',async()=>{
 const calls=[],api=Api.create({fetch:async(url,o)=>{calls.push([url,o.method]);return response(200,{ok:true});}});
 const cases=[
 ['health',[],'GET','/api/health'],['logout',[],'POST','/api/auth/logout'],['me',[],'GET','/api/auth/me'],['changePassword',[{}],'POST','/api/auth/password'],
 ['currentBatch',[],'GET','/api/batches/current'],['closeBatch',[3,{force:true}],'POST','/api/batches/3/close'],['getDocument',[4],'GET','/api/documents/4'],['reorderPages',[4,{version:2,page_ids:[9,8]}],'PUT','/api/documents/4/order'],
 ['getPageImage',[9],'GET','/api/pages/9/image'],['restorePage',[4,2],'POST','/api/documents/4/pages/2/restore'],['retryPage',[4,2],'POST','/api/documents/4/pages/2/retry'],
 ['cancelDocument',[4],'POST','/api/documents/4/cancel'],['recognizeRegion',[4,2,{image:'data:test'}],'POST','/api/documents/4/pages/2/region'],
 ['reviewDocument',[4,{}],'POST','/api/documents/4/review'],['registerExport',[4,{format:'txt',masked:false}],'POST','/api/documents/4/export'],['deleteDocument',[4],'DELETE','/api/documents/4'],
 ['listDocuments',[{q:'虚构 & 条件',page:2}],'GET','/api/documents?q='+encodeURIComponent('虚构 & 条件')+'&page=2'],
 ['listUsers',[],'GET','/api/admin/users'],['createUser',[{}],'POST','/api/admin/users'],['updateUser',[7,{}],'PUT','/api/admin/users/7'],['resetPassword',[7],'POST','/api/admin/users/7/reset-password'],
 ['listAudit',[{action:'login'}],'GET','/api/admin/audit?action=login'],['exportAudit',[{}],'GET','/api/admin/audit/export'],['getSettings',[],'GET','/api/admin/settings'],
 ['updateSettings',[{}],'PUT','/api/admin/settings'],['getStats',[],'GET','/api/admin/stats']
 ];
 for(const [name,args,method,url] of cases){await api[name](...args);assert.deepEqual(calls.at(-1),[url,method]);}
 assert.equal(Api.queryString({q:'',from:null,to:undefined,page:1}),'?page=1');
});
test('raw upload keeps original bytes and image content type',async()=>{
 const calls=[];const api=Api.create({fetch:async(u,o)=>{calls.push([u,o]);return response(200,{ok:true});}});const blob=new Blob(['image'],{type:'image/png'});
 await api.uploadPage(12,2,blob);assert.equal(calls[0][0],'/api/documents/12/pages/2/image');assert.equal(calls[0][1].body,blob);assert.equal(calls[0][1].headers['Content-Type'],'image/png');
});
test('page reorder preserves version and the exact page ID order; guards wrong methods',async()=>{
 async function assertReorder(moduleApi){
  const calls=[],payload={version:7,page_ids:[103,101,102]},api=moduleApi.create({fetch:async(url,options)=>{calls.push({url,options});return response(200,{ok:true,document:{version:8}});}});
  const result=await api.reorderPages(41,payload);
  assert.equal(calls[0].url,'/api/documents/41/order');assert.equal(calls[0].options.method,'PUT');assert.equal(calls[0].options.headers['X-OCR-Request'],'1');
  assert.deepEqual(JSON.parse(calls[0].options.body),payload);assert.equal(result.document.version,8);assert.deepEqual(payload.page_ids,[103,101,102]);
 }
 const fs=require('node:fs'),vm=require('node:vm'),source=fs.readFileSync(require.resolve('../api.js'),'utf8');
 const mutated=source.replace("'/order','PUT',data","'/order','POST',data");assert.notEqual(mutated,source,'controlled mutation must modify the reorder method');
 const context={module:{exports:{}}};vm.runInNewContext(mutated,context);
 await assert.rejects(assertReorder(context.module.exports),assert.AssertionError);
 await assertReorder(Api);
 const conflict=Api.create({fetch:async()=>response(409,{ok:false,error:{code:'CONFLICT'},document:{version:9}})});
 await assert.rejects(conflict.reorderPages(41,{version:7,page_ids:[103,101,102]}),e=>e.status===409&&e.code==='CONFLICT'&&e.document.version===9);
});
test('late expired responses reuse completed login instead of opening another dialog',async()=>{
 let calls=0,logins=0,release;const gate=new Promise(r=>release=r);
 const api=Api.create({fetch:async()=>{calls++;if(calls===1)return response(401,{ok:false,error:{code:'UNAUTHORIZED'}});if(calls===2){await gate;return response(401,{ok:false,error:{code:'UNAUTHORIZED'}});}return response(200,{ok:true});},reauthenticate:async()=>{logins++;}});
 const a=api.getDocument(1),b=api.getDocument(2);await a;release();await b;assert.equal(logins,1);assert.equal(calls,4);
});
test('save queue debounces 800ms, serializes saves, preserves newer edits',async()=>{
 const timer=clock(),saved=[],states=[];let release;const q=Sync.createSaveQueue({save:async(k,p)=>{saved.push(p);if(saved.length===1)await new Promise(r=>release=r);return {version:saved.length+1};},onState:(k,s)=>states.push(s),setTimeout:timer.setTimeout,clearTimeout:timer.clearTimeout});
 q.schedule('page:1',{version:1,text:'a'});await timer.advance(400);q.schedule('page:1',{version:1,text:'ab'});await timer.advance(799);assert.equal(saved.length,0);
 const first=timer.advance(1);await Promise.resolve();assert.equal(saved.length,1);q.schedule('page:1',{version:1,text:'abc'});release();await first;await timer.advance(800);await q.flush();
 assert.equal(saved.length,2);assert.equal(saved[1].text,'abc');assert.equal(saved[1].version,2);assert.equal(q.hasPending('page:1'),false);assert.equal(states.at(-1),'saved');
});
test('409 stops automatic overwrites until discard; failed save can retry',async()=>{
 let calls=0;const states=[],timer=clock();let conflict=true;
 const q=Sync.createSaveQueue({save:async()=>{calls++;if(conflict)throw Object.assign(new Error('冲突'),{status:409,code:'CONFLICT',document:{version:9}});return {version:10};},onState:(k,s)=>states.push(s),setTimeout:timer.setTimeout,clearTimeout:timer.clearTimeout});
 q.schedule('doc:1',{version:1,fields:[]});await timer.advance(800);assert.equal(states.at(-1),'conflict');q.schedule('doc:1',{version:1,fields:[1]});await timer.advance(800);assert.equal(calls,1);
 await assert.rejects(q.flush(),e=>e.code==='CONFLICT');q.discard('doc:1');assert.equal(q.hasPending('doc:1'),false);
 conflict=false;q.schedule('doc:1',{version:9,fields:[]});await q.flush();assert.equal(states.at(-1),'saved');
 let failure=true;const retry=Sync.createSaveQueue({save:async()=>{if(failure)throw new Error('network');return {};},setTimeout:timer.setTimeout,clearTimeout:timer.clearTimeout});retry.schedule('p',{text:'a'});await timer.advance(800);failure=false;await retry.retry('p');assert.equal(retry.hasPending('p'),false);
});
test('edits queued during a save are persisted after their debounce expires in flight',async()=>{
 const timer=clock(),saved=[];let release;const q=Sync.createSaveQueue({save:async(k,p)=>{saved.push(p);if(saved.length===1)await new Promise(r=>release=r);return {version:saved.length+1};},setTimeout:timer.setTimeout,clearTimeout:timer.clearTimeout});
 q.schedule('p',{version:1,text:'a'});const first=timer.advance(800);await Promise.resolve();q.schedule('p',{version:1,text:'ab'});const second=timer.advance(800);await Promise.resolve();release();await Promise.all([first,second]);await timer.advance(0);await Promise.resolve();assert.equal(saved.length,2);assert.equal(saved[1].version,2);
});
test('poller starts only for running docs, no overlap, stops when completed',async()=>{
 const timer=clock();let calls=0;const poll=Sync.createPoller({load:async()=>{calls++;return {documents:[{recognition:'done'}]};},onData:()=>{},setTimeout:timer.setTimeout,clearTimeout:timer.clearTimeout});
 poll.update([{recognition:'done'}]);assert.equal(timer.size(),0);poll.update([{recognition:'running'}]);poll.update([{recognition:'running'}]);assert.equal(timer.size(),1);
 await timer.advance(1499);assert.equal(calls,0);await timer.advance(1);assert.equal(calls,1);assert.equal(timer.size(),0);poll.update([{recognition:'running'}]);poll.stop();await timer.advance(2000);assert.equal(calls,1);
});
test('poll merge never overwrites dirty text/version or dirty document fields',()=>{
 const local={id:1,version:2,fields:[{value:'local'}],pages:[{page_no:1,text:'local edit',version:3}]};const remote={id:1,version:8,fields:[{value:'remote'}],pages:[{page_no:1,text:'remote text',version:9,status:'done'}]};
 const dirty=key=>key==='document:1'||key==='page:1:1';const merged=Sync.mergeDocument(local,remote,dirty);assert.equal(merged.pages[0].text,'local edit');assert.equal(merged.pages[0].version,3);assert.equal(merged.pages[0].status,'done');assert.equal(merged.version,8);assert.equal(merged.fields[0].value,'local');
 assert.equal(Sync.mergeDocument(local,remote,()=>false).pages[0].text,'remote text');
});
