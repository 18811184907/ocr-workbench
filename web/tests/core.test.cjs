const test = require('node:test');
const a = require('node:assert/strict');
const c = require('../core.js');
const limits={max_file_bytes:100,max_pages:3};

test('history date presets use local inclusive days and clamp calendar months',()=>{
 const today=new Date(2026,4,31,23,59),stamp=today.getTime();
 for(const [preset,from] of [['today','2026-05-31'],['7d','2026-05-25'],
  ['30d','2026-05-02'],['3m','2026-02-28']])
  a.deepEqual(c.historyDateRange(preset,today),{from,to:'2026-05-31'});
 a.deepEqual(c.historyDateRange('3m',new Date(2024,4,31)),{from:'2024-02-29',to:'2024-05-31'});
 a.deepEqual(c.historyDateRange('3m',new Date(2026,0,15)),{from:'2025-10-15',to:'2026-01-15'});
 a.deepEqual(c.historyDateRange('7d',new Date(2026,0,3)),{from:'2025-12-28',to:'2026-01-03'});
 for(const preset of ['all','custom','invalid','',null])a.deepEqual(c.historyDateRange(preset,today),{});
 a.deepEqual(c.historyDateRange('today',new Date(NaN)),{});
 a.equal(today.getTime(),stamp,'caller date unchanged');
});

test('history custom query preserves either date endpoint independently',()=>{
 const check=build=>{
  for(const endpoint of ['from','to']){
   const query=build(Object.assign(c.historyDateRange('custom',new Date(2026,4,31)),{[endpoint]:'2026-05-01'}));
   a.equal(query[endpoint],'2026-05-01');a.equal(query[endpoint==='from'?'to':'from'],undefined);
  }
 };
 a.throws(()=>check(()=>({})),a.AssertionError);check(c.listQuery);
});

test('修订9 地址解析、外部判定与预设',()=>{
 a.equal(c.modelEndpoint('https://host/v1/','openai'),'https://host/v1/chat/completions');
 a.equal(c.modelEndpoint('https://host/chat/completions/','openai'),'https://host/chat/completions');
 for(const base of ['https://host','https://host/v1','https://host/v1/messages'])
  a.equal(c.modelEndpoint(base,'anthropic'),'https://host/v1/messages');
 a.equal(c.modelEndpoint('http://host/raw/','openai',0),'http://host/raw/');
 a.equal(c.modelEndpoint('','openai'),'');
 for(const host of ['localhost','printer','ocr.local','ocr.internal','ocr.lan','10.1.2.3','172.16.1.2',
  '192.168.1.2','127.0.0.1','169.254.1.2','[::1]','[fc00::1]','[fe80::1]','[::ffff:192.168.1.1]'])
  a.equal(c.isExternalModel('http://'+host),false,host);
 for(const host of ['example.com','8.8.8.8','100.64.0.1','[2606:4700::1111]','[::ffff:8.8.8.8]'])
  a.equal(c.isExternalModel('https://'+host),true,host);
 a.equal(c.isExternalModel(''),false);
 a.equal(c.MODEL_PRESETS.length,12);
 a.equal(c.modelEndpoint('http://10.0.0.12:8090/','paddlex_layout',3),'http://10.0.0.12:8090/layout-parsing');
 a.deepEqual(c.validateModel({protocol:'paddlex_layout'},null),{protocol:'paddlex_layout'});
 c.MODEL_PRESETS.forEach(p=>{
  for(const key of ['label','protocol','base_url','model','prompt','description'])a.equal(typeof p[key],'string');
  a.ok(['openai','anthropic','paddlex_layout'].includes(p.protocol));
 });
 a.equal(c.MODEL_PRESETS[0].prompt,'OCR:');
 a.equal(c.MODEL_PRESETS.find(p=>p.label==='Anthropic Claude').protocol,'anthropic');
 a.ok(c.MODEL_PRESETS.slice(1).filter(p=>p.model!=='deepseek-ai/DeepSeek-OCR')
  .every(p=>p.prompt===c.DEFAULT_MODEL_PROMPT));
});

