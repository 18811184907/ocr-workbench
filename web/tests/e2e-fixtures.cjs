'use strict';
// Test-only v2 CDP adapter. GET document/current responses supply model fixtures;
// mutations still reach the real server. Edited text is never overwritten.
async function installFixtures({send,events,textFor,onUpload}){
 const documents=new Map(),pageText=new Map(),errors=[];
 async function jsonResponse(p,body,status=200){await send('Fetch.fulfillRequest',{requestId:p.requestId,responseCode:status,responseHeaders:[{name:'Content-Type',value:'application/json'}],body:Buffer.from(JSON.stringify(body)).toString('base64')});}
 async function handler(p){
  try{
   const url=new URL(p.request.url),image=url.pathname.match(/\/documents\/(\d+)\/pages\/(\d+)\/image$/);
   if(!p.responseStatusCode){
    if(image&&p.request.method==='PUT'){
     const info={filename:documents.get(Number(image[1]))?.name,page:Number(image[2])};
     const fault=onUpload&&await onUpload(info,p);
     if(fault){await jsonResponse(p,{ok:false,error:{code:fault.code,message:'测试注入上传故障',retryable:fault.retryable}},fault.status);return;}
    }
    await send('Fetch.continueRequest',{requestId:p.requestId});return;
   }
   if(p.responseStatusCode!==200){await send('Fetch.continueRequest',{requestId:p.requestId});return;}
   const raw=await send('Fetch.getResponseBody',{requestId:p.requestId});
   const body=JSON.parse(raw.base64Encoded?Buffer.from(raw.body,'base64').toString('utf8'):raw.body);
   for(const doc of [body.document,...(body.documents||[])].filter(Boolean)){
    documents.set(doc.id,doc);
    for(const page of doc.pages||[]){
     if(!['done','truncated','empty'].includes(page.status))continue;
     if(!pageText.has(page.id))pageText.set(page.id,{original:page.model_text,text:textFor(doc.name,page.page_no)});
     const fixture=pageText.get(page.id);
     if(fixture.text===undefined)continue;
     if(page.text===fixture.original)page.text=fixture.text;
     page.model_text=fixture.text;
    }
   }
   if(url.pathname.endsWith('/region')&&body.ok)body.text='框选模拟结果';
   await jsonResponse(p,body);
  }catch(error){errors.push(error);try{await send('Fetch.continueRequest',{requestId:p.requestId});}catch(e){} }
 }
 events.set('Fetch.requestPaused',handler);
 await send('Fetch.enable',{patterns:[
  {urlPattern:'*/api/documents/*/pages/*/image',requestStage:'Request'},
  {urlPattern:'*/api/documents*',requestStage:'Response'},
  {urlPattern:'*/api/batches/current',requestStage:'Response'}
 ]});
 return {documents,errors,stop:async()=>{await send('Fetch.disable');if(errors.length)throw errors[0];}};
}
module.exports={installFixtures};
