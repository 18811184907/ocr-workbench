'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const Editor=require('../editor.js');
test('保存使用当前版本，连续输入期间不丢新文本',async()=>{
 let release;const calls=[];const page={page_no:1,version:2,text:'原文'};
 const doc={id:1,pages:[page],review_status:'reviewed'};
 const editor=Editor.create({api:{saveText:async(id,n,body)=>{calls.push(body);if(calls.length===1)await new Promise(r=>release=r);return {page:{...page,text:body.text,version:body.version+1}};}},onState:()=>{}});
 editor.change(doc,page,'第一次');const saving=editor.flush(doc);await Promise.resolve();editor.change(doc,page,'第二次');release();await saving;
 assert.deepEqual(calls.map(c=>c.text),['第一次','第二次']);assert.equal(page.text,'第二次');assert.equal(page.version,4);assert.equal(editor.dirty(doc),false);assert.equal(doc.review_status,'pending');
});
test('失败与冲突保留输入，显式载入最新才替换',async()=>{
 const page={page_no:1,version:1,text:'原文'},doc={id:2,pages:[page]};let conflict=true;
 const editor=Editor.create({api:{saveText:async()=>{if(conflict)throw Object.assign(new Error('冲突'),{code:'CONFLICT'});return {page:{page_no:1,text:'修改',version:2}};},getDocument:async()=>({document:{id:2,pages:[{page_no:1,text:'远端',version:5}]}})},onState:()=>{}});
 editor.change(doc,page,'修改');await assert.rejects(editor.flush(doc));assert.equal(page.text,'修改');assert.equal(editor.state(doc,page),'conflict');assert.ok(editor.dirty(doc));await editor.loadLatest(doc,page);assert.equal(page.text,'远端');assert.equal(editor.dirty(doc),false);
 conflict=false;editor.change(doc,page,'修改');await editor.flush(doc);assert.equal(editor.state(doc,page),'saved');
});
test('示例保存完全本地，空操作不调用接口',async()=>{
 const editor=Editor.create({api:{saveText:()=>{throw Error('禁止');}},onState:()=>{}}),page={page_no:1,text:'原'},doc={id:'sample-1',sample:true,pages:[page]};
 await editor.flush(doc);editor.change(doc,page,'本地');await editor.flush(doc);assert.equal(page.text,'本地');assert.equal(editor.dirty(doc),false);
});
test('离开前keepalive保存也接收新版本，取消离开后不制造冲突',async()=>{
 let release;const page={page_no:1,version:1,text:'原'},doc={id:9,pages:[page]},requests=[];
 const editor=Editor.create({api:{request:async(path,opts)=>{requests.push(opts);await new Promise(r=>release=r);return {page:{...page,version:2}};}},onState(){}});
 editor.change(doc,page,'未保存');editor.keepalive();await Promise.resolve();editor.keepalive();assert.equal(requests.length,1,'重复离开事件不得发送两次保存');release();await editor.flush(doc);assert.equal(requests[0].keepalive,true);assert.equal(page.version,2);assert.equal(editor.dirty(doc),false);
});