test('修订9 表单范围、JSON、请求头和内置字段校验',()=>{
 const good={name:'测试模型',protocol:'openai',base_url:'http://localhost/v1',model:'vision',
  prompt:'OCR:',max_tokens:'4096',temperature:'',extra_headers:'',extra_body:'{}',api_key:''};
 a.deepEqual(c.validateModel(good),{name:'测试模型',protocol:'openai',base_url:'http://localhost/v1',
  model:'vision',prompt:'OCR:',max_tokens:4096,temperature:null,extra_body:{}});
 a.equal(c.validateModel({...good,api_key:'new'}).api_key,'new');
 a.equal(c.validateModel({...good,clear_key:true}).api_key,'');
 for(const [field,value] of [['name',''],['protocol','bad'],['base_url','ftp://host'],
  ['base_url','http://user:secret@host'],['model',''],['prompt',''],['max_tokens','15'],
  ['max_tokens','16.5'],['temperature','2.1'],['extra_headers','[]'],['extra_headers','{'],
  ['extra_headers','{"Host":"x"}'],['extra_headers','{"x":"a\\nb"}'],['extra_headers','{"x":1}'],
  ['extra_body','{"messages":[]}'],['extra_body','null']])
  a.throws(()=>c.validateModel({...good,[field]:value}),e=>e.field===field,field+' '+value);
 a.throws(()=>c.validateModel({...good,extra_body:JSON.stringify({x:'中'.repeat(3000)})}),e=>e.field==='extra_body');
 a.equal(c.validateModel({...good,max_tokens:'16',temperature:'0'}).max_tokens,16);
 a.equal(c.validateModel({...good,max_tokens:'65536',temperature:'2'}).temperature,2);
 const builtin={id:0,base_url:'',model:'legacy',prompt:'OCR:',max_tokens:4096,locked:['model']};
 a.deepEqual(c.validateModel({base_url:'',model:'legacy',prompt:'OCR:',max_tokens:'8192',api_key:''},builtin),
  {max_tokens:8192});
 a.throws(()=>c.validateModel({model:'changed'},builtin),e=>e.field==='model');
});

