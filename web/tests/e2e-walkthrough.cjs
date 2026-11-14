'use strict';
// 无第三方依赖的 Edge/Chrome DevTools 逐项检查。只对本地模拟服务注入测试故障。
// 若隔离环境拒绝创建浏览器子进程，由 Claude 在隔离环境外运行本文件。
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function wait(fn,timeout=20000){const start=Date.now();while(Date.now()-start<timeout){try{const v=await fn();if(v)return v;}catch(e){}await sleep(100);}throw new Error('等待超时');}
function pdf(){let s='%PDF-1.4\n',offsets=[0];const objects=['<< /Type /Catalog /Pages 2 0 R >>','<< /Type /Pages /Kids [3 0 R 5 0 R 7 0 R] /Count 3 >>'];for(let i=0;i<3;i++){objects.push('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 500] /Resources << >> /Contents '+(4+i*2)+' 0 R >>');const stream='0.2 0.5 0.4 rg 40 '+(50+i*40)+' 300 20 re f\n';objects.push('<< /Length '+stream.length+' >>\nstream\n'+stream+'endstream');}objects.forEach((v,i)=>{offsets.push(Buffer.byteLength(s));s+=(i+1)+' 0 obj\n'+v+'\nendobj\n';});const start=Buffer.byteLength(s);s+='xref\n0 '+offsets.length+'\n0000000000 65535 f \n'+offsets.slice(1).map(n=>String(n).padStart(10,'0')+' 00000 n \n').join('')+'trailer\n<< /Size '+offsets.length+' /Root 1 0 R >>\nstartxref\n'+start+'\n%%EOF';return Buffer.from(s);}
async function main({r5Only=false}={}){
fs.mkdirSync(path.join(__dirname,'screenshots'),{recursive:true});
const {start,loginOperator}=require('./e2e-helpers.cjs');const session=await start();
const out=fs.mkdtempSync(path.join(__dirname,'screenshots',r5Only?'r5-v2-':'walkthrough-v2-'));
const fixtures=path.join(session.temp,'fixtures');fs.mkdirSync(fixtures);
const b=session.browser,send=b.send.bind(b),evaluate=b.evaluate.bind(b),events=b.handlers,errors=b.errors;
const click=id=>b.click('#'+id),text=id=>b.text('#'+id);
try{await loginOperator(session);
assert.ok(await evaluate('!document.getElementById("emptyState").hidden'),'empty import guide');
const png=await evaluate(`(()=>{const c=document.createElement('canvas');c.width=500;c.height=650;const x=c.getContext('2d');x.fillStyle='white';x.fillRect(0,0,500,650);x.fillStyle='black';x.font='24px sans-serif';x.fillText('OCR 测试材料 123',30,60);return c.toDataURL('image/png').split(',')[1];})()`);fs.writeFileSync(path.join(fixtures,'sample.png'),Buffer.from(png,'base64'));fs.writeFileSync(path.join(fixtures,'three-pages.pdf'),pdf());
await send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:out,eventsEnabled:true});
if(r5Only){await require('./r5-e2e.cjs')({send,evaluate,click,text,wait,sleep,upload,png,fixtures,out,fs,path,assert,events,b});assert.deepEqual(errors,[]);return;}
const recognitionEvents=()=>fs.existsSync(session.faultLog)?fs.readFileSync(session.faultLog,'utf8').trim().split('\n').filter(Boolean).map(line=>JSON.parse(line)):[];
let injectedText='转账金额：人民币 128,600.00 元\n大写金额：壹拾贰万捌仟陆佰元整\n公民身份号码：11010519491231002X\n交易日期：2026年11月13日';
// v2 response fixtures rewrite GET documents/current pages, preserving model_text for diff/restore.
// e2e-server.py supplies two upstream 504s to the real server retry loop.
const {installFixtures}=require('./e2e-fixtures.cjs');
const fixtureControl=await installFixtures({send,events,textFor:()=>injectedText});



