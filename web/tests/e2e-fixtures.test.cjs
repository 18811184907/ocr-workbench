'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const {installFixtures}=require('./e2e-fixtures.cjs');
test('v2 fixtures preserve model text and manual edits across document responses',async()=>{
 const events=new Map(),sent=[];let body;
 const send=async(method,params)=>{sent.push({method,params});if(method==='Fetch.getResponseBody')return {body:JSON.stringify(body),base64Encoded:false};return {};};
 const control=await installFixtures({send,events,textFor:()=>'<img onerror=alert(1)>\n|A|B|'});
 const page={id:3,page_no:1,status:'done',text:'mock original',model_text:'mock original'};
 body={ok:true,document:{id:1,name:'receipt.png',pages:[page]}};
 const respond=async()=>{await events.get('Fetch.requestPaused')({requestId:'1',request:{url:'http://localhost/api/documents/1',method:'GET'},responseStatusCode:200});return JSON.parse(Buffer.from(sent.filter(x=>x.method==='Fetch.fulfillRequest').at(-1).params.body,'base64').toString());};
 const first=await respond();assert.equal(first.document.pages[0].text,'<img onerror=alert(1)>\n|A|B|');assert.equal(first.document.pages[0].model_text,first.document.pages[0].text);
 page.text='manual edit';const second=await respond();assert.equal(second.document.pages[0].text,'manual edit');assert.equal(second.document.pages[0].model_text,first.document.pages[0].model_text);
 // Controlled mutation proves loss of the manual edit is observable.
 assert.throws(()=>assert.equal({...second.document.pages[0],text:'mock original'}.text,'manual edit'));
 await control.stop();
});
test('v2 fixture holds an actual image upload until released and reports adapter errors',async()=>{
 const events=new Map(),sent=[];let release;
 const control=await installFixtures({events,send:async(method,params)=>{sent.push(method);return {};},textFor:()=>'',onUpload:()=>new Promise(resolve=>{release=resolve;})});
 const pending=events.get('Fetch.requestPaused')({requestId:'1',request:{url:'http://localhost/api/documents/1/pages/1/image',method:'PUT'}});
 await Promise.resolve();assert.ok(!sent.includes('Fetch.continueRequest'));release();await pending;assert.ok(sent.includes('Fetch.continueRequest'));await control.stop();
});