test('修订9 导出来源按页去重，空值回落，示例保留样张来源',()=>{
 const d={pages:[{model_label:'甲 · vision'},{model_label:''},{model_label:'甲 · vision'},
  {model_label:'乙 · ocr'}]};
 a.equal(c.exportSource(d),'甲 · vision、乙 · ocr');
 a.match(c.combinedText(d),/来源：甲 · vision、乙 · ocr/);
 a.equal(JSON.parse(c.resultJSON(d)).source,'甲 · vision、乙 · ocr');
 a.equal(c.exportSource({pages:[]}), '模型识别结果');
 a.equal(c.shortModelLabel('智谱 GLM-4V-Flash（备用） · glm-4v-flash'), '智谱 GLM-4V-Flash（备用）');
 a.equal(c.shortModelLabel('千问视觉 · Qwen/Qwen3-VL-32B-Instruct'), '千问视觉 · Qwen/Qwen3-VL-32B-Instruct');
 a.equal(c.shortModelLabel('Qwen3-VL-32B · Qwen/Qwen3-VL-32B'), 'Qwen3-VL-32B · Qwen/Qwen3-VL-32B');
 a.equal(c.shortModelLabel('模拟模式'), '模拟模式');
 a.equal(c.shortModelLabel(''), '');
 a.equal(c.exportSource({sample:true,pages:[]}), 'PaddleOCR-VL-1.6 识别结果');
});
test('v2 材料状态优先级与中文名称',()=>{
 a.equal(typeof c.recognitionStatus,'function');
 a.equal(c.recognitionStatus([]),'waiting');
 a.equal(c.recognitionStatus([{status:'waiting'}]),'waiting');
 a.equal(c.recognitionStatus([{status:'failed'},{status:'queued'}]),'running');
 a.equal(c.recognitionStatus([{status:'done'},{status:'cancelled'}]),'needs');
 a.equal(c.recognitionStatus([{status:'done'}]),'done');
 a.equal(c.recognitionStatus([{status:'unknown'}]),'needs');
 a.equal(c.recognitionName('done'),'识别完成'); a.equal(c.recognitionName('waiting'),'待识别');
 a.equal(c.recognitionName('running'),'识别中'); a.equal(c.recognitionName('needs'),'需处理');
 a.equal(c.recognitionName('unknown'),'需处理'); a.equal(c.statusNames.cancelled,'已取消');
});
test('v2 核对放行列出异常页且不接受空文稿',()=>{
 a.deepEqual(c.reviewReadiness([{page_no:2,status:'truncated',text:'补全'},{page_no:3,status:'done',text:''}]),{allowed:false,warnings:[2],blocked:[3]});
 a.deepEqual(c.reviewReadiness([{status:'empty',text:' '},{status:'cancelled',text:'a'}]),{allowed:false,warnings:[],blocked:[1,2]});
 a.equal(c.reviewReadiness([]).allowed,false);
 a.deepEqual(c.reviewReadiness([{status:'done',text:'流水',warnings:[{code:'check_balance'},{code:'check_date'}]}]),
   {allowed:true,warnings:[1],blocked:[]});
});
test('v2 文件必须为有限正数字节，魔数识别不接受短签名',()=>{
 for(const size of [-1,NaN,Infinity,'10'])a.equal(c.validateFile({name:'x.png',size},limits).ok,false);
 a.deepEqual(c.validateFile({name:'x.JPG',size:100},limits),{ok:true,type:'jpeg',reason:''});
 a.equal(c.sniffType(new Uint8Array([255,216])),null);
 a.equal(c.sniffType(Buffer.from('RIFF0000WEPB')),null);
 for(const [bytes,type] of [[Buffer.from('%PDF-1.7'),'pdf'],[Uint8Array.from([137,80,78,71,13,10,26,10]),'png'],[Uint8Array.from([255,216,255]),'jpeg'],[Buffer.from('RIFF0000WEBP'),'webp']])a.equal(c.sniffType(bytes),type);
 a.equal(c.validateFile({name:'x.exe',size:1},limits).ok,false);a.equal(c.validateFile({name:'x.pdf',size:101},limits).ok,false);a.equal(c.validateFile({name:'x.pdf',size:1},{}).ok,false);
});
test('v2 缩放保持比例且只缩小，受控错误替身能被测试发现',()=>{
 const check=fn=>{a.deepEqual(fn(4000,2000,2000),{width:2000,height:1000});a.deepEqual(fn(100,50,2000),{width:100,height:50});a.deepEqual(fn(1,4000,1000),{width:1,height:1000});};
 a.throws(()=>check(()=>({width:2000,height:2000})),a.AssertionError);check(c.scaleToFit);
 for(const args of [[0,1,2],[1,-1,2],[NaN,1,2],[1,2,Infinity]])a.throws(()=>c.scaleToFit(...args),RangeError);
});
test('v2 导出保留页序模型原文和状态，阅读块不生成HTML',()=>{
 const d={id:4,name:'测试.pdf',review_status:'pending',pages:[{page_no:3,status:'done',model_text:'原文',text:'<img onerror=x>'},{page_no:4,status:'empty',text:''}]};
 a.match(c.combinedText(d),/第 3 页 · 识别完成\n<img onerror=x>/); a.match(c.combinedText(d),/第 4 页 · 空结果/);
 const result=JSON.parse(c.resultJSON(d,'2026-01-01T00:00:00Z')); a.equal(result.source,'模型识别结果'); a.equal(result.document_id,4);a.equal(result.review_status,'pending');a.equal(result.exported_at,'2026-01-01T00:00:00Z');a.equal(result.pages[0].original,'原文');
 a.ok(c.combinedText({pages:[]}));a.deepEqual(JSON.parse(c.resultJSON({id:1,pages:[]})).pages,[]);
 // 修订 26：类别、来源与置信度，页级 warnings 原样带出；缺省时为 null 与空列表。
 const warn=[{code:'repetition',message:'模型输出出现重复循环，已压缩，内容可能不完整'}];
 const tagged=JSON.parse(c.resultJSON({id:5,category:'报表',classification:{source:'model',candidates:[{category:'报表',p:0.9}]},pages:[{page_no:1,status:'truncated',warnings:warn,text:'x'}]}));
 a.equal(tagged.category,'报表');a.deepEqual(tagged.classification,{source:'model',p:0.9});a.deepEqual(tagged.pages[0].warnings,warn);
 a.deepEqual(result.classification,{source:null,p:null});a.equal(result.category,null);a.deepEqual(result.pages[0].warnings,[]);

});
test('v2 设置只发送改动，MB转换与布尔保留，错误定位key',()=>{
 const items=[{key:'max_file_bytes',type:'integer',value:1048576,min:1048576,max:5242880,editable:true},{key:'model',type:'string',value:'ocr',editable:true},{key:'api_key',type:'secret',value:null,editable:true},{key:'password_require_mix',type:'boolean',value:true,editable:true},{key:'timeout_seconds',type:'integer',value:10,min:10,max:1800,source:'env',editable:false}];
 a.deepEqual(c.validateSettings(items,{max_file_bytes:'2',model:'ocr',api_key:'   ',password_require_mix:false},[]),{values:{max_file_bytes:2097152,password_require_mix:false},reset:[]});
 a.deepEqual(c.validateSettings(items,{model:'ignored'},['model','model']),{values:{},reset:['model']});
 for(const raw of [{max_file_bytes:'0'},{max_file_bytes:'2.2'},{timeout_seconds:'11'},{unknown:'x'},{password_require_mix:'false'}])a.throws(()=>c.validateSettings(items,raw,[]),e=>!!e.key);
 a.throws(()=>c.validateSettings(items,{},['timeout_seconds']),e=>e.key==='timeout_seconds');
 a.deepEqual(c.validateSettings(items,{timeout_seconds:'10'},[]),{values:{},reset:[]});
});
test('v2 列表参数仅发接口约定合法值',()=>{
 a.deepEqual(c.listQuery({query:'  合同 ',favorites:true,type:'文档',status:'需处理',oldest:true}),{page:1,page_size:50,q:'合同',favorite:1,kind:'pdf',recognition:'needs',order:'asc'});
 a.deepEqual(c.listQuery({page:-1,page_size:999,recognition:'bad',kind:'bad',order:'bad'}),{page:1,page_size:50,order:'desc'});
 a.deepEqual(c.listQuery({mine:true,kind:'image',recognition:'waiting',page:2}),{page:2,page_size:50,mine:1,kind:'image',recognition:'waiting',order:'desc'});
});
test('v2 设置字符串范围与模型地址按后端限制校验，不在错误中泄露密钥',()=>{
 const items=[{key:'api_url',type:'string',value:'',min:0,max:500},{key:'api_key',type:'string',value:null,min:1,max:16},{key:'model',type:'string',value:'ocr',min:1,max:100}];
 for(const value of ['ftp://host','http://user:pass@host','http://host/#secret','http://bad host'])a.throws(()=>c.validateSettings(items,{api_url:value}),e=>e.key==='api_url');
 for(const value of ['sensitive\nkey','abcdefghijklmnopq'])a.throws(()=>c.validateSettings(items,{api_key:value}),e=>e.key==='api_key'&&!e.message.includes(value));
 a.deepEqual(c.validateSettings(items,{api_url:'https://model.local/ocr',api_key:'fake-key'}),{values:{api_url:'https://model.local/ocr',api_key:'fake-key'},reset:[]});
});
test('v2 轮询保留脏页文本与版本并接收干净页新值',()=>{
 const local={id:1,pages:[{id:2,page_no:1,text:'编辑中',version:2},{id:3,page_no:2,text:'旧文',version:1}]};
 const remote={id:1,version:5,pages:[{id:2,page_no:1,text:'服务器',status:'done',version:3},{id:3,page_no:2,text:'新文',version:2}]};
 const merged=c.mergeDocument(local,remote,new Set([1])); a.equal(merged.version,5);a.equal(merged.pages[0].text,'编辑中');a.equal(merged.pages[0].version,2);a.equal(merged.pages[0].status,'done');a.equal(merged.pages[1].text,'新文');a.equal(remote.pages[0].text,'服务器');
 a.deepEqual(c.mergeDocument(null,remote,[]),remote);a.deepEqual(c.mergeDocument(local,null,[]),local);
 a.equal(c.mergeDocument(local,{id:9,pages:[]},[1]).id,9);
});
test('v2 改密按服务器策略校验，密码空格和确认输入保持原样',()=>{
 a.equal(c.validatePassword('user','old12345','new12345','new12345',{}),'');
 for(const args of [['u','','new12345','new12345',{}],['u','old12345','short1','short1',{}],['u','old12345','abcdefgh','abcdefgh',{}],['u','old12345','new12345','different',{}],['u','old12345','old12345','old12345',{}],['new12345','old12345','new12345','new12345',{}]])a.ok(c.validatePassword(...args));
 a.equal(c.validatePassword('u','old','abcdef','abcdef',{password_min_length:6,password_require_mix:false}),'');
});
test('v2 导出材料头、核对空页、轮询旧版本与可操作设置提示',()=>{
 a.deepEqual(c.reviewReadiness([{status:'done',text:' '}]),{allowed:false,warnings:[],blocked:[1]});
 a.deepEqual(c.reviewReadiness([{status:'done',text:'已核'}]),{allowed:true,warnings:[],blocked:[]});
 a.match(c.combinedText({name:'演示.pdf',review_status:'reviewed',pages:[{status:'done',text:'正文'}]}),/^材料：演示.pdf\n来源：模型识别结果\n识别状态：识别完成\n人工核对：已核对/);
 const local={id:1,version:4,review_status:'pending',name:'新名称',pages:[{id:5,page_no:1,version:6,text:'已保存'}]};
 const remote={id:1,version:3,review_status:'reviewed',name:'旧名称',pages:[{id:5,page_no:1,version:2,text:'旧文本'}]};
 a.equal(c.mergeDocument(local,remote,[]).name,'新名称');a.equal(c.mergeDocument(local,remote,[]).pages[0].text,'已保存');
 a.equal(c.mergeDocument(local,Object.assign({},remote,{version:5}),new Set([1])).review_status,'pending');
 a.throws(()=>c.validateSettings([{key:'max_file_bytes',label:'文件大小上限',type:'integer',min:1048576,max:5242880,value:1048576}],{max_file_bytes:8}),e=>e.key==='max_file_bytes'&&e.message==='文件大小上限应为 1 至 5 的整数');
});
test('未配置模型地址时可保存其他参数，也可清空允许为空的地址',()=>{
 const assert=require('node:assert/strict'),core=require('../core.js');
 const items=[{key:'api_url',type:'string',min:0,max:500,value:'',editable:true},{key:'max_tokens',type:'integer',min:256,max:32768,value:4096,editable:true}];
 assert.deepEqual(core.validateSettings(items,{api_url:'',max_tokens:'8192'},[]),{values:{max_tokens:8192},reset:[]});
 assert.deepEqual(core.validateSettings([{...items[0],value:'http://localhost/ocr'}],{api_url:''},[]),{values:{api_url:''},reset:[]});
});

