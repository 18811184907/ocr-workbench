'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const C=require('../core.js'),F=require('../fields.js'),R=require('../results.js');

// Only the DOM surface used by setupR5 is emulated; business modules run unchanged.
function harness(docs,hash='',mutate=source=>source){
  let document,clock=0,current=0,api,paused=false;
  const downloads=[],blobs=[],timers=[],calls={rows:[],summaries:[],sensitive:[],dirty:[],persisted:[]},messages=[];
  class Element{
    constructor(tag){this.tagName=tag.toUpperCase();this.children=[];this.parentNode=null;this.dataset={};this.style={};this.attributes={};this.listeners={};this.className='';this.hidden=false;this.value='';this._text='';
      this.classList={contains:c=>this.className.split(/\s+/).includes(c),add:(...cs)=>{this.className=Array.from(new Set(this.className.split(/\s+/).filter(Boolean).concat(cs))).join(' ');},remove:c=>{this.className=this.className.split(/\s+/).filter(x=>x!==c).join(' ');},toggle:(c,on)=>{const active=on===undefined?!this.classList.contains(c):on;active?this.classList.add(c):this.classList.remove(c);return active;}};
    }
    set textContent(value){this._text=String(value);this.children.forEach(c=>c.parentNode=null);this.children=[];}
    get textContent(){return this._text+this.children.map(c=>c.textContent).join('');}
    get firstChild(){return this.children[0]||null;}
    get lastChild(){return this.children[this.children.length-1]||null;}
    append(...nodes){nodes.forEach(n=>{if(typeof n==='string')n=document.createTextNode(n);n.remove();n.parentNode=this;this.children.push(n);});}
    prepend(...nodes){nodes.reverse().forEach(n=>{n.remove();n.parentNode=this;this.children.unshift(n);});}
    before(...nodes){const p=this.parentNode,at=p.children.indexOf(this);nodes.forEach((n,i)=>{n.remove();n.parentNode=p;p.children.splice(at+i,0,n);});}
    after(...nodes){const p=this.parentNode,at=p.children.indexOf(this)+1;nodes.forEach((n,i)=>{n.remove();n.parentNode=p;p.children.splice(at+i,0,n);});}
    remove(){if(this.parentNode){const a=this.parentNode.children,i=a.indexOf(this);if(i>=0)a.splice(i,1);this.parentNode=null;}}
    contains(node){return node===this||this.children.some(c=>c.contains(node));}
    setAttribute(k,v){this.attributes[k]=String(v);}
    getAttribute(k){return Object.prototype.hasOwnProperty.call(this.attributes,k)?this.attributes[k]:null;}
    addEventListener(k,fn){(this.listeners[k]||(this.listeners[k]=[])).push(fn);}
    dispatchEvent(e){e.target=e.target||this;if(this['on'+e.type])this['on'+e.type](e);for(const fn of this.listeners[e.type]||[])fn(e);return true;}
    click(){if(this.tagName==='A'&&this.download)downloads.push({name:this.download,time:clock});return this.dispatchEvent({type:'click',stopPropagation(){},preventDefault(){}});}
    focus(){document.activeElement=this;this.dispatchEvent({type:'focus'});}
    blur(){if(document.activeElement===this)document.activeElement=document.body;this.dispatchEvent({type:'blur'});}
    matches(selector){
      const m=selector.match(/^([a-z]+)?(?:#([\w-]+))?(?:\.([\w-]+))?(?:\[([\w-]+)(?:="([^"]*)")?\])?$/i);if(!m)return false;
      if(m[1]&&this.tagName!==m[1].toUpperCase()||m[2]&&this.id!==m[2]||m[3]&&!this.classList.contains(m[3]))return false;
      if(m[4]){const key=m[4].replace(/^data-/,'').replace(/-([a-z])/g,(_,c)=>c.toUpperCase()),value=m[4].startsWith('data-')?this.dataset[key]:this.getAttribute(m[4]);if(value===undefined||value===null||m[5]!==undefined&&value!==m[5])return false;}
      return true;
    }
    querySelectorAll(selector){
      const parts=selector.trim().split(/\s+/),out=[];
      const matchesChain=n=>{let i=parts.length-1,p=n;if(!p.matches(parts[i--]))return false;while(i>=0){p=p.parentNode;while(p&&!p.matches(parts[i]))p=p.parentNode;if(!p)return false;i--;}return true;};
      const visit=n=>n.children.forEach(c=>{if(matchesChain(c))out.push(c);visit(c);});visit(this);return out;
    }
    querySelector(s){return this.querySelectorAll(s)[0]||null;}
    closest(s){let n=this;while(n){if(s.split(',').some(part=>n.matches(part)))return n;n=n.parentNode;}return null;}
  }
  document=new Element('document');document.body=new Element('body');document.append(document.body);document.createElement=tag=>new Element(tag);document.createTextNode=text=>{const n=new Element('#text');n.textContent=text;return n;};document.getElementById=id=>document.querySelector('#'+id);document.activeElement=document.body;
  const source=fs.readFileSync(require.resolve('../r5.js'),'utf8'),html=fs.readFileSync(require.resolve('../index.html'),'utf8');
  for(const id of Array.from(html.matchAll(/\bid="([^"]+)"/g),m=>m[1])){const n=new Element(['category','view'].includes(id)?'select':id==='editor'?'textarea':'div');n.id=id;document.body.append(n);}
  for(const [tag,cls] of [['main',''],['div','overview'],['div','editorPane'],['div','viewerTools']]){const n=new Element(tag);n.className=cls;document.body.append(n);}
  document.getElementById('modal').hidden=true;
  const A={docs:()=>docs,doc:()=>docs[current],page:()=>docs[current]&&docs[current].pages[0],pageIndex:()=>0,session:()=>1,
    render:()=>api.render(),dirty:d=>{d.reviewed=false;d.exported=false;calls.dirty.push(d);},persistFields:d=>calls.persisted.push(d),message:m=>messages.push(m),modal:async()=>null,sensitive:async list=>{calls.sensitive.push(list);return true;},trackURL(){},releaseURL(){},stopEditing(){},focusField(){},retry(){},select:id=>{current=docs.findIndex(d=>d.id===id);},paused:()=>paused,pause:v=>paused=v,eta:()=>2};
  const results={...R,rows:list=>{const value=R.rows(list);calls.rows.push(value);return value;},summarize:(list,rows)=>{calls.summaries.push(rows);return R.summarize(list,rows);}};
  const context={document,window:{addEventListener(){},confirm:()=>true},location:{hash},OCRCore:C,OCRFields:F,OCRResults:results,Blob,URL:{createObjectURL:blob=>{blobs.push(blob);return String(Math.random());},revokeObjectURL(){}},setTimeout:(fn,ms)=>{const t={fn,ms,at:clock+ms};timers.push(t);return t;},clearTimeout:t=>{const at=timers.indexOf(t);if(at>=0)timers.splice(at,1);},console};
  vm.runInNewContext(mutate(source),context);api=context.setupR5(A);
  const advance=ms=>{clock+=ms;for(const t of timers.slice())if(t.at<=clock){timers.splice(timers.indexOf(t),1);t.fn();}};
  return {api,A,docs,document,downloads,blobs,timers,calls,messages,advance,$:id=>document.getElementById(id)};
}
const material=(id,extra={})=>({id,name:'material'+id+'.png',category:'未分类',reviewed:true,pages:[{status:'完成',text:'项目：值',original:'项目：值'}],fields:[],...extra});
const flush=()=>new Promise(resolve=>setImmediate(resolve));

test('编辑文本后的字段重新抽取也提交服务器保存队列',()=>{
 const d=material(1,{category:'业务凭证',reviewed:false}),h=harness([d]);h.api.render();
 d.pages[0].text='付款账号：12345678';h.$('editor').dispatchEvent({type:'input'});h.advance(399);assert.equal(h.calls.persisted.length,0);h.advance(1);
 assert.equal(d.fields.find(f=>f.key==='payerAccount').value,'12345678');assert.equal(h.calls.persisted.length,1);assert.equal(h.calls.persisted[0],d);
});

test('结果视图隐藏时不构建行，显示时汇总复用同一份行',()=>{
  const h=harness([material(1)]);h.api.render();assert.equal(h.calls.rows.length,0);
  h.$('resultsView').click();assert.equal(h.calls.rows.length,1);assert.equal(h.calls.summaries[0],h.calls.rows[0]);
  h.$('workView').click();assert.equal(h.calls.rows.length,1);
});
test('批量导出逐份下载且相邻请求间隔 300ms',async()=>{
  const h=harness([material(1),material(2),material(3)],'#results');h.api.render();
  let all=h.$('resultsSelectAll');all.checked=true;all.onchange();
  const action=h.$('resultsBulk').querySelectorAll('button').find(b=>b.textContent==='导出已核对');action.onclick();await flush();
  assert.equal(h.calls.sensitive.length,1);assert.equal(h.downloads.length,1);assert.equal(h.timers.filter(t=>t.ms===300).length,1);
  h.advance(299);await flush();assert.equal(h.downloads.length,1);
  h.advance(1);await flush();assert.equal(h.downloads.length,2);
  h.advance(299);await flush();assert.equal(h.downloads.length,2);
  h.advance(1);await flush();assert.deepEqual(h.downloads.map(d=>d.time),[0,300,600]);
});
test('字段 input 实时写回且 render 保留焦点节点与值',()=>{
  const d=material(1,{category:'业务凭证',reviewed:false});d.fields=F.extract('付款账号：12345678','业务凭证');const h=harness([d]);h.api.render();
  const input=h.$('fieldsPanel').querySelectorAll('input').find(n=>n.getAttribute('aria-label')==='付款账号');input.focus();input.value='87654321';input.dispatchEvent({type:'input'});h.api.render();
  assert.equal(h.$('fieldsPanel').querySelectorAll('input').find(n=>n.getAttribute('aria-label')==='付款账号'),input);
  assert.equal(input.value,'87654321');assert.equal(d.fields.find(f=>f.key==='payerAccount').value,'87654321');assert.equal(d.fields.find(f=>f.key==='payerAccount').source,'manual');
  input.value='11112222';h.api.commitFields();assert.equal(d.fields.find(f=>f.key==='payerAccount').value,'11112222');
});
test('clear 清空字段对照审计与框选状态，无材料 render 也清空面板',()=>{
  const d=material(1,{category:'业务凭证'});d.fields=F.extract('付款账号：12345678','业务凭证');const h=harness([d]);h.api.render();
  assert.ok(h.$('fieldsPanel').textContent);h.$('regionSelect').click();assert.equal(h.$('regionSelect').getAttribute('aria-pressed'),'true');
  h.api.log('edit',d,1,'修改');h.$('diffPanel').textContent='修改';h.api.clear();
  assert.equal(h.$('fieldsPanel').textContent,'');assert.equal(h.$('diffPanel').textContent,'');assert.equal(h.api.audit.list().length,0);assert.equal(h.$('regionSelect').getAttribute('aria-pressed'),'false');
  h.$('fieldsPanel').textContent='残留';h.$('diffPanel').textContent='残留';h.docs.length=0;h.api.render();assert.equal(h.$('fieldsPanel').textContent,'');assert.equal(h.$('diffPanel').textContent,'');
});
test('快捷键结果视图和模态框只允许约定按键',()=>{
  const h=harness([material(1)]);assert.equal(h.api.allowsShortcut({key:'Enter',ctrlKey:true}),true);
  h.$('resultsView').click();for(const e of [{key:'Enter',ctrlKey:true},{key:'j'},{key:'f',ctrlKey:true}])assert.equal(h.api.allowsShortcut(e),false);
  for(const key of ['g','?','Escape'])assert.equal(h.api.allowsShortcut({key}),true);
  h.$('workView').click();h.$('modal').hidden=false;for(const key of ['j','g','?','Enter'])assert.equal(h.api.allowsShortcut({key,ctrlKey:true}),false);assert.equal(h.api.allowsShortcut({key:'Escape'}),true);
});
test('队列空闲隐藏预计时间和暂停，暂停时显示剩余页数',()=>{
  const h=harness([material(1)]);h.api.render();assert.equal(h.$('pauseQueue').hidden,true);assert.equal(h.$('remainingTime').hidden,true);
  h.docs[0].pages[0].status='排队中';h.api.render();assert.equal(h.$('pauseQueue').hidden,false);h.$('pauseQueue').click();assert.equal(h.$('remainingTime').textContent,'已暂停 · 剩余 1 页');
});
test('结果筛选下拉与汇总卡选中状态联动',()=>{
  const h=harness([material(1),material(2,{reviewed:false})],'#results');h.api.render();const select=h.$('resultsFilter');select.value='pending';select.onchange();
  const active=h.document.querySelectorAll('.resultCard').filter(n=>n.classList.contains('active'));assert.equal(active.length,1);assert.equal(active[0].dataset.key,'pending');
  h.document.querySelectorAll('.resultCard').find(n=>n.dataset.key==='reviewed').click();assert.equal(select.value,'reviewed');assert.equal(h.document.querySelectorAll('.resultCard').find(n=>n.dataset.key==='reviewed').getAttribute('aria-pressed'),'true');
});
test('受控错误变异会被渲染缓存、字段写回、清空和快捷键断言检出',()=>{
  const hidden=harness([material(1)],'',s=>s.replace('if(view)renderResults();','renderResults();'));hidden.api.render();assert.throws(()=>assert.equal(hidden.calls.rows.length,0),assert.AssertionError);
  const d=material(1,{category:'业务凭证'});d.fields=F.extract('付款账号：12345678','业务凭证');
  const edit=harness([d],'',s=>s.replace('input.oninput=()=>{write();A.render(false);};','input.oninput=()=>{};'));edit.api.render();const input=edit.$('fieldsPanel').querySelectorAll('input').find(n=>n.getAttribute('aria-label')==='付款账号');input.focus();input.value='87654321';input.dispatchEvent({type:'input'});assert.throws(()=>assert.equal(d.fields.find(f=>f.key==='payerAccount').value,'87654321'),assert.AssertionError);
  const cleanup=harness([d],'',s=>s.replaceAll("fields.textContent='';diff.textContent='';",''));cleanup.api.render();cleanup.api.clear();assert.throws(()=>assert.equal(cleanup.$('fieldsPanel').textContent,''),assert.AssertionError);
  const shortcut=harness([material(1)],'#results',s=>s.replace('function allowsShortcut(e){','function allowsShortcut(e){return true;'));assert.throws(()=>assert.equal(shortcut.api.allowsShortcut({key:'Enter',ctrlKey:true}),false),assert.AssertionError);
});
test('受控移除批量下载间隔会被时间断言检出',async()=>{
  const h=harness([material(1),material(2)],'#results',s=>s.replace('setTimeout(resolve,300)','setTimeout(resolve,0)'));h.api.render();const all=h.$('resultsSelectAll');all.checked=true;all.onchange();
  h.$('resultsBulk').querySelectorAll('button').find(b=>b.textContent==='导出已核对').onclick();await flush();h.advance(0);await flush();assert.throws(()=>assert.equal(h.downloads.length,1),assert.AssertionError);
});
test('汇总摘要先脱敏再截断，姓名跨摘要边界仍受保护',async()=>{
 const name='张测试',d=material(1,{name:name+'11010519491231002X.png',fields:[{key:'name',label:'姓名',type:'name',value:name}],pages:[{status:'完成',text:'甲'.repeat(38)+name+' 11010519491231002X'}]});
 const h=harness([d],'#results');h.api.render();const all=h.$('resultsSelectAll');all.checked=true;all.onchange();
 const mask=h.$('maskExport');mask.checked=true;mask.onchange();
 h.$('resultsBulk').querySelectorAll('button').find(b=>b.textContent==='导出汇总 CSV').onclick();await flush();
 assert.equal(h.calls.sensitive.length,1);const csv=await h.blobs[0].text();assert.ok(!csv.includes('张测'));assert.ok(!csv.includes('11010519491231002X'));assert.match(csv,/张\*/);
});
