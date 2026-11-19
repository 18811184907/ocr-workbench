'use strict';
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {start,wait}=require('./e2e-proto-driver.cjs');
const {modelsFlow}=require('./e2e-models.cjs');
async function main(){
  const session=await start(),{browser:b,page:p,temp}=session;
  try{
    await wait(()=>b.visible('#login-form'),'login ready');
    for(const [w,h] of [[1536,900],[1366,768]])await p.shot('login',w,h);
    await p.login('protoadmin','AdminTemp1234','AdminFinal1234');
    await modelsFlow(b,p,temp);
    await p.route('settings');await b.click('[data-testid="admin-tab-settings"]');
    await wait(()=>b.visible('[data-testid="setting-timeout_seconds"]'),'settings loaded');
    const setting='[data-testid="setting-timeout_seconds"]';await b.fill(setting,'1');await b.click('[data-testid="settings-save"]');
    await wait(()=>b.evaluate('document.querySelector("[data-testid=setting-timeout_seconds]").getAttribute("aria-invalid")==="true"||!!document.querySelector("[data-testid=setting-timeout_seconds]:invalid")'),'invalid settings rejected');
    assert.notEqual((await b.request('/admin/settings')).settings.items.find(i=>i.key==='timeout_seconds').value,1,'invalid setting must not persist');
    await b.fill(setting,'180');for(const [w,h] of [[1536,900],[1366,768]])await p.shot('settings',w,h);
    await p.logout();await p.login('protooperator','OperatorTemp1234','OperatorFinal1234');
    assert.equal(await b.visible('[data-route="settings"]'),false,'operator settings navigation hidden');
    const forbidden=await b.evaluate('(async()=>{const r=await fetch("/api/admin/settings");return r.status})()');assert.equal(forbidden,403);assert.equal(await b.visible('[data-testid=admin-tab-models]'),false);const modelsForbidden=await b.evaluate('(async()=>{const r=await fetch("/api/admin/models");return r.status})()');assert.equal(modelsForbidden,403);
    const names=['proto-main.png','blank-proto.png','long-proto.png','fail-proto.png'];
    for(const name of names)fs.copyFileSync(path.join(__dirname,'fixtures','sample.png'),path.join(temp,name));
    fs.copyFileSync(path.join(__dirname,'fixtures','three-pages.pdf'),path.join(temp,'proto-three.pdf'));
    await p.importFile(path.join(temp,names[0]));const first=await p.finished(names[0]);
    await wait(async()=>/完成/.test(await b.text('#doc-status')),'PNG complete UI');
    await p.route('home');
    for(const [w,h] of [[1536,900],[1366,768]])await p.shot('home',w,h);
    await b.click('#sample-grid button');
    await wait(async()=>/示例/.test(await b.text('#current-meta')),'sample workspace');
    await wait(async()=>{
      const rows=await b.evaluate('Array.from(document.querySelectorAll("#document-list button b"),e=>e.textContent)');
      return /示例/.test(rows[0]||'')&&rows.includes(names[0]);
    },'sample first and uploaded material both in recent list');
    const sampleName=await b.text('#current-name');
    for(const [w,h] of [[1536,900],[1366,768]])await p.shot('sample-workspace',w,h,sampleName);
    await b.clickText('#document-list button b',names[0]);
    await wait(async()=>(await b.text('#current-name'))===names[0],'reopen uploaded material after sample');
    const edited='虚构测试材料\n人工修改自动保存验证 123.00';await p.edit(edited);
    await wait(async()=>(await p.detail(names[0])).pages[0].text===edited,'saved to server');
    await b.send('Page.reload');await wait(async()=>!await b.visible('#auth-overlay')&&await b.visible('[data-route="workspace"]'),'refresh authenticated');await p.route('workspace');await wait(async()=>/proto-main/.test(await b.text('#document-list')),'refresh document list');await b.clickText('#document-list button b',names[0]);await wait(async()=>(await b.text('#current-name'))===names[0],'reopen after refresh');
    assert.equal((await p.detail(names[0])).pages[0].text,edited);
    await b.click('#recognize');await wait(async()=>/人工修改/.test(await b.text('#toast')),'manual edit rejection');
    assert.equal((await p.detail(names[0])).pages[0].text,edited,'manual text retained');
    await b.click('#reset-text');await wait(()=>b.visible('#reset-dialog'),'restore dialog');await b.click('#apply-reset');await wait(async()=>(await p.detail(names[0])).pages[0].text===first.pages[0].model_text,'restore original');
    await b.click('#confirm-review');await wait(async()=>(await p.detail(names[0])).review_status==='reviewed','review ordinary');
    await b.click('#export-txt');await wait(()=>fs.readdirSync(path.join(temp,'downloads')).some(f=>f.endsWith('.txt')),'TXT download');
    await b.click('[data-mode="json"]');await b.click('#export-txt');await wait(()=>fs.readdirSync(path.join(temp,'downloads')).some(f=>f.endsWith('.json')),'JSON download');
    const downloads=fs.readdirSync(path.join(temp,'downloads'));assert.match(fs.readFileSync(path.join(temp,'downloads',downloads.find(f=>f.endsWith('.txt'))),'utf8'),/模拟模式/);assert.doesNotThrow(()=>JSON.parse(fs.readFileSync(path.join(temp,'downloads',downloads.find(f=>f.endsWith('.json'))),'utf8')));
    await wait(async()=>(await p.detail(names[0])).export_count===2,'both export registrations');
    await b.click('#favorite-current');await wait(async()=>(await p.detail(names[0])).favorite,'favorite persisted');await b.click('#favorite-tab');await wait(async()=>/proto-main/.test(await b.text('#document-list')),'favorite list');
    await b.click('#find-doc');await b.fill('#doc-search','no-match');await wait(async()=>!/proto-main/.test(await b.text('#document-list')),'favorite search filters');await b.fill('#doc-search','');await b.click('#recent-tab');
    await b.click('#filter-doc');await wait(()=>b.visible('#list-filter'),'filter popover');await b.click('#list-filter [name="kind"][value="image"]');await b.evaluate('document.querySelector("#list-filter").requestSubmit()');
    for(const [w,h] of [[1536,900],[1366,768]])await p.shot('workspace',w,h,names[0]);
    for(const [name,status] of [['blank-proto.png','empty'],['long-proto.png','truncated']]){
      await p.importFile(path.join(temp,name));await p.finished(name,status);if(status==='empty')await p.edit('对照虚构原件补全的文字');
      await b.click('#confirm-review');await wait(()=>b.visible('#review-dialog'),'warning confirmation');assert.notEqual((await p.detail(name)).review_status,'reviewed','warning requires confirmation');await b.click('#apply-review');await wait(async()=>(await p.detail(name)).review_status==='reviewed','warning acknowledged');
    }
    await p.importFile(path.join(temp,'fail-proto.png'));await p.finished('fail-proto.png','failed');await wait(()=>b.visible('#retry'),'retry visible');await b.click('#retry');await p.finished('fail-proto.png');
    await p.importFile(path.join(temp,'proto-three.pdf'));const pdf=await p.finished('proto-three.pdf');assert.equal(pdf.pages.length,3,'PDF rendered and uploaded all pages');await wait(async()=>/完成/.test(await b.text('#doc-status')),'PDF complete UI');
    await wait(async()=>!/proto-three\.pdf/.test(await b.text('#document-list'))&&/proto-main\.png/.test(await b.text('#document-list')),'image filter excludes PDF');
    await b.click('#favorite-tab');await wait(async()=>/proto-main\.png/.test(await b.text('#document-list'))&&!/long-proto/.test(await b.text('#document-list')),'favorites exclude other files');await b.click('#recent-tab');
    await p.route('history');await wait(()=>b.visible('[data-testid="history-query"]'),'history loaded');await b.fill('#history input[name="q"]','proto-main');await b.click('[data-testid="history-query"]');await wait(()=>b.visible('[data-testid="history-open-'+first.id+'"]'),'reviewed history result');
    for(const [w,h] of [[1536,900],[1366,768]])await p.shot('history',w,h);
    await b.click('[data-testid="history-open-'+first.id+'"]');await wait(async()=>(await b.text('#current-name'))===names[0],'history opens material');
    assert.deepEqual(b.errors,[],'no uncaught exceptions or console errors');
    console.log('PASS prototype E2E: forced passwords, roles/settings errors, PNG/PDF, autosave/refresh/restore, manual-edit protection, warning review, retry, TXT/JSON, favorites/search/filter, history, 1536x900/1366x768 screenshots');
  }finally{await session.close();}
}
if(require.main===module)main().catch(e=>{console.error(e.stack);process.exitCode=1;});
module.exports={main};