test('shortTime formats list timestamps compactly',()=>{
 const assert=require('node:assert/strict'),core=require('../core.js');
 const now=new Date(2026,10,19,10,0);
 assert.equal(core.shortTime(new Date(2026,0,5,8,3).toISOString(),now),'01-05 08:03');
 assert.equal(core.shortTime(new Date(2025,11,31,23,59).toISOString(),now),'2025-12-31');
 assert.equal(core.shortTime('',now),'—');
 assert.equal(core.shortTime('not-a-date',now),'—');
});

test('history page helpers format time, recognition tags, progress and file badges',()=>{
 const assert=require('node:assert/strict'),core=require('../core.js');
 const now=new Date(2026,10,25,10,0);
 assert.equal(core.historyTime(new Date(2026,10,25,9,12).toISOString(),now),'11/25 09:12');
 assert.equal(core.historyTime(new Date(2025,11,31,23,5).toISOString(),now),'2025/12/31 23:05');
 assert.equal(core.historyTime('',now),'—');assert.equal(core.historyTime('bad',now),'—');
 assert.deepEqual(core.historyRecognition({recognition:'done',page_count:5,pages_done:5}),{text:'识别完成',tone:'ok'});
 assert.deepEqual(core.historyRecognition({recognition:'running',page_count:12,pages_done:8}),{text:'识别中 8/12',tone:'run'});
 assert.deepEqual(core.historyRecognition({recognition:'running'}),{text:'识别中',tone:'run'});
 assert.deepEqual(core.historyRecognition({recognition:'needs',page_count:9,pages_done:7,pages_failed:2}),{text:'2 页失败',tone:'warn'});
 assert.deepEqual(core.historyRecognition({recognition:'needs',page_count:3,pages_failed:0}),{text:'需处理',tone:'warn'});
 assert.deepEqual(core.historyRecognition({recognition:'waiting'}),{text:'待识别',tone:'idle'});
 assert.deepEqual(core.historyRecognition(null),{text:'需处理',tone:'warn'});
 assert.equal(core.historyProgress({review_status:'reviewed',page_count:4,pages_done:1}),100);
 assert.equal(core.historyProgress({review_status:'pending',page_count:12,pages_done:3}),25);
 assert.equal(core.historyProgress({review_status:'pending',page_count:3,pages_done:2}),67);
 assert.equal(core.historyProgress({review_status:'pending',page_count:0}),0);
 assert.equal(core.historyProgress({review_status:'pending',page_count:2,pages_done:9}),100);
 assert.deepEqual(core.fileBadge('授信审批表.PDF'),{ext:'PDF',kind:'pdf'});
 assert.deepEqual(core.fileBadge('scan.jpeg'),{ext:'JPEG',kind:'image'});
 assert.deepEqual(core.fileBadge('id.png','image'),{ext:'PNG',kind:'image'});
 assert.deepEqual(core.fileBadge('无扩展名','pdf'),{ext:'PDF',kind:'pdf'});
 assert.deepEqual(core.fileBadge('',undefined),{ext:'IMG',kind:'image'});
});
test('设置页范围提示、单位与已修改项',()=>{
 const items=[
  {key:'timeout_seconds',type:'integer',value:180,default:180,min:10,max:1800,unit:'秒'},
  {key:'max_file_bytes',type:'integer',value:200*1048576,default:200*1048576,min:1048576,max:500*1048576,unit:'字节'},
  {key:'upstream_retries',type:'integer',value:1,min:0,max:5},
  {key:'password_require_mix',type:'boolean',value:true,default:true}
 ];
 a.equal(c.settingRangeText(items[0]),'10–1800，默认 180');
 a.equal(c.settingRangeText(items[1]),'1–500，默认 200');
 a.equal(c.settingRangeText(items[2]),'0–5');
 a.equal(c.settingRangeText(items[3]),'');
 a.equal(c.settingRangeText({key:'model',type:'string',value:'x',max:100}),'最长 100 字');
 a.deepEqual(items.map(c.settingUnit),['秒','MB','次','']);
 a.equal(c.settingUnit({key:'unknown_count'}),'');
 a.deepEqual(c.changedSettings(items,{timeout_seconds:'180',max_file_bytes:'200',upstream_retries:' 1 ',password_require_mix:true},[]),[]);
 a.deepEqual(c.changedSettings(items,{timeout_seconds:'240',max_file_bytes:'200',upstream_retries:'',password_require_mix:false},[]),
  ['timeout_seconds','upstream_retries','password_require_mix']);
 a.deepEqual(c.changedSettings(items,{timeout_seconds:'180'},['max_file_bytes']),['max_file_bytes']);
 a.deepEqual(c.changedSettings(items,null,[]),[]);
});

