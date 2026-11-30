'use strict';
const assert = require('node:assert/strict');
const http = require('node:http');
const fs = require('node:fs');
const path = require('node:path');
const {start, wait} = require('./e2e-proto-driver.cjs');

function request(key, route, image) {
  const headers = {Authorization: 'Bearer ' + key};
  if(image) {
    headers['Content-Type'] = 'image/png';
    headers['Content-Length'] = image.length;
  }
  return new Promise((resolve, reject) => {
    const req = http.request({hostname: '127.0.0.1', port: 8801, path: '/api/v1' + route,
      method: image ? 'POST' : 'GET', headers}, res => {
      let text = '';
      res.setEncoding('utf8');
      res.on('data', part => { text += part; });
      res.on('error', reject);
      res.on('end', () => {
        try { resolve({status: res.statusCode, body: JSON.parse(text)}); }
        catch(error) { reject(error); }
      });
    });
    req.setTimeout(35000, () => req.destroy(new Error('本机测试请求超时')));
    req.on('error', reject);
    req.end(image);
  });
}

async function apiFlow(b, p) {
  const pane = '#settings [aria-label="对外接口"]';
  const tab = '[data-testid="admin-tab-api-clients"]';
  const tbody = '[data-testid="api-client-table"]';
  const keyInput = '[data-testid="admin-secret-dialog"] input';
  const name = '档案查询测试系统';
  async function takeKey() {
    await wait(() => b.visible(keyInput), '一次性密钥');
    const key = await b.evaluate('document.querySelector(' + JSON.stringify(keyInput) + ').value');
    assert.ok(key.startsWith('ocrk_'), '密钥格式');
    await b.click('[data-testid="admin-secret-close"]');
    assert.equal(await b.visible(keyInput), false);
    return key;
  }
  await p.route('settings');
  await b.click(tab);
  await b.clickText(pane + ' button', '新建调用方');
  await b.fill(pane + ' [name=api_name]', name);
  await b.click(pane + ' button[type=submit]');
  const original = await takeKey();
  const image = fs.readFileSync(path.join(__dirname, 'fixtures', 'sample.png'));
  const submit = await request(original, '/jobs?name=archive.png&external_id=archive-001', image);
  assert.ok([200, 201, 202].includes(submit.status), '提交状态 ' + submit.status);
  const job = await request(original, '/jobs/' + submit.body.job.id + '?wait=30');
  assert.equal(job.status, 200);
  assert.equal(job.body.job.status, 'done');
  assert.ok(job.body.job.text);
  await p.route('history');
  const source = '#history [name=user_id]';
  const clientId = await wait(() => b.evaluate(`Array.from(document.querySelector('${source}').options)
    .find(o => o.textContent === ${JSON.stringify('接口：' + name)})?.value`), '历史来源选项');
  await b.fill(source, clientId);
  await b.click('[data-testid=history-review-pending]');
  await wait(() => b.visible('[data-testid=history-open-' + job.body.job.id + ']'), '历史查询显示接口材料');
  assert.ok((await b.text('#history .hxTable tbody')).includes(name));
  await b.fill(source, 'web');
  await b.click('[data-testid=history-query]');
  await wait(async () => (await b.text('#history .v2Status')).includes('查询完成') &&
    !await b.visible('[data-testid=history-open-' + job.body.job.id + ']'), '网页来源排除接口材料');
  await p.route('settings');
  await b.click(tab);
  await wait(() => b.evaluate(`Array.from(document.querySelectorAll('[data-testid=api-client-table] tr')).some(
    r=>r.cells[0].textContent===${JSON.stringify(name)}&&Number(r.cells[2].textContent)>=2&&Number(r.cells[3].textContent)===1)`), '今日用量');
  await p.shot('api-clients', 1536, 900);
  const prior = b.handlers.get('Page.javascriptDialogOpening');
  b.handlers.set('Page.javascriptDialogOpening', () => b.send('Page.handleJavaScriptDialog', {accept:true}).catch(() => {}));
  try {
    await b.clickText(tbody + ' button', '更换密钥');
    const updated = await takeKey();
    assert.ok(updated !== original, '密钥已轮换');
    assert.equal((await request(updated, '/categories')).status, 200);
    assert.equal((await request(original, '/categories')).status, 200);
    await b.clickText(tbody + ' button', '停用');
    await wait(async () => (await b.text(tbody)).includes('启用') && await b.evaluate(
      'document.querySelector("[data-testid=api-client-table] tr").cells[1].textContent==="停用"'), '停用完成');
    const disabled = await request(updated, '/categories');
    assert.equal(disabled.status, 401);
    assert.equal(disabled.body.error.code, 'API_KEY_INVALID');
  } finally {
    if(prior) b.handlers.set('Page.javascriptDialogOpening', prior);
    else b.handlers.delete('Page.javascriptDialogOpening');
  }
}

async function main() {
  const session = await start();
  try {
    await session.page.login('protoadmin', 'AdminTemp1234', 'AdminFinal1234');
    await apiFlow(session.browser, session.page);
    assert.deepEqual(session.browser.errors, []);
    console.log('通过：登记调用方、提交材料、等待结果、查看用量、轮换密钥与停用。');
  } finally { await session.close(); }
}
module.exports = {apiFlow};
if(require.main === module) main().catch(error => { console.error(error.stack); process.exitCode = 1; });
