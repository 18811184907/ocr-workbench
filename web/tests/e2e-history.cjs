'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path');
const {start,wait}=require('./e2e-proto-driver.cjs');
const preset='#history [name="date_preset"]',toggle='[data-testid="history-filter-toggle"]';
const ready=async b=>/查询完成/.test(await b.text('#history .v2Status'));
// 与 core.historyRecognition 独立实现同一规则，用接口数据核对界面标签。
function expectedTag(d){
  if(d.recognition==='done')return '识别完成';
  if(d.recognition==='running')return '识别中'+(d.page_count?' '+Math.min(d.pages_done||0,d.page_count)+'/'+d.page_count:'');
  if(d.recognition==='waiting')return '待识别';
  return d.pages_failed?d.pages_failed+' 页失败':'需处理';
}
function historyRows(b,selector){
  return b.evaluate(`Array.from(document.querySelectorAll(${JSON.stringify(selector)}),r=>({
    id:Number((r.querySelector('[data-testid^="history-open-"]')||r).dataset.testid.replace(/^history-(open|card)-/,'')),
    review:r.querySelector('.hxReviewText').textContent,tag:r.querySelector('.hxTag').textContent}))`);
}
async function segment(b,value){
  await b.click('[data-testid="history-review-'+value+'"]');
  await wait(()=>ready(b),'segment '+value);
  assert.equal(await b.evaluate(`document.querySelector('[data-testid="history-review-${value}"]').getAttribute('aria-pressed')`),'true');
}
async function reviewSegments(b){
  const q=await b.evaluate(`document.querySelector('#history [name="q"]').value`);
  await b.fill('#history [name="q"]','');
  try{
    for(const [value,text] of [['reviewed','已核对'],['pending','待核对']]){
      await segment(b,value);
      const rows=await historyRows(b,'#history .hxTable tbody tr'),list=await b.request('/documents?page=1&page_size=50&review_status='+value);
      assert.ok(rows.length>0,'history rows for '+value);
      assert.equal(rows.length,list.items.length,'row count matches API '+value);
      for(const row of rows){
        const doc=list.items.find(d=>d.id===row.id);
        assert.ok(doc,'row from API '+row.id);assert.equal(row.review,text,'review text '+value);
        assert.equal(row.tag,expectedTag(doc),'recognition tag '+row.id);
      }
    }
  }finally{
    await b.fill('#history [name="q"]',q);
    await segment(b,'reviewed');
  }
}
// T26：摘要数字与接口 total 一致；1536×800、1366×768 下筛选条所有控件在同一行。
async function summaryAndRow(b){
  const q=await b.evaluate(`document.querySelector('#history [name="q"]').value`);
  await b.fill('#history [name="q"]','');
  try{
    await segment(b,'all');
    const all=await b.request('/documents?page=1&page_size=50'),pending=await b.request('/documents?page=1&page_size=1&review_status=pending');
    const rows=await historyRows(b,'#history .hxTable tbody tr');
    assert.equal(rows.length,all.items.length,'summary rows match API');
    assert.equal(await b.text('[data-testid="history-summary"]'),'共 '+all.total+' 份 · 待核对 '+pending.total+' 份','summary all');
    await segment(b,'reviewed');
    const reviewed=await b.request('/documents?page=1&page_size=1&review_status=reviewed');
    assert.equal(await b.text('[data-testid="history-summary"]'),'共 '+reviewed.total+' 份','summary reviewed');
    assert.match(await b.text('#history .hxCount'),/^第 \d+ \/ \d+ 页$/,'pager text');
    assert.equal(await b.evaluate(`getComputedStyle(document.querySelector('#history .hxTitles h1')).fontSize`),'15px','history h1 size');
    for(const [width,height] of [[1536,800],[1366,768]]){
      await b.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
      const tops=await b.evaluate(`Array.from(document.querySelectorAll('#history .hxFilters>.hxSearchRow,#history .hxSeg,#history .hxBox,#history .hxReset,#history [data-testid="history-query"]'))
        .map(e=>e.offsetTop)`);
      const admin=await b.evaluate('!!document.querySelector("#history [name=user_id]")');
      assert.equal(tops.length,admin?8:7,'filter controls '+width);
      assert.ok(tops.every(t=>t===tops[0]),'filters single row '+width+' '+tops.join(','));
    }
  }finally{
    await b.send('Emulation.setDeviceMetricsOverride',{width:1536,height:900,deviceScaleFactor:1,mobile:false});
    await b.fill('#history [name="q"]',q);
    await segment(b,'reviewed');
  }
}
async function desktopHistory(b,p){
  await p.route('history');
  await wait(()=>ready(b),'history ready');
  assert.equal(await b.visible(toggle),false,'desktop toggle hidden');
  assert.equal(await b.visible('#history .hxList'),false,'desktop card list hidden');
  await reviewSegments(b);
  await summaryAndRow(b);
  await mergeHistory(b);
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
// 契约修订 41：真实勾选两份材料，生成的文件是合法 xlsx，保存后两份都登记导出。
async function mergeHistory(b){
  const q=await b.evaluate(`document.querySelector('#history [name="q"]').value`);
  await b.fill('#history [name="q"]','');await segment(b,'all');
  try{
    const list=(await b.request('/documents?page=1&page_size=50')).items.filter(d=>['done','needs'].includes(d.recognition)).slice(0,2);
    assert.equal(list.length,2);
    await b.evaluate(`window.showSaveFilePicker=async o=>{window.__name=o.suggestedName;return {createWritable:async()=>({
      write:async v=>{window.__head=Array.from(new Uint8Array(await v.arrayBuffer()).slice(0,2)).join()},close:async()=>{}})}}`);
    for(const d of list)await b.click('[data-testid="history-pick-'+d.id+'"]');
    assert.match(await b.text('[data-testid="history-pick-bar"]'),/已选 2 份/);
    await screenshot(b,'history-merge-1536x900.png');
    await b.click('[data-testid="history-merge"]');
    await wait(async()=>await b.visible('dialog[open]')||await b.evaluate('!!window.__head'),'merge reminder or file');
    if(await b.visible('dialog[open]'))await b.clickText('dialog[open] button','确认继续');
    await wait(async()=>await b.evaluate('window.__head')==='80,75','merged workbook saved');
    assert.match(await b.evaluate('window.__name'),/^合并导出_2份_\d{8}\.xlsx$/);
    await wait(async()=>!await b.visible('[data-testid="history-pick-bar"]'),'selection cleared');
    const after=(await b.request('/documents?page=1&page_size=50')).items;
    for(const d of list)assert.equal(after.find(x=>x.id===d.id).export_count,d.export_count+1);
  }finally{
    await b.evaluate('delete window.showSaveFilePicker');
    await b.fill('#history [name="q"]',q);await segment(b,'reviewed');
  }
}
async function mobileHistory(b,width,p){
  const filter='#history .hxFilters';
  assert.equal(await b.visible('#history .hxTable'),false,'mobile table hidden '+width);
  assert.equal(await b.visible('[data-testid="history-review-all"]'),true,'segment visible while collapsed');
  assert.ok(await b.evaluate(`Array.from(document.querySelectorAll('#history .hxSegBtn,#history .hxToggle,#history .hxItem,#history [name="q"]'))
    .every(e=>e.getBoundingClientRect().height>=44)`),'mobile 44px touch targets '+width);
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
  await wait(()=>ready(b),'collapsed search submission');
  if(p&&width===390)await openCard(b,p);
}
async function openCard(b,p){
  await b.fill('#history [name="q"]','');await segment(b,'all');
  const cards=await historyRows(b,'#history .hxList .hxItem');
  assert.ok(cards.length>0,'mobile cards rendered');
  await b.click('[data-testid="history-card-'+cards[0].id+'"]');
  await wait(()=>b.visible('#workspace'),'mobile card opens material');
  await p.route('history');await wait(()=>ready(b),'back to history');
  await segment(b,'reviewed');
}
async function screenshot(b,name){
  const shot=await b.send('Page.captureScreenshot',{format:'png'});
  fs.writeFileSync(path.join(__dirname,'screenshots','proto',name),Buffer.from(shot.data,'base64'));
}
async function main(){
  const session=await start(),{browser:b,page:p}=session;
  try{
    await p.login('protoadmin','AdminTemp1234','AdminFinal1234');
    // 造两份材料：一份已核对、一份待核对，供分段按钮与卡片断言使用。
    for(const name of ['history-reviewed.png','history-pending.png']){
      const file=path.join(session.temp,name);fs.copyFileSync(path.join(__dirname,'fixtures','sample.png'),file);
      await p.importFile(file);await p.finished(name);
      if(name==='history-reviewed.png'){
        await wait(async()=>/完成/.test(await b.text('#doc-status')),'recognized '+name);
        await b.click('#confirm-review');await wait(async()=>(await p.detail(name)).review_status==='reviewed','reviewed '+name);
      }
    }
    await desktopHistory(b,p);
    for(const [width,height] of [[390,844],[360,740]]){
      await b.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:2,mobile:true});
      await mobileHistory(b,width,p);
      assert.ok(await b.evaluate('document.documentElement.scrollWidth<=innerWidth'),'history overflow '+width);
    }
    await b.send('Emulation.setDeviceMetricsOverride',{width:1536,height:900,deviceScaleFactor:1,mobile:false});
    assert.equal(await b.visible(toggle),false);assert.equal(await b.visible('[data-testid="history-query"]'),true);
    assert.deepEqual(b.errors,[]);console.log('PASS T10 desktop presets and mobile history 390/360');
  }finally{await session.close();}
}
if(require.main===module)main().catch(e=>{console.error(e.stack);process.exitCode=1;});
module.exports={desktopHistory,mobileHistory};