async function upload(names,entry='import'){
  await click(entry);const dom=await send('DOM.getDocument');const input=await send('DOM.querySelector',{nodeId:dom.root.nodeId,selector:'#files'});await send('DOM.setFileInputFiles',{nodeId:input.nodeId,files:names.map(n=>path.join(fixtures,n))});
}
async function confirmCurrent(){
 await click('confirm');await sleep(100);
 if(await evaluate('!document.getElementById("modal").hidden && document.getElementById("modalTitle").textContent==="核对警告"'))await evaluate('document.querySelector("#modalBody input").click();document.querySelector("#modalActions button").click()');
 await sleep(250);
}
async function count(type){return evaluate(`Number(document.querySelector('#hints [data-type="${type}"]').dataset.count)`);}
async function setTheme(theme){if(await evaluate('document.documentElement.getAttribute("data-bs-theme")')!==theme)await click('themeToggle');assert.equal(await evaluate('document.documentElement.getAttribute("data-bs-theme")'),theme);}
async function viewports(stage='work'){
  for(const [width,height] of [[1920,1080],[1366,768],[1024,768],[390,844]]){
    await send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
    for(const theme of ['dark','light']){
      await setTheme(theme);await sleep(250);
      const layout=await evaluate(`({width:innerWidth,height:innerHeight,scrollWidth:document.documentElement.scrollWidth,scrollHeight:document.documentElement.scrollHeight})`);
      assert.ok(layout.scrollWidth<=width&&layout.scrollHeight<=height,'整体滚动 '+JSON.stringify(layout));
      const controls=stage==='work'?['confirm','export','pages']:['entrySingle','entryBatch','entryMerge'];
      for(const id of controls)assert.ok(await evaluate(`(()=>{const el=document.getElementById(${JSON.stringify(id)}),r=el.getBoundingClientRect();return r.width>0&&r.height>0&&r.left>=0&&r.right<=innerWidth&&r.top>=0&&r.bottom<=innerHeight;})()`),`${stage} ${width} ${theme} ${id} 首屏不可见`);
      if(stage==='work'){
        assert.ok(await evaluate('document.getElementById("preview").scrollWidth<=document.getElementById("preview").clientWidth'),'适宽溢出');
        assert.ok(await evaluate('document.getElementById("highlight").clientHeight>=30'),'文本区被操作条挤没');
      }
      const shot=await send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(out,stage+'-'+width+'x'+height+'-'+theme+'.png'),Buffer.from(shot.data,'base64'));
      console.log(`通过：${stage} ${width}×${height} ${theme} 无整体滚动、主按钮首屏可见、截图`);
    }
  }
}
fs.writeFileSync(path.join(fixtures,'back.png'),Buffer.from(png,'base64'));
await viewports('empty');await send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false});await setTheme('dark');
assert.equal(await evaluate('localStorage.getItem("ocr-theme")'),'dark');
console.log('通过：深浅主题切换更新 data-bs-theme 并保存选择');
await upload(['sample.png','back.png'],'entryMerge');try{await wait(async()=>(await text('docStatus')).startsWith('完成'));}catch(e){console.log('诊断合并：status='+(await text('docStatus'))+' msgs='+(await text('messages')).slice(0,200)+' bad='+(await evaluate('JSON.stringify(window.__bad)')).slice(0,800)+' pages='+(await evaluate('Array.from(document.querySelectorAll("#pages button")).map(b=>b.title).join(" | ")')));throw e;}
assert.match(await text('pageNumber'),/1 \/ 2/);assert.equal(await evaluate('document.querySelectorAll("#fileList .file").length'),1);
await sleep(300);const originalThumb=await evaluate('document.querySelector("#pages img").src');await click('pageDown');await sleep(400);assert.match(await text('pageNumber'),/2 \/ 2/);
assert.equal(await evaluate('document.querySelectorAll("#pages img")[1].src'),originalThumb);await click('pageUp');await sleep(400);assert.match(await text('pageNumber'),/1 \/ 2/);
console.log('通过：两张 PNG 合并为一份 2 页，页序上下调整，真实缩略图随页序变化');
await upload(['sample.png','three-pages.pdf']);try{await wait(async()=>(await text('docName'))==='three-pages.pdf');await wait(async()=>(await text('docStatus')).includes('部分完成'));}catch(e){console.log('诊断：docName='+(await text('docName'))+' docStatus='+(await text('docStatus'))+' files='+(await evaluate('Array.from(document.querySelectorAll("#fileList .file")).map(f=>f.textContent.replace(/\s+/g," ").slice(0,60)).join(" | ")'))+' msgs='+(await text('messages')).slice(0,200));throw e;}
assert.equal(recognitionEvents().filter(r=>r.attempt&&r.attempt<=2).length,2);assert.ok(await evaluate('Array.from(document.querySelectorAll("#pages button")).some(b=>b.title.includes("失败"))'));
await click('retry');try{await wait(async()=>(await text('docStatus')).startsWith('完成'));}catch(e){console.log('诊断重试：docStatus='+(await text('docStatus'))+' pages='+(await evaluate('Array.from(document.querySelectorAll("#pages button")).map(b=>b.title).join(" | ")'))+' msgs='+(await text('messages')).slice(0,300)+' events='+JSON.stringify(recognitionEvents().slice(-6)));throw e;}
const requests=recognitionEvents().filter(r=>r.filename);assert.equal(requests.filter(r=>r.filename==='three-pages.pdf'&&r.page===2).length,3);assert.ok([1,2,3].every(n=>requests.some(r=>r.filename==='three-pages.pdf'&&r.page===n)));
console.log('通过：批量 PNG + 3 页 PDF，注入失败页、自动重试一次、手动重试成功');
assert.ok(await count('amount')>=1);assert.ok(await count('date')>=1);assert.equal(await count('idcard'),3);assert.doesNotMatch(await text('hints'),/不一致/);
await confirmCurrent();assert.equal(await text('docName'),'sample.png');assert.ok(await evaluate('!document.getElementById("confirmToast").hidden'));
console.log('通过：确认核对并下一份跳转，显示确认成功轻提示');
// Current document is the two-page merged material; use a distinct one-page fixture for exact counts.
fs.writeFileSync(path.join(fixtures,'checks.png'),Buffer.from(png,'base64'));await upload(['checks.png']);await wait(async()=>(await text('docName'))==='checks.png'&&(await text('docStatus')).startsWith('完成'));
assert.ok(await count('amount')>=1);assert.ok(await count('date')>=1);assert.equal(await count('idcard'),1);assert.doesNotMatch(await text('hints'),/不一致/);
assert.ok(await evaluate('document.querySelectorAll("#highlight .hl-amount").length>=1&&document.querySelectorAll("#highlight .hl-date").length>=1&&document.querySelectorAll("#highlight .hl-idcard").length===1'));
await click('tabHints');assert.ok(await evaluate('!document.getElementById("hintList").hidden'));await evaluate('document.querySelector("#hintList button").click()');assert.ok(await evaluate('document.querySelector("#highlight mark.flash")!==null'));
await evaluate('document.getElementById("category").value="业务凭证";document.getElementById("category").dispatchEvent(new Event("change"))');assert.equal(await evaluate('document.querySelectorAll("#checklist input").length'),6);
await evaluate('Array.from(document.querySelectorAll("#checklist input")).slice(0,3).forEach(x=>x.click())');assert.match(await text('checklist'),/已勾选 3\/6/);
console.log('通过：金额≥1、日期≥1、证件号=1，无不一致警告；提示定位闪烁、凭证清单 3/6');
injectedText=injectedText.replace('壹拾贰万捌仟陆佰元整','壹拾贰万元整');fs.writeFileSync(path.join(fixtures,'mismatch.png'),Buffer.from(png,'base64'));await upload(['mismatch.png']);await wait(async()=>(await text('docName'))==='mismatch.png'&&(await text('docStatus')).startsWith('完成'));assert.match(await text('hints'),/金额大写与小写不一致/);
console.log('通过：大写壹拾贰万元整与 128,600.00 不一致警告');
injectedText='| 项目 | 数值 |\n| --- | --- |\n| 金额 | 人民币 128,600.00 元 |\n\n<img src=x onerror=alert(1)>\n\n交易日期：2026年11月13日';
fs.writeFileSync(path.join(fixtures,'markdown.png'),Buffer.from(png,'base64'));await upload(['markdown.png']);await wait(async()=>(await text('docName'))==='markdown.png'&&(await text('docStatus')).startsWith('完成'));
assert.ok(await evaluate('document.querySelector("#highlight table")!==null'));assert.ok(await evaluate('document.querySelector("#highlight table mark.hl-amount")!==null'));
assert.equal(await evaluate('document.querySelectorAll("#highlight [onerror]").length'),0);assert.equal(await evaluate('document.querySelectorAll("#highlight img").length'),0);
await click('editToggle');assert.match(await evaluate('document.getElementById("editor").value'),/<img src=x onerror=alert\(1\)>/);await click('editToggle');
console.log('通过：Markdown 表格、表格节点金额高亮、DOMPurify 清除 onerror，编辑保留原文');
await send('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});assert.ok(await evaluate('getComputedStyle(document.querySelector(".halo")).animationName==="none"'));await send('Emulation.setEmulatedMedia',{features:[]});console.log('通过：减少动态效果偏好禁用 CSS 动画');
await viewports();await send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false});
await click('rotate');assert.ok(await evaluate('!document.getElementById("recognizeRotation").hidden'));for(let i=0;i<3;i++)await click('rotate');assert.ok(await evaluate('document.getElementById("recognizeRotation").hidden'));
// Review every outstanding item through the public action; stops at the reviewed current item.
for(let i=0;i<10;i++){if(await evaluate('document.getElementById("confirm").disabled'))break;await confirmCurrent();}
if(!/本次作业已全部核对/.test(await text('messages')))console.log('诊断4xx：'+await evaluate('JSON.stringify(window.__bad)')+' 当前='+(await text('docName'))+' 状态='+(await text('docStatus'))+' 原因='+(await text('confirmReason'))+' 队列='+(await evaluate('Array.from(document.querySelectorAll("#fileList .file")).map(f=>f.textContent.replace(/\s+/g," ").slice(0,70)).join(" | ")'))+' 全部消息='+(await text('messages')).slice(0,300));
assert.match(await text('messages'),/本次作业已全部核对/);
await click('editToggle');await evaluate('document.getElementById("editor").value+="\\n人工修改：中文 123";document.getElementById("editor").dispatchEvent(new Event("input",{bubbles:true}))');assert.match(await text('docStatus'),/待核对/);await confirmCurrent();await click('editToggle');
const previousBatch=await b.request('/batches/current');
await send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:out,eventsEnabled:true});await click('endSession');assert.ok(await evaluate('document.querySelector("#modalBody table")!==null'));assert.match(await text('modalBody'),/已核对未导出/);
await evaluate('document.querySelector("#modalActions button").click()');try{await wait(async()=>(await text('modalTitle')).includes('敏感'));}catch(e){console.log('诊断点击后：title='+(await text('modalTitle'))+' hidden='+(await evaluate('document.getElementById("modal").hidden'))+' msgs='+(await text('messages')).slice(0,200));throw e;}await evaluate('document.getElementById("sensitiveSkip").checked=true;document.querySelector("#modalActions button").click()');
await wait(async()=>(await text('modalTitle'))==='作业已结束');await evaluate('document.querySelector("#modalActions button").click()');await wait(()=>evaluate('document.querySelectorAll("#fileList .file").length===0'));await wait(()=>fs.existsSync(path.join(out,'three-pages_全文.txt')));
const exported=fs.readFileSync(path.join(out,'three-pages_全文.txt'),'utf8');assert.ok(exported.startsWith('\ufeff'));assert.match(exported,/模拟模式/);assert.match(exported,/第 3 页/);assert.ok(await evaluate('!document.getElementById("emptyState").hidden'));
const archived=await b.request('/documents');assert.ok(archived.items.length>=6,'结束作业保留历史');console.log('通过：编辑重置核对、结束作业汇总表、导出后进入新作业、历史保留、BOM 原文导出');
assert.notEqual((await b.request('/batches/current')).batch.id,previousBatch.batch.id,'自动进入不同的新作业');
for(const old of previousBatch.documents)assert.equal((await b.request('/documents/'+old.id)).document.editable,false,'原作业材料保留且只读');
await fixtureControl.stop();
assert.deepEqual(errors,[]);assert.ok(Math.max(...recognitionEvents().map(r=>r.active||0))<=2);console.log('通过：浏览器无脚本异常；截图：'+out+'；请求数：'+requests.length);
}finally{await session.close();}}
if(require.main===module)main().catch(e=>{console.error(e.stack);process.exitCode=1;});
module.exports={main};
