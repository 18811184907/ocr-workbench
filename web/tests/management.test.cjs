'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
class Element{
 constructor(tag){this.tagName=tag;this.children=[];this.attrs={};this.handlers={};this.value='';this.classList={add(){}};this.style={};this._text='';}
 appendChild(x){x.parent=this;this.children.push(x);return x;}
 replaceChild(x,old){const i=this.children.indexOf(old);if(i<0)throw new Error('not a child');x.parent=this;this.children[i]=x;return old;}
 setAttribute(k,v){this.attrs[k]=v;}
 querySelector(selector){const match=selector.match(/^\[aria-label="([^"]+)"\]$/);return match ? flat(this).find(n=>n.attrs['aria-label']===match[1]) : null;}
 addEventListener(k,f){this.handlers[k]=f;}
 get textContent(){return this._text+this.children.map(x=>x.textContent).join('');}
 set textContent(v){this._text=String(v);this.children=[];}
 get elements(){return flat(this).filter(x=>['input','select','textarea','button'].includes(x.tagName));}
 click(){if(!this.disabled&&this.handlers.click)return this.handlers.click({preventDefault(){}});}
 focus(){this.focused=true;} select(){} reset(){this.elements.forEach(x=>x.value='');}
 remove(){if(this.parent)this.parent.children=this.parent.children.filter(x=>x!==this);}
}
const flat=n=>[n].concat(n.children.flatMap(flat));
const settle=async()=>{for(let i=0;i<20;i++)await Promise.resolve();};

function modelHarness(existing,overrides={}){
 const host=new Element('section');
 global.document={createElement:t=>new Element(t),body:new Element('body')};
 global.window={confirm:()=>true};
 const saved=[],tested=[];
 const api=Object.assign({listModels:async()=>({items:[existing],active_id:0}),
  getSettings:async()=>({settings:{mode:'mock'}}),
  updateModel:async(id,body)=>saved.push({id,body}),
  createModel:async body=>saved.push({body}),
  testModelProfile:async body=>{tested.push(body);return {result:{passed:true,latency_ms:5,sample_text:'桩文字'}};}
 },overrides);
 const models=require('../management-models.js').mount(host,{api,core:require('../core.js')});
 return {host,models,saved,tested};
}
const profile={id:1,name:'测试模型',protocol:'openai',base_url:'http://localhost/v1',
 endpoint:'http://localhost/v1/chat/completions',model:'vision',prompt:'OCR:',max_tokens:4096,
 temperature:0,extra_header_names:['x-secret'],extra_body:{},key_configured:true,locked:[],active:false};
const findTest=(host,id)=>flat(host).find(n=>n.attrs['data-testid']===id);

test('模型编辑留空密钥和请求头保持，显式清除发空串，JSON错在表单内',async()=>{
 const h=modelHarness(profile);await h.models.load();
 await findTest(h.host,'model-edit-1').click();
 let form=findTest(h.host,'model-form');
 assert.equal(form.noValidate,true);
 assert.ok(form.textContent.includes('x-secret'));
 findTest(h.host,'model-field-name').value='修改名称';
 await form.handlers.submit({preventDefault(){}});
 assert.equal(h.saved[0].body.name,'修改名称');
 assert.equal(Object.hasOwn(h.saved[0].body,'api_key'),false);
 assert.equal(Object.hasOwn(h.saved[0].body,'extra_headers'),false);
 await findTest(h.host,'model-edit-1').click();
 form=findTest(h.host,'model-form');
 findTest(h.host,'model-clear-key').checked=true;
 await form.handlers.submit({preventDefault(){}});
 assert.equal(h.saved[1].body.api_key,'');
 await findTest(h.host,'model-edit-1').click();
 form=findTest(h.host,'model-form');
 findTest(h.host,'model-field-extra_body').value='{';
 await form.handlers.submit({preventDefault(){}});
 assert.match(form.textContent,/有效的 JSON/);
 assert.equal(findTest(h.host,'model-field-extra_body').attrs['aria-invalid'],'true');
 assert.equal(h.saved.length,2);
});

test('未保存值测试携带id，显示上游错误和HTTP状态，测试中禁用',async()=>{
 let resolve;
 const h=modelHarness(profile,{testModelProfile:p=>{h.tested.push(p);return new Promise(r=>resolve=r);}});
 await h.models.load();await findTest(h.host,'model-edit-1').click();
 findTest(h.host,'model-field-api_key').value='fake-key';
 const button=findTest(h.host,'model-test');
 const flight=button.click();assert.equal(button.disabled,true);
 resolve({result:{passed:false,code:'UPSTREAM_HTTP',http_status:401,upstream_message:'invalid api key'}});
 await flight;assert.equal(button.disabled,false);
 assert.equal(h.tested[0].id,1);assert.equal(h.tested[0].values.api_key,'fake-key');
 assert.match(findTest(h.host,'model-result').textContent,/401.*invalid api key/);
});

test('后端400定位字段，429留在表单，附加头JSON错误不发请求',async()=>{
 const bad=Object.assign(new Error('名称不合法'),{status:400,data:{error:{details:{field:'name'}}}});
 const h=modelHarness(profile,{updateModel:async()=>{throw bad;},
  testModelProfile:async()=>{throw Object.assign(new Error('繁忙'),{status:429});}});
 await h.models.load();await findTest(h.host,'model-edit-1').click();
 const form=findTest(h.host,'model-form');
 findTest(h.host,'model-field-name').value='新名称';
 await form.handlers.submit({preventDefault(){}});
 assert.match(form.textContent,/名称不合法/);
 assert.equal(findTest(h.host,'model-field-name').attrs['aria-invalid'],'true');
 await findTest(h.host,'model-test').click();
 assert.match(findTest(h.host,'model-result').textContent,/已有测试在进行，请稍候/);
 findTest(h.host,'model-field-extra_headers').value='{';
 await form.handlers.submit({preventDefault(){}});
 assert.equal(findTest(h.host,'model-field-extra_headers').attrs['aria-invalid'],'true');
 assert.match(form.textContent,/有效的 JSON/);
});

test('内置模型只显示五项，锁定项只读且不提交，新增有预设',async()=>{
 const item={...profile,id:0,active:true,locked:['api_url','model','api_key'],temperature:null};
 const h=modelHarness(item);await h.models.load();
 assert.equal(findTest(h.host,'model-delete-0'),undefined);
 await findTest(h.host,'model-edit-0').click();
 for(const key of ['name','protocol','temperature','extra_headers','extra_body'])
  assert.equal(findTest(h.host,'model-field-'+key),undefined,key);
 for(const key of ['base_url','model','api_key'])
  assert.equal(findTest(h.host,'model-field-'+key).readOnly,true,key);
 assert.equal(findTest(h.host,'model-clear-key').disabled,true);
 findTest(h.host,'model-field-prompt').value='新提示词';
 await findTest(h.host,'model-form').handlers.submit({preventDefault(){}});
 assert.deepEqual(h.saved[0],{id:0,body:{prompt:'新提示词'}});
 await findTest(h.host,'model-add').click();
 const preset=findTest(h.host,'model-preset');
 assert.equal(preset.children.length,12);
 preset.value=String(require('../core.js').MODEL_PRESETS.findIndex(p=>p.protocol==='anthropic'));preset.handlers.change();
 assert.equal(findTest(h.host,'model-field-protocol').value,'anthropic');
 assert.match(findTest(h.host,'model-endpoint').textContent,/\/v1\/messages$/);
 assert.match(findTest(h.host,'model-external-warning').textContent,/材料图片会发送到该外部服务/);
});

test('外部模型设为识别模型需确认，正用于识别或分类的模型不能删除，测试成功展示耗时及样例',async()=>{
 let activated=0,deleted=0,question='';
 const builtin={...profile,id:0,name:'默认模型',active:true};
 const ext={...profile,external:true,base_url:'https://example.com/v1'};
 const h=modelHarness(profile,{listModels:async()=>({items:[builtin,ext],active_id:0,classify_model_id:-1}),
  activateModel:async()=>activated++,deleteModel:async()=>deleted++});
 await h.models.load();
 let select=findTest(h.host,'recognize-model');assert.equal(select.value,'0');
 window.confirm=text=>{question=text;return false;};
 select.value='1';await select.handlers.change();
 assert.equal(activated,0);assert.match(question,/example.com/);assert.equal(select.value,'0');
 window.confirm=()=>true;
 select.value='1';await select.handlers.change();await settle();assert.equal(activated,1);
 assert.match(h.host.textContent,/已保存，立即生效/);
 await findTest(h.host,'model-edit-1').click();
 await findTest(h.host,'model-test').click();
 assert.match(findTest(h.host,'model-result').textContent,/测试通过.*5 毫秒\n桩文字/);
 await findTest(h.host,'model-delete-1').click();assert.equal(deleted,1);
 const busy=modelHarness(profile,{listModels:async()=>({items:[builtin,{...profile,id:2,active:true},
  {...profile,id:3,classify:true}],active_id:2})});
 await busy.models.load();
 assert.equal(findTest(busy.host,'model-delete-0'),undefined);
 assert.equal(findTest(busy.host,'model-delete-2').disabled,true);
 assert.match(findTest(busy.host,'model-delete-2').title,/正用于识别/);
 assert.equal(findTest(busy.host,'model-delete-3').disabled,true);
 assert.match(findTest(busy.host,'model-delete-3').title,/正用于分类/);
});

test('新增测试只发values，密钥显示可切换，模拟提示可从stats获取',async()=>{
 const h=modelHarness(profile,{getSettings:async()=>({settings:{items:[]}}),
  getStats:async()=>({model:{mode:'mock'}})});
 await h.models.load();assert.match(h.host.textContent,/测试连接会真实请求所填地址/);
 findTest(h.host,'model-add').click();
 findTest(h.host,'model-field-name').value='新模型';
 findTest(h.host,'model-field-base_url').value='http://localhost/v1';
 findTest(h.host,'model-field-model').value='vision';
 findTest(h.host,'model-field-api_key').value='new-key';
 const key=findTest(h.host,'model-field-api_key');
 flat(h.host).find(n=>n.tagName==='button'&&n.textContent==='显示').click();
 assert.equal(key.type,'text');
 await findTest(h.host,'model-test').click();
 assert.equal(Object.hasOwn(h.tested[0],'id'),false);
 assert.equal(h.tested[0].values.api_key,'new-key');
 assert.equal(h.saved.length,0);
});

test('编辑抽屉：超时与并发留空沿用全局，Esc 与遮罩关闭前确认未保存，保存后焦点回到编辑按钮',async()=>{
 const h=modelHarness({...profile,timeout_seconds:null,max_concurrency:null},{getSettings:async()=>
  ({settings:{mode:'live',items:[{key:'timeout_seconds',value:200},{key:'max_concurrency',value:6}]}})});
 await h.models.load();
 const edit=findTest(h.host,'model-edit-1');edit.click();
 const drawer=flat(h.host).find(n=>n.tagName==='aside'),mask=flat(h.host).find(n=>n.className==='model-drawer-mask');
 assert.equal(drawer.hidden,false);assert.equal(mask.hidden,false);
 assert.equal(drawer.attrs.role,'dialog');assert.match(drawer.textContent,/基本.*调用参数.*高级/);
 const timeout=findTest(h.host,'model-field-timeout_seconds'),limit=findTest(h.host,'model-field-max_concurrency');
 assert.equal(timeout.value,'');assert.equal(timeout.placeholder,'200');assert.equal(limit.placeholder,'6');
 assert.match(drawer.textContent,/留空沿用全局 200 秒/);
 timeout.value='600';
 let asked=0;window.confirm=()=>{asked++;return false;};
 drawer.handlers.keydown({key:'Escape',preventDefault(){}});assert.equal(asked,1);assert.equal(drawer.hidden,false);
 mask.handlers.click();assert.equal(asked,2);assert.equal(drawer.hidden,false);
 window.confirm=()=>true;
 limit.value='129';await findTest(h.host,'model-form').handlers.submit({preventDefault(){}});
 assert.equal(h.saved.length,0);assert.match(drawer.textContent,/并发上限应为 1 至 128/);
 limit.value='2';await findTest(h.host,'model-form').handlers.submit({preventDefault(){}});
 assert.equal(h.saved[0].id,1);
 assert.equal(h.saved[0].body.timeout_seconds,600);assert.equal(h.saved[0].body.max_concurrency,2);
 assert.equal(drawer.hidden,true);assert.equal(mask.hidden,true);assert.equal(edit.focused,true);
 findTest(h.host,'model-edit-1').click();
 findTest(h.host,'model-field-name').value='改名';
 await findTest(h.host,'model-form').handlers.submit({preventDefault(){}});
 assert.equal(Object.hasOwn(h.saved[1].body,'timeout_seconds'),false);
 assert.equal(Object.hasOwn(h.saved[1].body,'max_concurrency'),false);
});
function harness(role,overrides,extra){
 const nodes={history:new Element('main'),settings:new Element('main')};
 global.document={getElementById:k=>nodes[k],createElement:t=>new Element(t),body:new Element('body')};
 const removed=[];global.window={confirm:()=>true,addEventListener(){},removeEventListener(name){removed.push(name);}};
 const calls=[];
 const clientApi={listApiClients:async()=>({items:[]})};
 const api=Object.assign(clientApi,{health:async()=>({db:'sqlite'}),listDocuments:async q=>{calls.push(q);return {items:[{id:3,name:'<img onerror=bad>',category:'合同',page_count:1,recognition:'done',review_status:'reviewed'}],total:51};},listUsers:async()=>({items:[]}),getSettings:async()=>({settings:{items:[]}})},overrides);
 const el=(t,s,c)=>{const n=new Element(t);if(s!==undefined)n.textContent=s;if(c)n.className=c;return n;};
 const button=(s,f,c)=>{const n=el('button',s,c);n.type='button';n.addEventListener('click',f);return n;};
 const core=Object.assign({},require('../core.js'));
 const opened=[];const management=require('../management.js').create({api,core,el,button,user:{role},onOpen:id=>opened.push(id),toast(){},...extra});
 return {management,nodes,calls,opened,core,removed};
}

test('管理员在经办人下拉框里按网页或调用方筛选历史材料，经办人没有该筛选',async()=>{
 const h=harness('admin',{listUsers:async()=>({items:[{id:2,display_name:'张三'}]}),listApiClients:async()=>({items:[{id:4,name:'档案系统'}]})});
 await h.management.showHistory();
 const select=flat(h.nodes.history).find(n=>n.name==='user_id');
 assert.ok(select,'经办人筛选');assert.deepEqual(select.children.map(n=>n.textContent),['全部','网页上传','张三','接口：档案系统']);
 const form=flat(h.nodes.history).find(n=>n.attrs['aria-label']==='历史查询条件');
 for(const [value,source,user] of [['web',0,undefined],['c:4',4,undefined],['2',undefined,2]]){
  select.value=value;await form.handlers.submit({preventDefault(){}});
  assert.equal(h.calls.at(-1).api_client_id,source,value);assert.equal(h.calls.at(-1).user_id,user,value);
 }
 assert.equal(flat(h.nodes.history).some(n=>n.name==='api_client_id'),false,'不再单独设来源框');
 const op=harness('operator');assert.equal(flat(op.nodes.history).some(n=>n.name==='user_id'),false);
});

test('对外接口页签显示调用统计，编辑失败保留输入',async()=>{
 const h=harness('admin',{listApiClients:async()=>({items:[{id:4,name:'档案系统',enabled:true,requests:17,pages:9,failures:2}]}),
  updateApiClient:async()=>{throw new Error('名称重复');}});
 h.management.showSettings();
 const tab=findTest(h.nodes.settings,'admin-tab-api-clients');assert.ok(tab,'对外接口页签');
 tab.click();await settle();
 const pane=h.nodes.settings.querySelector('[aria-label="对外接口"]');
 const row=flat(pane).find(n=>n.tagName==='tr'&&n.textContent.includes('档案系统'));
 assert.deepEqual(row.children.slice(0,5).map(n=>n.textContent),['档案系统','启用','17','9','2']);
 flat(row).find(n=>n.textContent==='编辑').click();
 const form=flat(pane).find(n=>n.tagName==='form');
 const name=form.elements.find(n=>n.name==='api_name');name.value='新名称';
 await form.onsubmit({preventDefault(){}});await settle();
 assert.match(pane.textContent,/名称重复/);assert.equal(name.value,'新名称');
});

test('保存期间刷新页签仍能领取一次性密钥，关闭后移除明文',async()=>{
 let finish,posted;
 const h=harness('admin',{createApiClient:data=>{posted=data;return new Promise(resolve=>finish=resolve);}});
 h.management.showSettings();
 const tab=findTest(h.nodes.settings,'admin-tab-api-clients');
 tab.click();await settle();
 const pane=h.nodes.settings.querySelector('[aria-label="对外接口"]');
 flat(pane).find(n=>n.tagName==='button'&&n.textContent==='新建调用方').click();
 const form=flat(pane).find(n=>n.tagName==='form');
 form.elements.find(n=>n.name==='api_name').value=' 档案系统 ';
 const saved=form.onsubmit({preventDefault(){}});
 assert.deepEqual(posted,{name:'档案系统',allowed_ips:'',rate_per_minute:60,daily_pages:2000,max_inflight_pages:0,enabled:true,note:'',expires_at:null});
 tab.click();await settle();
 finish({api_key:'mock-secret'});await saved;
 const dialog=findTest(document.body,'admin-secret-dialog');assert.ok(dialog,'保存响应仍显示');
 const key=flat(dialog).find(n=>n.tagName==='input');assert.equal(key.value,'mock-secret');
 assert.match(dialog.textContent,/关闭后无法再次查看/);
 findTest(dialog,'admin-secret-close').click();
 assert.equal(key.value,'');assert.equal(findTest(document.body,'admin-secret-dialog'),undefined);
});

test('运行状态从健康接口显示数据库类型及读取失败',async()=>{
 for(const backend of ['sqlite','mysql']){
  const h=harness('admin',{health:async()=>({db:backend})});await settle();
  const pane=h.nodes.settings.querySelector('[aria-label="运行状态"]');
  assert.ok(pane.textContent.includes('数据库：'+(backend==='mysql'?'MySQL':'SQLite')));
 }
 const h=harness('admin',{health:async()=>{throw new Error('offline');}});await settle();
 assert.ok(h.nodes.settings.textContent.includes('数据库：暂时无法获取'));
});
test('history defaults to reviewed, paginates and opens text-safe names',async()=>{
 const h=harness('operator');await h.management.showHistory();await settle();
 assert.equal(h.calls[0].review_status,'reviewed');assert.equal(h.calls[0].page,1);
 assert.equal(h.calls[0].page_size,50);assert.ok(h.nodes.history.textContent.includes('识别完成'));assert.ok(h.nodes.history.textContent.includes('第 1 / 2 页'));
 assert.ok(h.nodes.history.textContent.includes('<img onerror=bad>'));
 assert.equal(flat(h.nodes.history).some(n=>n.name==='user_id'),false);
 flat(h.nodes.history).find(n=>n.tagName==='button'&&n.textContent==='打开').click();await settle();assert.deepEqual(h.opened,[3]);
 flat(h.nodes.history).find(n=>n.textContent==='下一页'&&n.tagName==='button').click();await settle();assert.equal(h.calls[1].page,2);
 h.management.hide();assert.equal(h.nodes.history.hidden,true);
});

test('history custom dates allow either endpoint, clear on preset change and count conditions',async()=>{
 const h=harness('admin');await h.management.showHistory();
 const nodes=flat(h.nodes.history),form=nodes.find(n=>n.attrs['aria-label']==='历史查询条件');
 const field=name=>nodes.find(n=>n.name===name),toggle=findTest(h.nodes.history,'history-filter-toggle');
 assert.ok(toggle,'mobile filter toggle exists');
 assert.equal(toggle.textContent,'筛选');assert.equal(toggle.attrs['aria-expanded'],'false');
 toggle.click();assert.equal(toggle.attrs['aria-expanded'],'true');
 field('date_preset').value='custom';form.handlers.change();
 assert.equal(field('from').parent.parent.hidden,false);
 for(const endpoint of ['from','to']){
  field('from').value='';field('to').value='';field(endpoint).value='2026-11-01';
  await form.handlers.submit({preventDefault(){}});
  const query=h.calls[h.calls.length-1];assert.equal(query[endpoint],'2026-11-01');
  assert.equal(query[endpoint==='from'?'to':'from'],undefined);
 }
 field('q').value='名称';field('category').value='合同';form.handlers.input();
 assert.equal(toggle.textContent,'筛选 · 2');
 // 核对状态是常显的分段按钮，不计入「筛选」角标；点按即查询并切换选中态。
 field('review_status').value='';form.handlers.change();assert.equal(toggle.textContent,'筛选 · 2');
 const calls=h.calls.length;findTest(h.nodes.history,'history-review-pending').click();await settle();
 assert.equal(h.calls.length,calls+1);assert.equal(h.calls[h.calls.length-1].review_status,'pending');
 assert.equal(findTest(h.nodes.history,'history-review-pending').attrs['aria-pressed'],'true');
 assert.equal(findTest(h.nodes.history,'history-review-reviewed').attrs['aria-pressed'],'false');
 field('date_preset').value='all';form.handlers.change();
 assert.equal(field('from').value,'');assert.equal(field('to').value,'');
 assert.equal(field('from').parent.parent.hidden,true);
 await form.handlers.submit({preventDefault(){}});
 assert.equal(h.calls[h.calls.length-1].from,undefined);
 h.management.hide();
});
test('operators cannot load settings',async()=>{
 let count=0;const h=harness('operator',{getSettings:async()=>{count++;return {};}});h.management.showSettings();await settle();assert.equal(count,0);assert.equal(h.nodes.settings.hidden,true);
});

test('历史记录勾选多份材料合并导出：未完成的不可选、有上限、取消不登记',async()=>{
 const docs=[1,2,3,4].map(id=>({id,name:'材料'+id+'.pdf',page_count:1,recognition:id===4?'running':'done',review_status:'pending'}));
 const log=[];let agree=false,saved='';const toasts=[];
 const h=harness('operator',{listDocuments:async()=>({items:docs,total:4}),
  checkMerge:async ids=>{log.push('check '+ids);return {merge:{documents:ids.map(id=>({id,name:'材料'+id,reviewed:false,notes:0,repeats:0}))}};},
  getMergedWorkbook:async ids=>{log.push('get '+ids);return 'blob';},registerMergedExport:async ids=>{log.push('register '+ids);}},
  {limits:()=>({export_merge_limit:2}),toast:m=>toasts.push(m),confirm:async m=>{log.push(m);return agree;},
   save:async(blob,name)=>{log.push(name.replace(/\d{8}/,'日期'));return saved;}});
 await h.management.showHistory();
 const root=h.nodes.history,box=id=>findTest(root,'history-pick-'+id),bar=findTest(root,'history-pick-bar'),go=findTest(root,'history-merge');
 const tick=(node,on)=>{node.checked=on;node.handlers.change();};
 assert.equal(bar.hidden,true);assert.equal(box(4).disabled,true);
 tick(box(3),true);assert.equal(bar.hidden,false);assert.equal(go.disabled,true);
 tick(box(1),true);assert.equal(go.disabled,false);
 tick(box(2),true);assert.equal(box(2).checked,false);assert.match(toasts[0],/最多合并 2 份/);
 await go.click();assert.equal(log[0],'check 3,1');assert.match(log[1],/2 份还没有人工核对/);assert.equal(log.length,2);
 agree=true;await go.click();assert.deepEqual(log.slice(-2),['get 3,1','合并导出_2份_日期.xlsx']);
 saved='saved';await go.click();assert.equal(log.at(-1),'register 3,1');assert.equal(bar.hidden,true);assert.equal(box(1).checked,false);
 tick(findTest(root,'history-pick-all'),true);assert.match(bar.textContent,/已选 2 份/);
 findTest(root,'history-pick-clear').click();assert.equal(bar.hidden,true);h.management.hide();
});
test('history cells expose labels for both operator and administrator mobile cards',async()=>{
 for(const role of ['operator','admin']){
  const h=harness(role);await h.management.showHistory();
  const cells=flat(h.nodes.history).find(n=>n.tagName==='tbody').children[0].children;
  const labels=['材料','类别',...(role==='admin'?['经办人']:[]),'页数','识别','核对','上传时间','操作'];
  assert.deepEqual(cells.map(n=>n.attrs['data-label']),labels);
  const badge=cells[1].children[0];assert.match(badge.className,/^category-badge /);assert.ok(badge.textContent);
  assert.equal(flat(cells[0]).some(n=>n.className==='hxSub'),false);
  h.management.hide();
 }
});

test('运行参数移除模型配置字段，保留范围与完整来源说明',async()=>{
 const items=[
  {key:'api_url',type:'string',value:'',max:500,source:'default'},
  {key:'model',type:'string',value:'ocr',max:100,source:'ui'},
  {key:'prompt',type:'string',value:'OCR:',max:500,source:'file'},
  {key:'api_key',type:'string',value:null,configured:true,max:2000,source:'env'},
  {key:'timeout_seconds',type:'int',value:180,min:10,max:1800,source:'default'},
  {key:'upstream_retries',type:'int',value:1,min:0,max:5,source:'ui'},
  {key:'max_concurrency',type:'int',value:2,min:1,max:16,source:'file'},
  {key:'max_region_concurrency',type:'int',value:1,min:1,max:8,source:'env'}
 ].map(item=>Object.assign({group:'model',editable:true,min:0},item));
 const h=harness('admin',{getSettings:async()=>({settings:{items}})});
 h.management.showSettings();await settle();
 findTest(h.nodes.settings,'admin-tab-settings').click();await settle();
 for(const key of ['api_url','api_key','model','prompt','max_tokens'])
  assert.equal(flat(h.nodes.settings).some(n=>n.name===key),false,key);
 assert.ok(h.nodes.settings.textContent.includes('识别调用'));
 for(const label of ['来源：默认值','来源：界面保存','来源：配置文件','来源：环境变量（只读）']){
  assert.ok(h.nodes.settings.textContent.includes(label),label);
 }
 h.management.hide();
});
test('settings uses metadata, locks env, validates with core and shows field error',async()=>{
 const h=harness('admin',{getSettings:async()=>({settings:{items:[{key:'timeout_seconds',label:'超时',group:'model',type:'int',value:180,min:10,max:1800,editable:true,source:'ui'},{key:'upstream_retries',label:'重试',group:'model',type:'int',value:1,editable:false,source:'env'}]}})});
 h.core.validateSettings=()=>{throw Object.assign(new Error('须为整数'),{key:'timeout_seconds'});};
 h.management.showSettings();await settle();findTest(h.nodes.settings,'admin-tab-settings').click();await settle();
 const nodes=flat(h.nodes.settings),form=nodes.find(n=>n.attrs['aria-label']==='系统设置');assert.equal(form.noValidate,true);
 const key=nodes.find(n=>n.name==='upstream_retries');assert.equal(key.disabled,true);
 const tokens=nodes.find(n=>n.name==='timeout_seconds');tokens.value='1.5';await form.handlers.submit({preventDefault(){}});await settle();assert.equal(tokens.attrs['aria-invalid'],'true');assert.ok(h.nodes.settings.textContent.includes('须为整数'));h.management.hide();
});
test('save passes validated payload, reset and model test remain separate operations',async()=>{
 const saved=[],tested=[];let changed;
 const item={key:'timeout_seconds',label:'请求超时',group:'model',type:'int',value:180,default:180,min:10,max:1800,editable:true,source:'ui'};
 const h=harness('admin',{getSettings:async()=>({settings:{items:[item]}}),updateSettings:async p=>saved.push(p),testModel:async p=>{tested.push(p);return {result:{passed:true,latency_ms:2}};}});
 h.core.validateSettings=(items,raw,reset)=>{changed={values:{timeout_seconds:Number(raw.timeout_seconds)},reset:reset.slice()};return changed;};
 h.management.showSettings();await settle();findTest(h.nodes.settings,'admin-tab-settings').click();await settle();let nodes=flat(h.nodes.settings);nodes.find(n=>n.name==='timeout_seconds').value='240';
 await nodes.find(n=>n.attrs['data-testid']==='settings-test-model').click();assert.deepEqual(tested,[{values:{timeout_seconds:240}}]);assert.equal(saved.length,0);
 nodes.find(n=>n.tagName==='button'&&n.attrs['aria-label']==='恢复默认').click();
 await nodes.find(n=>n.attrs['aria-label']==='系统设置').handlers.submit({preventDefault(){}});assert.deepEqual(saved[0].reset,['timeout_seconds']);h.management.hide();
});
test('开启智能分类且分类模型为外网时先提示首页去向；运行参数不再显示分类模型 ID',async()=>{
 const saved=[],questions=[];
 const items=[{key:'classify_model_id',group:'classify',value:1,type:'integer',min:-1,max:99,editable:true},
  {key:'classify_enabled',group:'classify',value:false,type:'boolean',editable:true}];
 const h=harness('admin',{getSettings:async()=>({settings:{items}}),
  listModels:async()=>({items:[{id:0,name:'行内模型',active:true,external:false},{id:1,name:'测试外网模型',external:true}]}),
  updateSettings:async payload=>saved.push(payload)});
 h.core.validateSettings=()=>({values:{classify_enabled:true},reset:[]});
 h.management.showSettings();await settle();findTest(h.nodes.settings,'admin-tab-settings').click();await settle();
 assert.equal(findTest(h.nodes.settings,'setting-classify_model_id'),undefined);
 const form=flat(h.nodes.settings).find(n=>n.attrs['aria-label']==='系统设置');
 findTest(h.nodes.settings,'setting-classify_enabled').checked=true;
 window.confirm=message=>{questions.push(message);return false;};
 await form.handlers.submit({preventDefault(){}});
 assert.equal(saved.length,0);assert.match(questions[0],/首页图片将发往外网.*测试外网模型/);
 window.confirm=()=>true;
 await form.handlers.submit({preventDefault(){}});
 assert.deepEqual(saved[0],{values:{classify_enabled:true},reset:[]});
 h.management.hide();
});
test('user temporary password disappears on close and on hide',async()=>{
 const h=harness('admin',{createUser:async()=>({temporary_password:'FictionalOnly42'})});h.management.showSettings();await settle();
 flat(h.nodes.settings).find(n=>n.attrs['data-testid']==='admin-tab-users').click();await settle();
 const form=flat(h.nodes.settings).find(n=>n.attrs['aria-label']==='新建账号');form.handlers.submit({preventDefault(){}});await settle();
 assert.ok(document.body.textContent.includes('仅显示一次'));assert.equal(flat(document.body).find(n=>n.attrs['aria-label']==='临时密码').value,'FictionalOnly42');
 h.management.hide();assert.equal(document.body.children.length,0);
});
test('history failures remain visible and late responses cannot repaint hidden history',async()=>{
 const h=harness('operator',{listDocuments:async()=>{throw new Error('连接中断');}});await h.management.showHistory();assert.ok(h.nodes.history.textContent.includes('连接中断'));
 h.management.hide();assert.equal(h.nodes.history.hidden,true);
});
test('admin audit filters and pagination call the server with supported fields',async()=>{
 const queries=[];const h=harness('admin',{listAudit:async q=>{queries.push(q);return {items:[{action:'favorite',username:'测试账号',detail:{favorite:true}}],total:21};}});
 h.management.showSettings();await settle();flat(h.nodes.settings).find(n=>n.attrs['data-testid']==='admin-tab-audit').click();await settle();assert.equal(queries[0].page,1);
 const audit=flat(h.nodes.settings).find(n=>n.attrs['aria-label']==='审计日志');flat(audit).find(n=>n.name==='document_id').value='3';
 await flat(audit).find(n=>n.attrs['aria-label']==='审计查询条件').handlers.submit({preventDefault(){}});await settle();assert.equal(queries[1].document_id,'3');
 flat(audit).find(n=>n.tagName==='button'&&n.textContent==='下一页').click();await settle();assert.equal(queries[2].page,2);h.management.hide();
});
test('model connection validates only model values and resets with real core',async()=>{
 const tested=[];
 const h=harness('admin',{getSettings:async()=>({settings:{items:[{key:'timeout_seconds',label:'请求超时',group:'model',type:'int',value:180,default:180,min:10,max:1800,editable:true,source:'ui'},{key:'max_pages',label:'页数上限',group:'image',type:'int',value:30,default:30,min:1,max:1000,editable:true,source:'ui'}]}}),testModel:async p=>{tested.push(p);return {result:{passed:true,latency_ms:1}};}});
 h.management.showSettings();await settle();findTest(h.nodes.settings,'admin-tab-settings').click();await settle();const nodes=flat(h.nodes.settings);nodes.find(n=>n.name==='timeout_seconds').value='240';
 const image=nodes.find(n=>n.name==='max_pages');flat(image.parent.parent).find(n=>n.tagName==='button'&&n.attrs['aria-label']==='恢复默认').click();
 await nodes.find(n=>n.attrs['data-testid']==='settings-test-model').click();assert.deepEqual(tested,[{values:{timeout_seconds:240}}]);h.management.destroy();assert.ok(h.removed.includes('beforeunload'));
});
test('admin history converts user selector into a positive integer for real core',async()=>{
 const h=harness('admin');await h.management.showHistory();const selector=flat(h.nodes.history).find(n=>n.name==='user_id');selector.value='7';
 flat(h.nodes.history).find(n=>n.attrs['aria-label']==='历史查询条件').handlers.submit({preventDefault(){}});await settle();assert.equal(h.calls[1].user_id,7);h.management.hide();
});
test('history renders status tags, mobile cards open material and reset clears every filter',async()=>{
 const items=[{id:5,name:'报表.pdf',category:'',page_count:12,pages_done:8,recognition:'running',review_status:'pending',created_at:'2026-11-24T19:45:00'},
  {id:6,name:'合同.pdf',category:'合同',page_count:9,pages_done:7,pages_failed:2,recognition:'needs',review_status:'pending'}];
 const h=harness('admin',{listDocuments:async q=>{h.calls.push(q);return {items,total:2};}});
 await h.management.showHistory();await settle();
 const text=h.nodes.history.textContent;
 for(const part of ['识别中 8/12','2 页失败','未分类','PDF','第 1 / 1 页','没有符合条件的材料'])assert.ok(text.includes(part),part);
 assert.equal(flat(h.nodes.history).find(n=>n.className==='hxEmpty').hidden,true);
 assert.equal(flat(h.nodes.history).find(n=>n.className==='hxFill').style.width,'67%');
 findTest(h.nodes.history,'history-card-6').click();await settle();assert.deepEqual(h.opened,[6]);
 const nodes=flat(h.nodes.history),field=name=>nodes.find(n=>n.name===name);
 field('q').value='合同';field('category').value='合同';field('recognition').value='needs';field('user_id').value='7';
 field('date_preset').value='custom';field('from').value='2026-11-01';
 findTest(h.nodes.history,'history-reset').click();await settle();
 const query=h.calls[h.calls.length-1];
 for(const key of ['q','category','recognition','user_id','from','to','review_status'])assert.equal(query[key],undefined,key);
 assert.equal(field('date_preset').value,'all');assert.equal(field('from').value,'');
 assert.equal(findTest(h.nodes.history,'history-filter-toggle').textContent,'筛选');
 assert.equal(findTest(h.nodes.history,'history-review-all').attrs['aria-pressed'],'true');
 h.management.hide();
});
test('运行参数行内标记、开关与底部保存栏',async()=>{
 const items=[
  {key:'timeout_seconds',label:'模型超时',group:'model',type:'integer',value:180,default:180,min:10,max:1800,unit:'秒',editable:true,source:'default'},
  {key:'max_file_bytes',label:'文件大小上限',group:'image',type:'integer',value:200*1048576,default:200*1048576,min:1048576,max:500*1048576,unit:'字节',editable:false,source:'env'},
  {key:'password_require_mix',label:'密码同时包含字母与数字',group:'account',type:'boolean',value:true,default:true,editable:true,source:'ui'}
 ];
 const h=harness('admin',{getSettings:async()=>({settings:{items}})});
 h.management.showSettings();await settle();findTest(h.nodes.settings,'admin-tab-settings').click();await settle();
 assert.equal(findTest(h.nodes.settings,'admin-tab-settings').attrs['aria-current'],'page');
 assert.equal(findTest(h.nodes.settings,'admin-tab-models').attrs['aria-current'],'false');
 const text=h.nodes.settings.textContent;
 for(const part of ['运行参数','保存后立即生效','10–1800，默认 180','1–500，默认 200','MB','环境变量锁定','来源：默认值'])assert.ok(text.includes(part),part);
 const summary=findTest(h.nodes.settings,'settings-dirty-summary'),save=findTest(h.nodes.settings,'settings-save');
 assert.equal(summary.textContent,'没有未保存的修改');assert.equal(save.disabled,true);
 const timeout=findTest(h.nodes.settings,'setting-timeout_seconds');timeout.value='240';timeout.handlers.input();
 assert.equal(summary.textContent,'已修改 1 项：模型超时');assert.equal(save.disabled,false);
 assert.equal(timeout.parent.parent.attrs['data-changed'],'true');
 const mix=findTest(h.nodes.settings,'setting-password_require_mix');
 assert.equal(mix.attrs.role,'switch');assert.equal(mix.attrs['aria-checked'],'true');
 mix.checked=false;mix.handlers.change();assert.equal(mix.attrs['aria-checked'],'false');
 assert.equal(summary.textContent,'已修改 2 项：模型超时、密码同时包含字母与数字');
 assert.equal(findTest(h.nodes.settings,'setting-max_file_bytes').disabled,true);
 findTest(h.nodes.settings,'settings-discard').click();
 assert.equal(findTest(h.nodes.settings,'setting-timeout_seconds').value,'180');
 assert.equal(findTest(h.nodes.settings,'setting-password_require_mix').checked,true);
 assert.equal(findTest(h.nodes.settings,'settings-dirty-summary').textContent,'没有未保存的修改');
 h.management.hide();
});
test('模型配置：分类模型下拉改动即保存，标出用于分类的模型，外网先确认，环境变量锁定时只读',async()=>{
 const active={...profile,id:0,name:'识别模型',active:true,external:false};
 const vision={...profile,id:3,name:'通用视觉',model:'qwen-vl',external:true};
 let listing={items:[{...active,classify:true},{...vision,classify:false}],active_id:0,classify_model_id:-1,
  classify_locked:false};
 const updates=[],questions=[];
 const h=modelHarness(profile,{listModels:async()=>listing,updateSettings:async p=>{updates.push(p);
  listing={...listing,classify_model_id:3,items:[{...active,classify:false},{...vision,classify:true}]};}});
 await h.models.load();
 let select=findTest(h.host,'classify-model');
 assert.equal(select.value,'-1');assert.match(select.children[0].textContent,/跟随识别模型（当前：识别模型）/);
 assert.match(findTest(h.host,'model-card-0').textContent,/分类/);
 window.confirm=m=>{questions.push(m);return false;};
 select.value='3';await select.handlers.change();
 assert.equal(updates.length,0);assert.match(questions[0],/首页图片将发往外网.*通用视觉/);assert.equal(select.value,'-1');
 window.confirm=()=>true;
 select.value='3';await select.handlers.change();await settle();
 assert.deepEqual(updates[0],{values:{classify_model_id:3},reset:[]});
 assert.equal(findTest(h.host,'classify-model').value,'3');
 assert.match(findTest(h.host,'model-card-3').textContent,/分类/);
 assert.doesNotMatch(findTest(h.host,'model-card-0').textContent,/分类/);
 listing={...listing,classify_locked:true};await h.models.load();
 assert.equal(findTest(h.host,'classify-model').disabled,true);
 assert.match(h.host.textContent,/已由环境变量设定/);
});
test('模型配置：版面分析服务只进复杂版面下拉，选中即保存，在用不可删；表单隐藏提示词等参数',async()=>{
 const active={...profile,id:0,name:'识别模型',active:true,classify:true};
 const layout={...profile,id:4,name:'版面分析',protocol:'paddlex_layout',endpoint:'http://localhost:8090/layout-parsing'};
 let listing={items:[active,{...layout,layout:false}],active_id:0,classify_model_id:-1,layout_model_id:-1};
 const updates=[];
 const h=modelHarness(profile,{listModels:async()=>listing,updateSettings:async p=>{updates.push(p);
  listing={...listing,layout_model_id:4,items:[active,{...layout,layout:true}]};}});
 await h.models.load();
 const values=id=>findTest(h.host,id).children.map(o=>o.value);
 assert.deepEqual(values('recognize-model'),['0']);
 assert.deepEqual(values('classify-model'),['-1','0']);
 assert.deepEqual(values('layout-model'),['-1','4']);
 const select=findTest(h.host,'layout-model');select.value='4';await select.handlers.change();await settle();
 assert.deepEqual(updates[0],{values:{layout_model_id:4},reset:[]});
 assert.equal(findTest(h.host,'layout-model').value,'4');
 assert.match(findTest(h.host,'model-card-4').textContent,/复杂版面/);
 assert.equal(findTest(h.host,'model-delete-4').disabled,true);
 await findTest(h.host,'model-add').click();
 const preset=findTest(h.host,'model-preset');
 preset.value=String(require('../core.js').MODEL_PRESETS.findIndex(p=>p.protocol==='paddlex_layout'));
 preset.handlers.change();
 const row=key=>findTest(h.host,'model-field-'+key).parent;
 assert.equal(findTest(h.host,'model-field-protocol').value,'paddlex_layout');
 assert.equal(row('prompt').hidden,true);assert.equal(row('max_tokens').hidden,true);assert.equal(row('temperature').hidden,true);
 findTest(h.host,'model-field-base_url').value='http://10.0.0.12:8090';findTest(h.host,'model-field-base_url').handlers.input();
 assert.match(findTest(h.host,'model-endpoint').textContent,/8090\/layout-parsing$/);
 const protocol=findTest(h.host,'model-field-protocol');protocol.value='openai';protocol.handlers.change();
 assert.equal(row('prompt').hidden,false);
});
test('模型配置：上方分类模型、识别模型、复杂版面服务三张卡片（依此顺序），下方模型库表格标用途、类别与参数',async()=>{
 const active={...profile,id:2,name:'当前模型',active:true,classify:true,prompt:'<|grounding|>OCR',
  timeout_seconds:60,max_concurrency:8};
 const h=modelHarness(profile,{listModels:async()=>({items:[active,profile],active_id:2,classify_model_id:-1}),
  getSettings:async()=>({settings:{mode:'mock',items:[{key:'timeout_seconds',value:180},{key:'max_concurrency',value:4}]}}),
  listAdminCategories:async()=>({items:[{id:1,name:'对公开户',model_id:1,enabled:true},
   {id:2,name:'停用类',model_id:1,enabled:false}]})});
 await h.models.load();
 const cards=flat(h.host).filter(n=>/model-purpose-card/.test(n.className||''));
 assert.equal(cards.length,3);
 assert.match(cards[2].textContent,/复杂版面服务.*不用上面的识别模型.*模型库中还没有版面分析服务/);
 assert.equal(findTest(h.host,'layout-model').value,'-1');
 assert.match(cards[1].textContent,/识别模型.*内网$/);assert.doesNotMatch(cards[1].textContent,/超时|并发/);
 assert.match(cards[0].textContent,/分类模型.*PaddleOCR-VL 不能用于分类/);
 assert.equal(findTest(h.host,'recognize-model').value,'2');
 assert.match(findTest(h.host,'model-card-2').textContent,/识别分类带坐标定位/);
 assert.match(findTest(h.host,'model-card-2').textContent,/超时 60 秒 · 并发 4/);
 assert.match(findTest(h.host,'model-card-1').textContent,/沿用全局参数.*类别：对公开户/);
 assert.doesNotMatch(findTest(h.host,'model-card-1').textContent,/停用类/);
 assert.equal(flat(h.host).find(n=>n.className==='model-count').textContent,'共 2 个');
 const hint=flat(h.host).find(n=>n.className==='model-mock-hint');assert.equal(hint.hidden,false);
 assert.equal(hint.attrs.role,'status');
});
test('历史摘要按核对筛选显示共 N 份与待核对 M 份，额外请求失败只显示总数',async()=>{
 const reviewOf=q=>q.review_status||'all';
 const h=harness('admin',{listDocuments:async q=>{h.calls.push(q);
  return {items:[],total:q.review_status==='pending'?4:q.review_status==='reviewed'?7:11};}});
 const summary=()=>findTest(h.nodes.history,'history-summary').textContent;
 await h.management.showHistory();await settle();
 assert.equal(summary(),'共 7 份');assert.equal(h.calls.length,1);
 assert.equal(h.nodes.history.textContent.includes('共 7 份，'),false);
 findTest(h.nodes.history,'history-review-all').click();await settle();
 assert.equal(summary(),'共 11 份 · 待核对 4 份');
 const extra=h.calls[h.calls.length-2],main=h.calls[h.calls.length-1];
 assert.equal(reviewOf(main),'all');assert.equal(main.page_size,50);
 assert.equal(extra.review_status,'pending');assert.equal(extra.page_size,1);assert.equal(extra.page,1);
 findTest(h.nodes.history,'history-review-pending').click();await settle();
 assert.equal(summary(),'共 4 份 · 待核对 4 份');assert.equal(reviewOf(h.calls[h.calls.length-1]),'pending');
 h.management.hide();
 const f=harness('operator',{listDocuments:async q=>{if(q.review_status==='pending')throw new Error('统计失败');return {items:[],total:9};}});
 await f.management.showHistory();await settle();findTest(f.nodes.history,'history-review-all').click();await settle();
 assert.equal(findTest(f.nodes.history,'history-summary').textContent,'共 9 份');
 assert.ok(f.nodes.history.textContent.includes('查询完成'));
 f.management.hide();
 const e=harness('operator',{listDocuments:async()=>{throw new Error('连接中断');}});
 await e.management.showHistory();await settle();assert.equal(findTest(e.nodes.history,'history-summary').textContent,'');
});
test('设置页只有当前分页标题是 h1，左栏没有「设置」标题',async()=>{
 const h=harness('admin');h.management.showSettings();await settle();
 const h1=()=>flat(h.nodes.settings).filter(n=>n.tagName==='h1');
 assert.deepEqual(h1().map(n=>n.textContent),['模型配置']);
 assert.equal(flat(h.nodes.settings).some(n=>n.textContent==='设置'&&/^h/.test(n.tagName)),false);
 for(const [tab,title] of [['settings','运行参数'],['users','账号管理'],['audit','审计日志'],['stats','运行状态'],['models','模型配置']]){
  findTest(h.nodes.settings,'admin-tab-'+tab).click();await settle();
  assert.deepEqual(h1().map(n=>n.textContent),[title],tab);
 }
 h.management.hide();
});
test('账号列表默认只读，点编辑后才可修改，保存后恢复只读',async()=>{
 const updates=[];const people=[{id:7,username:'zhang',display_name:'张三',role:'operator',disabled:false}];
 const h=harness('admin',{listUsers:async()=>({items:people.map(x=>Object.assign({},x))}),updateUser:async(id,v)=>{updates.push([id,v]);Object.assign(people[0],v);return {};}});
 h.management.showSettings();await settle();
 flat(h.nodes.settings).find(n=>n.attrs['data-testid']==='admin-tab-users').click();await settle();
 const inputs=()=>flat(h.nodes.settings).filter(n=>n.attrs['aria-label']==='zhang 姓名');
 assert.equal(inputs().length,0,'只读时没有输入框');
 flat(h.nodes.settings).find(n=>n.attrs['data-testid']==='admin-user-edit-zhang').click();await settle();
 assert.equal(inputs().length,1,'编辑后出现输入框');
 inputs()[0].value='张三丰';
 const pane=flat(h.nodes.settings).find(n=>n.attrs['aria-label']==='账号管理'&&n.tagName==='section');
 flat(pane).find(n=>n.tagName==='button'&&n.textContent==='保存').click();await settle();
 assert.deepEqual(updates,[[7,{display_name:'张三丰',role:'operator',disabled:false}]]);
 assert.equal(inputs().length,0,'保存后恢复只读');
 h.management.hide();
});
