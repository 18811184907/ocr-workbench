'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {appHarness,tick}=require('./v2-harness.cjs');

test('暂停保留待上传页，进行中完成后不派发，继续恢复',async t=>{
 let ui;const h=appHarness(A=>{ui=A;return {render(){},log(){},recognized(){}};});t.after(()=>h.stop());
 await tick();await h.import('pause.pdf',4);
 assert.equal(h.server.uploads().length,2);ui.pause(true);await h.complete();
 assert.equal(h.server.uploads().length,2);assert.equal(ui.paused(),true);
 assert.deepEqual(h.server.documents[0].pages.slice(0,2).map(p=>p.status),['done','done']);
 ui.pause(false);await tick();assert.equal(h.server.uploads().length,4);await h.complete();
 assert.match(h.$('docStatus').textContent,/完成/);
});

test('上传最多两页在途，逐页完成，编辑取消核对并保存服务器',async t=>{
 const h=appHarness();t.after(()=>h.stop());await tick();await h.import('a.pdf',3);
 assert.equal(h.server.uploads().length,2);await h.complete();assert.equal(h.server.uploads().length,3);await h.complete();
 assert.equal(h.server.peak(),2);assert.match(h.$('docStatus').textContent,/完成/);
 await h.$('confirm').click();assert.match(h.$('docStatus').textContent,/已核对/);
 h.$('editor').value='人工修改';h.$('editor').oninput();assert.match(h.$('docStatus').textContent,/待核对/);
 await h.controller().flush();assert.equal(h.server.documents[0].pages[0].text,'人工修改');assert.equal(h.server.documents[0].review_status,'pending');
});

test('识别自动重试由服务器负责，失败后手动调用重试接口',async t=>{
 const h=appHarness();t.after(()=>h.stop());h.server.setFailure('recognition');await tick();await h.import('a.png');await h.complete();
 assert.equal(h.server.uploads().length,1);assert.match(h.$('docStatus').textContent,/失败/);
 h.server.setFailure(null);await h.$('retry').click();await tick();await h.controller().load();
 assert.equal(h.server.records.filter(r=>r.url.endsWith('/retry')).length,1);assert.equal(h.server.uploads().length,1);assert.match(h.$('docStatus').textContent,/完成/);
});

test('上传可重试错误不会自动重传，手动重试保留原图片',async t=>{
 const h=appHarness();t.after(()=>h.stop());h.server.setFailure('upload');await tick();await h.import('upload.png');await h.complete();
 assert.equal(h.server.uploads().length,1);assert.match(h.$('docStatus').textContent,/失败/);
 h.server.setFailure(null);await h.$('retry').click();await tick();assert.equal(h.server.uploads().length,2);await h.complete();assert.match(h.$('docStatus').textContent,/完成/);
});

test('取消任务走服务器接口且不再发出剩余页请求',async t=>{
 const h=appHarness();t.after(()=>h.stop());await tick();await h.import('a.pdf',4);await h.$('cancel').click();await tick();
 assert.equal(h.server.uploads().length,2);assert.equal(h.server.records.filter(r=>r.url.endsWith('/cancel')).length,1);
 assert.match(h.$('docStatus').textContent,/已取消/);assert.equal(h.$('confirm').disabled,true);
 await h.complete();assert.equal(h.server.uploads().length,2);
});

test('empty state and rotation visibility',async t=>{
 const h=appHarness();t.after(()=>h.stop());await tick();assert.equal(h.$('emptyState').hidden,false);assert.equal(h.$('recognizeRotation').hidden,true);assert.ok(h.$('retry').title);
 await h.import('a.png');assert.equal(h.$('emptyState').hidden,true);await h.complete();assert.equal(h.$('pageHint').hidden,true);
 h.$('rotate').click();assert.equal(h.$('recognizeRotation').hidden,false);for(let i=0;i<3;i++)h.$('rotate').click();assert.equal(h.$('recognizeRotation').hidden,true);
});

test('failure hint and confirm reason',async t=>{
 const h=appHarness();t.after(()=>h.stop());h.server.setFailure('recognition');await tick();await h.import('a.png');await h.complete();
 assert.equal(h.$('pageHint').className,'hint error');assert.equal(h.$('pageHint').hidden,false);assert.ok(h.$('confirmReason').textContent);
});

test('confirmation respects the active R5 view and commits focused fields first',async t=>{
 let allowed=false,commits=0;
 const h=appHarness(()=>({render(){},log(){},recognized(){},allowsShortcut(){return allowed;},commitFields(){commits++;},warnings(){return [];}}));t.after(()=>h.stop());
 await tick();await h.import('guard.png');await h.complete();
 await h.$('confirm').click();assert.match(h.$('docStatus').textContent,/待核对/);assert.equal(commits,0);
 allowed=true;await h.$('confirm').click();assert.equal(commits,1);assert.match(h.$('docStatus').textContent,/已核对/);
 assert.equal(h.server.records.filter(r=>r.url.endsWith('/review')).length,1);
});
