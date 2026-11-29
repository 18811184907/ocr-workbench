'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function harness(){
 const nodes={},events=[],pending=[],docs=[],core=require('../core.js');let concurrent=0,max=0,current;
 const $=id=>nodes[id]||(nodes[id]={hidden:true,classList:{add(){},remove(){}},addEventListener(){},click(){}});
 const api={createDocument:async body=>{events.push('create');const doc={id:1,name:body.name,page_count:body.page_count,pages:[]};docs.push(body);return {document:doc};},uploadPage:async(id,n,blob,mime)=>{concurrent++;max=Math.max(max,concurrent);assert.equal(mime,'image/png');await Promise.resolve();concurrent--;events.push('put'+n);}};
 const work={flush:async()=>{},open:async()=>{current={id:1};},current:()=>current,refresh:async()=>{},uploadDone:async()=>{},uploadProgress(){}};
 const media={convert:async()=>[{type:'image/png'}],stream:async(file,limits,consume)=>consume(3,async emit=>{for(let i=0;i<3;i++){events.push('render'+i);await emit({type:'image/png'},i);}})};
 const context={window:{addEventListener(){}},OCRCore:core,OCRUI:{$,toast:s=>pending.push(s),guard:f=>f},OCRMedia:media,Map,Array,Promise,Error};vm.runInNewContext(fs.readFileSync(require.resolve('../upload.js'),'utf8'),context);
 const controller=context.window.OCRUpload.create({api,work,settings:()=>({limits:{max_file_bytes:1000,max_pages:30}})});return{controller,events,docs,pending,nodes,api,max:()=>max};
}
test('PDF先建材料再逐页渲染，单页上传并发不超过2',async()=>{
 const h=harness();await h.controller.importFiles([{name:'sample.pdf',size:30}]);assert.equal(h.events[0],'create');assert.ok(h.events.includes('render2'));assert.ok(h.max()<=2);assert.equal(h.docs[0].page_count,3);assert.equal(h.docs[0].category,'PDF 文档');
});
test('多文件逐个处理，坏文件汇总且不创建材料',async()=>{
 const h=harness();await h.controller.importFiles([{name:'bad.exe',size:1},{name:'empty.png',size:0},{name:'ok.png',size:3}]);assert.equal(h.docs.length,1);assert.equal(h.docs[0].category,'图片');assert.match(h.pending[h.pending.length-1],/1 \/ 3/);assert.match(h.pending[h.pending.length-1],/bad.exe/);
});
test('上传失败页保留待重传，成功后移除重传入口',async()=>{
 const h=harness();let first=true,attempts=0;h.api.uploadPage=async()=>{attempts++;if(first)throw new Error('模拟断网');};await h.controller.importFiles([{name:'retry.png',size:5}]);assert.equal(h.nodes['retry-upload'].hidden,false);first=false;await h.nodes['retry-upload'].onclick();assert.equal(attempts,2);assert.equal(h.nodes['retry-upload'].hidden,true);
});
test('智能识别携带文件类型与首页去空白说明，手选和工作台上传不带说明', async () => {
 for(const [category,homeHidden,note] of [['智能识别',false,'开户材料'],['合同',false,undefined],['智能识别',true,undefined]]) {
  const h = harness();
  h.nodes['upload-category'].value = category;
  h.nodes['upload-note'].value = ' 开户材料 ';
  h.nodes.home = {hidden:homeHidden};
  await h.controller.importFiles([{name:'虚构.png',size:3}]);
  assert.equal(h.docs[0].note,note);
  assert.equal(h.docs[0].file_category,category === '智能识别' ? '图片' : undefined);
 }
});
