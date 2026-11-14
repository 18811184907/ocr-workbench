'use strict';
// 无第三方依赖的 Edge/Chrome DevTools 逐项检查。只对本地模拟服务注入测试故障。
// 若隔离环境拒绝创建浏览器子进程，由 Claude 在隔离环境外运行本文件。
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),cp=require('node:child_process'),assert=require('node:assert/strict');
const base=path.resolve(__dirname,'../..'),out=path.join(__dirname,'screenshots'),fixtures=path.join(__dirname,'fixtures');
const sleep=ms=>new Promise(r=>setTimeout(r,ms));
async function wait(fn,timeout=20000){const start=Date.now();while(Date.now()-start<timeout){try{const v=await fn();if(v)return v;}catch(e){}await sleep(100);}throw new Error('等待超时');}
function pdf(){let s='%PDF-1.4\n',offsets=[0];const objects=['<< /Type /Catalog /Pages 2 0 R >>','<< /Type /Pages /Kids [3 0 R 5 0 R 7 0 R] /Count 3 >>'];for(let i=0;i<3;i++){objects.push('<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 500] /Resources << >> /Contents '+(4+i*2)+' 0 R >>');const stream='0.2 0.5 0.4 rg 40 '+(50+i*40)+' 300 20 re f\n';objects.push('<< /Length '+stream.length+' >>\nstream\n'+stream+'endstream');}objects.forEach((v,i)=>{offsets.push(Buffer.byteLength(s));s+=(i+1)+' 0 obj\n'+v+'\nendobj\n';});const start=Buffer.byteLength(s);s+='xref\n0 '+offsets.length+'\n0000000000 65535 f \n'+offsets.slice(1).map(n=>String(n).padStart(10,'0')+' 00000 n \n').join('')+'trailer\n<< /Size '+offsets.length+' /Root 1 0 R >>\nstartxref\n'+start+'\n%%EOF';return Buffer.from(s);}
async function main(){console.log("开始浏览器检查");fs.mkdirSync(out,{recursive:true});fs.mkdirSync(fixtures,{recursive:true});const children=[];let ws;const profile=fs.mkdtempSync(path.join(os.tmpdir(),'ocr-browser-check-'));
try{if(!process.env.OCR_E2E_URL){const server=cp.spawn(process.env.PYTHON||'python',['server/app.py','--mock','--port','8799'],{cwd:base,windowsHide:true,stdio:'ignore'});children.push(server);server.on('error',e=>console.error('服务启动失败',e.message));}const url=process.env.OCR_E2E_URL||'http://127.0.0.1:8799';console.log('等待模拟后端');await wait(async()=>{const r=await fetch(url+'/api/health',{signal:AbortSignal.timeout(2000)});return r.ok;});
const binary=process.env.OCR_BROWSER||['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','C:/Program Files/Google/Chrome/Application/chrome.exe'].find(p=>fs.existsSync(p));assert.ok(binary,'未找到 Edge/Chrome，请设置 OCR_BROWSER');
console.log('启动浏览器');const browser=cp.spawn(binary,['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--remote-debugging-port=9237','--remote-allow-origins=*','--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:['ignore','ignore','pipe']});browser.stderr.on('data',b=>process.stderr.write(b));browser.on('exit',(code)=>console.log('浏览器退出',code));children.push(browser);browser.on('error',e=>console.error('浏览器启动失败',e.message));const targets=await wait(async()=>{const r=await fetch('http://127.0.0.1:9237/json',{signal:AbortSignal.timeout(2000)});const a=await r.json();return a.find(x=>x.type==='page');});
console.log('已连接调试端口');assert.equal(typeof WebSocket,'function','需要 Node 22+ 内置 WebSocket');ws=new WebSocket(targets.webSocketDebuggerUrl);await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});let seq=0;const pending=new Map(),events=new Map();ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.id){const p=pending.get(m.id);if(p){pending.delete(m.id);m.error?p.reject(new Error(JSON.stringify(m.error))):p.resolve(m.result);}}else if(events.has(m.method))events.get(m.method)(m.params);};ws.onclose=()=>{for(const p of pending.values())p.reject(new Error('浏览器已退出；若为隔离环境 GPU 限制，请交 Claude 在隔离环境外运行'));pending.clear();};const send=(method,params={})=>new Promise((resolve,reject)=>{const id=++seq;const timer=setTimeout(()=>{pending.delete(id);reject(new Error('CDP 超时 '+method));},15000);pending.set(id,{resolve:v=>{clearTimeout(timer);resolve(v);},reject:e=>{clearTimeout(timer);reject(e);}});ws.send(JSON.stringify({id,method,params}));});const evaluate=async expression=>{const r=await send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(r.exceptionDetails)throw new Error(JSON.stringify(r.exceptionDetails));return r.result.value;};const click=id=>evaluate(`document.getElementById(${JSON.stringify(id)}).click()`);const text=id=>evaluate(`document.getElementById(${JSON.stringify(id)}).textContent`);
console.log('WebSocket 已连接');await send('Page.enable');await send('Runtime.enable');const errors=[];events.set('Runtime.exceptionThrown',p=>errors.push(p.exceptionDetails.text));events.set('Page.javascriptDialogOpening',()=>send('Page.handleJavaScriptDialog',{accept:true}));await send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false});await send('Page.navigate',{url});await wait(async()=>(await text('health')).includes('模拟模式'));
assert.ok(await evaluate('!document.getElementById("emptyState").hidden'),'empty import guide');
const png=await evaluate(`(()=>{const c=document.createElement('canvas');c.width=500;c.height=650;const x=c.getContext('2d');x.fillStyle='white';x.fillRect(0,0,500,650);x.fillStyle='black';x.font='24px sans-serif';x.fillText('OCR 测试材料 123',30,60);return c.toDataURL('image/png').split(',')[1];})()`);fs.writeFileSync(path.join(fixtures,'sample.png'),Buffer.from(png,'base64'));fs.writeFileSync(path.join(fixtures,'three-pages.pdf'),pdf());
let failedAttempts=0,inFlight=0,maxInFlight=0;const requests=[];let injectedText='转账金额：人民币 128,600.00 元\n大写金额：壹拾贰万捌仟陆佰元整\n公民身份号码：11010519491231002X\n交易日期：2026年11月13日';
events.set('Fetch.requestPaused',async p=>{const body=JSON.parse(p.request.postData||'{}');requests.push(body);inFlight++;maxInFlight=Math.max(maxInFlight,inFlight);try{if(body.filename==='three-pages.pdf'&&body.page===2&&failedAttempts<2){failedAttempts++;await send('Fetch.fulfillRequest',{requestId:p.requestId,responseCode:504,responseHeaders:[{name:'Content-Type',value:'application/json'}],body:Buffer.from(JSON.stringify({ok:false,error:{code:'UPSTREAM_TIMEOUT',message:'逐项检查注入的可重试故障',retryable:true}})).toString('base64')});}else await send('Fetch.fulfillRequest',{requestId:p.requestId,responseCode:200,responseHeaders:[{name:'Content-Type',value:'application/json'}],body:Buffer.from(JSON.stringify({ok:true,text:injectedText,mode:'mock',finish_reason:'stop',empty:false,truncated:false})).toString('base64')});}finally{inFlight--;}});await send('Fetch.enable',{patterns:[{urlPattern:'*/api/ocr/page',requestStage:'Request'}]});

