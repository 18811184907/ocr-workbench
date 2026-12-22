'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
function harness(extra={}){
 const asked=[],opened=[],nodes={},events=[],pending=[],docs=[],core=require('../core.js');let concurrent=0,max=0,current;
 const $=id=>nodes[id]||(nodes[id]={hidden:true,classList:{add(){},remove(){}},handlers:{},
  addEventListener(k,f){this.handlers[k]=f;},appendChild(){},click(){}});
 const api={checkDuplicates:async hashes=>({duplicates:(extra.known||[]).filter(k=>hashes.includes(k.sha256))}),createDocument:async body=>{events.push('create');const doc={id:1,name:body.name,page_count:body.page_count,pages:[]};docs.push(body);return {document:doc};},listCategories:async()=>({items:extra.categories||[]}),listModels:async()=>({items:extra.models||[]}),uploadPage:async(id,n,blob,mime)=>{concurrent++;max=Math.max(max,concurrent);assert.equal(mime,'image/png');await Promise.resolve();concurrent--;events.push('put'+n);}};
 const work={flush:async()=>{},open:async id=>{opened.push(id);current={id:1};},current:()=>current,refresh:async()=>{},uploadDone:async()=>{},uploadProgress(){}};
 const media={convert:async()=>[{type:'image/png'}],stream:async(file,limits,consume)=>consume(3,async emit=>{for(let i=0;i<3;i++){events.push('render'+i);await emit({type:'image/png'},i);}})};
 const context={window:{addEventListener(){}},document:{createElement:()=>({setAttribute(){},appendChild(){}})},OCRCore:core,OCRUI:{$,time:s=>s,choose:async(title,lines,actions)=>{asked.push({title,lines,actions:actions.map(a=>a.text)});return extra.choice||'';},toast:s=>pending.push(s),guard:f=>f},OCRMedia:media,OCRDigest:{sha256:async f=>f.hash||f.name},Map,Array,Promise,Error};vm.runInNewContext(fs.readFileSync(require.resolve('../upload.js'),'utf8'),context);
 const controller=context.window.OCRUpload.create({api,work,user:()=>extra.user,settings:()=>({limits:{max_file_bytes:1000,max_pages:30},capabilities:extra.capabilities||{},classify_enabled:true})});return{asked,opened,controller,events,docs,pending,nodes,api,max:()=>max};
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
test('复杂版面复选框跟随类别默认值，只有经办人改过才随材料发送',async()=>{
 const h=harness({capabilities:{layout:true},categories:[{name:'报表',layout_mode:true},{name:'证件',layout_mode:false}]});
 h.nodes.home={hidden:false};
 await h.controller.refreshCategories();
 assert.equal(h.nodes['upload-layout-row'].hidden,false);
 const pick=async name=>{h.nodes['upload-category'].value=name;h.nodes['upload-category'].handlers.change({target:{value:name}});};
 await pick('报表');assert.equal(h.nodes['upload-layout'].checked,true);
 assert.equal(h.nodes['upload-layout-hint'].textContent,'该类别默认开启');assert.equal(h.nodes['upload-layout-row'].title,'先做版面分析再识别；该类别默认开启');
 await pick('证件');assert.equal(h.nodes['upload-layout'].checked,false);
 await h.controller.importFiles([{name:'跟随.png',size:3}]);
 assert.equal(Object.hasOwn(h.docs[0],'layout'),false);
 h.nodes['upload-layout'].checked=true;h.nodes['upload-layout'].handlers.change();
 await pick('报表');await pick('证件');assert.equal(h.nodes['upload-layout'].checked,true);
 await h.controller.importFiles([{name:'手选.png',size:3}]);
 assert.equal(h.docs[1].layout,true);
 assert.equal(h.nodes['upload-layout'].checked,false);
 const off=harness({categories:[{name:'报表',layout_mode:true}]});await off.controller.refreshCategories();
 assert.equal(off.nodes['upload-layout-row'].hidden,true);
});
test('首页按启用类别展示图标与名称，无类别时隐藏',async()=>{
 const h=harness({categories:[{name:'银行流水',code:'bank_statement'},{name:'自定义'}]});await h.controller.refreshCategories();
 assert.equal(h.nodes['home-categories-section'].hidden,false);
 const none=harness();await none.controller.refreshCategories();assert.equal(none.nodes['home-categories-section'].hidden,true);
});
test('只有管理员的模型标签变成下拉框，选了才随材料发送，勾复杂版面时不发',async()=>{
 const models=[{id:0,name:'默认模型',model:'vl',protocol:'openai',builtin:true},{id:3,name:'乙',model:'b',protocol:'openai'},{id:4,name:'版面',model:'x',protocol:'paddlex_layout'}];
 const op=harness({user:{id:1,role:'operator'},models,categories:[{name:'合同'}]});op.nodes.home={hidden:false};
 await op.controller.refreshCategories();assert.equal(op.nodes['upload-model'].hidden,true);assert.equal(op.nodes['upload-model-label'].hidden,false);
 await op.controller.importFiles([{name:'经办.png',size:3}]);assert.equal(Object.hasOwn(op.docs[0],'model_id'),false);
 const h=harness({user:{id:2,role:'admin'},models,categories:[{name:'合同'}],capabilities:{layout:true}});h.nodes.home={hidden:false};
 const options=[],labels=[];h.nodes['upload-model'].appendChild=o=>{options.push(o.value);labels.push(o.textContent);};
 await h.controller.refreshCategories();
 assert.equal(h.nodes['upload-model'].hidden,false);assert.equal(h.nodes['upload-model-label'].hidden,true);assert.deepEqual(options,['','0','3']);assert.deepEqual(labels,['跟随类别','vl（内置）','乙']);
 await h.controller.importFiles([{name:'默认.png',size:3}]);assert.equal(Object.hasOwn(h.docs[0],'model_id'),false);
 h.nodes['upload-model'].value='3';h.nodes['upload-model'].handlers.change();
 await h.controller.importFiles([{name:'指定.png',size:3}]);assert.equal(h.docs[1].model_id,3);
 h.nodes['upload-layout'].checked=true;h.nodes['upload-layout'].handlers.change();
 assert.equal(h.nodes['upload-model'].disabled,true);
 await h.controller.importFiles([{name:'版面.png',size:3}]);assert.equal(h.docs[2].layout,true);assert.equal(Object.hasOwn(h.docs[2],'model_id'),false);
});
test('内容相同的文件先提示：取消、打开已有、只传其余、全部重传',async()=>{
 const known=[{sha256:'h1',count:2,document:{id:7,name:'旧名.png',category:'合同',created_at:'2026-12-01',recognition:'done',review_status:'reviewed'}}];
 const old={name:'一.png',size:3,hash:'h1'},fresh={name:'二.png',size:3,hash:'h2'},twin={name:'三.png',size:3,hash:'h2'};
 const run=async(choice,files)=>{const h=harness({known,choice});await h.controller.importFiles(files);return h;};
 let h=await run('',[old]);assert.equal(h.docs.length,0);assert.equal(h.opened.length,0);
 assert.equal(h.asked[0].title,'这份文件已经上传过');assert.deepEqual(Array.from(h.asked[0].actions),['取消','仍然上传','打开已有材料']);
 assert.equal(h.asked[0].lines[0],'“一.png”已于 2026-12-01 上传，当时名为“旧名.png”（合同，识别完成，已核对），共传过 2 次');
 h=await run('open',[old]);assert.deepEqual(h.opened,[7]);assert.equal(h.docs.length,0);
 h=await run('all',[old]);assert.equal(h.docs.length,1);assert.equal(h.docs[0].file_sha256,'h1');
 h=await run('rest',[old,fresh,twin]);assert.deepEqual(h.docs.map(d=>d.name),['二.png']);
 assert.equal(h.asked[0].title,'2 份文件重复');assert.equal(h.asked[0].actions[2],'只传其余 1 份');assert.equal(h.asked[0].lines[1],'“三.png”与本次所选的“二.png”内容相同');
 h=await run('',[fresh]);assert.equal(h.asked.length,0);assert.equal(h.docs.length,1);
});
test('查重接口出错不拦上传',async()=>{
 const h=harness();h.api.checkDuplicates=async()=>{throw new Error('断网');};
 await h.controller.importFiles([{name:'一.png',size:3}]);assert.equal(h.docs.length,1);
});
test('自备的 SHA-256 与标准结果一致，含跨块和补位边界',async()=>{
 const digest=require('../digest.js'),crypto=require('node:crypto'),{Blob}=require('node:buffer');
 for(const size of [0,1,55,56,63,64,65,119,120,4194304,4194304+77]){
  const bytes=crypto.randomBytes(size),want=crypto.createHash('sha256').update(bytes).digest('hex'),blob=new Blob([bytes]);
  assert.equal(await digest.plain(blob),want,'size '+size);assert.equal(await digest.sha256(blob),want);
 }
});
