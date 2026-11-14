'use strict';
const {test}=require('node:test'),assert=require('node:assert/strict'),A=require('../admin.js'),Auth=require('../auth.js');
const items=[{key:'max_tokens',type:'integer',value:4096,min:256,max:32768,editable:true},{key:'max_image_bytes',type:'integer',value:15728640,min:1048576,max:52428800,editable:true},{key:'api_key',type:'string',value:null,editable:true}];
test('settings converts MB and sends only changed values and resets',()=>{
 assert.equal(A.displayValue(items[1]),15);
 assert.deepEqual(A.settingsPayload(items,{max_tokens:'8192',max_image_bytes:'15',api_key:''},[]),{values:{max_tokens:8192},reset:[]});
 assert.deepEqual(A.settingsPayload(items,{max_tokens:'',max_image_bytes:'15',api_key:''},['max_tokens']),{values:{},reset:['max_tokens']});
 assert.throws(()=>A.settingsPayload(items,{max_tokens:'255',max_image_bytes:'15',api_key:''},[]),e=>e.key==='max_tokens');
 assert.throws(()=>A.settingsPayload(items,{max_tokens:'4096.5',max_image_bytes:'15',api_key:''},[]));
 assert.deepEqual(A.settingsPayload([{key:'api_url',value:'',type:'string',editable:true}],{api_url:''},[]),{values:{},reset:[]});
});
test('audit settings uses shared Chinese labels and hides secrets',()=>{
 assert.equal(A.formatDetail('settings_update',{changes:[{key:'max_tokens',old:4096,new:8192},{key:'api_key',old:'***',new:'***'}],reset:['session_idle_minutes']}),'输出上限：4096→8192；模型密钥：已更改；恢复默认：会话空闲分钟');
 assert.equal(A.formatDetail('settings_test_model',{passed:true}),'测试模型连接：通过');
});
test('password uses effective policy',()=>{assert.equal(Auth.passwordError('user','abcdef','abcdef',{password_min_length:6,password_require_mix:false}),'');});
test('settings rejects invalid types and ranges and ignores environment locks',()=>{
 const bool={key:'password_require_mix',type:'boolean',value:true,editable:true};assert.throws(()=>A.settingsPayload([bool],{password_require_mix:'false'},[]));assert.deepEqual(A.settingsPayload([bool],{password_require_mix:false},[]),{values:{password_require_mix:false},reset:[]});
 assert.throws(()=>A.settingsPayload(items,{max_tokens:'32769',max_image_bytes:'15',api_key:''},[]));assert.throws(()=>A.settingsPayload(items,{max_tokens:'4096',max_image_bytes:'51',api_key:''},[]));
 assert.deepEqual(A.settingsPayload([{...items[0],source:'env'}],{max_tokens:'8192'},[]),{values:{},reset:[]});
 assert.equal(A.formatDetail('settings_test_model',{passed:false,code:'UPSTREAM_TIMEOUT'}),'测试模型连接：失败（UPSTREAM_TIMEOUT）');
});
class Element{
 constructor(tag){this.tagName=tag;this.children=[];this.attrs={};this.handlers={};this.classList={add(){}};this.value='';this._text='';}
 appendChild(n){this.children.push(n);return n;}setAttribute(k,v){this.attrs[k]=v;}addEventListener(k,v){this.handlers[k]=v;}
 get textContent(){return this._text+this.children.map(n=>n.textContent).join('');}set textContent(v){this._text=v;this.children=[];}
 get elements(){return all(this).filter(n=>['input','button','textarea','select'].includes(n.tagName));}focus(){this.focused=true;}
}
function all(n){return [n,...n.children.flatMap(all)];}async function settle(){for(let i=0;i<20;i++)await Promise.resolve();}
test('dynamic form, locked item, secret, reset, validation and server field errors',async t=>{
 const old=global.document,win=global.window;t.after(()=>{global.document=old;global.window=win;});global.document={createElement:tag=>new Element(tag)};let confirm=false;global.window={confirm:()=>confirm};
 const fixture=require('./settings-fixture.cjs')();fixture.push({key:'model',group:'model',value:'locked',type:'string',source:'env',editable:false});
 const sent=[],tests=[];let reject=false;
 const host=new Element('div'),view=A.mount(host,{user:{role:'admin'},api:{listUsers:async()=>({items:[]}),getSettings:async()=>({settings:{items:fixture}}),updateSettings:async p=>{if(reject)throw {message:'范围错误',data:{error:{details:{key:'max_tokens'}}}};sent.push(p);},testModel:async p=>{tests.push(p);return {result:{passed:true,latency_ms:4}};}}});
 view.show();await settle();all(host).find(n=>n.attrs['data-testid']==='admin-tab-settings').handlers.click();await settle();
 const field=k=>all(host).find(n=>n.name===k),form=all(host).find(n=>n.attrs['aria-label']==='系统设置');
 assert.equal(all(form).filter(n=>n.tagName==='fieldset').length,4);assert.equal(field('max_image_bytes').value,'15');assert.equal(field('model').disabled,true);assert.equal(field('api_key').type,'password');assert.equal(field('api_key').value,'');assert.equal(field('api_key').placeholder,'已配置（不显示）');
 field('max_tokens').value='255';await form.handlers.submit({preventDefault(){}});assert.equal(sent.length,0);assert.equal(field('max_tokens').attrs['aria-invalid'],'true');assert.equal(field('max_tokens').focused,true);
 field('max_tokens').value='8192';assert.equal(view.canLeave(),false);confirm=true;assert.equal(view.canLeave(),true);
 const test=all(form).find(n=>n.attrs['data-testid']==='settings-test-model'),pending=test.handlers.click();assert.equal(test.disabled,true);await pending;assert.deepEqual(tests,[{values:{max_tokens:8192}}]);assert.match(host.textContent,/连接正常，用时 4 毫秒/);
 reject=true;await form.handlers.submit({preventDefault(){}});assert.equal(field('max_tokens').attrs['aria-invalid'],'true');reject=false;
 await form.handlers.submit({preventDefault(){}});assert.deepEqual(sent[0],{values:{max_tokens:8192},reset:[]});assert.match(host.textContent,/已保存，立即生效/);
 const clear=all(form).find(n=>n.textContent==='清除密钥');clear.handlers.click();await form.handlers.submit({preventDefault(){}});assert.deepEqual(sent[1],{values:{},reset:['api_key']});view.destroy();
});
test('media uses effective image and PDF edges with legacy fallbacks',async()=>{
 const vm=require('node:vm'),fs=require('node:fs'),C=require('../core.js');
 for(const custom of [false,true]){const edges=[],sizes=[];const ctx={window:{},Uint8Array,OCRCore:{...C,scaleToFit(w,h,e){edges.push(e);return C.scaleToFit(w,h,e);}},createImageBitmap:async()=>({width:5000,height:3000,close(){}}),pdfjsLib:{GlobalWorkerOptions:{},getDocument:()=>({promise:Promise.resolve({numPages:1,getPage:async()=>({getViewport({scale}){if(scale!==1)sizes.push(scale*100);return {width:100*scale,height:100*scale};},render:()=>({promise:Promise.resolve()}),cleanup(){}})}),destroy:async()=>{}})},document:{createElement:()=>({getContext:()=>({fillRect(){},drawImage(){}}),toBlob:fn=>fn(new Blob(['page']))})}};
 vm.runInNewContext(fs.readFileSync(require.resolve('../media.js'),'utf8'),ctx);const limits={max_file_bytes:100,max_image_bytes:100,max_pages:2,...custom?{pdf_long_edge:3000,image_long_edge:3500}:{}};
 const pdf=new Blob(['%PDF-1.7 fake']);pdf.name='fake.pdf';await ctx.window.OCRMedia.convert(pdf,limits);await ctx.window.OCRMedia.stream(pdf,limits,async(n,produce)=>produce(async()=>{}));
 const png=new Blob([new Uint8Array([137,80,78,71,13,10,26,10])]);png.name='fake.png';await ctx.window.OCRMedia.convert(png,limits);assert.deepEqual(sizes,[custom?3000:2000,custom?3000:2000]);assert.deepEqual(edges,[custom?3500:2560]);}
});
