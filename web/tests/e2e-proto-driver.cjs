'use strict';
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),cp=require('node:child_process'),assert=require('node:assert/strict'),net=require('node:net');
async function wait(check,description,timeout=25000){const start=Date.now();let last;while(Date.now()-start<timeout){try{const result=await check();if(result)return result;}catch(e){last=e;}await pause(100);}throw new Error('Wait timed out: '+description+(last?' '+last.message:''));}
class Browser {
  constructor(socket){this.socket=socket;this.sequence=0;this.pending=new Map();this.handlers=new Map();this.errors=[];
    socket.onmessage=event=>{const value=JSON.parse(event.data);if(value.id){const pending=this.pending.get(value.id);if(pending){this.pending.delete(value.id);clearTimeout(pending.timer);value.error?pending.reject(new Error(value.error.message)):pending.resolve(value.result);}}else if(this.handlers.has(value.method))this.handlers.get(value.method)(value.params);};
  }
  send(method,params={}){return new Promise((resolve,reject)=>{const id=++this.sequence;const timer=setTimeout(()=>{this.pending.delete(id);reject(new Error('CDP timeout: '+method));},20000);this.pending.set(id,{resolve,reject,timer});this.socket.send(JSON.stringify({id,method,params}));});}
  async evaluate(expression){const result=await this.send('Runtime.evaluate',{expression,returnByValue:true,awaitPromise:true});if(result.exceptionDetails)throw new Error(result.exceptionDetails.text+' '+JSON.stringify(result.exceptionDetails.exception));return result.result.value;}
  visible(selector){return this.evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});return !!e&&!e.closest('[hidden]')&&e.getBoundingClientRect().width>0})()`);}
  async click(selector){await wait(()=>this.evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});return !!e&&!e.closest('[hidden]')&&e.getBoundingClientRect().width>0&&!e.disabled})()`),'enabled '+selector);return this.evaluate(`document.querySelector(${JSON.stringify(selector)}).click()`);}
  fill(selector,value){return this.evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(selector)});if(!e)throw new Error('Input missing');e.value=${JSON.stringify(value)};e.dispatchEvent(new Event('input',{bubbles:true}));e.dispatchEvent(new Event('change',{bubbles:true}))})()`);}
  text(selector){return this.evaluate(`document.querySelector(${JSON.stringify(selector)})?.textContent||''`);}
  clickText(selector,label){return this.evaluate(`(()=>{const e=Array.from(document.querySelectorAll(${JSON.stringify(selector)})).find(e=>e.textContent.trim()===${JSON.stringify(label)});if(!e)throw new Error('Control missing: '+${JSON.stringify(label)});if(e.disabled)throw new Error('Control disabled');e.click()})()`);}
  request(route,method='GET',body){return this.evaluate(`(async()=>{const r=await fetch('/api'+${JSON.stringify(route)},{method:${JSON.stringify(method)},headers:{'X-OCR-Request':'1','Content-Type':'application/json'},${body===undefined?'':`body:JSON.stringify(${JSON.stringify(body)}),`}cache:'no-store'});const b=await r.json();if(!r.ok||!b.ok)throw new Error(b.error?.code||'HTTP '+r.status);return b})()`);}
}
const root=path.resolve(__dirname,'../..'),shots=process.env.E2E_SCREENSHOTS||path.join(__dirname,'screenshots','proto');
const pause=ms=>new Promise(resolve=>setTimeout(resolve,ms));
function free(port){return new Promise((resolve,reject)=>{const probe=net.createServer();probe.once('error',()=>reject(new Error('E2E port occupied: '+port)));probe.listen(port,'127.0.0.1',()=>probe.close(resolve));});}
class ProtoPage {
  constructor(browser){this.b=browser;}
  async login(username,password,newPassword){const b=this.b;await wait(()=>b.visible('#login-form'),'login');await b.fill('#login-username',username);await b.fill('#login-password',password);await b.click('#login-submit');if(newPassword){await wait(()=>b.visible('#password-form'),'forced password change');await b.fill('#old-password',password);await b.fill('#new-password',newPassword);await b.fill('#confirm-password',newPassword);await b.click('#password-submit');}await wait(async()=>!await b.visible('#auth-overlay'),'authenticated');}
  async logout(){await this.b.click('#user-menu-btn');await this.b.click('#logout');await wait(()=>this.b.visible('#login-form'),'logout');}
  // 刷新后要等新文档登录完成：登录遮罩由脚本创建，未创建时「遮罩不可见」不代表已登录。
  async reload(){const b=this.b;await b.evaluate('window.__beforeReload=true');await b.send('Page.reload');await wait(()=>b.evaluate('!window.__beforeReload&&document.body.classList.contains("authenticated")'),'reloaded and authenticated');}
  async route(name){await this.b.click('[data-route="'+name+'"]');await wait(()=>this.b.visible('#'+name),'route '+name);}
  async importFile(file){const b=this.b,dom=await b.send('DOM.getDocument');const input=await b.send('DOM.querySelector',{nodeId:dom.root.nodeId,selector:'#file-input'});await b.send('DOM.setFileInputFiles',{nodeId:input.nodeId,files:[file]});
    // 走查用同一张图换名反复上传，会弹出重复提醒（契约修订 46），这里一律选仍然上传。
    await wait(async()=>{if(await b.visible('.choose-dialog'))await b.clickText('.choose-dialog button','仍然上传');
      return (await b.text('#current-name'))===path.basename(file);},'imported file');}
  async detail(name){const docs=await this.b.request('/documents?mine=1&page_size=100');const summary=docs.items.find(d=>d.name===name);return summary&&(await this.b.request('/documents/'+summary.id)).document;}
  async finished(name,status='done'){return wait(async()=>{const d=await this.detail(name);return d&&d.pages.length&&d.pages.every(p=>p.status===status)&&d;},'recognition '+name+' '+status,60000);}
  async edit(text){if(!await this.b.visible('#text-editor'))await this.b.click('#edit-toggle');await this.b.fill('#text-editor',text);await wait(async()=>/已保存/.test(await this.b.text('#save-hint')),'autosave');}
  async shot(name,width,height,documentName){
    const b=this.b;
    if(documentName)await wait(async()=>{
      const rows=await b.evaluate('Array.from(document.querySelectorAll("#document-list button b"),e=>e.textContent)');
      return rows.includes(documentName);
    },'rendered list before screenshot: '+documentName);
    await b.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
    await wait(()=>b.evaluate('document.fonts.status==="loaded"'),'fonts');
    if(name==='models-add')
      await b.evaluate('document.querySelector("[data-testid=model-form]").parentElement.scrollIntoView({block:"start"})');
    assert.ok(await b.evaluate('document.documentElement.scrollWidth<=innerWidth'),'horizontal overflow '+name);
    if(name==='settings'){
      assert.ok(await b.evaluate(`Array.from(document.querySelectorAll('.v2SettingRow>.btn')).every(e=>{
        const style=getComputedStyle(e);
        return style.whiteSpace==='nowrap'&&e.scrollWidth<=e.clientWidth;
      })`),'settings reset buttons fit on one line');
    }
    const image=await b.send('Page.captureScreenshot',{format:'png'});
    fs.writeFileSync(path.join(shots,name+'-'+width+'x'+height+'.png'),Buffer.from(image.data,'base64'));
  }
}
async function start(){
  await free(8801);await free(9251);fs.mkdirSync(shots,{recursive:true});
  const temp=fs.mkdtempSync(path.join(os.tmpdir(),'ocr-proto-e2e-')),children=[],url='http://127.0.0.1:8801',env={...process.env};let browser;
  for(const key of Object.keys(env))if(key.startsWith('OCR_'))delete env[key];
  const config=path.join(temp,'config.json');fs.writeFileSync(config,JSON.stringify({host:'127.0.0.1',port:8801,data_dir:path.join(temp,'data'),mock:true,min_free_disk_mb:100,seed_categories:false,
    // 显式附加配置（如 MySQL 走查）；OCR_* 环境变量仍被清除，避免本机配置混入
    ...(process.env.E2E_EXTRA_CONFIG?JSON.parse(process.env.E2E_EXTRA_CONFIG):{})}),{encoding:'utf8'});
  async function close(){if(browser){browser.send('Browser.close').catch(()=>{});await pause(600);browser.socket.close();}for(const child of children.reverse())if(child.exitCode===null)child.kill();await pause(400);const target=path.resolve(temp);assert.ok(target.startsWith(path.resolve(os.tmpdir())+path.sep)&&path.basename(target).startsWith('ocr-proto-e2e-'));try{fs.rmSync(target,{recursive:true,force:true,maxRetries:3,retryDelay:100});}catch(_){console.warn('Temporary fixture retained: '+target);}}
  try{
    let serverLog='';const server=cp.spawn(process.env.PYTHON||'python',['web/tests/e2e-proto-server.py','--mock','--config',config,'--port','8801'],{cwd:root,env,windowsHide:true,stdio:['ignore','pipe','pipe']});children.push(server);server.stdout.on('data',d=>{serverLog+=d;fs.appendFileSync(process.env.E2E_SERVER_LOG||path.join(temp,'server.log'),d);});server.stderr.on('data',d=>{serverLog+=d;fs.appendFileSync(process.env.E2E_SERVER_LOG||path.join(temp,'server.log'),d);});server.on('error',e=>{serverLog+=e.message;});
    try{await wait(async()=>{const r=await fetch(url+'/api/health',{signal:AbortSignal.timeout(1000)});return r.ok&&(await r.json()).mode==='mock';},'local mock server');}catch(e){throw new Error(e.message+' '+serverLog.slice(-1500));}
    const binary=process.env.OCR_BROWSER||['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','C:/Program Files/Google/Chrome/Application/chrome.exe'].find(f=>fs.existsSync(f));assert.ok(binary,'Edge/Chrome required');assert.equal(typeof WebSocket,'function','Node 22+ required');
    const edge=cp.spawn(binary,['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--remote-debugging-port=9251','--remote-allow-origins=*','--user-data-dir='+path.join(temp,'profile'),'about:blank'],{windowsHide:true,stdio:'ignore'});children.push(edge);
    const target=await wait(async()=>{const r=await fetch('http://127.0.0.1:9251/json');return(await r.json()).find(t=>t.type==='page');},'CDP');const socket=new WebSocket(target.webSocketDebuggerUrl);await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});browser=new Browser(socket);
    browser.handlers.set('Runtime.exceptionThrown',e=>browser.errors.push(e.exceptionDetails.text));browser.handlers.set('Runtime.consoleAPICalled',e=>{if(e.type==='error')browser.errors.push(e.args.map(a=>a.value||a.description).join(' '));});
    await browser.send('Page.enable');await browser.send('Runtime.enable');await browser.send('DOM.enable');
    // 系统“另存为”窗口无法自动操作：默认按不支持处理（普通下载），由走查中的替身单独验证。
    await browser.send('Page.addScriptToEvaluateOnNewDocument',{source:'delete Window.prototype.showSaveFilePicker;delete window.showSaveFilePicker;'});
    fs.mkdirSync(path.join(temp,'downloads'));await browser.send('Page.setDownloadBehavior',{behavior:'allow',downloadPath:path.join(temp,'downloads')});await browser.send('Emulation.setDeviceMetricsOverride',{width:1536,height:900,deviceScaleFactor:1,mobile:false});await browser.send('Page.navigate',{url});
    return{browser,page:new ProtoPage(browser),temp,url,close};
  }catch(e){await close();throw e;}
}
module.exports={start,wait};
