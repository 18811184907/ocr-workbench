const test=require('node:test'),assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const C=require('../core.js');
function setup(responder,integration){const nodes=new Map(),listeners={},requests=[],outstanding=[];let live=0,peak=0;
class Element{constructor(){this.value='';this.textContent='';this.children=[];this.style={};this.dataset={};this.clientWidth=400;this.classList={add(){},remove(){}};}setAttribute(k,v){this[k]=v;}append(...x){this.children.push(...x);}prepend(x){this.children.unshift(x);}addEventListener(){}getContext(){return {translate(){},rotate(){},drawImage(){}};}click(){if(!this.disabled&&this.onclick)return this.onclick();}remove(){}}
const $=id=>{if(!nodes.has(id))nodes.set(id,new Element());return nodes.get(id);};$('view').value='page';$('zoom').value='fit';
const context={console,OCRCore:C,OCRMedia:{convert:async file=>Array.from({length:file.count||1},()=>({})),bitmap:async()=>({width:100,height:100,close(){}}),dataURL:async()=> 'data:image/png;base64,iVBORw0KGgo='},document:{getElementById:$,createElement:()=>new Element(),createTextNode:text=>({textContent:text}),body:new Element(),addEventListener:(n,fn)=>listeners[n]=fn},URL:{createObjectURL:()=> 'blob:test',revokeObjectURL(){}},navigator:{clipboard:{writeText:async()=>{}}},AbortController,DOMException,Blob,Date,Math,Promise,setInterval(){},setTimeout:(fn,ms)=>{if(ms===2000)return setTimeout(fn,1);return setTimeout(fn,ms);},clearTimeout,fetch:async(url,options)=>{if(url==='/api/health')return {ok:true,json:async()=>({mode:'mock',limits:{max_file_bytes:100,max_image_bytes:100,max_pages:100},model:'test'})};const request=JSON.parse(options.body);requests.push(request);live++;peak=Math.max(peak,live);return new Promise((resolve,reject)=>{let finished=false;const finish=()=>{if(finished)return;finished=true;live--;if(options.signal.aborted){reject(new DOMException('取消','AbortError'));return;}resolve(responder?responder(request,requests.length):{ok:true,json:async()=>({ok:true,text:'模型文字',mode:'mock'})});};outstanding.push(finish);options.signal.addEventListener('abort',finish);});}};if(integration)context.setupR5=integration;context.window={addEventListener(){},confirm:()=>true};vm.runInNewContext(fs.readFileSync(require.resolve('../app.js'),'utf8'),context);return {$,requests,outstanding,peak:()=>peak,flush:()=>{outstanding.splice(0).forEach(f=>f());}};}
const tick=()=>new Promise(r=>setTimeout(r,10));
test('暂停保留排队页，进行中完成后不派发，继续恢复',async()=>{
 let api;
 const h=setup(null,A=>{api=A;return {render(){},log(){},recognized(){}};});
 await tick();await h.$('files').onchange({target:{files:[{name:'pause.pdf',count:4}],value:''}});await tick();
 assert.equal(h.requests.length,2);api.pause(true);h.flush();await tick();
 assert.equal(h.requests.length,2);assert.equal(api.paused(),true);
 api.pause(false);await tick();assert.equal(h.requests.length,4);h.flush();await tick();
 assert.match(h.$('docStatus').textContent,/完成/);
});
test('队列最多两页在途，逐页完成，编辑取消核对',async()=>{const h=setup();await tick();await h.$('files').onchange({target:{files:[{name:'a.pdf',count:3}],value:''}});await tick();assert.equal(h.requests.length,2);h.flush();await tick();assert.equal(h.requests.length,3);h.flush();await tick();assert.equal(h.peak(),2);assert.match(h.$('docStatus').textContent,/完成/);h.$('confirm').click();assert.match(h.$('docStatus').textContent,/已核对/);h.$('editor').value='人工修改';h.$('editor').oninput();assert.match(h.$('docStatus').textContent,/待核对/);});
test('可重试错误自动只重试一次，随后手动重试',async()=>{let fail=true;const h=setup(()=>fail?{ok:false,json:async()=>({ok:false,error:{message:'超时',retryable:true}})}:{ok:true,json:async()=>({ok:true,text:'完成',mode:'mock'})});await tick();await h.$('files').onchange({target:{files:[{name:'a.png'}],value:''}});await tick();h.flush();await tick();assert.equal(h.requests.length,2);h.flush();await tick();assert.match(h.$('docStatus').textContent,/失败/);fail=false;h.$('retry').click();await tick();h.flush();await tick();assert.match(h.$('docStatus').textContent,/完成/);});
test('取消任务后不再发出剩余页请求',async()=>{const h=setup();await tick();await h.$('files').onchange({target:{files:[{name:'a.pdf',count:4}],value:''}});await tick();h.$('cancel').click();await tick();assert.equal(h.requests.length,2);assert.match(h.$('docStatus').textContent,/已取消/);assert.equal(h.$('confirm').disabled,true);});

test('empty state and rotation visibility',async()=>{const h=setup();await tick();assert.equal(h.$('emptyState').hidden,false);assert.equal(h.$('recognizeRotation').hidden,true);assert.ok(h.$('retry').title);await h.$('files').onchange({target:{files:[{name:'a.png'}],value:''}});await tick();assert.equal(h.$('emptyState').hidden,true);h.flush();await tick();assert.equal(h.$('pageHint').hidden,true);h.$('rotate').click();assert.equal(h.$('recognizeRotation').hidden,false);for(let i=0;i<3;i++)h.$('rotate').click();assert.equal(h.$('recognizeRotation').hidden,true);});
test('failure hint and confirm reason',async()=>{const h=setup(()=>({ok:false,json:async()=>({ok:false,error:{message:'test failure',retryable:false}})}));await tick();await h.$('files').onchange({target:{files:[{name:'a.png'}],value:''}});await tick();h.flush();await tick();assert.equal(h.$('pageHint').className,'hint error');assert.equal(h.$('pageHint').hidden,false);assert.ok(h.$('confirmReason').textContent);});

test('confirmation respects the active R5 view and commits focused fields first',async()=>{
 let allowed=false,commits=0;
 const h=setup(null,()=>({render(){},log(){},recognized(){},allowsShortcut(){return allowed;},commitFields(){commits++;},warnings(){return [];}}));
 await tick();await h.$('files').onchange({target:{files:[{name:'guard.png'}],value:''}});await tick();h.flush();await tick();
 await h.$('confirm').click();assert.match(h.$('docStatus').textContent,/待核对/);assert.equal(commits,0);
 allowed=true;await h.$('confirm').click();assert.equal(commits,1);assert.match(h.$('docStatus').textContent,/已核对/);
});