const dom=await send('DOM.getDocument');const input=await send('DOM.querySelector',{nodeId:dom.root.nodeId,selector:'#files'});
async function upload(names,entry='import'){
  await click(entry);await send('DOM.setFileInputFiles',{nodeId:input.nodeId,files:names.map(n=>path.join(fixtures,n))});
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
await upload(['sample.png','back.png'],'entryMerge');await wait(async()=>(await text('docStatus')).startsWith('完成'));
assert.match(await text('pageNumber'),/1 \/ 2/);assert.equal(await evaluate('document.querySelectorAll("#fileList .file").length'),1);
const originalThumb=await evaluate('document.querySelector("#pages img").src');await click('pageDown');assert.match(await text('pageNumber'),/2 \/ 2/);
assert.equal(await evaluate('document.querySelectorAll("#pages img")[1].src'),originalThumb);await click('pageUp');assert.match(await text('pageNumber'),/1 \/ 2/);
console.log('通过：两张 PNG 合并为一份 2 页，页序上下调整，真实缩略图随页序变化');
await upload(['sample.png','three-pages.pdf']);await wait(async()=>(await text('docName'))==='three-pages.pdf');await wait(async()=>(await text('docStatus')).includes('部分完成'));
assert.equal(failedAttempts,2);assert.ok(await evaluate('Array.from(document.querySelectorAll("#pages button")).some(b=>b.title.includes("失败"))'));
await click('retry');await wait(async()=>(await text('docStatus')).startsWith('完成'));
assert.equal(requests.filter(r=>r.filename==='three-pages.pdf'&&r.page===2).length,3);assert.ok([1,2,3].every(n=>requests.some(r=>r.filename==='three-pages.pdf'&&r.page===n)));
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
assert.match(await text('messages'),/本次作业已全部核对/);
await click('editToggle');await evaluate('document.getElementById("editor").value+="\\n人工修改：中文 123";document.getElementById("editor").dispatchEvent(new Event("input",{bubbles:true}))');assert.match(await text('docStatus'),/待核对/);await confirmCurrent();await click('editToggle');
await send('Browser.setDownloadBehavior',{behavior:'allow',downloadPath:out,eventsEnabled:true});await click('endSession');assert.ok(await evaluate('document.querySelector("#modalBody table")!==null'));assert.match(await text('modalBody'),/已核对未导出/);
await evaluate('document.querySelector("#modalActions button").click()');await wait(async()=>(await text('modalTitle')).includes('敏感'));await evaluate('document.getElementById("sensitiveSkip").checked=true;document.querySelector("#modalActions button").click()');
await wait(()=>evaluate('document.querySelectorAll("#fileList .file").length===0'));await wait(()=>fs.existsSync(path.join(out,'three-pages_全文.txt')));
const exported=fs.readFileSync(path.join(out,'three-pages_全文.txt'),'utf8');assert.ok(exported.startsWith('\ufeff'));assert.match(exported,/模拟模式/);assert.match(exported,/第 3 页/);assert.ok(await evaluate('!document.getElementById("emptyState").hidden'));
console.log('通过：编辑重置核对、结束作业汇总表、导出全部已核对材料并清空、BOM 原文导出');
await require('./r5-e2e.cjs')({send,evaluate,click,text,wait,sleep,upload,png,fixtures,out,fs,path,assert,events});
assert.deepEqual(errors,[]);assert.ok(maxInFlight<=2);console.log('通过：浏览器无脚本异常；截图：'+out+'；请求数：'+requests.length);
}finally{if(ws)ws.close();children.reverse().forEach(p=>{try{p.kill();}catch(e){}});}}
main().catch(e=>{console.error(e.stack);process.exitCode=1;});
