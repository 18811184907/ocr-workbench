(function(root){
'use strict';
const C = typeof module !== 'undefined' && module.exports ? require('./core.js') : root.OCRCore;
const needsPage = p => ['失败','空结果','可能截断'].includes(p.status) || p.finish_reason === 'length' || p.truncated === true || (p.status === '完成' && !String(p.text || '').trim());

/** Row models use Chinese recognition/review labels; needs is independent of review. */
function rows(docs){
  return docs.map(d => {
    const hints = {amount:0,date:0,account:0,idcard:0,total:0}, warnings = [];
    d.pages.forEach(p => C.findHints(p.text || '').forEach(h => {
      if(Object.prototype.hasOwnProperty.call(hints,h.type)) hints[h.type]++;
      hints.total++;
      if(h.warning && !warnings.includes(h.warning)) warnings.push(h.warning);
    }));
    (d.fields || []).filter(f=>f.status==='warn').forEach(f=>{hints.total++;const warning=f.label+'：'+f.message;if(!warnings.includes(warning))warnings.push(warning);});
    const first = d.pages.find(p => String(p.text || '').trim());
    return {id:d.id,name:d.name,category:d.category || '未分类',pages:d.pages.length,
      recognition:C.docRecognitionStatus(d.pages),review:d.reviewed ? '已核对' : '待核对',
      hints,warnings,exported:!!d.exported,excerpt:first ? Array.from(first.text.replace(/[\r\n]/g,'')).slice(0,40).join('') : '',
      pending:C.sessionSummary([d]).pending===1,needs:d.pages.some(needsPage)};
  });
}
function summarize(docs,precomputedRows){
  const rs = precomputedRows || rows(docs);
  return {total:rs.length,pages:rs.reduce((n,r)=>n+r.pages,0),reviewed:rs.filter(r=>r.review==='已核对').length,
    pending:rs.filter(r=>r.pending).length,needs:rs.filter(r=>r.needs).length,
    warning:rs.filter(r=>r.warnings.length).length,exported:rs.filter(r=>r.exported).length};
}
function filterRows(list,options){
  const {status='all',query=''} = options || {}, q = String(query).toLocaleLowerCase('zh-CN');
  return list.filter(r => String(r.name).toLocaleLowerCase('zh-CN').includes(q) &&
    (status==='all' || status==='pending' && r.pending || status==='reviewed' && r.review==='已核对' ||
      status==='needs' && r.needs || status==='warning' && r.warnings.length));
}
function sortRows(list,key,dir){
  const value = r => key==='hints' || key==='hints.total' ? r.hints.total : key==='status' ? r.recognition : r[key];
  return list.slice().sort((a,b)=>{
    const x=value(a), y=value(b), sign=dir==='desc' ? -1 : 1;
    return sign * (typeof x==='number' && typeof y==='number' ? x-y : String(x == null ? '' : x).localeCompare(String(y == null ? '' : y),'zh-CN'));
  });
}
function csvCell(value){
  let s = value == null ? '' : Array.isArray(value) ? value.join('；') : String(value);
  if(/^[=+\-@\t\r]/.test(s)) s="'"+s;
  return /[,"\r\n]/.test(s) ? '"'+s.replace(/"/g,'""')+'"' : s;
}
/** Columns are keys or {key,label}; dotted keys address nested values. */
function toCSV(list,columns){
  const cols = columns || Object.keys(list[0] || {});
  const keys = cols.map(c=>typeof c==='string' ? c : c.key);
  const lines = [cols.map(c=>csvCell(typeof c==='string' ? c : c.label || c.key)).join(',')];
  list.forEach(r=>lines.push(keys.map(k=>csvCell(k.split('.').reduce((v,p)=>v == null ? undefined : v[p],r))).join(',')));
  return '\ufeff'+lines.join('\r\n');
}
function toMarkdown(doc){return doc.pages.map((p,i)=>'## 第 '+(i+1)+' 页\n\n'+(p.text || '')).join('\n\n');}
function toJSON(doc,options){
  const {fields={},audit=[],exportedAt=new Date().toISOString()} = options || {};
  const output=options && options.masked ? maskDocument({...doc,fields,audit},options) : {...doc,fields,audit};
  return JSON.stringify({name:output.name,category:output.category || '未分类',pages:output.pages.map((p,i)=>({page:i+1,text:p.text || '',status:p.status})),fields:output.fields,audit:output.audit,exportedAt},null,2);
}
/** Tables accept {header,rows}, {headers,rows} or an array of row arrays. */
function toTablesCSV(tables){
  return '\ufeff'+tables.map((t,i)=>{
    const header=t.header || t.headers;
    const data = Array.isArray(t) ? t : (header ? [header] : []).concat(t.rows || []);
    return ['表 '+(i+1)].concat(data.map(r=>r.map(csvCell).join(','))).join('\r\n');
  }).join('\r\n\r\n');
}
function fileName(base,ext,date){
  const d = date === undefined ? new Date() : new Date(date);
  if(Number.isNaN(d.getTime())) throw new RangeError('日期无效');
  const clean = s => String(s).replace(/[<>:"/\\|?*\x00-\x1f]/g,'').replace(/[. ]+$/g,'');
  let name = clean(base) || '材料';
  if(/^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)/i.test(name)) name='_'+name;
  const pad = n => String(n).padStart(2,'0');
  return name+'_'+d.getFullYear()+pad(d.getMonth()+1)+pad(d.getDate())+'_'+pad(d.getHours())+pad(d.getMinutes())+'.'+(clean(ext).replace(/^\.+/,'') || 'txt');
}
/** Options: idcard/account/phone (default true), names (known names only).
 * Returns {text,counts:{idcard,account,phone,name,total}}; each span counts once.
 * Decimal/grouped amounts and valid compact dates are excluded from accounts.
 */
function mask(text,options){
  const opts=options || {}, source=String(text), spans=[], counts={idcard:0,account:0,phone:0,name:0,total:0};
  function add(start,end,type,replacement){
    if(spans.some(s=>start<s.end && end>s.start)) return;
    spans.push({start,end,replacement}); counts[type]++; counts.total++;
  }
  function scan(re,type,replace){for(const m of source.matchAll(re)) add(m.index,m.index+m[0].length,type,replace(m[0]));}
  if(opts.idcard!==false) scan(/(?<![\d.,])\d{17}[\dXx](?!\d|[.,]\d)/g,'idcard',s=>s.slice(0,6)+'********'+s.slice(-4));
  if(opts.phone!==false) scan(/(?<![\d.,])1[3-9]\d{9}(?!\d|[.,]\d)/g,'phone',s=>s.slice(0,3)+'****'+s.slice(-4));
  if(opts.account!==false){
    const dates=Array.from(source.matchAll(/(?<!\d)(?:19|20)\d{2}(?:[-/.年 ]\d{1,2}[-/.月 ]\d{1,2}日?|\d{4})(?!\d)/g),m=>({start:m.index,end:m.index+m[0].length}));
    for(const m of source.matchAll(/\d+(?: +\d+)*/g)){
      const s=m[0], digits=s.replace(/ /g,''), start=m.index, end=start+s.length;
      if(digits.length<8 || digits.length>30 || /[\d.,]/.test(source[start-1] || '') || /^\d|^[.,]\d/.test(source.slice(end,end+2))) continue;
      if(dates.some(d=>start<d.end && end>d.start)) continue;
      const compact=digits.match(/^((?:19|20)\d{2})(\d{2})(\d{2})$/);
      if(compact){const d=new Date(+compact[1],+compact[2]-1,+compact[3]);if(d.getFullYear()===+compact[1] && d.getMonth()===+compact[2]-1 && d.getDate()===+compact[3]) continue;}
      add(start,end,'account','*'.repeat(digits.length-4)+digits.slice(-4));
    }
  }
  const names=Array.from(new Set(opts.names || [])).filter(n=>typeof n==='string' && n.length>1).sort((a,b)=>b.length-a.length);
  names.forEach(name=>{let pos=source.indexOf(name);while(pos!==-1){add(pos,pos+name.length,'name',Array.from(name)[0]+'*'.repeat(Array.from(name).length-1));pos=source.indexOf(name,pos+name.length);}});
  let result='', offset=0;
  spans.sort((a,b)=>a.start-b.start).forEach(s=>{result+=source.slice(offset,s.start)+s.replacement;offset=s.end;});
  return {text:result+source.slice(offset),counts};
}
/** Clone export data before masking so live fields and in-memory audit stay intact. */
function maskDocument(doc,options){
  const opts=options || {},fields=Array.isArray(doc.fields)?doc.fields:[];
  const nameKeys=['name','payerName','payeeName','partyA','partyB'];
  const names=(opts.names || []).concat(fields.filter(f=>f.type==='name' || !f.type && nameKeys.includes(f.key)).map(f=>f.value));
  const redact=value=>mask(value,{...opts,names}).text;
  function clone(value){
    if(Array.isArray(value))return value.map(clone);
    if(value && typeof value==='object' && Object.getPrototypeOf(value)===Object.prototype){
      const copy={};Object.keys(value).forEach(key=>Object.defineProperty(copy,key,{value:clone(value[key]),enumerable:true,writable:true,configurable:true}));return copy;
    }
    return value;
  }
  const output=clone(doc);
  output.name=redact(doc.name || '');
  output.pages=(doc.pages || []).map(p=>({...clone(p),text:redact(p.text || '')}));
  if(Array.isArray(doc.fields))output.fields=fields.map(f=>({...clone(f),value:redact(f.value || '')}));
  if(Array.isArray(doc.audit))output.audit=doc.audit.map(entry=>{
    const copy=clone(entry);
    if(typeof copy.detail==='string')copy.detail=redact(copy.detail);
    else if(copy.detail){for(const key of ['name','message'])if(typeof copy.detail[key]==='string')copy.detail[key]=redact(copy.detail[key]);}
    return copy;
  });
  return output;
}
function diffLines(original,edited){
  const split=s=>s==='' ? [] : s.replace(/\r\n?/g,'\n').split('\n'), a=split(original), b=split(edited);
  if(a.length>2000 || b.length>2000) return original===edited ? [{type:'same',text:original}] :
    (original ? [{type:'del',text:original}] : []).concat(edited ? [{type:'add',text:edited}] : []);
  const dp=Array.from({length:a.length+1},()=>new Uint16Array(b.length+1));
  for(let i=a.length-1;i>=0;i--) for(let j=b.length-1;j>=0;j--) dp[i][j]=a[i]===b[j] ? dp[i+1][j+1]+1 : Math.max(dp[i+1][j],dp[i][j+1]);
  const out=[];let i=0,j=0;
  while(i<a.length || j<b.length){
    if(i<a.length && j<b.length && a[i]===b[j]){out.push({type:'same',text:a[i++]});j++;}
    else if(i<a.length && (j===b.length || dp[i+1][j]>=dp[i][j+1])) out.push({type:'del',text:a[i++]});
    else out.push({type:'add',text:b[j++]});
  }
  return out;
}
const actions=['import','recognize','retry','edit','restore','field-edit','confirm','export','remove','region-recognize'];
function createAudit(){
  let entries=[];
  const copy=value=>JSON.parse(JSON.stringify(value));
  return {add(entry){
    if(!entry || !actions.includes(entry.action)) throw new RangeError('操作类型无效');
    entries.push(copy({time:entry.time || new Date().toISOString(),doc:entry.doc == null ? '' : entry.doc,page:entry.page == null ? null : entry.page,action:entry.action,detail:entry.detail == null ? '' : entry.detail}));
  },list(){return copy(entries);},clear(){entries=[];}};
}
function toText(list){return list.map(e=>'['+e.time+'] '+e.doc+(e.page == null ? '' : ' 第 '+e.page+' 页')+' | '+e.action+' | '+(typeof e.detail==='string' ? e.detail : JSON.stringify(e.detail))).join('\n');}
function remainingMinutes(samples,remaining,concurrency){return samples.length<2 ? null : Math.ceil(samples.slice(-10).reduce((a,b)=>a+b,0)/Math.min(samples.length,10)*Math.max(0,remaining)/Math.max(1,concurrency)/60000);}
const api={summarize,rows,filterRows,sortRows,toCSV,toMarkdown,toJSON,toTablesCSV,fileName,mask,maskDocument,diffLines,createAudit,toText,remainingMinutes};
if(typeof module!=='undefined' && module.exports) module.exports=api;
else root.OCRResults=api;
})(typeof window==='undefined' ? globalThis : window);
