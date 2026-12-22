'use strict';
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {start,wait}=require('./e2e-proto-driver.cjs');
const {modelsFlow}=require('./e2e-models.cjs');
const {mobileFlow,mobileLoginFlow}=require('./e2e-mobile.cjs');
const {desktopHistory}=require('./e2e-history.cjs');
async function sourceLocateFlow(b,p,temp){
  const name='proto-ground-source-locate.png';
  const data=await b.evaluate(`(()=>{const c=document.createElement('canvas');c.width=800;c.height=1600;
    const x=c.getContext('2d');x.fillStyle='white';x.fillRect(0,0,800,1600);x.fillStyle='black';
    x.font='26px sans-serif';for(let n=0;n<8;n++)x.fillText('Paragraph '+n+' example source text',60,100+n*180);
    return c.toDataURL('image/png').split(',')[1]})()`);
  const file=path.join(temp,name);fs.writeFileSync(file,Buffer.from(data,'base64'));
  await p.importFile(file);await p.finished(name);
  await wait(()=>b.evaluate(`document.querySelectorAll('#parsed-text .result-block').length>=2&&
    !!document.querySelector('.source-image-frame img')?.naturalWidth`),'location ready');
  await b.click('#parsed-text .result-block');
  await wait(()=>b.visible('.source-highlight'),'first source highlight');
  assert.equal(await b.evaluate(`document.querySelector('.source-highlight').classList.contains('exact')`),true);
  assert.equal(await b.evaluate(`document.querySelector('.source-highlight').textContent`),'');
  const first=await b.evaluate(`parseFloat(document.querySelector('.source-highlight').style.top)`);
  await b.click('#parsed-text .result-block:nth-child(2)');
  await wait(()=>b.evaluate(`parseFloat(document.querySelector('.source-highlight')?.style.top)>${first}`),'clicked second block');
  await b.evaluate(`(()=>{const c=document.querySelectorAll('#parsed-text .result-block')[1];
    c.focus();c.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true}))})()`);
  await wait(()=>b.evaluate(`parseFloat(document.querySelector('.source-highlight')?.style.top)>${first}`),'second source highlight');
  assert.ok(await b.evaluate(`(()=>{const f=document.querySelector('.source-image-frame').getBoundingClientRect(),
    r=document.querySelector('.source-highlight').getBoundingClientRect();
    return r.width>0&&r.height>0&&r.left>=f.left-1&&r.right<=f.right+1&&r.top>=f.top-1&&r.bottom<=f.bottom+1})()`));
  // 框按块的实际宽度绘制（不再整宽），缩放后框相对页图的比例应保持不变。
  const ratio=`(()=>{const f=document.querySelector('.source-image-frame').getBoundingClientRect(),
    r=document.querySelector('.source-highlight').getBoundingClientRect();return [(r.left-f.left)/f.width,r.width/f.width]})()`;
  const before=await b.evaluate(ratio);
  await b.click('#zoom-in');
  const after=await b.evaluate(ratio);
  assert.ok(Math.abs(before[0]-after[0])<.01&&Math.abs(before[1]-after[1])<.01,'highlight keeps its relative box after zoom');
  // 放大到 400% 后按住鼠标拖动原件：视野跟着移动，松手不触发点击定位。
  for(let i=0;i<12;i++) if(!(await b.evaluate(`document.querySelector('#zoom-in').disabled`))) await b.click('#zoom-in');
  assert.equal(await b.text('#zoom-label'),'400%');
  const selected=await b.evaluate(`document.querySelector('.source-selected')?.dataset.blockIndex`);
  const start=JSON.parse(await b.evaluate(`(()=>{const s=document.querySelector('#original-stage'),r=s.getBoundingClientRect();
    return JSON.stringify({x:r.left+r.width/2,y:r.top+r.height/2,left:s.scrollLeft,top:s.scrollTop})})()`));
  const mouse=(type,x,y,extra)=>b.send('Input.dispatchMouseEvent',Object.assign({type,x,y,button:'left',clickCount:1},extra));
  await mouse('mousePressed',start.x,start.y,{buttons:1});
  for(let k=1;k<=5;k++) await mouse('mouseMoved',start.x-k*24,start.y-k*24,{buttons:1});
  await mouse('mouseReleased',start.x-120,start.y-120);
  const moved=JSON.parse(await b.evaluate(`JSON.stringify({left:document.querySelector('#original-stage').scrollLeft,
    top:document.querySelector('#original-stage').scrollTop,dragging:document.querySelector('#original-stage').classList.contains('is-dragging')})`));
  assert.ok(moved.left-start.left>100&&moved.top-start.top>100,'drag pans the zoomed source '+JSON.stringify([start,moved]));
  assert.equal(moved.dragging,false);
  assert.equal(await b.evaluate(`document.querySelector('.source-selected')?.dataset.blockIndex`),selected,'drag does not locate');
  await b.send('Input.dispatchMouseEvent',{type:'mouseWheel',x:start.x,y:start.y,deltaX:0,deltaY:120,modifiers:2});
  await wait(async()=>(await b.text('#zoom-label'))==='364%','ctrl+wheel zooms out around the pointer');
  await b.click('#zoom-reset');
  await b.evaluate(`(()=>{const i=document.querySelector('.source-image-frame img'),r=i.getBoundingClientRect();
    i.dispatchEvent(new MouseEvent('click',{clientX:r.left+r.width/2,clientY:r.top+r.height*.5,bubbles:true}))})()`);
  assert.ok(await b.evaluate(`Number(document.querySelector('.source-selected').dataset.blockIndex)>0`));
  await wait(()=>b.evaluate(`(()=>{const a=document.querySelector('#original-stage').getBoundingClientRect(),
    r=document.querySelector('.source-highlight').getBoundingClientRect();return r.top<a.bottom&&r.bottom>a.top})()`),'highlight in source viewport');
  await p.shot('source-locate',1536,900,name);
  await b.click('#edit-toggle');assert.equal(await b.visible('.source-highlight'),false);
  await b.click('#edit-toggle');
  await b.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:false});
  await b.click('#mobile-text');await b.click('#parsed-text .result-block');
  assert.equal(await b.evaluate(`document.querySelector('#work-detail').dataset.mobilePane`),'original');
  assert.equal(await b.visible('.source-highlight'),true);
  await b.send('Emulation.setDeviceMetricsOverride',{width:1536,height:900,deviceScaleFactor:1,mobile:false});
  const ordinary='proto-source-ordinary.png';
  const ordinaryFile=path.join(temp,ordinary);fs.writeFileSync(ordinaryFile,Buffer.from(data,'base64'));
  await p.importFile(ordinaryFile);await p.finished(ordinary);
  await b.click('#parsed-text .result-block');
  assert.equal(await b.visible('.source-highlight'),false);
  assert.equal(await b.evaluate(`document.querySelectorAll('#parsed-text .source-locatable').length`),0);
  await b.evaluate(`(()=>{const i=document.querySelector('.source-image-frame img'),r=i.getBoundingClientRect();
    i.dispatchEvent(new MouseEvent('click',{clientX:r.left+r.width/2,clientY:r.top+r.height/2,bubbles:true}))})()`);
  assert.equal(await b.visible('.source-highlight'),false);
}
async function resultViewFlow(b,p,temp){
  const name='proto-table.png';
  fs.copyFileSync(path.join(__dirname,'fixtures','sample.png'),path.join(temp,name));
  await p.importFile(path.join(temp,name));await p.finished(name);
  await wait(()=>b.visible('#parsed-text table'),'table result rendered');
  assert.equal(await b.evaluate('document.querySelectorAll("#parsed-text table tr").length'),3);
  const rect=await b.evaluate(`(()=>{const e=document.querySelector('#parsed-text .result-table');
    e.scrollIntoView({block:'nearest'});const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+15}})()`);
  await b.send('Input.dispatchMouseEvent',{type:'mouseMoved',...rect});
  await wait(()=>b.evaluate(`getComputedStyle(document.querySelector('#parsed-text .result-table .result-block-actions')).opacity==='1'`),'block hover');
  assert.equal(await b.text('#parsed-text .result-table .block-copy'),'复制');
  await b.evaluate(`window.t19Copy=null;window.t19OriginalCopy=OCRUI.copy;OCRUI.copy=async text=>{window.t19Copy=text}`);
  await b.click('#parsed-text .result-table .block-copy');
  assert.equal(await b.evaluate('window.t19Copy'),'项目\t金额（元）\n测试项目甲\t100.00\n测试项目乙\t200.00');
  await b.evaluate('OCRUI.copy=window.t19OriginalCopy');
  await b.fill('#font-size','20');
  assert.equal(await b.evaluate('getComputedStyle(document.querySelector("#parsed-text table")).fontSize'),'20px');
  await b.fill('#font-size','15');
  await p.shot('result-table',1536,900,name);
  // 宽长表：横向滚动条浮在文本区底部并与表格同步（2026-12-17 使用者要求）。
  await b.evaluate(`(()=>{const t=document.querySelector('#parsed-text .result-table table');t.style.minWidth='3000px';
    const body=t.tBodies[0];for(let i=0;i<60;i++)body.append(body.rows[0].cloneNode(true))})()`);
  await wait(()=>b.evaluate(`!document.querySelector('#parsed-text .table-float-scroll').hidden`),'float scrollbar');
  const rail=await b.evaluate(`(()=>{const r=document.querySelector('#parsed-text .table-float-scroll');r.scrollLeft=500;
    return {rail:r.getBoundingClientRect().bottom,box:document.querySelector('#parsed-text').getBoundingClientRect().bottom}})()`);
  assert.ok(Math.abs(rail.rail-rail.box)<=2,'float scrollbar pinned to bottom '+JSON.stringify(rail));
  await wait(()=>b.evaluate(`document.querySelector('#parsed-text .result-table .result-block-content').scrollLeft===500`),
    'table follows float scrollbar');
  await p.shot('result-table-wide',1536,900,name);
  await b.click('#parsed-text .result-table .block-edit');
  assert.equal(await b.evaluate(`(()=>{const e=document.querySelector('#text-editor');
    return e.value.slice(e.selectionStart,e.selectionEnd).startsWith('| 项目 |')})()`),true);
  await b.click('#edit-toggle');
  // Exercise the real vendor parser and sanitizer, including malicious table cells.
  const attack='<script>window.t19Xss=1</script><img src=x onerror="window.t19Xss=2">'+
    '<a href="http://example.invalid">链接</a><span style="color:red">正文</span>';
  const malicious='| 字段 |\n| --- |\n| '+attack+' |\n\n'+attack;
  await p.edit(malicious);await b.click('#edit-toggle');
  assert.equal(await b.evaluate(`document.querySelectorAll('#parsed-text script,#parsed-text img,#parsed-text iframe,'+
    '#parsed-text .result-block-content [style],#parsed-text [href],#parsed-text [onerror]').length`),0);
  assert.equal(await b.evaluate('window.t19Xss===undefined'),true);

}
async function listActionsFlow(b,p,temp,mainName){
  const name='proto-delete-only.png',file=path.join(temp,name);
  fs.copyFileSync(path.join(__dirname,'fixtures','sample.png'),file);
  await p.importFile(file);const doc=await p.finished(name);
  await b.clickText('#document-list button b',mainName);
  await wait(async()=>(await b.text('#current-name'))===mainName,'main material open');
  const row='[data-document-id="'+doc.id+'"]',favorite=row+' .doc-favorite';
  await b.evaluate('document.activeElement.blur()');
  assert.equal(await b.evaluate(`getComputedStyle(document.querySelector(${JSON.stringify(favorite)})).opacity`),'0','inactive actions hidden');
  const rect=await b.evaluate(`(()=>{const e=document.querySelector(${JSON.stringify(row)});e.scrollIntoView({block:'nearest'});const r=e.getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}})()`);
  await b.send('Input.dispatchMouseEvent',{type:'mouseMoved',...rect});
  await wait(()=>b.evaluate(`getComputedStyle(document.querySelector(${JSON.stringify(favorite)})).opacity==='1'`),'hover shows actions');
  await p.shot('workspace-list-actions',1536,900,name);
  await b.click(favorite);await wait(async()=>(await p.detail(name)).favorite,'row favorite persisted');
  assert.equal(await b.text('#current-name'),mainName,'favorite does not open material');
  await b.click('#favorite-tab');
  await wait(()=>b.visible(favorite),'favorite material appears');
  assert.equal(await b.text(favorite),'★');
  await b.click(favorite);await wait(async()=>!await b.visible(row),'unfavorite removes row');
  await b.click('#recent-tab');await wait(()=>b.visible(row),'recent material returns');
  await b.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:false});
  assert.ok(await b.evaluate(`Array.from(document.querySelectorAll('#document-list .doc-action')).every(e=>{const r=e.getBoundingClientRect();return getComputedStyle(e).opacity==='1'&&r.width>=36&&r.height>=36})`),'mobile actions visible and tappable');
  assert.ok(await b.evaluate('document.documentElement.scrollWidth<=innerWidth'),'mobile has no horizontal overflow');
  await b.send('Emulation.setDeviceMetricsOverride',{width:1536,height:900,deviceScaleFactor:1,mobile:false});
  await b.clickText('#document-list button b',name);await wait(async()=>(await b.text('#current-name'))===name,'deletion fixture open');
  await b.click(row+' .doc-delete');await wait(()=>b.visible('#delete-dialog'),'delete confirmation');
  assert.match(await b.text('#delete-message'),/proto-delete-only.png/);
  assert.ok((await b.request('/documents?mine=1')).items.some(d=>d.id===doc.id),'confirmation required');
  await b.click('#apply-delete');
  await wait(async()=>!await b.visible(row)&&await b.visible('#work-empty'),'deleted row removed and workspace cleared');
  assert.ok(!(await b.request('/documents?mine=1')).items.some(d=>d.id===doc.id),'deleted document absent from API');
  await b.clickText('#document-list button b',mainName);await wait(async()=>(await b.text('#current-name'))===mainName,'main restored');
}
// T28：页码条已去掉，页状态改在原件页脚显示；识别完成页不显示标签。
const footStates=`Array.from(document.querySelectorAll('#original-stage .source-page-state'),e=>e.hidden?'':e.className+'|'+e.textContent)`;
// 契约修订 42：用真实鼠标事件拖动列表与原件之间的分隔线。
async function sidebarResize(b,p){
  let handle='#sidebar-resizer',pane='.document-sidebar';
  const width=()=>b.evaluate(`Math.round(parseFloat(getComputedStyle(document.querySelector('${pane}')).width))`);
  const mouse=(type,x,y,clickCount=1)=>b.send('Input.dispatchMouseEvent',{type,x,y,button:'left',buttons:type==='mouseReleased'?0:1,clickCount});
  const spot=()=>b.evaluate(`(()=>{const r=document.querySelector('${handle}').getBoundingClientRect();return [r.left+r.width/2,r.top+300]})()`);
  const drag=async dx=>{const [x,y]=await spot();await mouse('mousePressed',x,y);await mouse('mouseMoved',x+dx/2,y);await mouse('mouseMoved',x+dx,y);await mouse('mouseReleased',x+dx,y);};
  assert.equal(await width(),218);
  await drag(150);assert.equal(await width(),368,'follows the pointer');
  await p.shot('sidebar-wide',1536,900);
  assert.equal(await b.evaluate('localStorage.getItem("ocr-side-width")'),'368','remembered');
  assert.ok(await b.evaluate('document.documentElement.scrollWidth<=innerWidth'),'no page overflow');
  await drag(-900);assert.equal(await width(),180,'minimum');
  await drag(1300);assert.equal(await width(),768,'at most half');
  const again=async()=>{const [x,y]=await spot();for(const n of [1,2]){await mouse('mousePressed',x,y,n);await mouse('mouseReleased',x,y,n);}};
  await again();
  assert.equal(await width(),218,'double click restores');assert.equal(await b.evaluate('localStorage.getItem("ocr-side-width")'),null);
  // 契约修订 43：原件与文本之间，按比例记忆。
  handle='#pane-resizer';pane='.original-column';
  const total=await b.evaluate('document.querySelector(".compare").clientWidth'),half=await width();
  assert.ok(Math.abs(half-total/2)<=1,'starts even');
  await drag(100);assert.ok(Math.abs(await width()-half-100)<=1,'pane follows the pointer');
  await p.shot('pane-wide',1536,900);
  assert.ok(await b.evaluate(`(()=>{const e=document.querySelector('.result-head');return e.scrollWidth<=e.clientWidth})()`),'result toolbar fits');
  const ratio=await width()/total;
  handle='#sidebar-resizer';await drag(200);
  assert.ok(Math.abs(await width()/await b.evaluate('document.querySelector(".compare").clientWidth')-ratio)<.005,'keeps the ratio');
  await again();handle='#pane-resizer';
  await drag(-1100);assert.equal(await width(),320,'original minimum');
  await drag(1100);assert.equal(await width(),total-440,'text minimum');
  assert.ok(await b.evaluate(`(()=>{const e=document.querySelector('.result-head');return e.scrollWidth<=e.clientWidth})()`),'toolbar fits at minimum '+await b.evaluate('document.querySelector(".result-head").scrollWidth'));
  await p.shot('pane-text-min',1536,900);
  await again();assert.equal(await width(),half);assert.equal(await b.evaluate('localStorage.getItem("ocr-pane-ratio")'),null);
}
// 契约修订 41：在工作台列表勾选两份，用真实点击和 Shift 连选。
// 契约修订 46：换个文件名再传同一内容，先提示；可打开已有材料，不新建。
async function repeatUpload(b,p,temp,source){
  const copy=path.join(temp,'repeat-copy'+path.extname(source));fs.copyFileSync(source,copy);
  const total=async()=>(await b.request('/documents?mine=1&page_size=100')).items.length,before=await total();
  const pick=async()=>{
    const dom=await b.send('DOM.getDocument'),input=await b.send('DOM.querySelector',{nodeId:dom.root.nodeId,selector:'#file-input'});
    await b.send('DOM.setFileInputFiles',{nodeId:input.nodeId,files:[copy]});
    await wait(()=>b.visible('.choose-dialog'),'repeat dialog');
  };
  await pick();
  const text=await b.text('.choose-dialog');
  assert.ok(text.includes('这份文件已经上传过')&&text.includes('当时名为“'+path.basename(source)+'”'),text);
  await p.shot('repeat-upload',1536,900);
  await b.clickText('.choose-dialog button','取消');await wait(async()=>!await b.visible('.choose-dialog'),'repeat cancelled');
  await pick();await b.clickText('.choose-dialog button','打开已有材料');
  await wait(async()=>(await b.text('#current-name'))===path.basename(source),'existing opened');
  assert.equal(await total(),before,'nothing created');
}
async function listMerge(b,p){
  await p.shot('list-pick',1536,900);
  const spots=await b.evaluate(`[...document.querySelectorAll('.doc-pick:not(:disabled)')].slice(0,2).map(e=>{
    const r=e.getBoundingClientRect(),s=e.parentElement.querySelector('.doc-symbol').getBoundingClientRect(),x=r.left+r.width/2,y=r.top+r.height/2;
    return {x,y,clear:document.elementFromPoint(x,y)===e&&r.top>=s.bottom&&Math.abs(x-s.left-s.width/2)<2}})`);
  assert.equal(spots.length,2);assert.ok(spots.every(s=>s.clear),'checkbox sits under the type icon '+JSON.stringify(spots));
  const name=await b.text('#current-name');
  for(const [i,s] of spots.entries())for(const type of ['mousePressed','mouseReleased'])
    await b.send('Input.dispatchMouseEvent',{type,x:s.x,y:s.y,button:'left',clickCount:1,modifiers:i?8:0});
  assert.equal(await b.text('#merge-count'),'已选 2 份');assert.equal(await b.text('#current-name'),name,'ticking does not open');
  assert.ok(await b.evaluate('(e=>e.scrollWidth<=e.clientWidth)(document.querySelector("#merge-bar"))'),'bar fits');
  await p.shot('list-merge',1536,900);
  await b.evaluate(`window.showSaveFilePicker=async o=>({createWritable:async()=>({
    write:async v=>{window.__merged=o.suggestedName+' '+v.size},close:async()=>{}})})`);
  await b.click('#merge-export');await wait(async()=>await b.visible('dialog[open]')||await b.evaluate('!!window.__merged'),'merge');
  if(await b.visible('dialog[open]'))await b.clickText('dialog[open] button','确认继续');
  await wait(()=>b.evaluate('/^合并导出_2份_/.test(window.__merged||"")'),'merged from list');
  await wait(async()=>!await b.visible('#merge-bar'),'list selection cleared');
  await b.evaluate('delete window.showSaveFilePicker');
}
async function workspaceLayoutFlow(b,p,pdf){
  await listMerge(b,p);
  await sidebarResize(b,p);
  assert.equal(await b.evaluate('document.querySelectorAll(".review-bottom,.text-foot").length'),0);
  assert.equal(await b.evaluate('document.querySelectorAll("#page-thumbs,.page-thumbs,.thumb").length'),0,'page strip removed');
  assert.equal(await b.evaluate('!!document.querySelector(".work-title #confirm-review")'),true);
  await wait(()=>b.evaluate('document.querySelectorAll("#original-stage .source-image-frame").length===3'),'all source pages');
  await b.evaluate(`(()=>{const s=document.querySelector('#original-stage'),f=s.children[2];
    s.scrollTop+=f.getBoundingClientRect().top-s.getBoundingClientRect().top})()`);
  await wait(()=>b.evaluate('document.querySelector("#page-input").value==="3"'),'scroll selects page three');
  assert.equal(await b.text('#page-label'),'3 / 3');
  assert.equal(await b.evaluate('document.querySelector("#text-editor").value'),pdf.pages[2].text);
  assert.deepEqual(await b.evaluate(footStates),['','',''],'done pages show no footer state');
  assert.deepEqual(await b.evaluate(`Array.from(document.querySelectorAll('#original-stage .source-page-foot'),e=>e.textContent)`),
    ['第 1 页','第 2 页','第 3 页']);
  assert.ok(await b.evaluate(`(()=>{const s=document.querySelector('#original-stage').getBoundingClientRect(),
    b=document.querySelector('.source-body').getBoundingClientRect();return Math.abs(s.left-b.left)<1&&Math.abs(s.width-b.width)<1})()`),
  'source stage takes the full width');
  await b.click('#prev-page');
  await wait(async()=>await b.evaluate('document.querySelector("#page-input").value==="2"')&&(await b.text('#page-label'))==='2 / 3','previous page');
  await b.click('#prev-page');
  await wait(()=>b.evaluate('document.querySelector("#page-input").value==="1"&&document.querySelector("#prev-page").disabled'),'first page');
  assert.equal(await b.evaluate('document.querySelector("#text-editor").value'),pdf.pages[0].text);
  await b.click('#next-page');
  await wait(()=>b.evaluate(`(()=>{const s=document.querySelector('#original-stage'),f=s.children[1];
    return document.querySelector('#page-input').value==='2'&&Math.abs(f.getBoundingClientRect().top-s.getBoundingClientRect().top)<3})()`),
  'next aligns page two');
  await b.click('#next-page');
  await wait(()=>b.evaluate('document.querySelector("#page-input").value==="3"&&document.querySelector("#next-page").disabled'),'last page');
  await b.fill('#page-input','2');
  await b.evaluate('document.querySelector("#page-input").dispatchEvent(new KeyboardEvent("keydown",{key:"Enter",bubbles:true}))');
  await wait(()=>b.evaluate(`(()=>{const s=document.querySelector('#original-stage'),f=s.children[1];
    return document.querySelector('#page-input').value==='2'&&
      Math.abs(f.getBoundingClientRect().top-s.getBoundingClientRect().top)<3})()`),'jump aligns page two');
  assert.equal(await b.evaluate('document.querySelector("#text-editor").value'),pdf.pages[1].text);
  for(const [width,height] of [[1536,900],[1366,768]]){
    await b.send('Emulation.setDeviceMetricsOverride',{width,height,deviceScaleFactor:1,mobile:false});
    assert.ok(await b.evaluate(`['.original-column','.text-column','#original-stage','#parsed-text'].every(selector=>{
      const r=document.querySelector(selector).getBoundingClientRect();
      return r.height>0&&Math.abs(innerHeight-r.bottom)<=24})`),'workspace fills viewport '+width);
    await p.shot('workspace-layout',width,height);
  }
  await b.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:false});
  await b.click('#mobile-original');
  assert.ok(await b.evaluate(`(()=>{const r=document.querySelector('.page-controls').getBoundingClientRect();
    return r.left>=0&&r.right<=innerWidth&&document.documentElement.scrollWidth<=innerWidth})()`),'mobile toolbar fits');
  await p.shot('workspace-layout-mobile',390,844);
  await b.click('#mobile-text');
  await b.send('Emulation.setDeviceMetricsOverride',{width:1536,height:900,deviceScaleFactor:1,mobile:false});
  await b.click('#confirm-review');
  await wait(async()=>(await p.detail(pdf.name)).review_status==='reviewed','title review confirms PDF');
}
// T27：识别结果到达前文本区显示识别中插画。mock 识别太快，这里在浏览器内改写该材料的详情响应，
// 让页面走真实的轮询渲染路径，依次看到排队中、识别中，放开后看到结果。
async function pendingFlow(b,p,temp){
  const name='pending-proto.png',file=path.join(temp,name),view='#parsed-text [data-testid="pending-illustration"]';
  fs.copyFileSync(path.join(__dirname,'fixtures','sample.png'),file);
  await b.evaluate(`(()=>{window.t27Status='queued';window.t27Fetch=window.fetch;
    window.fetch=async(url,options)=>{const r=await window.t27Fetch(url,options);
      if(!window.t27Status||!/[/]api[/]documents[/][0-9]+$/.test(String(url))||(options&&options.method||'GET')!=='GET')return r;
      const body=await r.clone().json();if(!body.document||body.document.name!==${JSON.stringify(name)})return r;
      for(const page of body.document.pages)Object.assign(page,{status:window.t27Status,text:'',model_text:''});
      return new Response(JSON.stringify(body),{status:r.status,headers:r.headers});};})()`);
  await p.importFile(file);
  // 绕过改写直接问服务器，确认真实识别已完成而界面仍按改写后的状态渲染。
  await wait(()=>b.evaluate(`(async()=>{const h={'X-OCR-Request':'1'},list=await (await window.t27Fetch('/api/documents?mine=1&page_size=100',
    {headers:h,cache:'no-store'})).json(),d=list.items.find(x=>x.name===${JSON.stringify(name)});if(!d)return false;
    const doc=(await (await window.t27Fetch('/api/documents/'+d.id,{headers:h,cache:'no-store'})).json()).document;
    return doc.pages.length>0&&doc.pages.every(x=>x.status==='done')})()`),'real recognition '+name,60000);
  await b.send('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'no-preference'}]});
  await wait(async()=>await b.visible(view)&&(await b.text(view+' .pending-label'))==='排队中…','queued illustration');
  assert.deepEqual(await b.evaluate(`(()=>{const v=document.querySelector(${JSON.stringify(view)}),l=v.querySelector('.pending-label'),
    s=v.querySelector('svg'),c=getComputedStyle(l);return [l.getAttribute('role'),l.getAttribute('aria-live'),s.getAttribute('aria-hidden'),
    Math.round(s.getBoundingClientRect().width),c.fontSize,c.color,getComputedStyle(v.querySelector('.pending-scan')).animationName]})()`),
  ['status','polite','true',200,'14px','rgb(36, 41, 67)','pending-scan']);
  assert.match(await b.text('#page-status'),/排队中/);
  assert.deepEqual(await b.evaluate(footStates),['source-page-state is-idle|排队中'],'queued footer state');
  assert.ok(await b.evaluate(`(()=>{const t=document.querySelector('#parsed-text'),v=t.querySelector('svg').getBoundingClientRect(),
    r=t.getBoundingClientRect();return t.scrollHeight<=t.clientHeight&&Math.abs((v.left+v.right)/2-(r.left+r.right)/2)<2})()`),
  'illustration centered without scrollbar');
  await b.send('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'reduce'}]});
  // 系统关了动画效果时仍慢速扫描（使用者要能看出在工作），取景框不再缩放。
  assert.deepEqual(await b.evaluate(`(()=>{const q=s=>getComputedStyle(document.querySelector('#parsed-text '+s));
    return [q('.pending-scan').animationName,q('.pending-scan').animationDuration,q('.pending-frame').animationName]})()`),
    ['pending-scan','4s','none']);
  await b.send('Emulation.setEmulatedMedia',{features:[{name:'prefers-reduced-motion',value:'no-preference'}]});
  await b.evaluate(`window.t27Status='recognizing'`);
  await wait(async()=>(await b.text(view+' .pending-label'))==='识别中…'&&/识别中/.test(await b.text('#page-status')),'recognizing illustration');
  await wait(async()=>(await b.evaluate(footStates))[0]==='source-page-state is-run|识别中','recognizing footer state');
  assert.equal(await b.evaluate(`getComputedStyle(document.querySelector('.source-page-state'),'::before').content`),'"·"');
  await p.shot('workspace-pending',1536,900,name);
  await b.send('Emulation.setDeviceMetricsOverride',{width:390,height:844,deviceScaleFactor:1,mobile:false});
  await b.click('#mobile-text');
  assert.equal(await b.evaluate(`Math.round(document.querySelector('#parsed-text .pending-art').getBoundingClientRect().width)`),160);
  assert.ok(await b.evaluate(`document.querySelector('#parsed-text .pending-label').getBoundingClientRect().bottom<=innerHeight`),'mobile illustration in first screen');
  await p.shot('workspace-pending-mobile',390,844,name);
  await b.send('Emulation.setDeviceMetricsOverride',{width:1536,height:900,deviceScaleFactor:1,mobile:false});
  await b.evaluate(`window.t27Status=null`);
  await wait(async()=>!await b.visible(view)&&await b.visible('#parsed-text .result-block'),'illustration replaced by result');
  await wait(async()=>(await b.evaluate(footStates))[0]==='','footer state cleared when done');
  await b.evaluate(`window.fetch=window.t27Fetch`);
}
// 模拟模式下通过人工编辑产生真实的服务端核验提示。
async function crosscheckFlow(b,p){
  const original=(await p.detail('pending-proto.png')).pages[0].text;
  await p.edit(['甲ת֧','乙ת֧','丙ת֧','丁ת֧'].join('\n'));
  const toggle='#page-hint button',rows='#page-hint .check-row';
  await wait(()=>b.visible(toggle),'check warnings collapsed');
  assert.equal(await b.text(toggle),'自动核对发现 4 处疑点，请对照原件确认 · 展开 ▾');
  await p.shot('check-panel',1536,900,'pending-proto.png');
  assert.equal(await b.visible(rows),false);
  await b.click(toggle);
  await wait(()=>b.visible(rows),'check warnings expanded');
  assert.equal(await b.evaluate('document.querySelectorAll("#page-hint .check-row").length'),4);
  assert.match(await b.text(rows),/异常字符/);
  assert.doesNotMatch(await b.text('#page-hint .check-text'),/^第 \d+ 页/);
  await p.shot('check-panel-open',1536,900,'pending-proto.png');
  await b.click(toggle);
  await wait(async()=>!await b.visible(rows),'check warnings collapsed again');
  await p.edit(original);
  await wait(async()=>!await b.visible('#page-hint'),'warnings cleared after edit');
}
// 契约修订 32：类别改为银行流水后出现流水下载；笔数与页眉不符时确认框提示，确认后得到 CSV。
// 下载结果是文件类型列表：先展开，再选一种。
async function download(b,type){
  await b.click('#export-toggle');await wait(()=>b.visible('#export-menu'),'export menu');
  await b.click('#export-'+type);await wait(async()=>!(await b.visible('#export-menu')),'export menu closed');
}
// 契约修订 40：另存为。替身记录调用与写入内容；取消和写入失败都不登记导出。
async function savePicker(b,p,name){
  const count=async()=>(await p.detail(name)).export_count,before=await count();
  const fake=mode=>b.evaluate(`(()=>{window.__saved=null;let calls=0;window.showSaveFilePicker=async o=>{calls++;
    window.__asked=o.suggestedName+' '+Object.values(o.types[0].accept)[0][0];
    if('${mode}'==='cancel')throw new DOMException('x','AbortError');
    if('${mode}'==='blocked'&&calls===1)throw new DOMException('x','SecurityError');
    return {createWritable:async()=>{if('${mode}'==='locked')throw new DOMException('x','NoModificationAllowedError');
      return {write:async v=>{window.__saved=await v.text()},close:async()=>{}}}}}})()`);
  await fake('ok');await download(b,'txt');await wait(async()=>/已保存纯文本/.test(await b.text('#toast')),'saved to chosen place');
  assert.match(await b.evaluate('window.__asked'),/_全文\.txt \.txt$/);assert.match(await b.evaluate('window.__saved'),/模拟模式/);
  await wait(async()=>await count()===before+1,'saved export registered');
  await fake('cancel');await download(b,'json');await new Promise(done=>setTimeout(done,500));assert.equal(await count(),before+1,'cancel is not registered');
  await fake('locked');await download(b,'json');await wait(async()=>/没有保存成功/.test(await b.text('#toast')),'write failure shown');
  await fake('blocked');await download(b,'json');await wait(()=>b.visible('dialog[open]'),'ask again');
  await b.clickText('dialog[open] button','确认继续');await wait(async()=>await b.evaluate('!!window.__saved'),'saved after asking again');
  await wait(async()=>await count()===before+2,'only successful saves registered');
  await b.evaluate('delete window.showSaveFilePicker');
}
async function ledgerFlow(b,p,temp){
  const offered=()=>b.evaluate(`[...document.querySelectorAll('#export-menu button')].filter(e=>!e.hidden).map(e=>e.id.slice(7)).join()`);
  const name='pending-proto.png',before=await p.detail(name),original=before.pages[0].text;
  const setCategory=async value=>{
    await b.click('#category-badge');await wait(()=>b.visible('#category-dialog'),'category dialog');
    await b.evaluate(`(()=>{const s=document.querySelector('#category-select');if(![...s.options].some(o=>o.value===${JSON.stringify(value)}))s.add(new Option(${JSON.stringify(value)},${JSON.stringify(value)}));s.value=${JSON.stringify(value)};document.querySelector('#category-recognize').checked=false;})()`);
    await b.click('#apply-category');await wait(async()=>(await p.detail(name)).category===value,'category saved');
  };
  assert.equal(await offered(),'xlsx,txt,json','ledger hidden for other categories');
  // 走查环境没有预置类别；当前登录的是经办人，另开一个管理员会话临时建一个，用完删掉。
  const origin=await b.evaluate('location.origin'),headers={'Content-Type':'application/json','X-OCR-Request':'1'};
  const admin=async(route,method,body)=>{
    const response=await fetch(origin+'/api'+route,{method,headers,body:body&&JSON.stringify(body)});
    assert.equal(response.status,200,method+' '+route);
    if(response.headers.get('set-cookie'))headers.Cookie=response.headers.get('set-cookie').split(';')[0];
    return response.json();
  };
  await admin('/auth/login','POST',{username:'protoadmin',password:'AdminFinal1234'});
  const bank=(await admin('/admin/categories','POST',{name:'银行流水',code:'bank_statement',description:'走查用'})).category;
  await setCategory(bank.name);
  await wait(async()=>(await offered())==='xlsx,ledger,txt,json','ledger type for statements');
  await p.edit('账号：6222000011112222333  户名：测试科技有限公司\n起止日期：20240501-20240531\n本页支出笔数：2\n本页收入笔数：1\n\n| 日期时间 | 摘要 | 交易金额 | 本次余额 |\n| --- | --- | --- | --- |\n'+
    '| 20240501 101500 | 转入 | 100.00 | 600.00 |\n| 20240502 090000 | =消费 | -50.00 | 550.00 |');
  const downloads=path.join(temp,'downloads');
  await b.click('#export-toggle');await wait(()=>b.visible('#export-menu'),'export menu');
  await p.shot('export-menu',1536,900);
  await b.click('#current-name');await wait(async()=>!(await b.visible('#export-menu')),'outside click closes export menu');
  await download(b,'xlsx');
  await wait(async()=>/共 2 笔/.test(await b.text('dialog[open]')),'workbook summary');
  await wait(async()=>/户名 测试科技有限公司 · 账号 6222000011112222333/.test(await b.text('#account-info')),'account line');
  await b.clickText('dialog[open] button','确认继续');
  const book=await wait(()=>fs.readdirSync(downloads).find(f=>f.endsWith('_识别结果.xlsx')),'XLSX download');
  assert.equal(fs.readFileSync(path.join(downloads,book)).subarray(0,2).toString(),'PK');
  await wait(async()=>!(await b.visible('dialog[open]')),'workbook dialog closed');
  await download(b,'ledger');
  await wait(async()=>/共 2 笔/.test(await b.text('dialog[open]')),'ledger summary');
  assert.match(await b.text('dialog[open]'),/账号 6222000011112222333 · 2024-05-01 至 2024-05-31。共 2 笔/);
  assert.match(await b.text('dialog[open]'),/1 页可能漏笔：第 1 页取出 2 笔，页眉为 3 笔/);
  await p.shot('ledger-confirm',1536,900);
  await b.clickText('dialog[open] button','确认继续');
  const folder=path.join(temp,'downloads'),file=await wait(()=>fs.readdirSync(folder).find(f=>f.endsWith('.csv')),'CSV download');
  const csv=fs.readFileSync(path.join(folder,file),'utf8');
  assert.ok(csv.startsWith('\ufeff页码,交易日期,交易时间,摘要,收入,支出,余额,核对说明\r\n'));
  assert.match(csv,/1,2024-05-02,09:00:00,'=消费,,50\.00,550\.00,余额连续/);
  await p.edit(original);
  await setCategory(before.category);
  await admin('/admin/categories/'+bank.id,'DELETE');
}
async function main(){
  const session=await start(),{browser:b,page:p,temp}=session;
  try{
    await wait(()=>b.visible('#login-form'),'login ready');
    assert.deepEqual(await b.evaluate('[document.querySelector("#auth-overlay h1").textContent,document.querySelector("#auth-overlay .auth-card>p").textContent]'),['勘文·OCR','文档识别与人工核对']);
    for(const [w,h] of [[1536,900],[1366,768]])await p.shot('login',w,h);
    await mobileLoginFlow(b);
    await p.login('protoadmin','AdminTemp1234','AdminFinal1234');
    // T26：产品名「勘文·OCR」。
    assert.equal(await b.evaluate('document.title'),'勘文·OCR');
    assert.equal(await b.evaluate('document.querySelector(".topbar .brand b").textContent'),'勘文·OCR');
    await modelsFlow(b,p,temp);
    await p.route('settings');await b.click('[data-testid="admin-tab-settings"]');
    await wait(()=>b.visible('[data-testid="setting-timeout_seconds"]'),'settings loaded');
    assert.equal(await b.evaluate('document.querySelectorAll("#settings h1").length'),1,'settings single h1');
    assert.equal(await b.text('#settings h1'),'运行参数');
    assert.equal(await b.evaluate('getComputedStyle(document.querySelector("#settings h1")).fontSize'),'15px');
    const setting='[data-testid="setting-timeout_seconds"]';await b.fill(setting,'1');await b.click('[data-testid="settings-save"]');
    await wait(()=>b.evaluate('document.querySelector("[data-testid=setting-timeout_seconds]").getAttribute("aria-invalid")==="true"||!!document.querySelector("[data-testid=setting-timeout_seconds]:invalid")'),'invalid settings rejected');
    assert.notEqual((await b.request('/admin/settings')).settings.items.find(i=>i.key==='timeout_seconds').value,1,'invalid setting must not persist');
    const summary='[data-testid="settings-dirty-summary"]',timeoutRow=`document.querySelector('[data-testid=setting-timeout_seconds]').closest('.v2SettingRow')`;
    await b.fill(setting,'240');
    await wait(async()=>(await b.text(summary))==='已修改 1 项：模型超时','dirty summary shows one change');
    assert.equal(await b.evaluate(timeoutRow+'.dataset.changed'),'true','changed row marked');
    assert.equal(await b.evaluate(timeoutRow+'.querySelector(".v2TagChanged").hidden'),false,'changed tag visible');
    assert.equal(await b.evaluate(`document.querySelector('[data-testid=setting-password_require_mix]').getAttribute('role')`),'switch');
    assert.ok(await b.evaluate(`(()=>{const r=document.querySelector('.v2SaveBar').getBoundingClientRect();return r.bottom<=innerHeight+1&&r.top<innerHeight})()`),'sticky save bar in viewport');
    for(const [w,h] of [[1536,900],[1366,768]])await p.shot('settings',w,h);
    await b.click('[data-testid="settings-discard"]');
    await wait(()=>b.evaluate(`document.querySelector('[data-testid=setting-timeout_seconds]').value==='180'`),'discard restores saved value');
    assert.equal(await b.text(summary),'没有未保存的修改');
    assert.equal(await b.evaluate(`document.querySelector('[data-testid=settings-save]').disabled`),true,'save disabled without changes');
    // 2026-12-04 美化：账号管理、审计日志、运行状态三页截图；账号表固定列宽，各行同列左边缘对齐。
    for(const [tab,ready] of [['users','#settings .users-table tbody tr'],['audit','[data-testid=admin-audit-table] tr'],['stats','#settings .v2StatCard']]){
      await b.click('[data-testid="admin-tab-'+tab+'"]');
      await wait(()=>b.evaluate(`!!document.querySelector('${ready}')&&!/正在处理/.test(document.querySelector('#settings>.v2Status').textContent)`),'admin '+tab);
      for(const [w,h] of [[1536,900],[1366,768]]){await p.shot('admin-'+tab,w,h);
        assert.ok(await b.evaluate('document.documentElement.scrollWidth<=innerWidth'),'admin '+tab+' overflow '+w);}
    }
    assert.ok(await b.evaluate(`Array.from(document.querySelectorAll('#settings .users-table tr')).map(r=>Math.round(r.children[1].getBoundingClientRect().left)).every((v,i,a)=>v===a[0])`),'users columns aligned');
    await b.click('[data-testid="admin-tab-users"]');
    await wait(()=>b.visible('[data-testid="admin-user-edit-protooperator"]'),'users read-only');
    assert.equal(await b.evaluate(`document.querySelectorAll('#settings .users-table input:not([type=checkbox])').length`),0,'users read-only by default');
    await b.click('[data-testid="admin-user-edit-protooperator"]');
    await wait(()=>b.evaluate(`!!document.querySelector('#settings .users-table tr.is-editing input')`),'user edit row');
    await p.shot('admin-users-edit',1536,900);
    await b.click('[data-testid="admin-tab-settings"]');
    await p.logout();await p.login('protooperator','OperatorTemp1234','OperatorFinal1234');
    assert.equal(await b.visible('[data-route="settings"]'),false,'operator settings navigation hidden');
    const forbidden=await b.evaluate('(async()=>{const r=await fetch("/api/admin/settings");return r.status})()');assert.equal(forbidden,403);assert.equal(await b.visible('[data-testid=admin-tab-models]'),false);assert.equal(await b.visible('#settings .v2AdminTabs'),false,'operator settings nav hidden');const modelsForbidden=await b.evaluate('(async()=>{const r=await fetch("/api/admin/models");return r.status})()');assert.equal(modelsForbidden,403);
    const names=['proto-main.png','blank-proto.png','long-proto.png','fail-proto.png'];
    for(const name of names)fs.copyFileSync(path.join(__dirname,'fixtures','sample.png'),path.join(temp,name));
    fs.copyFileSync(path.join(__dirname,'fixtures','three-pages.pdf'),path.join(temp,'proto-three.pdf'));
    await p.importFile(path.join(temp,names[0]));const first=await p.finished(names[0]);await repeatUpload(b,p,temp,path.join(temp,names[0]));
    await wait(async()=>/完成/.test(await b.text('#doc-status')),'PNG complete UI');
    await listActionsFlow(b,p,temp,names[0]);
    await resultViewFlow(b,p,temp);
    await sourceLocateFlow(b,p,temp);
    await pendingFlow(b,p,temp);
    await crosscheckFlow(b,p);await ledgerFlow(b,p,temp);
    await p.route('home');
    for(const [w,h] of [[1536,900],[1366,768]])await p.shot('home',w,h);
    // 首页展示启用的材料类别（修订 24），原示例卡片已去掉。
    assert.equal(await b.evaluate('!!document.querySelector("#sample-grid")'),false,'sample cards removed');
    assert.equal(await b.visible('#home-categories-section'),false,'no enabled categories, section hidden');
    await p.route('workspace');
    await b.clickText('#document-list button b',names[0]);
    await wait(async()=>(await b.text('#current-name'))===names[0],'reopen uploaded material');
    const edited='虚构测试材料\n人工修改自动保存验证 123.00';await p.edit(edited);
    await wait(async()=>(await p.detail(names[0])).pages[0].text===edited,'saved to server');
    await p.reload();await wait(()=>b.visible('#home'),'home after refresh');await p.route('workspace');await wait(async()=>/proto-main/.test(await b.text('#document-list')),'refresh document list');await b.clickText('#document-list button b',names[0]);await wait(async()=>(await b.text('#current-name'))===names[0],'reopen after refresh');
    assert.equal((await p.detail(names[0])).pages[0].text,edited);
    await b.click('#upload-work');await wait(async()=>await b.visible('#home')&&await b.evaluate(`document.activeElement&&document.activeElement.id==='upload-home'`),'workspace upload goes to home upload area');
    await p.route('workspace');await b.clickText('#document-list button b',names[0]);await wait(async()=>(await b.text('#current-name'))===names[0],'reopen after upload jump');
    await b.click('#recognize');await wait(()=>b.visible('#recognize-dialog'),'recognize dialog');await b.click('#recognize-scope-all');await b.click('#apply-recognize');await wait(async()=>/人工修改/.test(await b.text('#toast')),'manual edit rejection');
    assert.equal((await p.detail(names[0])).pages[0].text,edited,'manual text retained');
    await b.click('#reset-text');await wait(()=>b.visible('#reset-dialog'),'restore dialog');await b.click('#apply-reset');await wait(async()=>(await p.detail(names[0])).pages[0].text===first.pages[0].model_text,'restore original');
    await b.click('#confirm-review');await wait(async()=>(await p.detail(names[0])).review_status==='reviewed','review ordinary');
    await download(b,'txt');await wait(()=>fs.readdirSync(path.join(temp,'downloads')).some(f=>f.endsWith('.txt')),'TXT download');
    await b.click('[data-mode="json"]');await download(b,'json');await wait(()=>fs.readdirSync(path.join(temp,'downloads')).some(f=>f.endsWith('.json')),'JSON download');
    const downloads=fs.readdirSync(path.join(temp,'downloads'));assert.match(fs.readFileSync(path.join(temp,'downloads',downloads.find(f=>f.endsWith('.txt'))),'utf8'),/模拟模式/);assert.doesNotThrow(()=>JSON.parse(fs.readFileSync(path.join(temp,'downloads',downloads.find(f=>f.endsWith('.json'))),'utf8')));
    await wait(async()=>(await p.detail(names[0])).export_count===2,'both export registrations');
    await savePicker(b,p,names[0]);
    await b.click('#favorite-current');await wait(async()=>(await p.detail(names[0])).favorite,'favorite persisted');await b.click('#favorite-tab');await wait(async()=>/proto-main/.test(await b.text('#document-list')),'favorite list');
    await b.click('#find-doc');await b.fill('#doc-search','no-match');await wait(async()=>!/proto-main/.test(await b.text('#document-list')),'favorite search filters');await b.fill('#doc-search','');await b.click('#recent-tab');
    await b.click('#filter-doc');await wait(()=>b.visible('#list-filter'),'filter popover');await b.click('#list-filter [name="kind"][value="image"]');await b.evaluate('document.querySelector("#list-filter").requestSubmit()');
    for(const [w,h] of [[1536,900],[1366,768]])await p.shot('workspace',w,h,names[0]);
    for(const [name,status] of [['blank-proto.png','empty']]){
      await p.importFile(path.join(temp,name));await p.finished(name,status);if(status==='empty')await p.edit('对照虚构原件补全的文字');
      await b.click('#confirm-review');await wait(()=>b.visible('#review-dialog'),'warning confirmation');assert.notEqual((await p.detail(name)).review_status,'reviewed','warning requires confirmation');await b.click('#apply-review');await wait(async()=>(await p.detail(name)).review_status==='reviewed','warning acknowledged');
    }
    await p.importFile(path.join(temp,'long-proto.png'));
    const splitLong=await p.finished('long-proto.png','done');
    assert.equal(splitLong.pages[0].finish_reason,'split','length page automatically completes through split OCR');
    await wait(async()=>/识别完成/.test(await b.text('#page-status')),'automatic split completion displayed');
    await p.reload();
    await wait(()=>b.visible('#home'),'home after reload');await p.route('workspace');await wait(async()=>/long-proto/.test(await b.text('#document-list')),'split document listed');
    await b.clickText('#document-list button b','long-proto.png');
    await wait(async()=>(await b.text('#current-name'))==='long-proto.png','split document reopened');
    assert.equal((await p.detail('long-proto.png')).pages[0].finish_reason,'split','reload retains split result');
    // 刷新会清掉前面设的「图片」筛选，后续断言依赖它，这里重新设置。
    await b.click('#filter-doc');await wait(()=>b.visible('#list-filter'),'filter popover after reload');await b.click('#list-filter [name="kind"][value="image"]');await b.evaluate('document.querySelector("#list-filter").requestSubmit()');
    await p.importFile(path.join(temp,'fail-proto.png'));await p.finished('fail-proto.png','failed');await wait(()=>b.visible('#retry'),'retry visible');
    await wait(async()=>(await b.evaluate(footStates))[0]==='source-page-state is-warn|识别失败','failed footer state');
    await b.evaluate(`document.querySelector('#original-stage .source-page-foot').scrollIntoView({block:'center'})`);
    await p.shot('workspace-failed',1536,900,'fail-proto.png');
    await b.evaluate(`document.querySelector('#original-stage').scrollTop=0`);await b.click('#retry');await p.finished('fail-proto.png');
    await p.importFile(path.join(temp,'proto-three.pdf'));const pdf=await p.finished('proto-three.pdf');assert.equal(pdf.pages.length,3,'PDF rendered and uploaded all pages');await wait(async()=>/完成/.test(await b.text('#doc-status')),'PDF complete UI');
    await workspaceLayoutFlow(b,p,pdf);
    await wait(async()=>!/proto-three\.pdf/.test(await b.text('#document-list'))&&/proto-main\.png/.test(await b.text('#document-list')),'image filter excludes PDF');
    await b.click('#favorite-tab');await wait(async()=>/proto-main\.png/.test(await b.text('#document-list'))&&!/long-proto/.test(await b.text('#document-list')),'favorites exclude other files');await b.click('#recent-tab');
    await p.route('history');await wait(()=>b.visible('[data-testid="history-query"]'),'history loaded');await b.fill('#history input[name="q"]','proto-main');await b.click('[data-testid="history-query"]');await wait(()=>b.visible('[data-testid="history-open-'+first.id+'"]'),'reviewed history result');
    await desktopHistory(b,p);
    for(const [w,h] of [[1536,900],[1366,768]])await p.shot('history',w,h);
    await b.click('[data-testid="history-open-'+first.id+'"]');await wait(async()=>(await b.text('#current-name'))===names[0],'history opens material');
    await p.logout();await p.login('protoadmin','AdminFinal1234');
    const mobileName='mobile-admin.png',mobileFile=path.join(temp,mobileName);
    fs.copyFileSync(path.join(__dirname,'fixtures','sample.png'),mobileFile);
    await p.importFile(mobileFile);await p.finished(mobileName);
    await wait(async()=>/完成/.test(await b.text('#doc-status')),'mobile recognized material ready');
    await b.click('#confirm-review');
    await wait(async()=>(await p.detail(mobileName)).review_status==='reviewed','mobile history material reviewed');
    await mobileFlow(b,p);
    await p.route('workspace');
    assert.equal(await b.visible('#mobile-pane-switch'),false,'desktop mobile switch hidden');
    assert.equal(await b.visible('.original-column'),true,'desktop original retained');
    assert.equal(await b.visible('.text-column'),true,'desktop text retained');
    await p.shot('workspace-after-mobile',1536,900,mobileName);
    await require('./e2e-classify.cjs').classifyFlow(b,p,temp);
    await p.logout();await p.login('protoadmin','AdminFinal1234');
    await require('./e2e-rotate.cjs').rotateFlow(b,p,temp);
    await require('./e2e-api.cjs').apiFlow(b,p);
    assert.deepEqual(b.errors,[],'no uncaught exceptions or console errors');
    console.log('PASS prototype E2E: forced passwords, roles/settings errors, PNG/PDF, autosave/refresh/restore, manual-edit protection, warning review, retry, TXT/JSON, favorites/search/filter, history, 1536x900/1366x768 screenshots');
  }finally{await session.close();}
}
if(require.main===module)main().catch(e=>{console.error(e.stack);process.exitCode=1;});
module.exports={main,sourceLocateFlow};
