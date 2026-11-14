(function(root){
'use strict';
const labels={waiting:'待识别',queued:'排队中',recognizing:'识别中',done:'完成',empty:'空结果',truncated:'可能截断',failed:'失败',cancelled:'已取消'};
function normalize(detail,local,isDirty){
 const dirty=isDirty||(()=>false),keep=local&&dirty('d:'+detail.id);
 const out={...detail,uploadEpoch:local&&local.uploadEpoch,uploadTotal:local&&local.uploadTotal,uploaded:local&&local.uploaded,category:detail.category||'未分类',reviewed:detail.review_status==='reviewed',exported:detail.export_count>0,supplemented:local&&local.supplemented||false,source:local&&local.source||{},importedAt:new Date(detail.created_at||Date.now()).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit'})};
 if(keep)for(const key of ['name','category','fields','checklist'])out[key]=local[key];
 out.pages=(detail.pages||[]).map(p=>{
  const old=local&&(local.pages||[]).find(x=>x.id===p.id),pending=old&&dirty('p:'+detail.id+':'+p.page_no);
  const original=typeof p.model_text==='string'?p.model_text:old&&old.original!=null?old.original:p.model_text_changed?null:p.text||'';
  const uploadError=old&&old.uploadError&&p.status==='waiting'?old.uploadError:'';
  return {...p,serverStatus:p.status,status:uploadError?'失败':labels[p.status]||p.status,text:pending?old.text:p.text||'',version:pending?old.version:p.version,original,rotation:old&&old.rotation||0,generation:old&&old.generation||0,blob:p.image_purged?null:old&&old.blob||null,url:p.image_purged?'':p.image_url||old&&old.url||'',uploadError,error:uploadError||p.error_message||(p.status==='waiting'&&!(old&&old.blob)?'上传未完成，需重新导入或取消':''),source:old&&old.source||out.source};
 });
 if(keep||out.pages.some(p=>dirty('p:'+detail.id+':'+p.page_no)))out.reviewed=false;
 return out;
}
function createUploadQueue(options){
 let pending=[],active=0,paused=false;const waiters=[];
 function settled(){if(!pending.length&&!active)waiters.splice(0).forEach(resolve=>resolve());}
 function pump(){while(!paused&&active<2&&pending.length){const job=pending.shift();active++;let promise;try{promise=options.upload(job);}catch(e){promise=Promise.reject(e);}Promise.resolve(promise).catch(e=>{if(options.onError)options.onError(e,job);}).finally(()=>{active--;pump();if(options.onChange)options.onChange();settled();});}settled();}
 return {add(jobs){pending.push(...jobs);pump();},pause(value){paused=value;pump();},remove(predicate){pending=pending.filter(job=>!predicate(job));settled();},size:()=>pending.length+active,idle:()=>!pending.length&&!active?Promise.resolve():new Promise(resolve=>waiters.push(resolve))};
}
function createController(A,options){
 const api=options.api,S=options.sync;let batch=null,loading=false,stopped=false,epoch=0,reloadRequested=false;
 const states=new Map(),locks=new Map(),failedUploads=new Map(),objectURLs=new Set();
 function release(url){if(objectURLs.has(url)){URL.revokeObjectURL(url);objectURLs.delete(url);}}
 const find=id=>A.docs().find(d=>d.id===id),key=(id,n)=>n==null?'d:'+id:'p:'+id+':'+n;
 const dirty=k=>saves.hasPending(k)||['saving','error','conflict'].includes(states.get(k));
 function apply(remote,ownSave){const old=find(remote.id),next=normalize(remote,old,dirty);if(old){
   if(ownSave){next.version=remote.version;next.pages.forEach(p=>{const rp=remote.pages.find(x=>x.page_no===p.page_no);p.version=rp.version;});}
   const pages=next.pages.map(p=>{const prior=old.pages.find(x=>x.id===p.id);if(prior){if(prior.url!==p.url)release(prior.url);Object.assign(prior,p);return prior;}return p;});Object.assign(old,next,{pages});return old;
  }A.setDocs(A.docs().concat(next));return next;}
 function serial(id,fn){const previous=locks.get(id)||Promise.resolve(),next=previous.catch(()=>{}).then(fn);locks.set(id,next);next.finally(()=>{if(locks.get(id)===next)locks.delete(id);}).catch(()=>{});return next;}
 const saves=S.createSaveQueue({delay:800,onState(k,state,error){states.set(k,state);if(A.saveState)A.saveState(k,state,error);},save(k,payload){return serial(payload.id,async()=>{
   const d=find(payload.id);if(!d||d.editable===false)throw new Error('材料只读');
   if(payload.n!=null){const p=d.pages.find(x=>x.page_no===payload.n);await api.saveText(d.id,payload.n,{version:p.version,text:p.text});}
   else {const fields={name:d.name,category:d.category,fields:d.fields||[],checklist:d.checklist||[]};try{await api.updateDocument(d.id,{version:d.version,...fields});}catch(error){if(error.status!==409||!error.document||!Number.isInteger(error.document.version))throw error;d.version=error.document.version;await api.updateDocument(d.id,{version:d.version,...fields});}}
   const result=await api.getDocument(d.id);apply(result.document,true);if(A.changed)A.changed(false);return result;
  });}});
 const poller=S.createPoller({interval:1500,load:()=>load(false),onData(){},onRecovered:()=>A.message('已恢复连接'),onError:e=>A.message('刷新识别状态失败：'+e.message)});
 async function load(initial){if(stopped)return A.docs();if(loading){reloadRequested=true;return A.docs();}const token=epoch;loading=true;try{const result=await api.currentBatch();if(stopped||token!==epoch)return [];batch=result.batch;const ids=new Set(result.documents.map(d=>d.id));
  A.setDocs(A.docs().filter(d=>ids.has(d.id)));for(const summary of result.documents){const local=find(summary.id);if(initial||!local||summary.recognition==='running'||summary.version!==local.version||local.recognition==='running'||summary.recognition!==local.recognition||summary.pages_done!==local.pages_done||summary.pages_failed!==local.pages_failed||summary.updated_at!==local.updated_at){const detail=await api.getDocument(summary.id);if(stopped||token!==epoch)return [];const wasRunning=local&&local.recognition==='running';const d=apply(detail.document);if((wasRunning&&d.recognition!=='running'||initial&&d.recognition!=='running'&&!(d.fields||[]).length&&A.hasTemplate&&A.hasTemplate(d))&&A.recognized)A.recognized(d);}}
  if(stopped)return [];if(A.changed)A.changed(initial);poller.update(A.docs());return A.docs();
 }finally{if(token===epoch){loading=false;if(reloadRequested&&!stopped){reloadRequested=false;Promise.resolve().then(()=>load(false)).catch(()=>{});}}}}
 const uploads=createUploadQueue({upload:async job=>{if(!find(job.id))return;const d=find(job.id),p=d.pages[job.index];p.uploadError='';const result=await api.uploadPage(d.id,p.page_no,job.blob);p.blob=null;release(p.url);p.url=result.page&&result.page.image_url||'/api/pages/'+p.id+'/image';job.blob=null;if(d.uploadEpoch!==job.epoch&&job.epoch!==undefined)return;d.uploaded=(d.uploaded||0)+1;failedUploads.delete(key(d.id,p.page_no));p.status='排队中';p.serverStatus='queued';if(A.changed)A.changed(false);await load(false);poller.update(A.docs());},onError(e,job){const d=find(job.id);if(!d)return;const p=d.pages[job.index];if(e.status===409||d.uploadEpoch!==job.epoch&&job.epoch!==undefined){failedUploads.delete(key(d.id,p.page_no));p.status='已取消';p.serverStatus='cancelled';p.uploadError='';}else{failedUploads.set(key(d.id,p.page_no),job);p.uploadError=e.message;p.status='失败';A.message('上传失败，可重试：'+e.message);}if(A.changed)A.changed(false);},onChange(){if(A.changed)A.changed(false);}});
 async function flush(id){await saves.flush();const bad=Array.from(states).some(([k,s])=>(id==null||k.startsWith('p:'+id+':')||k==='d:'+id)&&['error','conflict'].includes(s));if(bad)throw new Error('存在未保存修改，请重试保存或载入最新');}
 async function mutate(d,fn){if(!d||d.editable===false)return;await flush(d.id);try{await serial(d.id,fn);const result=await api.getDocument(d.id);apply(result.document,true);poller.update(A.docs());if(A.changed)A.changed(false);}catch(error){if(error.code==='CONFLICT'){states.set(key(d.id),'conflict');if(A.saveState)A.saveState(key(d.id),'conflict',error);}throw error;}}
 return {load:()=>load(true),batch:()=>batch,uploads,saves,states,flush,
  flushOnLeave(){for(const k of saves.pendingKeys()){const parts=k.split(':'),d=find(Number(parts[1]));if(!d||d.editable===false)continue;const p=parts[0]==='p'&&d.pages.find(p=>p.page_no===Number(parts[2]));const body=p?{version:p.version,text:p.text}:{version:d.version,name:d.name,category:d.category,fields:d.fields||[],checklist:d.checklist||[]};api.request('/documents/'+d.id+(p?'/pages/'+p.page_no+'/text':''),{method:'PUT',body,keepalive:true,reauth:false}).catch(()=>{});}},
  pause:value=>uploads.pause(value),pending:()=>uploads.size(),stop(){stopped=true;epoch++;loading=false;poller.stop();},resume(){stopped=false;},reset(){stopped=true;epoch++;loading=false;batch=null;poller.stop();uploads.remove(()=>true);for(const k of states.keys())saves.discard(k);states.clear();failedUploads.clear();Array.from(objectURLs).forEach(release);},
  scheduleDoc(d){if(d&&d.editable!==false)saves.schedule(key(d.id),{id:d.id});},scheduleText(d,p){if(d&&d.editable!==false)saves.schedule(key(d.id,p.page_no),{id:d.id,n:p.page_no});},
  async reload(d){const result=await api.getDocument(d.id);for(const k of [key(d.id),...d.pages.map(p=>key(d.id,p.page_no))]){saves.discard(k);states.delete(k);}apply(result.document);if(A.changed)A.changed(true);},
  async add(name,blobs,source){const result=await api.createDocument({name,category:'未分类',page_count:blobs.length}),d=apply(result.document);d.source=source;d.uploaded=0;d.uploadEpoch=0;d.uploadTotal=blobs.length;d.pages.forEach((p,i)=>{p.blob=blobs[i];p.url=URL.createObjectURL(blobs[i]);objectURLs.add(p.url);});if(A.imported)A.imported(d);uploads.add(blobs.map((blob,index)=>({id:d.id,index,blob,epoch:d.uploadEpoch||0})));poller.update(A.docs());return d;},
  async addStream(name,count,produce,source){const result=await api.createDocument({name,category:'未分类',page_count:count}),d=apply(result.document);d.source=source;d.uploaded=0;d.uploadTotal=count;const generation=d.uploadEpoch||0;d.uploadEpoch=generation;if(A.imported)A.imported(d);await produce(async(blob,index)=>{if(d.uploadEpoch!==generation||!find(d.id))throw new Error('上传已取消');const p=d.pages[index];p.blob=blob;uploads.add([{id:d.id,index,blob,epoch:generation}]);if(A.changed)A.changed(false);await uploads.idle();if(d.uploadEpoch!==generation)throw new Error('上传已取消');if(p.uploadError)throw new Error(p.uploadError);});return d;},
  async retry(d,indices){if(!d||d.editable===false)return;await flush(d.id);for(const i of indices){const p=d.pages[i];let waiting=p.serverStatus==='waiting'||p.status==='待识别';if(!waiting){const result=await api.retryPage(d.id,p.page_no);const remote=result.page||(await api.getDocument(d.id)).document.pages.find(x=>x.id===p.id);waiting=remote.status==='waiting';p.serverStatus=remote.status;}if(waiting){if(p.blob){p.uploadError='';uploads.add([{id:d.id,index:i,blob:p.blob,epoch:d.uploadEpoch}]);}else{p.error='上传未完成，需重新导入或取消';A.message('需重新导入');}}}await load(false);poller.update(A.docs());},
  async cancel(d){d.uploadEpoch=(d.uploadEpoch||0)+1;uploads.remove(job=>job.id===d.id);for(const k of failedUploads.keys())if(k.startsWith('p:'+d.id+':'))failedUploads.delete(k);d.uploadTotal=d.uploaded||0;await mutate(d,()=>api.cancelDocument(d.id));},
  async remove(d){await flush(d.id);await api.deleteDocument(d.id);uploads.remove(job=>job.id===d.id);d.pages.forEach(p=>release(p.url));A.setDocs(A.docs().filter(x=>x.id!==d.id));poller.update(A.docs());if(A.changed)A.changed(true);},
  reorder:(d,pageIds)=>mutate(d,()=>api.reorderPages(d.id,{version:d.version,page_ids:pageIds})),
  restore:(d,p)=>mutate(d,()=>api.restorePage(d.id,p.page_no)),review:(d,warnings)=>mutate(d,()=>api.reviewDocument(d.id,{version:d.version,acknowledged_warnings:!!warnings})),
  region:(d,p,image)=>api.recognizeRegion(d.id,p.page_no,{image}),
  async registerExport(d,format,masked){await flush(d.id);await api.registerExport(d.id,{format,masked});d.exported=true;d.export_count=(d.export_count||0)+1;},
  async close(force){await flush();if(uploads.size())throw new Error('请等待上传完成，或先取消材料上传');const result=await api.closeBatch(batch.id,{force:!!force});Array.from(objectURLs).forEach(release);A.setDocs([]);await load(true);return result.summary;}
 };
}
const api={normalize,createUploadQueue,createController};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.OCRWorkbench=api;
})(typeof window==='undefined'?globalThis:window);
