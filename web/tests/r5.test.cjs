const {test}=require('node:test'),assert=require('node:assert/strict');
const F=require('../fields.js'),R=require('../results.js');
test('manual fields survive extraction; category change discards old fields',()=>{
 const old=[{key:'payerName',label:'付款人户名',value:'人工值',source:'manual'}];
 assert.equal(F.mergeManual(F.extract('付款人：新值','业务凭证'),old).find(f=>f.key==='payerName').value,'人工值');
 assert.equal(F.mergeManual(F.extract('姓名：测试','身份证'),old).find(f=>f.key==='name').value,'测试');
});
test('ETA requires two samples and accounts for concurrency',()=>{
 assert.equal(R.remainingMinutes([1000],10,2),null);
 assert.equal(R.remainingMinutes([60000,60000],10,2),5);
 assert.equal(R.remainingMinutes([60000,60000],0,2),0);
});
test('field warnings participate in result rows without duplicating core warnings',()=>{
 const d={id:'x',name:'虚构',category:'业务凭证',pages:[{status:'完成',text:'正文'}],fields:[{label:'付款账号',status:'warn',message:'账号位数不符'}]};
 assert.equal(R.rows([d])[0].hints.total,1);
 assert.match(R.rows([d])[0].warnings[0],/付款账号/);
 assert.equal(R.summarize([d]).warning,1);
});
test('manual merge leaves fresh and previous inputs unchanged',()=>{
 const fresh=[{key:'a',value:'自动',source:'auto'}],previous=[{key:'a',value:'人工',source:'manual'}];
 const actual=F.mergeManual(fresh,previous);actual[0].value='修改';
 assert.equal(previous[0].value,'人工');assert.equal(fresh[0].value,'自动');
 assert.deepEqual(F.mergeManual([],previous),[]);
});
test('header navigation is declared once with a single keyboard icon',()=>{
 const html=require('node:fs').readFileSync(require('node:path').join(__dirname,'../index.html'),'utf8');
 for(const id of ['workView','resultsView','auditOpen','shortcutHelp'])assert.equal((html.match(new RegExp('id="'+id+'"','g'))||[]).length,1);
 const help=html.match(/<button[^>]*id="shortcutHelp"[^>]*>[\s\S]*?<\/button>/)[0];
 assert.match(help,/aria-label="快捷键"/);assert.match(help,/<i class="ti ti-keyboard"/);assert.doesNotMatch(help,/<button[^>]*class="[^"]*\bti\b/);
 assert.doesNotMatch(html.slice(html.indexOf('<header>'),html.indexOf('</header>')),/[▣☷⌨]/);
});
