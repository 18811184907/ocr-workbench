'use strict';
const $=id=>document.getElementById(id);
const samples=[
 {category:'业务凭证',name:'转账业务凭证_示例.png',title:'转账业务凭证',tag:'金额与账号核对',pages:['业务凭证（虚构示例）\n\n业务编号：DEMO-001\n交易日期：2026年11月17日\n付款户名：示例贸易有限公司\n付款账号：DEMO-ACCOUNT-001\n收款户名：示例设备有限公司\n收款账号：DEMO-ACCOUNT-002\n转账金额：人民币 128,600.00 元\n大写金额：壹拾贰万捌仟陆佰元整\n用途：设备采购款\n\n本凭证为虚构材料，仅供演示。']},
 {category:'身份证',name:'身份证_虚构示例.jpg',title:'居民身份信息',tag:'证件文字提取',pages:['居民身份信息（虚构示例）\n\n姓名：示例人员\n性别：女\n民族：汉\n出生：1990年01月01日\n住址：示例省示例市演示路1号\n身份号码：DEMO-ID-000001\n签发机关：示例签发机构\n有效期限：2020.01.01—2040.01.01\n\n本样张不是有效身份证件。']},
 {category:'财务报表',name:'资产负债表_示例.pdf',title:'资产负债表',tag:'表格内容核对',pages:['资产负债表（虚构示例）\n\n编制单位：示例贸易有限公司\n日期：2026年09月30日\n单位：人民币元\n\n项目                  期末余额\n货币资金          2,380,000.00\n应收账款          1,560,000.00\n存货                860,000.00\n流动资产合计      4,800,000.00\n固定资产          3,200,000.00\n资产总计          8,000,000.00\n负债合计          3,000,000.00\n所有者权益合计    5,000,000.00\n\n数据仅供演示，不用于财务判断。']},
 {category:'合同',name:'设备采购合同_示例.pdf',title:'设备采购合同',tag:'多页全文提取',pages:['设备采购合同（虚构示例）\n\n合同编号：DEMO-CONTRACT-001\n甲方：示例贸易有限公司\n乙方：示例设备有限公司\n\n第一条 采购内容\n采购办公设备一批，具体规格以双方确认的清单为准。\n\n第二条 合同价款\n含税总价为人民币128,600.00元。\n\n第三条 交付与验收\n乙方在收到款项后十五个工作日内交付，甲方在到货后五个工作日内验收。','设备采购合同（虚构示例）\n\n第四条 售后服务\n乙方提供十二个月的设备维护服务。\n\n第五条 争议解决\n双方因履行本合同发生争议，应先行协商解决。\n\n甲方：示例贸易有限公司\n乙方：示例设备有限公司\n签署日期：2026年11月17日\n\n本合同为虚构演示材料，不具有法律效力。']},
 {category:'扫描版 PDF',name:'业务说明_扫描示例.pdf',title:'业务情况说明',tag:'异常页重试演示',pages:['业务情况说明（虚构示例）\n\n致：示例银行\n\n本公司拟办理设备采购相关转账业务，交易对手为示例设备有限公司，交易金额为人民币128,600.00元。\n\n现提交相关材料供核对。\n\n附件说明见下一页。','业务情况说明附件（虚构示例）\n\n附件一：设备采购合同\n附件二：付款业务凭证\n\n以上材料仅用于网页交互演示。\n\n示例贸易有限公司\n2026年11月17日'],exception:true}
];
let documents=samples.map((s,i)=>({id:i+1,uploaded:Date.now()-(5-i)*60000,name:s.name,category:s.category,title:s.title,sample:true,reviewed:false,pages:s.pages.map((text,n)=>({text:s.exception&&n===1?text.slice(0,36):text,original:s.exception&&n===1?text.slice(0,36):text,source:text,baseline:s.exception&&n===1?text.slice(0,36):text,status:s.exception&&n===1?'truncated':'done'}))}));
let activeId=1,pageIndex=0,mode='parsed',zoom=1,nextId=6,routeName='home',busyIds=new Set(),toastTimer;
const statusNames={waiting:'待识别',queued:'排队中',recognizing:'识别中',done:'识别完成',empty:'空结果',truncated:'可能截断',failed:'识别失败'};
function doc(){return documents.find(d=>d.id===activeId);}
function replaceDoc(value){documents=documents.map(d=>d.id===value.id?value:d);}
function toast(text){$('toast').textContent=text;$('toast').style.display='block';clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').style.display='none',3800);}
function route(name){routeName=name;for(const el of document.querySelectorAll('.view'))el.hidden=el.id!==name;for(const el of document.querySelectorAll('.nav-link'))el.classList.toggle('active',el.dataset.route===name);if(name==='workspace')renderWorkbench();if(name==='history')renderHistory();window.scrollTo(0,0);}
for(const button of document.querySelectorAll('[data-route]'))button.onclick=()=>route(button.dataset.route);
$('reference-home').onclick=()=>route('references');$('about').onclick=()=>$('about-dialog').showModal();
function openDocument(id){activeId=id;pageIndex=0;zoom=1;mode='parsed';route('workspace');}
function renderSamples(){for(let i=0;i<samples.length;i++){const s=samples[i],button=document.createElement('button');button.className='sample-card';button.setAttribute('aria-label',`体验${s.category}示例`);const preview=document.createElement('div');preview.className='sample-preview';const paper=document.createElement('div');paper.className='mini-paper';paper.textContent=s.title;for(let n=0;n<5;n++)paper.append(document.createElement('i'));preview.append(paper);const title=document.createElement('b');title.textContent=s.category;const small=document.createElement('small');small.textContent=s.tag;const arrow=document.createElement('span');arrow.className='arrow';arrow.textContent='↗';button.append(preview,title,small,arrow);button.onclick=()=>openDocument(i+1);$('sample-grid').append(button);}}
let favorites = false;
let filter = {sort:'时间从新到旧', type:'全部', status:'全部'};
function selectList(value) {
 favorites = value;
 $('recent-tab').classList.toggle('selected', !value);
 $('favorite-tab').classList.toggle('selected', value);
 renderList();
}
$('recent-tab').onclick = () => selectList(false);
$('favorite-tab').onclick = () => selectList(true);
$('favorite-current').onclick = () => {doc().favorite = !doc().favorite; renderWorkbench();};
$('find-doc').onclick = () => {
 const row = $('search-row');
 row.hidden = !row.hidden;
 if (!row.hidden) $('doc-search').focus();
 else { $('doc-search').value=''; renderList(); }
};
$('filter-doc').onclick = () => {
 for (const [key,value] of Object.entries(filter)) $('list-filter').elements[key].value=value;
};
$('cancel-filter').onclick = () => $('list-filter').hidePopover();
$('list-filter').onsubmit = event => {
 event.preventDefault();
 filter=Object.fromEntries(new FormData(event.target));
 $('filter-doc').classList.toggle('selected', filter.type!=='全部'||filter.status!=='全部'||filter.sort==='时间从旧到新');
 $('list-filter').hidePopover();
 renderList();
};
function renderList(){
 const query=$('doc-search').value.trim().toLowerCase();$('document-list').replaceChildren();
 for(const d of DemoCore.visibleDocs(documents,{...filter,query,favorites,oldest:filter.sort==='时间从旧到新'})){const button=document.createElement('button');button.className='doc-row'+(d.id===activeId?' active':'');button.setAttribute('aria-pressed',String(d.id===activeId));const icon=document.createElement('span');icon.className='doc-symbol';icon.textContent=/\.pdf$/i.test(d.name)?'PDF':'IMG';const main=document.createElement('span');main.className='doc-row-main';const title=document.createElement('b');title.textContent=d.name;title.title=d.name;const sub=document.createElement('small');sub.textContent=`${d.unknownPages?'页数未解析':d.pages.length+' 页'} · ${d.reviewed?'已核对':DemoCore.recognitionStatus(d.pages)}`;sub.textContent=new Date(d.uploaded).toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})+' · '+sub.textContent;main.append(title,sub);button.append(icon,main);button.onclick=()=>openDocument(d.id);$('document-list').append(button);}
 if(!$('document-list').children.length){const p=document.createElement('p');p.className='muted';p.textContent='未找到匹配材料';$('document-list').append(p);}
}
function resultJSON() {
 const d=doc();
 return JSON.stringify({filename:d.name,source:'模拟识别',reviewed:d.reviewed,pages:d.pages.map((p,i)=>({page:i+1,status:p.status,original:p.original,text:p.text}))},null,2);
}
function renderReading(text) {
 const area=$('parsed-text');
 area.replaceChildren();
 text.split(/\n\s*\n/).filter(Boolean).forEach((block,i)=>{
   const lines=block.split('\n');
   const heading=i===0 || /^(第[一二三四五六七八九十]+条|[一二三四五六七八九十]+、)/.test(lines[0]);
   if(heading){const h=document.createElement(i===0?'h2':'h3');h.textContent=lines.shift();area.append(h);}
   if(lines.length){const p=document.createElement('p');p.textContent=lines.join('\n');area.append(p);}
 });
 if(!area.childNodes.length) area.textContent='暂无解析结果，请点击右上角重新解析。';
}
$('edit-toggle').onclick=()=>{mode=mode==='edit'?'parsed':'edit';renderWorkbench();if(mode==='edit')$('text-editor').focus();};
$('original-toggle').onclick=()=>{mode=mode==='original'?'parsed':'original';renderWorkbench();};
$('font-size').onchange=e=>{$('parsed-text').style.fontSize=e.target.value+'px';$('text-editor').style.fontSize=e.target.value+'px';};
function renderWorkbench(){
 const d=doc(),p=d.pages[pageIndex],status=DemoCore.recognitionStatus(d.pages),busy=busyIds.has(d.id);renderList();
 $('current-name').textContent=d.name;$('current-meta').textContent=`${d.category} · ${d.unknownPages?'PDF 本地预览':d.pages.length+' 页'} · ${d.sample?'虚构示例':'本地上传'}`;$('doc-status').textContent=status;$('doc-status').className='status'+(status==='需处理'?' warn':status==='完成'?' good':'');
 $('review-status').textContent=d.reviewed?'已核对':'待核对';$('recognize').disabled=busy;$('recognize').textContent=busy?'…':'↻';$('favorite-current').textContent=d.favorite?'★ 已收藏':'☆ 收藏';
 const abnormal=d.pages.some(p=>['empty','truncated','failed'].includes(p.status));$('warning').hidden=!(abnormal||!d.sample);
 $('warning').textContent=abnormal?'存在空内容、截断或失败页。请先处理异常，再确认整份核对。此为模拟异常。':d.unknownPages?'上传 PDF 仅用浏览器预览；真实页数未解析。模拟结果不来自该文件，也不代表整份 PDF 已识别。':'上传文件仅在本机预览；模拟文字不来自该文件，不代表真实识别结果。';
 $('page-thumbs').replaceChildren();
 if(!d.unknownPages)for(let i=0;i<d.pages.length;i++){const button=document.createElement('button');button.className='thumb'+(pageIndex===i?' active':'');button.setAttribute('aria-label',`查看第${i+1}页`);button.textContent=`${i+1}`;const s=document.createElement('small');s.textContent=d.pages[i].status==='done'?'完成':d.pages[i].status==='truncated'?'截断':'待处理';button.append(s);button.onclick=()=>{pageIndex=i;zoom=1;renderWorkbench();};$('page-thumbs').append(button);}
 $('page-thumbs').hidden=d.unknownPages;$('page-label').textContent=d.unknownPages?'请使用 PDF 内置翻页':`${pageIndex+1} / ${d.pages.length}`;$('prev-page').disabled=pageIndex===0||d.unknownPages;$('next-page').disabled=pageIndex===d.pages.length-1||d.unknownPages;$('source-note').textContent=d.sample?'虚构原件样张':'仅本机预览';
 renderSource();$('text-editor').value=p.text;$('original-text').textContent=p.original||'尚无模拟原文';$('text-editor').readOnly=busy;$('text-editor').hidden=mode!=='edit';$('original-text').hidden=mode!=='original';
 $('parsed-text').hidden=mode!=='parsed';$('json-text').hidden=mode!=='json';$('json-text').textContent=resultJSON();renderReading(p.text);
 $('edit-toggle').textContent=mode==='edit'?'完成编辑':'编辑本页';$('original-toggle').textContent=mode==='original'?'返回解析':'模型原文';
 for(const id of ['edit-toggle','original-toggle','reset-text'])$(id).hidden=mode==='json';
 for(const t of document.querySelectorAll('.text-tab'))t.classList.toggle('active',t.dataset.mode===(mode==='json'?'json':'parsed'));
 $('page-status').textContent=`${d.unknownPages?'模拟结果':`第 ${pageIndex+1} 页`} · ${statusNames[p.status]}`;$('text-origin').textContent=d.sample?'样张模拟结果':'非上传文件的识别结果';$('reset-text').disabled=busy||!p.original;$('export-txt').disabled=busy||!d.pages.some(p=>p.text.trim());$('copy-text').disabled=$('export-txt').disabled;
 $('retry').hidden=!abnormal;$('retry').disabled=busy;$('confirm-review').disabled=busy||d.reviewed||status!=='完成'||d.pages.some(p=>!p.text.trim());
 refreshTextMeta();
}
function refreshTextMeta(){const d=doc(),p=d.pages[pageIndex];$('char-count').textContent=`本页 ${p.text.length} 字符`;$('review-status').textContent=d.reviewed?'已核对':'待核对';$('save-hint').textContent=d.reviewed?'已确认 · 当前页面保存':'修改保留在当前页面';$('review-message').textContent=d.reviewed?'已完成人工核对；再次修改后需重新确认。':'请逐页对照原件，核实数字、遗漏及文字顺序。';$('confirm-review').disabled=busyIds.has(d.id)||d.reviewed||DemoCore.recognitionStatus(d.pages)!=='完成'||d.pages.some(p=>!p.text.trim());}
function renderSource(){
 const d=doc(),p=d.pages[pageIndex];$('original-stage').replaceChildren();
 if(d.sample){const paper=document.createElement('article');paper.className='document-paper';const mark=document.createElement('div');mark.className='sample-mark';mark.textContent='虚构样张 / DEMONSTRATION';const title=document.createElement('h2');title.textContent=d.title;const pre=document.createElement('pre');pre.textContent=p.source;const num=document.createElement('div');num.className='paper-page';num.textContent=`第 ${pageIndex+1} 页 / 共 ${d.pages.length} 页`;paper.append(mark,title,pre,num);if(d.category==='业务凭证'){const stamp=document.createElement('span');stamp.className='stamp';stamp.textContent='演示专用';paper.append(stamp);}$('original-stage').append(paper);
 }else if(d.pdf){const holder=document.createElement('div');holder.className='pdf-holder';$('original-stage').append(holder);PDFPreview.render(d.pdf,pageIndex+1,holder).catch(error=>{holder.textContent='预览失败：'+error.message;});
 }else{const img=document.createElement('img');img.src=d.url;img.alt=d.name;img.onerror=()=>toast('图片无法解码，请确认文件内容与扩展名一致');$('original-stage').append(img);}
 updateZoom();
}
function updateZoom(){const d=doc();$('zoom-in').disabled=false;$('zoom-out').disabled=false;$('zoom-reset').disabled=false;$('zoom-label').textContent=Math.round(zoom*100)+'%';const el=$('original-stage').firstElementChild;if(el)el.style.width=zoom*100+'%';}
$('zoom-in').onclick=()=>{zoom=Math.min(2,zoom+.1);updateZoom();};$('zoom-out').onclick=()=>{zoom=Math.max(.6,zoom-.1);updateZoom();};$('zoom-reset').onclick=()=>{zoom=1;updateZoom();};
$('prev-page').onclick=()=>{if(pageIndex>0){pageIndex--;zoom=1;renderWorkbench();}};$('next-page').onclick=()=>{if(pageIndex<doc().pages.length-1){pageIndex++;zoom=1;renderWorkbench();}};
$('doc-search').oninput=renderList;
for(const button of document.querySelectorAll('[data-mode]'))button.onclick=()=>{mode=button.dataset.mode;renderWorkbench();};
$('text-editor').oninput=e=>{replaceDoc(DemoCore.editPage(doc(),pageIndex,e.target.value));refreshTextMeta();renderList();};
$('confirm-review').onclick=()=>{try{replaceDoc(DemoCore.confirmReview(doc()));renderWorkbench();toast('已确认整份核对，演示记录保留在当前页面');}catch(error){toast(error.message);}};
$('reset-text').onclick=()=>$('reset-dialog').showModal();$('cancel-reset').onclick=()=>$('reset-dialog').close();$('apply-reset').onclick=()=>{const d=doc();replaceDoc({...DemoCore.editPage(d,pageIndex,d.pages[pageIndex].original),reviewed:false});$('reset-dialog').close();renderWorkbench();toast('已恢复本页模型原文');};
function combinedText(d){return d.pages.map((p,i)=>`${d.unknownPages?'【模拟文本，非上传文件识别结果】':`第 ${i+1} 页 · ${statusNames[p.status]}`}\n${p.text}`).join('\n\n');}
$('copy-text').onclick=async()=>{try{await navigator.clipboard.writeText(mode==='json'?resultJSON():combinedText(doc()));toast(mode==='json'?'已复制 JSON':'已复制全文及页状态');}catch(_){if(mode==='json'){const range=document.createRange();range.selectNodeContents($('json-text'));const sel=window.getSelection();sel.removeAllRanges();sel.addRange(range);toast('请按 Ctrl+C 复制 JSON');return;}mode='edit';renderWorkbench();$('text-editor').focus();$('text-editor').select();toast('浏览器限制剪贴板，请按 Ctrl+C 复制选中的本页文本');}};
$('export-txt').onclick=()=>{const d=doc();const text=`材料：${d.name}\n来源：${d.sample?'虚构样张模拟结果':'模拟文字，不来自上传文件'}\n识别状态：${DemoCore.recognitionStatus(d.pages)}\n人工核对：${d.reviewed?'已核对':'未核对'}\n\n${combinedText(d)}`;const url=URL.createObjectURL(new Blob([mode==='json'?resultJSON():'\ufeff'+text],{type:mode==='json'?'application/json':'text/plain;charset=utf-8'}));const a=document.createElement('a');a.href=url;a.download=d.name.replace(/\.[^.]+$/,'')+(mode==='json'?'_模拟结果.json':'_模拟全文.txt');a.click();setTimeout(()=>URL.revokeObjectURL(url),1500);toast(mode==='json'?'已导出 JSON':'已导出模拟全文，附来源及异常状态');};
function recognize(onlyErrors=false){
 const id=activeId,d=doc();if(busyIds.has(id))return;
 const indices=d.pages.map((p,i)=>i).filter(i=>!onlyErrors||['empty','truncated','failed'].includes(d.pages[i].status));
 if(!DemoCore.canReplace(d,indices)){toast('目标页含人工修改。请先导出，或恢复模型原文后重试；演示不会直接替换人工文本。');return;}
 busyIds.add(id);d.reviewed=false;for(const i of indices)d.pages[i].status='queued';renderWorkbench();
 let step=0;
 const next=()=>{const live=documents.find(x=>x.id===id);if(step>=indices.length){busyIds.delete(id);if(activeId===id&&routeName==='workspace')renderWorkbench();toast('模拟识别完成，结果仅用于演示');return;}
   const i=indices[step++];live.pages[i].status='recognizing';if(activeId===id&&routeName==='workspace')renderWorkbench();
   setTimeout(()=>{const p=live.pages[i];p.text=live.sample?p.source:'【模拟识别结果，非模型输出】\n\n此文字用于演示全文编辑、确认和导出。\n上传文件未发送至模型，未提取其真实文字。';p.original=p.text;p.baseline=p.text;p.status='done';if(activeId===id&&routeName==='workspace')renderWorkbench();next();},500);
 };setTimeout(next,150);
}
$('recognize').onclick=()=>recognize(false);$('retry').onclick=()=>recognize(true);
async function importFiles(files){let count=0,first,errors=[];const selected=Array.from(files);$('file-input').value='';for(const file of selected){const error=DemoCore.validateFile(file);if(error){errors.push(file.name+'：'+error);continue;}try{const isPDF=/\.pdf$/i.test(file.name),pdf=isPDF?await PDFPreview.load(file):null;const d={id:nextId++,uploaded:Date.now(),name:file.name,category:isPDF?'扫描版 PDF':'上传图片',sample:false,reviewed:false,pdf,url:isPDF?null:URL.createObjectURL(file),unknownPages:false,pages:Array.from({length:pdf?pdf.numPages:1},()=>({text:'',original:'',source:'',baseline:'',status:'waiting'}))};documents.push(d);if(!first)first=d.id;count++;}catch(error){errors.push(file.name+'：'+error.message);}}if(first)openDocument(first);toast(errors.length?errors.join('；'):`已添加 ${count} 份材料，仅本机预览`);}
$('upload-home').onclick=()=>$('file-input').click();$('upload-work').onclick=()=>$('file-input').click();$('file-input').onchange=e=>importFiles(e.target.files);
for(const name of ['dragenter','dragover'])$('drop-zone').addEventListener(name,e=>{e.preventDefault();$('drop-zone').classList.add('dragging');});$('drop-zone').addEventListener('dragleave',()=>$('drop-zone').classList.remove('dragging'));$('drop-zone').addEventListener('drop',e=>{e.preventDefault();$('drop-zone').classList.remove('dragging');importFiles(e.dataTransfer.files);});window.addEventListener('dragover',e=>e.preventDefault());window.addEventListener('drop',e=>e.preventDefault());
function renderHistory(){const body=$('history-body');body.replaceChildren();const checked=documents.filter(d=>d.reviewed);if(!checked.length){const tr=document.createElement('tr'),td=document.createElement('td');td.colSpan=5;td.className='empty-row';td.textContent='当前无已核对记录。请先在工作台完成一份材料核对。';tr.append(td);body.append(tr);return;}for(const d of checked){const tr=document.createElement('tr');for(const text of [d.name,d.category,DemoCore.recognitionStatus(d.pages),'已核对']){const td=document.createElement('td');td.textContent=text;tr.append(td);}const td=document.createElement('td'),button=document.createElement('button');button.textContent='打开材料';button.onclick=()=>openDocument(d.id);td.append(button);tr.append(td);body.append(tr);}}
$('settings-form').onsubmit=e=>{e.preventDefault();const values={maxTokens:$('setting-tokens').value,timeout:$('setting-timeout').value,concurrency:$('setting-concurrency').value,retention:$('setting-retention').value};const errors=DemoCore.validateSettings(values);$('settings-error').textContent=errors.join('；');if(!errors.length)toast('演示参数已保存，仅当前表单生效，未修改任何服务');};
window.addEventListener('beforeunload',()=>{for(const d of documents)if(d.url)URL.revokeObjectURL(d.url);});
renderSamples();route('home');
