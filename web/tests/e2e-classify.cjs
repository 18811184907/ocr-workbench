'use strict';
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {start, wait} = require('./e2e-proto-driver.cjs');

async function classifyFlow(b, p, temp, fresh = false) {
  const names = ['开户材料', '企业证照'];
  for(const name of names)
    await b.request('/admin/categories', 'POST', {name, description:'用于识别' + name});
  await p.logout();
  if(fresh) await p.login('protooperator', 'OperatorTemp1234', 'OperatorFinal1234');
  else await p.login('protooperator', 'OperatorFinal1234');
  await wait(() => b.visible('#upload-note'), '智能识别默认选中');
  assert.deepEqual(await b.evaluate('Array.from(document.querySelector("#upload-category").options, x => x.textContent)'),
    ['智能识别（推荐）', '不指定类别', ...names]);
  // 首页按启用类别展示卡片，仅作说明（修订 24）。
  await wait(() => b.visible('#home-categories li'), 'home category cards');
  assert.deepEqual(await b.evaluate('Array.from(document.querySelectorAll("#home-categories b"), x => x.textContent)'), names);
  assert.equal(await b.evaluate('document.querySelectorAll("#home-categories button,#home-categories a").length'), 0);
  await b.fill('#upload-note', '本次开户使用');
  async function upload(name) {
    const file = path.join(temp, name);
    fs.copyFileSync(path.join(__dirname, 'fixtures', 'sample.png'), file);
    await p.importFile(file);
  }
  async function shot(name) {
    await b.send('Emulation.setDeviceMetricsOverride', {width:1536,height:900,deviceScaleFactor:1,mobile:false});
    await wait(() => b.evaluate('document.fonts.status==="loaded"'), '字体加载完成');
    assert.ok(await b.evaluate('document.documentElement.scrollWidth <= innerWidth'));
    const image = await b.send('Page.captureScreenshot', {format:'png'});
    const dir = path.join(__dirname, 'screenshots', 'proto');
    fs.mkdirSync(dir, {recursive:true});
    fs.writeFileSync(path.join(dir, name + '-1536x900.png'), Buffer.from(image.data, 'base64'));
  }
  const auto = names[0] + '-首页.png';
  await upload(auto);
  await p.finished(auto);
  await wait(async () => (await b.text('#category-badge')) === names[0] + ' · 智能 95%', '自动路由标签');
  await shot('classify-auto');
  // 识别后改类别：点标签打开对话框，改选另一类且不重新识别。
  await b.click('#category-badge');
  await wait(() => b.visible('#category-dialog'), '修改类别对话框');
  await shot('category-edit');
  await b.evaluate(`(()=>{const s=document.querySelector('#category-select');s.value=${JSON.stringify(names[1])};
    document.querySelector('#category-recognize').checked=false;})()`);
  await b.click('#apply-category');
  await wait(async () => (await b.text('#category-badge')) === names[1] + ' · 手选', '改类别后标签');
  assert.equal((await p.detail(auto)).category, names[1]);
  const ask = 'cls-ask-选择.png';
  await upload(ask);
  const choice = '[data-testid="classify-choice"]';
  await wait(() => b.visible(choice), '待确认选项');
  assert.match(await b.text(choice), /62%/);
  assert.equal((await p.detail(ask)).pages[0].status, 'waiting');
  assert.match(await b.text('#parsed-text'), /等待确认类别/);
  // 待确认时限默认 1 分钟：卡片上倒数并写明超时去向。
  assert.match(await b.text('[data-testid="classify-timeout"]'), /未选择将在 \d+ 秒后按「.+」识别/);
  await shot('classify-card');
  await b.click(choice);
  assert.equal((await p.finished(ask)).classification.source, 'answered');
  const again = 'cls-ask-描述.png';
  await upload(again);
  await b.click('[data-testid="classify-describe"]');
  await b.fill('[data-testid="classify-description"]', '这是经办人提交的补充材料');
  await b.click('[data-testid="classify-resubmit"]');
  await wait(async () => (await b.text('#classification-card')).includes('第 2 / 2 轮') &&
    await b.visible('.classify-options.full'), '第二轮完整清单');
  assert.equal(await b.evaluate('document.querySelectorAll(".classify-options.full [data-testid=classify-choice]").length'), 2);
  assert.match(await b.text(choice), /倾向 62%/);
  await b.click(choice);
  await p.finished(again);
  const fail = 'cls-fail-确认.png';
  await upload(fail);
  await wait(() => b.visible(choice), '判断失败后显示常用类别');
  const result = (await p.detail(fail)).classification;
  assert.equal(result.status, 'awaiting');
  assert.deepEqual(result.candidates.map(x => x.category), names);
  assert.ok(result.candidates.every(x => x.p === null));
  assert.equal(await b.text(choice), names[0]);
  await b.click('[data-testid="classify-default"]');
  await wait(async () => (await b.text('#category-badge')) === '未分类 · 通用模型', '通用模型标签');
  assert.equal((await p.detail(fail)).classification.source, 'fallback');
  const batchNames = ['cls-ask-批内甲.png', 'cls-ask-批内乙.png'];
  const files = batchNames.map(name => {
    const file = path.join(temp, name);
    fs.copyFileSync(path.join(__dirname, 'fixtures', 'sample.png'), file);
    return file;
  });
  const dom = await b.send('DOM.getDocument');
  const input = await b.send('DOM.querySelector', {nodeId:dom.root.nodeId,selector:'#file-input'});
  await b.send('DOM.setFileInputFiles', {nodeId:input.nodeId, files});
  await wait(() => b.visible('.choose-dialog'), '同图重复提醒');
  await b.clickText('.choose-dialog button', '全部重新上传');
  await wait(() => b.visible('[data-testid="classify-batch"]'), '同批两份待确认');
  // 第二份可能仍在上传；两份都进入待确认后再刷新，避免刷新打断上传。
  await wait(async () => {
    for(const name of batchNames) {
      const detail = await p.detail(name);
      if(!detail || !detail.classification || detail.classification.status !== 'awaiting')
        return false;
    }
    return true;
  }, '同批两份都已待确认');
  await p.reload();
  await wait(() => b.visible('#home'), '刷新后返回首页');
  await p.route('workspace');
  await wait(async () => (await b.text('#document-list')).includes(batchNames[0]), '同批材料仍可打开');
  await b.clickText('#document-list button b', batchNames[0]);
  await b.click('[data-testid="classify-batch"]');
  for(const name of batchNames)
    assert.equal((await p.finished(name)).classification.source, 'answered');
}
async function main() {
  const session = await start();
  try {
    await session.page.login('protoadmin', 'AdminTemp1234', 'AdminFinal1234');
    await classifyFlow(session.browser, session.page, session.temp, true);
    assert.deepEqual(session.browser.errors, []);
    console.log('PASS 智能分类上传、自动路由、两轮确认、常用候选及通用模型');
  } finally {
    await session.close();
  }
}
module.exports = {classifyFlow};
if(require.main === module) main().catch(error => { console.error(error.stack); process.exitCode = 1; });
