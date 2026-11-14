'use strict';
const Workbench=require('../workbench.js'),Sync=require('../sync.js'),Core=require('../core.js'),fs=require('node:fs'),vm=require('node:vm');
const copy=value=>JSON.parse(JSON.stringify(value));
const tick=()=>new Promise(resolve=>setImmediate(resolve));
function fakeServer(){
 const records=[],documents=[],pending=[];let nextId=1,active=0,peak=0,failure=null;
 function record(method,url,data){records.push({method,url,data:copy(data||{})});}
 function find(id){const d=documents.find(x=>x.id===id);if(!d)throw new Error('材料不存在');return d;}
 function refresh(d){d.recognition=d.pages.some(p=>['waiting','queued','recognizing'].includes(p.status))?'running':d.pages.some(p=>['failed','empty','truncated','cancelled'].includes(p.status))?'needs':'done';d.pages_done=d.pages.filter(p=>p.status==='done').length;d.pages_failed=d.pages.filter(p=>p.status==='failed').length;}
 const api={
  async currentBatch(){record('GET','/batches/current');return {ok:true,batch:{id:1,status:'open'},documents:documents.map(d=>{refresh(d);const summary=copy(d);delete summary.pages;return summary;})};},
  async createDocument(data){record('POST','/documents',data);const id=nextId++,d={id,batch_id:1,name:data.name,category:data.category||'未分类',page_count:data.page_count,review_status:'pending',export_count:0,version:1,editable:true,fields:[],checklist:[],created_at:'2026-11-13T08:00:00+08:00',pages:Array.from({length:data.page_count},(_,index)=>({id:id*100+index+1,page_no:index+1,status:'waiting',text:'',model_text_changed:false,version:1,image_url:null}))};refresh(d);documents.push(d);return {ok:true,document:copy(d)};},
  async getDocument(id){record('GET','/documents/'+id);const d=find(id);refresh(d);return {ok:true,document:copy(d)};},
  async getPageImage(){return new Blob(['fictional'],{type:'image/png'});},
  uploadPage(id,n,blob){record('PUT','/documents/'+id+'/pages/'+n+'/image',{size:blob.size});active++;peak=Math.max(peak,active);const d=find(id),p=d.pages[n-1];p.status='queued';refresh(d);return new Promise((resolve,reject)=>pending.push(()=>{active--;if(failure==='upload'){p.status='waiting';refresh(d);reject(Object.assign(new Error('上传连接中断'),{retryable:true}));return;}p.status=d.cancelled?'cancelled':failure==='recognition'?'failed':'done';p.text=p.status==='done'?'虚构模型文字':'';p.model_text_changed=false;p.error_message=p.status==='failed'?'模型超时，请重试':'';p.image_url='/api/pages/'+p.id+'/image';p.version++;d.version++;refresh(d);resolve({ok:true,page:copy(p)});}));},
  async saveText(id,n,data){record('PUT','/documents/'+id+'/pages/'+n+'/text',data);const d=find(id),p=d.pages[n-1];if(data.version!==p.version)throw Object.assign(new Error('保存冲突'),{status:409,code:'CONFLICT'});p.text=data.text;p.model_text_changed=true;p.version++;d.review_status='pending';d.version++;return {ok:true,page:copy(p)};},
  async updateDocument(id,data){record('PUT','/documents/'+id,data);const d=find(id);if(data.version!==d.version)throw Object.assign(new Error('保存冲突'),{status:409,code:'CONFLICT'});Object.assign(d,data,{version:d.version+1});return {ok:true,document:copy(d)};},
  async reviewDocument(id,data){record('POST','/documents/'+id+'/review',data);const d=find(id);if(d.pages.some(p=>p.status!=='done'))throw Object.assign(new Error('仍有页面未完成'),{status:409,code:'NOT_READY'});d.review_status='reviewed';d.version++;return {ok:true,document:copy(d)};},
  async cancelDocument(id){record('POST','/documents/'+id+'/cancel');const d=find(id);d.cancelled=true;d.pages.forEach(p=>{if(['queued','recognizing'].includes(p.status))p.status='cancelled';});d.version++;refresh(d);return {ok:true};},
  async retryPage(id,n){record('POST','/documents/'+id+'/pages/'+n+'/retry');const d=find(id),p=d.pages[n-1];p.status='done';p.text='虚构重试结果';p.error_message='';p.version++;d.version++;refresh(d);return {ok:true,page:copy(p)};},
  async deleteDocument(id){record('DELETE','/documents/'+id);documents.splice(documents.indexOf(find(id)),1);return {ok:true};},
  async registerExport(id,data){record('POST','/documents/'+id+'/export',data);find(id).export_count++;return {ok:true};}
 };
 return {api,records,documents,peak:()=>peak,setFailure:value=>failure=value,complete(){pending.splice(0).forEach(f=>f());},uploads:()=>records.filter(r=>r.method==='PUT'&&r.url.endsWith('/image')),pending:()=>pending.length};
}
function controllerHarness(){
 const server=fakeServer(),messages=[],states=[];let documents=[];
 const callbacks={docs:()=>documents,setDocs:value=>documents=value,message:value=>messages.push(value),saveState:(...args)=>states.push(args),changed(){}};
 const controller=Workbench.createController(callbacks,{api:server.api,sync:Sync});
 return {server,controller,messages,states,documents:()=>documents,doc:()=>documents[0],async import(name,count){return controller.add(name,Array.from({length:count||1},()=>new Blob(['fictional'],{type:'image/png'})),{mode:'mock'});},async complete(){server.complete();await tick();await tick();},stop(){controller.stop();controller.saves.dispose();}};
}
function appHarness(integration){
 const server=fakeServer(),nodes=new Map(),listeners={},windowListeners={};let controller,r5api;
 class Element{
  constructor(){this.value='';this._text='';this.children=[];this.style={};this.dataset={};this.clientWidth=400;this.classList={add(){},remove(){}};}
  get textContent(){return this._text;}set textContent(value){this._text=String(value);this.children=[];}
  get firstChild(){return this.children[0];}setAttribute(k,v){this[k]=v;}append(...items){this.children.push(...items);}prepend(item){item.parent=this;this.children.unshift(item);}addEventListener(){}
  getContext(){return {translate(){},rotate(){},drawImage(){}};}click(){if(!this.disabled&&this.onclick)return this.onclick();}remove(){if(this.parent)this.parent.children=this.parent.children.filter(x=>x!==this);}focus(){}querySelector(){return null;}
 }
 const $=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);};$('view').value='page';$('zoom').value='fit';
 const context={console,OCRCore:Core,OCRWorkbench:Workbench,OCRSync:Sync,OCRApi:server.api,OCRMedia:{convert:async file=>Array.from({length:file.count||1},()=>new Blob(['fictional'],{type:'image/png'})),bitmap:async()=>({width:100,height:100,close(){}}),dataURL:async()=> 'data:image/png;base64,iVBORw0KGgo='},
  document:{getElementById:$,createElement:()=>new Element(),createTextNode:text=>({textContent:text}),body:new Element(),addEventListener:(name,fn)=>listeners[name]=fn},
  URL,navigator:{clipboard:{writeText:async()=>{}}},AbortController,DOMException,Blob,Date,Math,Promise,setInterval(){},setTimeout,clearTimeout,
  setupV2UI(A){controller=A.controller;return {async start(){A.setHealth({mode:'mock',limits:{max_file_bytes:100,max_image_bytes:100,max_pages:100}});await controller.load();},render(){},renderSave(){},canWork:()=>true,probe:async()=>{}};}
 };
 if(integration)context.setupR5=A=>{r5api=A;return integration(A);};
 context.window={addEventListener(name,fn){windowListeners[name]=fn;},confirm:()=>true,matchMedia:()=>({matches:true})};
 vm.runInNewContext(fs.readFileSync(require.resolve('../app.js'),'utf8'),context);
 return {$,server,listeners,windowListeners,document:context.document,r5api:()=>r5api,controller:()=>controller,async import(name,count){$('files').onchange({target:{files:[{name,count}],value:''}});await tick();await tick();},async complete(){server.complete();await tick();await controller.load();await tick();},stop(){controller.stop();controller.saves.dispose();}};
}
module.exports={fakeServer,controllerHarness,appHarness,tick};
