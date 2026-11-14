'use strict';
// 后端 v2 完成后由 Claude 在可启动浏览器的环境执行：node web/tests/e2e-v2.cjs。
// 沿用仓库的原生 CDP 驱动，不新增浏览器依赖；所有账号和文件均为临时虚构测试数据。
const fs=require('node:fs'),path=require('node:path'),os=require('node:os');
const cp=require('node:child_process'),assert=require('node:assert/strict');
const net=require('node:net');
const root=path.resolve(__dirname,'../..'),shots=path.join(__dirname,'screenshots','v2');
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function wait(check,description,timeout=25000){
  const start=Date.now();let last;
  while(Date.now()-start<timeout){try{const result=await check();if(result)return result;}catch(e){last=e;}await pause(100);}
  throw new Error('等待超时：'+description+(last?'；'+last.message:''));
}
function requireFreePort(port){return new Promise((resolve,reject)=>{const probe=net.createServer();probe.once('error',()=>reject(new Error('测试端口 '+port+' 已占用；请先停止占用进程，避免连接到其他服务')));probe.listen(port,'127.0.0.1',()=>probe.close(resolve));});}
class Browser {
  constructor(socket){this.socket=socket;this.sequence=0;this.pending=new Map();this.handlers=new Map();this.errors=[];
    socket.onmessage=event=>{const value=JSON.parse(event.data);if(value.id){const pending=this.pending.get(value.id);if(pending){this.pending.delete(value.id);clearTimeout(pending.timer);value.error?pending.reject(new Error(value.error.message)):pending.resolve(value.result);}}else if(this.handlers.has(value.method))this.handlers.get(value.method)(value.params);};
  }
  send(method,params={}){return new Promise((resolve,reject)=>{const id=++this.sequence;const timer=setTimeout(()=>{this.pending.delete(id);reject(new Error('CDP 超时：'+method));},20000);this.pending.set(id,{resolve,reject,timer});this.socket.send(JSON.stringify({id,method,params}));});}
  async evaluate(expression){const result=await this.send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(result.exceptionDetails)throw new Error(result.exceptionDetails.text+' '+JSON.stringify(result.exceptionDetails.exception));return result.result.value;}
  async visible(selector){return this.evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});return !!e&&!e.closest('[hidden]')&&e.getBoundingClientRect().width>0})()`);}
  async click(selector){await wait(()=>this.visible(selector),'控件可见 '+selector);return this.evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});if(e.disabled)throw new Error('控件禁用');e.click()})()`);}
  fill(selector,value){return this.evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});if(!e)throw new Error('缺少输入控件');e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))})()`);}
  text(selector){return this.evaluate(`document.querySelector(${JSON.stringify(selector)})?.textContent||''`);}
  async clickText(selector,label){return this.evaluate(`(()=>{const e=Array.from(document.querySelectorAll(${JSON.stringify(selector)})).find(e=>e.textContent.trim()===${JSON.stringify(label)});if(!e)throw new Error('缺少按钮 '+${JSON.stringify(label)});if(e.disabled)throw new Error('按钮禁用');e.click()})()`);}
  async request(route,method='GET',body){return this.evaluate(`(async()=>{const r=await fetch('/api'+${JSON.stringify(route)},{method:${JSON.stringify(method)},headers:{'X-OCR-Request':'1','Content-Type':'application/json'},${body===undefined?'':`body:JSON.stringify(${JSON.stringify(body)}),`}cache:'no-store'});const b=await r.json();if(!r.ok||!b.ok)throw new Error(b.error?.code||'HTTP '+r.status);return b})()`);}
  async screenshot(name,width,height){await this.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
    await wait(()=>this.evaluate('document.fonts.status==="loaded"'),'字体完成');
    if(width>=1024){const layout=await this.evaluate('({w:document.documentElement.scrollWidth,h:document.documentElement.scrollHeight})');assert.ok(layout.w<=width&&layout.h<=height,name+' 出现整体滚动 '+JSON.stringify(layout));}
    const result=await this.send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(shots,name+'-'+width+'x'+height+'.png'),Buffer.from(result.data,'base64'));
  }
}
class AuthPage {
  constructor(browser){this.b=browser;}
  async login(username,password){await wait(()=>this.b.visible('#loginForm'),'登录界面');await this.b.fill('#loginUsername',username);await this.b.fill('#loginPassword',password);await this.b.click('#loginSubmit');}
  async changeForced(oldPassword,newPassword){await wait(()=>this.b.visible('#passwordForm'),'强制改密');await this.b.fill('#oldPassword',oldPassword);await this.b.fill('#newPassword',newPassword);await this.b.fill('#confirmPassword',newPassword);await this.b.click('#passwordSubmit');await wait(async()=>!await this.b.visible('#authOverlay'),'密码修改完成');}
  async logout(){await this.b.click('#accountMenu');await this.b.click('#logout');await wait(()=>this.b.visible('#loginForm'),'退出后登录界面');}
}
class WorkbenchPage {
  constructor(browser){this.b=browser;}
  async importFile(file){await this.b.click('#import');const dom=await this.b.send('DOM.getDocument');const input=await this.b.send('DOM.querySelector',{nodeId:dom.root.nodeId,selector:'#files'});await this.b.send('DOM.setFileInputFiles',{nodeId:input.nodeId,files:[file]});await wait(async()=>/完成/.test(await this.b.text('#docStatus')),'识别完成',60000);}
  async confirm(){await this.b.click('#confirm');await wait(async()=>await this.b.visible('#modal')||/已核对/.test(await this.b.text('#docStatus')),'核对结果或警告');if(await this.b.visible('#modal')){assert.equal(await this.b.text('#modalTitle'),'核对警告');await this.b.evaluate('document.querySelector("#modalBody input[type=checkbox]").click();document.querySelector("#modalActions button").click()');}await wait(async()=>/已核对/.test(await this.b.text('#docStatus')),'核对完成');}
  async export(){await this.b.click('#export');await this.b.click('#exportMenu [data-format="txt"]');if(await this.b.visible('#modal')){assert.match(await this.b.text('#modalTitle'),/敏感信息/);await this.b.click('#modalActions button');}}
  async closeBatch(){await this.b.click('#endSession');await this.b.clickText('#modalActions button','结束作业');await wait(async()=>(await this.b.text('#modalTitle'))==='作业已结束','结束汇总');await this.b.clickText('#modalActions button','继续');await wait(()=>this.b.evaluate('document.querySelectorAll("#fileList .file").length===0'),'新作业为空');}
}
async function start(){
  fs.mkdirSync(shots,{recursive:true});
  const temp=fs.mkdtempSync(path.join(os.tmpdir(),'ocr-v2-e2e-')),config=path.join(temp,'config.json');
  const children=[];let browser;
  const serverEnv={...process.env};for(const key of Object.keys(serverEnv)){if(key.startsWith('OCR_'))delete serverEnv[key];}
  const admin={username:'v2admin',password:'AdminTest1234'},operator={username:'v2operator',password:'OperatorTest1234'};
  try{
    await requireFreePort(8799);await requireFreePort(9249);
    fs.writeFileSync(config,JSON.stringify({host:'127.0.0.1',port:8799,data_dir:path.join(temp,'data'),mock:true,cookie_secure:false,model:'mock-v2',image_retention_days:90,session_idle_minutes:30}),{encoding:'utf8'});
    const init=cp.spawnSync(process.env.PYTHON||'python',['server/manage.py','init','--config',config,'--admin-username',admin.username,'--password-stdin'],{cwd:root,input:admin.password+'\n',encoding:'utf8',windowsHide:true,env:serverEnv});
    assert.equal(init.status,0,'manage.py init 失败；请先完成 v2 后端。'+(init.stderr||''));
    const faultLog=path.join(temp,'recognition.jsonl');serverEnv.OCR_E2E_FAULT_LOG=faultLog;
    const server=cp.spawn(process.env.PYTHON||'python',['web/tests/e2e-server.py','--mock','--config',config,'--port','8799'],{cwd:root,windowsHide:true,stdio:'ignore',env:serverEnv});children.push(server);
    server.on('error',e=>console.error('模拟服务启动失败：'+e.message));
    const url='http://127.0.0.1:8799';await wait(async()=>{const r=await fetch(url+'/api/health',{signal:AbortSignal.timeout(1500)});return r.ok;},'临时模拟服务');
    const binary=process.env.OCR_BROWSER||['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','C:/Program Files/Google/Chrome/Application/chrome.exe'].find(file=>fs.existsSync(file));
    assert.ok(binary,'未找到 Edge/Chrome，请设置 OCR_BROWSER');assert.equal(typeof WebSocket,'function','需要 Node 22+ 原生 WebSocket');
    const processBrowser=cp.spawn(binary,['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--remote-debugging-port=9249','--remote-allow-origins=*','--user-data-dir='+path.join(temp,'profile'),'about:blank'],{windowsHide:true,stdio:'ignore'});children.push(processBrowser);
    const target=await wait(async()=>{const r=await fetch('http://127.0.0.1:9249/json');return (await r.json()).find(t=>t.type==='page');},'浏览器调试端口');
    const socket=new WebSocket(target.webSocketDebuggerUrl);await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});browser=new Browser(socket);
    browser.handlers.set('Runtime.exceptionThrown',event=>browser.errors.push(event.exceptionDetails.text));
    browser.handlers.set('Page.javascriptDialogOpening',()=>browser.send('Page.handleJavaScriptDialog',{accept:true}));
    await browser.send('Page.enable');await browser.send('Runtime.enable');await browser.send('DOM.enable');await browser.send('Page.setDownloadBehavior',{behavior:'allow',downloadPath:path.join(temp,'downloads')});
    await browser.send('Page.addScriptToEvaluateOnNewDocument',{source:"window.__bad=[];const __f=window.fetch;window.fetch=async(u,i)=>{const r=await __f(u,i);if(r.status>=400){r.clone().text().then(b=>window.__bad.push([String(u),i&&i.method,i&&typeof i.body==='string'?i.body.slice(0,200):'',r.status,b.slice(0,200)]));}return r;};"});await browser.send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false});await browser.send('Page.navigate',{url});

    return {browser,admin,operator,temp,url,faultLog,close:async()=>{
      browser.socket.close();
      for(const child of children.reverse())if(child.exitCode===null)child.kill();
      // Only remove the directory created by this helper, after child processes exit.
      await pause(400);
      const resolved=path.resolve(temp),tempRoot=path.resolve(os.tmpdir());
      assert.ok(resolved.startsWith(tempRoot+path.sep)&&path.basename(resolved).startsWith('ocr-v2-e2e-'));
      try{fs.rmSync(temp,{recursive:true,force:true,maxRetries:3,retryDelay:100});}catch(e){console.warn('Temporary test directory retained: '+temp);}
    }};
  }catch(error){if(browser)browser.socket.close();for(const child of children.reverse())child.kill();throw error;}
}
async function loginOperator(session){
  const {browser:b,admin,operator}=session,auth=new AuthPage(b);
  await auth.login(admin.username,admin.password);await wait(async()=>!await b.visible('#authOverlay'),'admin login');
  const created=await b.request('/admin/users','POST',{username:operator.username,display_name:'测试经办',role:'operator'});
  await auth.logout();await auth.login(operator.username,created.temporary_password);
  await auth.changeForced(created.temporary_password,operator.password);
  await wait(()=>b.visible('#entrySingle'),'operator workbench');
}
module.exports={Browser,AuthPage,WorkbenchPage,wait,start,loginOperator};
