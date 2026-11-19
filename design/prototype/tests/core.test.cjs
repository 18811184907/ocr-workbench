const {test}=require('node:test');
const assert=require('node:assert/strict');
const core=require('../core.js');
test('重试只允许替换未被人工编辑的目标页',()=>{const d={pages:[{text:'人工修改',baseline:'原文'},{text:'截断',baseline:'截断'}]};assert.equal(core.canReplace(d,[1]),true);assert.equal(core.canReplace(d,[0]),false);assert.equal(core.canReplace(d,[0,1]),false);});
test('上传支持常见图片和PDF，大小边界可接受',()=>{for(const name of ['x.PNG','x.jpeg','x.jpg','x.webp','x.pdf'])assert.equal(core.validateFile({name,size:30*1024*1024}),null);});
test('拒绝空文件、超限、未知格式和无效大小',()=>{for(const file of [{name:'x.pdf',size:0},{name:'x.pdf',size:30*1024*1024+1},{name:'x.html',size:10},{name:'x.jpg',size:NaN}])assert.equal(typeof core.validateFile(file),'string');});
test('材料识别状态汇总：全部完成、排队、部分异常及空材料',()=>{assert.equal(core.recognitionStatus([{status:'done'}]),'完成');assert.equal(core.recognitionStatus([{status:'done'},{status:'queued'}]),'处理中');assert.equal(core.recognitionStatus([{status:'done'},{status:'failed'}]),'需处理');assert.equal(core.recognitionStatus([]),'待识别');});
test('全页非空并成功识别后才能确认，确认保存版本',()=>{const d={pages:[{text:'甲',status:'done'},{text:'乙',status:'done'}],reviewed:false};const r=core.confirmReview(d);assert.equal(r.reviewed,true);assert.deepEqual(r.reviewSnapshot,['甲','乙']);assert.equal(d.reviewed,false);});
test('失败、截断、空结果或待处理不能确认',()=>{for(const status of ['failed','truncated','empty','queued'])assert.throws(()=>core.confirmReview({pages:[{text:'内容',status}]}));assert.throws(()=>core.confirmReview({pages:[{text:' ',status:'done'}]}));assert.throws(()=>core.confirmReview({pages:[]}));});
test('编辑文本保留模型原文，实质修改撤销核对',()=>{const d=core.confirmReview({pages:[{text:'原文',original:'原文',status:'done'}],reviewed:false});const same=core.editPage(d,0,'原文');assert.equal(same.reviewed,true);const changed=core.editPage(d,0,'修改');assert.equal(changed.reviewed,false);assert.equal(changed.pages[0].original,'原文');assert.equal(d.pages[0].text,'原文');assert.throws(()=>core.editPage(d,5,'错页'));});
test('管理员参数校验有效值、空值、范围和小数',()=>{assert.deepEqual(core.validateSettings({maxTokens:4096,timeout:180,concurrency:2,retention:90}),[]);for(const v of ['',0,1.5,999999])assert.ok(core.validateSettings({maxTokens:v,timeout:180,concurrency:2,retention:90}).length);assert.ok(core.validateSettings({maxTokens:4096,timeout:0,concurrency:0,retention:-1}).length===3);});
test('材料列表按名称、收藏、类型和解析状态组合筛选并按上传时间排序',()=>{
 const docs=[
 {name:'合同甲.pdf',favorite:true,uploaded:1,pages:[{status:'done'}]},
 {name:'合同乙.jpg',favorite:false,uploaded:2,pages:[{status:'truncated'}]}];
 const select=options=>require('../core.js').visibleDocs(docs,options).map(d=>d.name);
 assert.deepEqual(select({}),['合同乙.jpg','合同甲.pdf']);
 assert.deepEqual(select({oldest:true}),['合同甲.pdf','合同乙.jpg']);
 assert.deepEqual(select({favorites:true,query:'合同',type:'文档',status:'解析完成'}),['合同甲.pdf']);
 assert.deepEqual(select({type:'图片',status:'解析失败'}),['合同乙.jpg']);
 assert.deepEqual(select({query:'不存在'}),[]);
});
