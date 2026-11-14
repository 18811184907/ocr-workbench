'use strict';
// Frontend-only browser smoke: the HTTP server below implements a fictional v2 API.
// It never starts the Python backend or connects to an upstream model.
const fs=require('node:fs'),path=require('node:path'),os=require('node:os'),http=require('node:http'),net=require('node:net');
const cp=require('node:child_process'),assert=require('node:assert/strict');
const {Browser,AuthPage,wait}=require('./e2e-v2.cjs');
const web=path.resolve(__dirname,'..'),screenshots=path.join(__dirname,'screenshots','v2-frontend');
const sizes=[[1920,1080],[1366,768],[1024,768],[390,844]];
const copy=value=>JSON.parse(JSON.stringify(value));
function documentFixture(id,closed){
 const original='虚构转账凭证\n付款人：测试甲\n金额：120.00';
 return {id,batch_id:closed?7:8,name:closed?'虚构已结束材料.pdf':'虚构恢复材料.pdf',category:'业务凭证',page_count:2,review_status:'reviewed',recognition:'done',pages_done:2,pages_failed:0,export_count:0,created_at:'2026-11-13T08:00:00+08:00',updated_at:'2026-11-13T09:00:00+08:00',version:3,image_purged:false,editable:!closed,username:'smokeadmin',display_name:'测试管理员',batch_status:closed?'closed':'open',
  fields:[{key:'payer',label:'付款人',value:'测试甲',type:'name',source:'manual',status:'ok',page:0}],checklist:[],
  pages:[{id:id*10+1,page_no:1,status:'done',text:original.replace('120.00','125.00'),model_text:original,model_text_changed:true,finish_reason:'stop',latency_ms:50,error_code:null,error_message:null,attempts:1,version:2,image_url:'/api/pages/'+(id*10+1)+'/image',image_purged:false},{id:id*10+2,page_no:2,status:'done',text:'虚构第二页\n用途：测试核对',model_text:'虚构第二页\n用途：测试核对',model_text_changed:false,finish_reason:'stop',latency_ms:50,error_code:null,error_message:null,attempts:1,version:1,image_url:'/api/pages/'+(id*10+2)+'/image',image_purged:false}]};
}
function mockServer(){
 const state={user:null,documents:[documentFixture(11,false),documentFixture(22,true)],calls:[],unexpected:[],audit:[]};
 const settingItems=require('./settings-fixture.cjs')();
 const settings={image_retention_days:90,session_idle_minutes:30,limits:{max_image_bytes:15728640,max_pages:100,max_file_bytes:52428800,pdf_long_edge:2000,image_long_edge:2560,password_min_length:8,password_require_mix:true}};
 const users=[{id:1,username:'smokeadmin',display_name:'测试管理员',role:'admin',disabled:false,must_change_password:false},{id:2,username:'smokeoperator',display_name:'测试经办',role:'operator',disabled:false,must_change_password:false}];
 const image=fs.readFileSync(path.join(__dirname,'fixtures','sample.png'));
 function json(res,status,value){res.writeHead(status,{'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});res.end(JSON.stringify(value));}
 function failure(res,status,code,message){json(res,status,{ok:false,error:{code,message,retryable:false}});}
 function summary(d){const result=copy(d);delete result.pages;delete result.fields;delete result.checklist;return result;}
 const server=http.createServer(async(req,res)=>{
  const url=new URL(req.url,'http://localhost'),route=url.pathname;
  try{
   if(!route.startsWith('/api/')){
    const target=path.resolve(web,'.'+decodeURIComponent(route==='/'?'/index.html':route));
    if(!target.startsWith(web+path.sep)||!fs.existsSync(target)||!fs.statSync(target).isFile()){res.writeHead(404);res.end();return;}
    const type={'.html':'text/html; charset=utf-8','.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.png':'image/png','.svg':'image/svg+xml','.woff':'font/woff','.woff2':'font/woff2','.ttf':'font/ttf','.ico':'image/x-icon'}[path.extname(target)]||'application/octet-stream';
    res.writeHead(200,{'Content-Type':type,'X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; worker-src 'self' blob:"});fs.createReadStream(target).pipe(res);return;
   }
   state.calls.push({method:req.method,route});
   if(!['GET','HEAD'].includes(req.method)&&req.headers['x-ocr-request']!=='1'){failure(res,403,'CSRF','请求校验失败');return;}
   let body='';for await(const chunk of req)body+=chunk.toString('utf8');const data=body?JSON.parse(body):{};
   if(route==='/api/health'){json(res,200,{ok:true,version:'2.0-smoke',mode:'mock'});return;}
   if(route==='/api/auth/login'){
    const user=users.find(item=>item.username===data.username);if(!user||data.password!=='SmokeTest1234'){failure(res,401,'BAD_CREDENTIALS','用户名或密码错误');return;}
    state.user=copy(user);res.setHeader('Set-Cookie','ocr_sid=frontend-smoke; HttpOnly; SameSite=Strict; Path=/');json(res,200,{ok:true,user:state.user});return;
   }
   if(!state.user){failure(res,401,'UNAUTHORIZED','请重新登录');return;}
   if(route==='/api/auth/me'){json(res,200,{ok:true,user:state.user,settings});return;}
   if(route==='/api/auth/logout'){state.user=null;json(res,200,{ok:true});return;}
   if(route==='/api/auth/password'){state.user.must_change_password=false;json(res,200,{ok:true});return;}
   if(route.startsWith('/api/admin/')&&state.user.role!=='admin'){failure(res,403,'FORBIDDEN','没有管理权限');return;}
   if(route==='/api/batches/current'){json(res,200,{ok:true,batch:{id:8,status:'open',created_at:'2026-11-13T08:00:00+08:00'},documents:state.documents.filter(d=>d.editable).map(summary)});return;}
   if(route==='/api/documents'){const q=url.searchParams.get('q')||'';const items=state.documents.filter(d=>d.name.includes(q)).map(summary);json(res,200,{ok:true,items,total:items.length,page:1,page_size:20});return;}
   let match=route.match(/^\/api\/documents\/(\d+)$/);
   if(match){const d=state.documents.find(item=>item.id===Number(match[1]));if(!d){failure(res,404,'NOT_FOUND','材料不存在');return;}if(req.method==='PUT'){if(data.version!==d.version){json(res,409,{ok:false,error:{code:'CONFLICT',message:'保存冲突'},document:d});return;}Object.assign(d,data,{version:d.version+1});}json(res,200,{ok:true,document:copy(d)});return;}
   match=route.match(/^\/api\/documents\/(\d+)\/export$/);
   if(match){const d=state.documents.find(item=>item.id===Number(match[1]));d.export_count++;state.audit.push({id:state.audit.length+1,time:'2026-11-13T10:00:00+08:00',username:state.user.username,action:'export',document_id:d.id,page_no:null,ip:'127.0.0.1',detail:{format:data.format,masked:data.masked}});json(res,200,{ok:true});return;}
   if(/^\/api\/pages\/\d+\/image$/.test(route)){res.writeHead(200,{'Content-Type':'image/png','Cache-Control':'private, no-store'});res.end(image);return;}
   if(route==='/api/admin/users'){json(res,200,{ok:true,items:users});return;}
   if(route==='/api/admin/audit'){json(res,200,{ok:true,items:state.audit,total:state.audit.length,page:1,page_size:20});return;}
   if(route==='/api/admin/settings/test-model'){json(res,200,{ok:true,result:{passed:true,latency_ms:0}});return;}
   if(route==='/api/admin/settings'){if(req.method==='PUT'){const body=data;for(const item of settingItems){if((body.reset||[]).includes(item.key)){item.value=item.default;item.source='default';}else if(Object.prototype.hasOwnProperty.call(body.values||{},item.key)){item.value=item.key==='api_key'?null:body.values[item.key];item.source='ui';}}}json(res,200,{ok:true,settings:{items:settingItems,mode:'mock',upstream_configured:true}});return;}
   if(route==='/api/admin/stats'){json(res,200,{ok:true,users:2,documents_total:2,documents_today:2,pages_today:4,queue_depth:0,recognizing:0,failed_today:0,disk:{db_bytes:4096,images_bytes:image.length,free_bytes:1073741824},model:{mode:'mock',model:'frontend-smoke',upstream_configured:false,last_ok_at:'2026-11-13T10:00:00+08:00',last_error:null}});return;}
   state.unexpected.push(req.method+' '+route);failure(res,404,'NOT_FOUND','测试替身未配置该请求');
  }catch(error){state.unexpected.push(req.method+' '+route+': '+error.message);failure(res,500,'INTERNAL','测试替身处理失败');}
 });
 return {server,state};
}
async function freePort(){return new Promise((resolve,reject)=>{const probe=net.createServer();probe.once('error',reject);probe.listen(0,'127.0.0.1',()=>{const port=probe.address().port;probe.close(()=>resolve(port));});});}
async function capture(browser,name,width,height){
 await browser.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
 await wait(()=>browser.evaluate('document.fonts.status==="loaded"'),'字体加载');
 await browser.evaluate('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))');
 const bounds=await browser.evaluate('({width:document.documentElement.scrollWidth,height:document.documentElement.scrollHeight})');
 if(width>=1024)assert.ok(bounds.width<=width&&bounds.height<=height,name+' 存在整体滚动 '+JSON.stringify(bounds));
 const result=await browser.send('Page.captureScreenshot',{format:'png'});fs.writeFileSync(path.join(screenshots,name+'-'+width+'x'+height+'.png'),Buffer.from(result.data,'base64'));
}
async function main(){
 const {server,state}=mockServer(),profile=fs.mkdtempSync(path.join(os.tmpdir(),'ocr-frontend-smoke-'));let child,browser,browserLog='';
 try{
  assert.equal(typeof WebSocket,'function','需要支持原生 WebSocket 的 Node');
  const binary=process.env.OCR_BROWSER||['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe','C:/Program Files/Google/Chrome/Application/chrome.exe'].find(fs.existsSync);assert.ok(binary,'未找到 Edge/Chrome');
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));const origin='http://127.0.0.1:'+server.address().port,debugPort=await freePort();
  fs.mkdirSync(screenshots,{recursive:true});
  child=cp.spawn(binary,['--headless=new','--disable-gpu','--no-first-run','--no-default-browser-check','--remote-debugging-port='+debugPort,'--remote-allow-origins=*','--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:['ignore','ignore','pipe']});
  child.stderr.on('data',value=>{browserLog=(browserLog+value.toString()).slice(-2500);});
  let launchError;child.on('error',error=>launchError=error);
  const target=await wait(async()=>{if(launchError)throw launchError;const response=await fetch('http://127.0.0.1:'+debugPort+'/json',{signal:AbortSignal.timeout(1500)});return (await response.json()).find(item=>item.type==='page');},'浏览器启动');
  const socket=new WebSocket(target.webSocketDebuggerUrl);await new Promise((resolve,reject)=>{socket.onopen=resolve;socket.onerror=reject;});browser=new Browser(socket);
  socket.onclose=()=>{for(const item of browser.pending.values()){clearTimeout(item.timer);item.reject(new Error('浏览器调试连接关闭'));}browser.pending.clear();};
  browser.handlers.set('Runtime.exceptionThrown',event=>browser.errors.push(event.exceptionDetails.text+' '+(event.exceptionDetails.exception&&event.exceptionDetails.exception.description||'')));
  browser.handlers.set('Page.javascriptDialogOpening',()=>browser.send('Page.handleJavaScriptDialog',{accept:true}));
  for(const domain of ['Page','Runtime','DOM'])await browser.send(domain+'.enable');await browser.send('Page.setDownloadBehavior',{behavior:'allow',downloadPath:path.join(profile,'downloads')});
  await browser.send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false});await browser.send('Page.navigate',{url:origin});
  const auth=new AuthPage(browser);await wait(()=>browser.visible('#loginForm'),'登录页');
  for(const [width,height] of sizes)await capture(browser,'login',width,height);
  await browser.send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false});await auth.login('smokeadmin','SmokeTest1234');
  await wait(async()=>/虚构恢复材料/.test(await browser.text('#docName')),'恢复服务器材料');
  await wait(()=>browser.evaluate('document.querySelectorAll("#pages button").length===2'),'恢复两页');
  await browser.click('#tabFields');await wait(async()=>/测试甲/.test(await browser.evaluate('Array.from(document.querySelectorAll("#fieldsPanel input")).map(e=>e.value).join(" ")')),'恢复字段');
  await browser.click('#tabDiff');await wait(async()=>/120\.00/.test(await browser.text('#diffPanel'))&&/125\.00/.test(await browser.text('#diffPanel')),'修改对照保留模型原文');
  await browser.click('#tabPage');for(const [width,height] of sizes)await capture(browser,'work',width,height);
  await browser.send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false});await browser.send('Page.reload');await wait(async()=>/虚构恢复材料/.test(await browser.text('#docName')),'刷新恢复');
  await browser.click('#historyView');await wait(()=>browser.visible('[data-testid="history-query"]'),'历史查询');await browser.fill('[data-testid="history-name"]','已结束');await browser.click('[data-testid="history-query"]');await wait(()=>browser.visible('[data-testid="history-open-22"]'),'历史查询结果');await browser.click('[data-testid="history-open-22"]');
  await wait(()=>browser.visible('#readOnlyNotice'),'只读详情');assert.match(await browser.text('#readOnlyNotice'),/只读/);
  for(const selector of ['#category','#confirm','#retry','#restore'])assert.equal(await browser.evaluate('document.querySelector('+JSON.stringify(selector)+').disabled'),true,selector+' 必须禁用');
  assert.equal(await browser.evaluate('document.querySelector("#editor").readOnly'),true);
  await browser.click('#tabFields');assert.equal(await browser.evaluate('Array.from(document.querySelectorAll("#fieldsPanel input")).every(e=>e.disabled)'),true);
  await browser.click('#tabDiff');assert.match(await browser.text('#diffPanel'),/120\.00/);
  await browser.click('#export');await browser.click('#exportMenu [data-format="txt"]');await wait(()=>state.documents.find(d=>d.id===22).export_count===1,'只读导出登记');
  await capture(browser,'history-detail',1366,768);await browser.click('#adminView');await wait(()=>browser.visible('[data-testid="admin-create-user"]'),'管理账号');assert.match(await browser.text('#adminPane'),/测试管理员/);
  await browser.click('[data-testid="admin-tab-audit"]');await wait(async()=>/导出/.test(await browser.text('[data-testid="admin-audit-table"]')),'管理员中文审计动作');
  await browser.click('[data-testid="admin-tab-settings"]');await wait(()=>browser.evaluate('document.querySelector("#adminPane input[name=image_retention_days]")?.value==="90"'),'管理设置');
  await browser.click('[data-testid="admin-tab-stats"]');await wait(async()=>/今日材料/.test(await browser.text('#adminPane')),'运行状态卡片');for(const [width,height] of sizes)await capture(browser,'admin',width,height);
  await browser.send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false});await auth.logout();await auth.login('smokeoperator','SmokeTest1234');await wait(async()=>!await browser.visible('#authOverlay'),'经办登录');assert.equal(await browser.visible('#adminView'),false,'经办管理入口隐藏');
  assert.deepEqual(state.unexpected,[],'前端发出了测试服务未配置的请求');assert.deepEqual(browser.errors,[],'浏览器异常');
  console.log('通过：真实页面登录、服务器两页恢复、字段与修改对照、刷新恢复、历史只读与导出登记、管理四页、角色入口、四种分辨率截图。');
 }catch(error){if(browserLog)error.message+='\nBrowser diagnostics:\n'+browserLog;throw error;}finally{
  if(browser)browser.socket.close();if(child&&child.exitCode===null){child.kill();await Promise.race([new Promise(resolve=>child.once('exit',resolve)),new Promise(resolve=>setTimeout(resolve,2000))]);}if(child&&child.stderr)child.stderr.destroy();
  server.closeAllConnections();await new Promise(resolve=>server.close(resolve));
  const resolved=path.resolve(profile),temporary=path.resolve(os.tmpdir());assert.ok(resolved.startsWith(temporary+path.sep)&&path.basename(resolved).startsWith('ocr-frontend-smoke-'));
  try{fs.rmSync(resolved,{recursive:true,force:true,maxRetries:2,retryDelay:100});}catch(error){console.warn('临时浏览器目录待退出后清理：'+resolved);}
 }
}
if(require.main===module)main().catch(error=>{console.error(error.stack||error.message);process.exitCode=1;});
module.exports={mockServer,documentFixture};