test('pending illustration follows page status and hides once text exists',()=>{
 for(const [status,label] of [['waiting','等待识别…'],['queued','排队中…'],['recognizing','识别中…']])
  a.deepEqual(c.pendingIllustration({status,text:''}),{label,animated:true});
 a.deepEqual(c.pendingIllustration({status:'truncated',text:''},true),{label:'分段重识别中…',animated:true});
 for(const status of ['failed','empty','truncated','cancelled'])
  a.deepEqual(c.pendingIllustration({status,text:'  '}),{label:'',animated:false});
 a.equal(c.pendingIllustration({status:'recognizing',text:'已有'}),null);
 a.equal(c.pendingIllustration({status:'done',text:''}),null);
 a.equal(c.pendingIllustration(null),null);
});

test('page footer state label hides done pages and keeps status tones',()=>{
 a.equal(c.pageStateLabel({status:'done'}),null);
 a.equal(c.pageStateLabel(null),null);
 a.deepEqual(c.pageStateLabel({status:'failed'}),{text:'识别失败',tone:'warn'});
 a.deepEqual(c.pageStateLabel({status:'empty'}),{text:'空结果',tone:'warn'});
 a.deepEqual(c.pageStateLabel({status:'truncated'}),{text:'可能截断',tone:'warn'});
 a.deepEqual(c.pageStateLabel({status:'cancelled'}),{text:'已取消',tone:'warn'});
 a.deepEqual(c.pageStateLabel({status:'recognizing'}),{text:'识别中',tone:'run'});
 a.deepEqual(c.pageStateLabel({status:'waiting'}),{text:'待识别',tone:'idle'});
 a.deepEqual(c.pageStateLabel({status:'queued'}),{text:'排队中',tone:'idle'});
 a.deepEqual(c.pageStateLabel({status:'truncated'},true),{text:'分段重识别中',tone:'run'});
 a.deepEqual(c.pageStateLabel({status:'done'},true),{text:'分段重识别中',tone:'run'});
});

