'use strict';
const test=require('node:test'),assert=require('node:assert/strict'),API=require('../api.js');

test('模型配置接口按接口约定发送方法、路径和请求体',async()=>{
 const calls=[];
 const api=API.create({fetch:async(url,init)=>{calls.push({url,init});
  return {ok:true,status:200,json:async()=>({ok:true})};}});
 await api.listModels();await api.createModel({name:'本机桩'});
 await api.updateModel(2,{api_key:''});await api.deleteModel(2);
 await api.activateModel(3);await api.testModelProfile({id:3,values:{model:'vision'}});
 assert.deepEqual(calls.map(c=>[c.url,c.init.method]),[
  ['/api/admin/models','GET'],['/api/admin/models','POST'],['/api/admin/models/2','PUT'],
  ['/api/admin/models/2','DELETE'],['/api/admin/models/active','PUT'],['/api/admin/models/test','POST']]);
 assert.equal(calls[2].init.body,'{"api_key":""}');
 assert.equal(calls[4].init.body,'{"id":3}');
});
test('会话过期只重登录一次并重放并发请求及请求体',async()=>{
 let authenticated=false,logins=0;const attempts=[];
 const api=API.create({fetch:async(url,init)=>{attempts.push({url,init});return {ok:authenticated,status:authenticated?200:401,json:async()=>authenticated?{ok:true}:{ok:false,error:{code:'UNAUTHORIZED'}}};},reauthenticate:async()=>{logins++;authenticated=true;}});
 await Promise.all([api.saveText(1,1,{version:2,text:'未保存输入'}),api.listDocuments({mine:1})]);assert.equal(logins,1);const saves=attempts.filter(a=>a.init.method==='PUT');assert.equal(saves.length,2);assert.equal(saves[1].init.body,saves[0].init.body);assert.equal(saves[1].init.headers['X-OCR-Request'],'1');
});
test('错误保留冲突详情且网络故障可重试',async()=>{
 const api=API.create({fetch:async()=>({ok:false,status:409,json:async()=>({ok:false,error:{code:'MANUAL_EDIT',message:'目标页含人工修改',details:{pages:[2]}}})})});
 await assert.rejects(api.request('/documents/1/recognize',{method:'POST',body:{scope:'all'}}),e=>e.code==='MANUAL_EDIT'&&e.data.error.details.pages[0]===2);
 await assert.rejects(API.create({fetch:async()=>{throw Error('offline');}}).me(),e=>e.code==='NETWORK'&&e.retryable);
});
