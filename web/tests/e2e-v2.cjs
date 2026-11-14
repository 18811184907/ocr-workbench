'use strict';
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {Browser,AuthPage,WorkbenchPage,wait,start}=require('./e2e-helpers.cjs');
const shots=path.join(__dirname,'screenshots','v2');
const pause=ms=>new Promise(r=>setTimeout(r,ms));
async function main(){
  const session=await start();const {browser,admin,operator,temp}=session;
  try{
    const auth=new AuthPage(browser),work=new WorkbenchPage(browser);
    await wait(()=>browser.visible('#loginForm'),'初始登录');
    for(const [width,height] of [[1920,1080],[1366,768],[1024,768],[390,844]])await browser.screenshot('login',width,height);
    await browser.send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false});
    await auth.login(admin.username,admin.password);await wait(async()=>!await browser.visible('#authOverlay'),'管理员登录');
    assert.ok(await browser.visible('#adminView'),'管理员可见管理入口');
    await browser.click('#adminView');
    await wait(()=>browser.visible('[data-testid="admin-create-user"]'),'账号管理');
    assert.equal(await browser.visible('.overview'),false,'管理视图隐藏概览');assert.equal(await browser.visible('#pauseQueue'),false,'管理视图隐藏暂停');assert.equal(await browser.visible('#remainingTime'),false,'管理视图隐藏预计剩余');
    await browser.fill('[data-testid="admin-new-username"]',operator.username);await browser.fill('[data-testid="admin-new-display-name"]','测试经办');await browser.fill('[data-testid="admin-new-role"]','operator');await browser.click('[data-testid="admin-create-user"]');
    const temporary=await wait(()=>browser.evaluate('document.querySelector("input[aria-label=临时密码]")?.value||null'),'一次性临时密码');
    assert.equal(temporary.length,12,'临时密码为 12 位');assert.match(await browser.text('[data-testid="admin-secret-dialog"]'),/仅显示一次/);
    await browser.click('[data-testid="admin-secret-close"]');await auth.logout();
    await auth.login(operator.username,temporary);await auth.changeForced(temporary,operator.password);
    assert.equal(await browser.visible('#adminView'),false,'经办看不到管理入口');
    const forbidden=await browser.evaluate('(async()=>{const r=await fetch("/api/admin/audit");return r.status})()');assert.equal(forbidden,403,'服务器拒绝经办审计');
    const fixture=path.join(temp,'v2-sample.png');fs.copyFileSync(path.join(__dirname,'fixtures','sample.png'),fixture);
    await work.importFile(fixture);
    await browser.click('#editToggle');await browser.fill('#editor','虚构测试材料\n金额：123.00\nV2 自动保存验证');
    await wait(async()=>{const batch=await browser.request('/batches/current');if(!batch.documents.length)return false;const detail=await browser.request('/documents/'+batch.documents[0].id);return detail.document.pages[0].text.includes('V2 自动保存验证');},'800ms 自动保存');
    const current=await browser.request('/batches/current'),documentId=current.documents[0].id;
    await browser.send('Page.reload');await wait(async()=>/v2-sample/.test(await browser.text('#docName')),'刷新恢复当前材料');
    const restored=await browser.request('/documents/'+documentId);assert.match(restored.document.pages[0].text,/V2 自动保存验证/);
    await work.confirm();await work.export();await wait(async()=>(await browser.request('/documents/'+documentId)).document.export_count>0,'导出登记');
    for(const [width,height] of [[1920,1080],[1366,768],[1024,768],[390,844]])await browser.screenshot('work',width,height);
    await browser.send('Emulation.setDeviceMetricsOverride',{width:1366,height:768,deviceScaleFactor:1,mobile:false});
    // Hold image requests before transmission so cancellation deterministically leaves browser blobs.
    await browser.evaluate(`(()=>{window.v2NativeFetch=window.fetch;window.v2Uploads=[];window.v2Hold=true;window.fetch=async function(url,init){if(window.v2Hold&&init?.method==='PUT'&&String(url).endsWith('/image'))await new Promise(resolve=>window.v2Uploads.push(resolve));return window.v2NativeFetch(url,init);};})()`);
    await browser.evaluate(`(async()=>{const data=new DataTransfer();for(let n=1;n<=3;n++){const response=await fetch('/api/pages/'+${restored.document.pages[0].id}+'/image');data.items.add(new File([await response.blob()],'v2-cancel-'+n+'.png',{type:'image/png'}));}document.querySelector('#drop').dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:data}));})()`);
    await browser.clickText('#modalActions button','合并为一份');
    await wait(()=>browser.evaluate('window.v2Uploads.length===2'),'两页等待上传');
    const uploading=(await browser.request('/batches/current')).documents.find(d=>d.name==='v2-cancel-1.png');assert.ok(uploading);
    await browser.fill('#category','业务凭证');
    await wait(async()=>(await browser.request('/documents/'+uploading.id)).document.category==='业务凭证','识别任务进行中改类别保存');
    assert.doesNotMatch(await browser.text('#saveStatus'),/冲突/,'进行中改类别不冲突');
    await browser.click('#cancel');await wait(async()=>(await browser.request('/documents/'+uploading.id)).document.pages.every(p=>p.status==='cancelled'),'取消包含 waiting 页');
    await browser.evaluate('window.v2Hold=false;window.v2Uploads.splice(0).forEach(resolve=>resolve())');
    try{await wait(async()=>!await browser.visible('#pauseQueue'),'取消上传请求收尾');}catch(e){console.log('诊断：',await browser.evaluate('JSON.stringify({held:(window.v2Uploads||[]).length,hold:window.v2Hold,pause:document.getElementById("pauseQueue").textContent,eta:document.getElementById("remainingTime").textContent,msgs:document.getElementById("messages").textContent.slice(0,300),hiddenAttr:document.getElementById("pauseQueue").hidden})'));console.log('诊断批次：',JSON.stringify((await browser.request('/batches/current')).documents.map(d=>[d.name,d.recognition,d.pages_done])));throw e;}
    await browser.click('#retry');await wait(async()=>(await browser.request('/documents/'+uploading.id)).document.pages.every(p=>p.status==='done'),'取消后重试恢复上传',60000);
    assert.doesNotMatch(await browser.text('#messages'),/上传失败.*冲突/,'取消的 409 不计上传失败');
    await browser.evaluate('window.fetch=window.v2NativeFetch');
    await wait(async()=>/完成/.test(await browser.text('#docStatus')),'恢复上传后界面完成');await work.confirm();
    // A blank mock page remains empty in server status after a manual text supplement and refresh.
    const blank=path.join(temp,'blank-v2.png');fs.copyFileSync(fixture,blank);await browser.click('#import');
    const importDOM=await browser.send('DOM.getDocument'),importInput=await browser.send('DOM.querySelector',{nodeId:importDOM.root.nodeId,selector:'#files'});await browser.send('DOM.setFileInputFiles',{nodeId:importInput.nodeId,files:[blank]});
    const emptyDoc=await wait(async()=>{const batch=await browser.request('/batches/current');const d=batch.documents.find(x=>x.name==='blank-v2.png');return d&&(await browser.request('/documents/'+d.id)).document.pages[0].status==='empty'&&d;},'空结果页面',60000);
    await wait(async()=>/空结果/.test(await browser.text('#pageStatus')),'空结果显示');await browser.click('#editToggle');await browser.fill('#editor','已对照虚构原件人工补全文字');
    await wait(async()=>(await browser.request('/documents/'+emptyDoc.id)).document.pages[0].text.includes('人工补全'),'补全文本保存');
    await browser.send('Page.reload');await wait(()=>browser.visible('#fileList .fileSelect'),'刷新恢复列表');
    await browser.clickText('#fileList .fileSelect','blank-v2.png');await work.confirm();
    assert.equal((await browser.request('/documents/'+emptyDoc.id)).document.review_status,'reviewed','刷新后补全空结果可核对');
    await work.closeBatch();await browser.click('#historyView');
    assert.equal(await browser.visible('.overview'),false,'历史视图隐藏概览');assert.equal(await browser.visible('#pauseQueue'),false,'历史视图隐藏暂停');assert.equal(await browser.visible('#remainingTime'),false,'历史视图隐藏预计剩余');
    await wait(()=>browser.visible('[data-testid="history-query"]'),'历史查询');await browser.fill('[data-testid="history-name"]','v2-sample');await browser.click('[data-testid="history-query"]');
    await wait(async()=>/v2-sample/.test(await browser.text('[data-testid="history-table"]')),'历史材料');await browser.click('[data-testid="history-open-'+documentId+'"]');
    await wait(async()=>/只读/.test(await browser.text('#docStatus'))||/只读/.test(await browser.text('#readOnlyNotice')),'历史只读详情');
    assert.ok(await browser.evaluate('document.querySelector("#editor").readOnly'),'只读文本');assert.ok(await browser.evaluate('document.querySelector("#category").disabled'),'只读类别');assert.ok(await browser.evaluate('document.querySelector("#confirm").disabled'),'只读核对');
    assert.ok(await browser.evaluate('document.querySelector("#import").disabled'),'历史详情禁止导入按钮');
    const documentsBefore=(await browser.request('/batches/current')).documents.length;
    await browser.evaluate(`(()=>{const data=new DataTransfer();data.items.add(new File([new Uint8Array([137,80,78,71,13,10,26,10])],'forbidden.png',{type:'image/png'}));document.querySelector('#drop').dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:data}));document.dispatchEvent(new ClipboardEvent('paste',{bubbles:true,cancelable:true,clipboardData:data}));})()`);
    await pause(1200);assert.equal((await browser.request('/batches/current')).documents.length,documentsBefore,'历史详情拖放粘贴无效');
    const before=(await browser.request('/documents/'+documentId)).document.export_count;await work.export();await wait(async()=>(await browser.request('/documents/'+documentId)).document.export_count===before+1,'历史导出登记');
    await auth.logout();await auth.login(admin.username,admin.password);await wait(async()=>!await browser.visible('#authOverlay'),'管理员再登录');await browser.click('#adminView');
    await browser.click('[data-testid="admin-tab-audit"]');await browser.fill('[data-testid="admin-audit-document"]',String(documentId));await browser.click('[data-testid="admin-audit-query"]');
    await wait(async()=>/导出/.test(await browser.text('[data-testid="admin-audit-table"]')),'审计显示中文动作');
    assert.equal(await browser.evaluate(`Array.from(document.querySelectorAll('[data-testid="admin-audit-table"] tr')).every(row=>!row.lastElementChild.textContent.includes('{'))`),true,'审计详情不含原始 JSON');
    const audit=await browser.request('/admin/audit?document_id='+documentId+'&page_size=100');
    for(const action of ['document_create','page_upload','recognize_done','text_edit','review_confirm','export'])assert.ok(audit.items.some(item=>item.action===action),'审计缺少动作 '+action);
    for(const [width,height] of [[1920,1080],[1366,768],[1024,768],[390,844]])await browser.screenshot('admin',width,height);
    assert.deepEqual(browser.errors,[],'浏览器未捕获异常');
    console.log('通过：登录、强制改密、账号创建、经办导入与保存、刷新恢复、核对导出、结束作业、历史只读、审计、角色入口和四种分辨率截图');
  }finally{
    await session.close();
  }
}
if(require.main===module)main().catch(error=>{console.error(error.message);process.exitCode=1;});
module.exports={Browser,AuthPage,WorkbenchPage,wait};
