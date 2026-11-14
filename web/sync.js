(function(root){
'use strict';
function createSaveQueue(options){
 const settings=options||{},entries=new Map(),later=settings.setTimeout||setTimeout,cancel=settings.clearTimeout||clearTimeout;
 const delay=settings.delay===undefined?800:settings.delay;
 function notify(key,state,detail){if(settings.onState)settings.onState(key,state,detail);}
 function entry(key){if(!entries.has(key))entries.set(key,{payload:null,timer:null,inFlight:null,error:null,generation:0});return entries.get(key);}
 function clearTimer(e){if(e.timer!==null){cancel(e.timer);e.timer=null;}}
 function revision(result){return result&&(result.page&&result.page.version||result.document&&result.document.version||result.version);}
 function run(key){
  const e=entry(key);clearTimer(e);
  if(e.inFlight)return e.inFlight;
  if(e.error)return Promise.reject(e.error);
  if(!e.payload)return Promise.resolve();
  const payload=e.payload,generation=e.generation;e.payload=null;notify(key,'saving');
  e.inFlight=Promise.resolve().then(function(){return settings.save(key,payload);}).then(function(result){
   if(e.generation!==generation)return result;
   const version=revision(result);if(e.payload&&version!==undefined)e.payload=Object.assign({},e.payload,{version:version});
   e.error=null;notify(key,e.payload?'dirty':'saved',result);return result;
  },function(error){
   if(e.generation===generation){e.payload=e.payload||payload;e.error=error;clearTimer(e);notify(key,error&&((error.status===409)||(error.code==='CONFLICT'))?'conflict':'error',error);}
   throw error;
  }).finally(function(){e.inFlight=null;if(e.payload&&!e.error&&e.timer===null)e.timer=later(function(){e.timer=null;return run(key).catch(function(){});},0);});
  return e.inFlight;
 }
 function schedule(key,payload){
  const e=entry(key);e.payload=Object.assign({},e.payload||{},payload);clearTimer(e);
  if(e.error){notify(key,e.error.status===409||e.error.code==='CONFLICT'?'conflict':'error',e.error);return;}
  notify(key,'dirty');e.timer=later(function(){e.timer=null;return run(key).catch(function(){});},delay);
 }
 async function flush(key){
  const keys=key===undefined?Array.from(entries.keys()):[key];
  await Promise.all(keys.map(async function(k){const e=entry(k);clearTimer(e);if(e.inFlight)await e.inFlight;if(e.error)throw e.error;while(e.payload){await run(k);if(e.error)throw e.error;}}));
 }
 async function retry(key){const e=entry(key);if(e.error&&(e.error.status===409||e.error.code==='CONFLICT'))throw e.error;e.error=null;return flush(key);}
 function discard(key){const e=entry(key);clearTimer(e);e.generation++;e.payload=null;e.error=null;notify(key,'saved');}
 function hasPending(key){if(key===undefined)return Array.from(entries.values()).some(function(e){return !!(e.payload||e.inFlight||e.error);});const e=entries.get(key);return !!(e&&(e.payload||e.inFlight||e.error));}
 return {pendingKeys:()=>Array.from(entries.keys()).filter(hasPending),schedule:schedule,flush:flush,retry:retry,discard:discard,hasPending:hasPending,getError:function(key){const e=entries.get(key);return e&&e.error;},dispose:function(){entries.forEach(clearTimer);}};
}
function hasRunning(documents){return (documents||[]).some(function(doc){return doc.recognition==='running'&&(!doc.pages||doc.pages.some(p=>['queued','recognizing','排队中','识别中'].includes(p.serverStatus||p.status)||['waiting','待识别'].includes(p.serverStatus||p.status)&&!!p.blob));});}
function createPoller(options){
 const settings=options||{},later=settings.setTimeout||setTimeout,cancel=settings.clearTimeout||clearTimeout;
 let timer=null,active=false,inFlight=false,generation=0,failures=0,lastError='';
 function schedule(){if(!active||inFlight||timer!==null)return;timer=later(tick,Math.min(30000,(settings.interval===undefined?1500:settings.interval)*Math.pow(2,failures)));}
 async function tick(){
  timer=null;if(!active||inFlight)return;inFlight=true;const requestGeneration=generation;
  try{
   const data=await settings.load();if(requestGeneration!==generation)return;
   if(failures&&settings.onRecovered)settings.onRecovered();failures=0;lastError='';
   if(settings.onData)await settings.onData(data);
   if(requestGeneration===generation)active=hasRunning(Array.isArray(data)?data:data.documents);
  }catch(error){if(requestGeneration===generation){failures++;const signature=error.code||error.message;if(signature!==lastError&&settings.onError)settings.onError(error);lastError=signature;}}
  finally{inFlight=false;schedule();}
 }
 function update(documents){active=hasRunning(documents);if(!active){if(timer!==null){cancel(timer);timer=null;}}else schedule();}
 function stop(){active=false;generation++;if(timer!==null){cancel(timer);timer=null;}}
 return {update:update,stop:stop,isRunning:function(){return active;}};
}
function mergeDocument(local,remote,isDirty){
 if(!local)return remote;const dirty=isDirty||function(){return false;},merged=Object.assign({},local,remote);
 if(dirty('document:'+remote.id))['name','category','fields','checklist','review_status'].forEach(function(key){if(Object.prototype.hasOwnProperty.call(local,key))merged[key]=local[key];});
 const oldPages=new Map((local.pages||[]).map(function(page){return [page.page_no,page];}));
 merged.pages=(remote.pages||[]).map(function(page){const old=oldPages.get(page.page_no);return old&&dirty('page:'+remote.id+':'+page.page_no)?Object.assign({},old,page,{text:old.text,version:old.version}):Object.assign({},old||{},page);});
 return merged;
}
const exported={createSaveQueue:createSaveQueue,createPoller:createPoller,hasRunning:hasRunning,mergeDocument:mergeDocument};
if(typeof module!=='undefined'&&module.exports)module.exports=exported;else root.OCRSync=exported;
})(typeof globalThis!=='undefined'?globalThis:this);
