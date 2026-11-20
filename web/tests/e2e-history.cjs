'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {start,wait}=require('./e2e-proto-driver.cjs');
const preset='#history [name="date_preset"]',toggle='[data-testid="history-filter-toggle"]';
async function desktopHistory(b,p){
  await p.route('history');
  await wait(async()=>/查询完成/.test(await b.text('#history .v2Status')),'history ready');
  assert.equal(await b.visible(toggle),false,'desktop toggle hidden');
  await b.evaluate(`window.historyRequests=[];window.historyFetch=window.fetch;
    window.fetch=function(url,options){if(String(url).includes('/documents?'))window.historyRequests.push(String(url));
      return window.historyFetch.call(this,url,options)};`);
  try{
    await b.fill(preset,'7d');
    const expected=await b.evaluate(`(()=>{const d=new Date(),end=new Date(d.getFullYear(),d.getMonth(),d.getDate());
      const start=new Date(end);start.setDate(start.getDate()-6);
      const fmt=d=>[d.getFullYear(),String(d.getMonth()+1).padStart(2,'0'),String(d.getDate()).padStart(2,'0')].join('-');
      return {from:fmt(start),to:fmt(end)}})()`);
    await b.click('[data-testid="history-query"]');
    await wait(()=>b.evaluate('window.historyRequests.length>0'),'history request');
    const url=new URL(await b.evaluate('window.historyRequests.at(-1)'), 'http://localhost');
    assert.equal(url.searchParams.get('from'),expected.from);assert.equal(url.searchParams.get('to'),expected.to);
    await b.fill(preset,'custom');
    for(const name of ['from','to'])assert.equal(await b.visible('#history [name="'+name+'"]'),true);
  }finally{
    await b.evaluate('window.fetch=window.historyFetch;delete window.historyFetch;delete window.historyRequests');
    await b.fill(preset,'all');
  }
}
async function mobileHistory(b,width){
  const filter='#history .v2Filters';
  assert.equal(await b.visible('#history [name="category"]'),false,'filters initially collapsed');
  assert.equal(await b.visible(toggle),true);
  assert.equal(await b.evaluate(`getComputedStyle(document.querySelector('#history [name="q"]')).fontSize`),'14px');
  if(width===390)await screenshot(b,'history-mobile-390.png');
  await b.click(toggle);
  assert.equal(await b.visible('#history [name="category"]'),true,'filters expanded');
  await b.fill(preset,'custom');
  assert.ok(await b.evaluate(`(()=>{const card=document.querySelector('${filter}').getBoundingClientRect();
    return ['from','to'].every(name=>{const e=document.querySelector('#history [name="'+name+'"]');
      const r=e.getBoundingClientRect();return r.width>0&&r.right<=card.right&&r.left>=card.left&&
        getComputedStyle(e).fontSize==='14px'})})()`),'custom dates fit card '+width);
  if(width===390)await screenshot(b,'history-mobile-filters-390.png');
  await b.fill('#history [name="from"]','2026-11-01');
  assert.equal(await b.text(toggle),'筛选 · 1');
  await b.fill('#history [name="category"]','合同');
  assert.equal(await b.text(toggle),'筛选 · 2');
  await b.fill(preset,'all');await b.fill('#history [name="category"]','');
  assert.equal(await b.evaluate(`document.querySelector('#history [name="from"]').value`),'');
  await b.click(toggle);
  assert.equal(await b.visible('[data-testid="history-query"]'),false,'filters collapse again');
  await b.evaluate(`(()=>{window.historySubmitted=false;const input=document.querySelector('#history [name="q"]');
    input.form.addEventListener('submit',()=>{window.historySubmitted=true},{once:true});input.focus()})()`);
  await b.send('Input.dispatchKeyEvent',{type:'keyDown',key:'Enter',code:'Enter',windowsVirtualKeyCode:13,text:'\r'});
  await b.send('Input.dispatchKeyEvent',{type:'keyUp',key:'Enter',code:'Enter',windowsVirtualKeyCode:13});
  await wait(()=>b.evaluate('window.historySubmitted'),'Enter submits collapsed search');
  await wait(async()=>/查询完成/.test(await b.text('#history .v2Status')),'collapsed search submission');
}
async function screenshot(b,name){
  const shot=await b.send('Page.captureScreenshot',{format:'png'});
  fs.writeFileSync(path.join(__dirname,'screenshots','proto',name),Buffer.from(shot.data,'base64'));
}
async function main(){
  const session=await start(),{browser:b,page:p}=session;
  try{
    await p.login('protoadmin','AdminTemp1234','AdminFinal1234');
    await desktopHistory(b,p);
    for(const [width,height] of [[390,844],[360,740]]){
      await b.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:2,mobile:true});
      await mobileHistory(b,width);
      assert.ok(await b.evaluate('document.documentElement.scrollWidth<=innerWidth'),'history overflow '+width);
    }
    await b.send('Emulation.setDeviceMetricsOverride',{width:1536,height:900,deviceScaleFactor:1,mobile:false});
    assert.equal(await b.visible(toggle),false);assert.equal(await b.visible('[data-testid="history-query"]'),true);
    assert.deepEqual(b.errors,[]);console.log('PASS T10 desktop presets and mobile history 390/360');
  }finally{await session.close();}
}
if(require.main===module)main().catch(e=>{console.error(e.stack);process.exitCode=1;});
module.exports={desktopHistory,mobileHistory};