test('轮询间隔：有进度回到起始，没变化逐步放慢到上限',()=>{
 a.equal(c.nextPollDelay(0,false,2000,10000),2000);
 a.equal(c.nextPollDelay(2000,false,2000,10000),3000);
 a.equal(c.nextPollDelay(3000,false,2000,10000),4500);
 let d=2000;for(let i=0;i<10;i++)d=c.nextPollDelay(d,false,2000,10000);
 a.equal(d,10000);
 a.equal(c.nextPollDelay(10000,true,2000,10000),2000);
 const doc={id:1,version:3,pages:[{status:'queued'},{status:'done'}]};
 a.equal(c.progressKey(doc),c.progressKey({...doc,pages:[{status:'queued'},{status:'done'}]}));
 a.notEqual(c.progressKey(doc),c.progressKey({...doc,pages:[{status:'recognizing'},{status:'done'}]}));
 a.notEqual(c.progressKey({id:1,pages_done:1}),c.progressKey({id:1,pages_done:2}));
 a.equal(c.progressKey(null),'');
});

test('account line skips missing items and merge notice lists account gaps',()=>{
 a.equal(c.accountText({name:'张三',number:'622200001111',bank:'',issuer:'样例银行',currency:'',start:'2024-01-01',end:'2024-03-31'}),
  '户名 张三 · 账号 622200001111 · 样例银行 · 2024-01-01 至 2024-03-31');
 a.equal(c.accountText(null),'');
 a.equal(c.mergeNotice([],[{number:'622200001111',notes:['甲','乙','丙']},{number:'',notes:['丁']},{number:'1',notes:[]}]),
  '尾号 1111 的账户：甲；乙 等 3 处。未读到账号的流水：丁。');
 a.equal(c.mergeNotice([]),'');
});

test('ledger CSV quotes separators and guards formula-like text but not numbers',()=>{
 const csv=c.ledgerCSV({columns:['日期','支出','摘要','附言'],rows:[
  ['2024-05-01','-12.50','=SUM(A1)','a,"b"'],
  [1,'','@x','+86 138']]});
 a.equal(csv,'日期,支出,摘要,附言\r\n2024-05-01,-12.50,\'=SUM(A1),"a,""b"""\r\n1,,\'@x,\'+86 138\r\n');
});
