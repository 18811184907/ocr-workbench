'use strict';
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {wait} = require('./e2e-proto-driver.cjs');

async function modelsFlow(b, p, temp) {
  const stubFile = path.join(temp, 'data', 'stub-upstream.json');
  await wait(() => fs.existsSync(stubFile), 'local upstream ready');
  const {base_url} = JSON.parse(fs.readFileSync(stubFile, 'utf8'));
  assert.equal(new URL(base_url).hostname, '127.0.0.1');
  await p.route('settings');
  await b.click('[data-testid="admin-tab-models"]');
  await wait(() => b.visible('[data-testid="model-edit-0"]'), 'models list');
  assert.match(await b.text('[aria-label="模型配置"]'), /当前为模拟模式/);
  await b.click('[data-testid="model-add"]');
  await b.fill('[data-testid="model-preset"]', '9');
  await b.fill('[data-testid="model-field-name"]', '本机桩模型');
  await b.fill('[data-testid="model-field-base_url"]', base_url);
  await b.fill('[data-testid="model-field-model"]', 'stub-vision');
  await b.fill('[data-testid="model-field-api_key"]', 'wrong-stub-key');
  assert.equal(await b.text('[data-testid="model-external-warning"]'), '');
  assert.match(await b.text('[data-testid="model-endpoint"]'), /\/v1\/chat\/completions$/);
  for(const [w, h] of [[1536, 900], [1366, 768]])
    await p.shot('models-add', w, h);
  await b.click('[data-testid="model-test"]');
  await wait(async () => /invalid api key/.test(await b.text('[data-testid="model-result"]')), 'bad upstream key');
  assert.match(await b.text('[data-testid="model-result"]'), /401/);
  await b.fill('[data-testid="model-field-api_key"]', 'proto-stub-key');
  await b.click('[data-testid="model-test"]');
  await wait(async () => /测试通过/.test(await b.text('[data-testid="model-result"]')), 'test passed');
  assert.match(await b.text('[data-testid="model-result"]'), /桩模型识别结果/);
  await b.click('[data-testid="model-save"]');
  await wait(async () => !await b.visible('[data-testid="model-form"]'), 'model saved');
  const models = await b.request('/admin/models');
  const item = models.items.find(m => m.name === '本机桩模型');
  assert.ok(item);
  // 额外登记一个可删除模型，保证当前模型的删除保护也得到验证。
  const spare = await b.request('/admin/models', 'POST', {
    name: '待删除桩模型', protocol: 'openai', base_url, model: 'stub-spare', api_key: 'proto-stub-key'
  });
  await b.click('[data-testid="model-activate-' + item.id + '"]');
  await wait(async () => (await b.request('/admin/models')).active_id === item.id, 'active model changed');
  await wait(() => b.visible('[data-testid="model-delete-' + spare.model.id + '"]'), 'refreshed models');
  assert.equal(await b.evaluate('document.querySelector("[data-testid=model-delete-' + item.id + ']").disabled'), true);
  b.handlers.set('Page.javascriptDialogOpening', () => {
    b.send('Page.handleJavaScriptDialog', {accept: true}).catch(() => {});
  });
  await b.click('[data-testid="model-delete-' + spare.model.id + '"]');
  await wait(async () => !(await b.request('/admin/models')).items.some(m => m.id === spare.model.id), 'spare deleted');
  b.handlers.delete('Page.javascriptDialogOpening');
  await wait(() => b.visible('[data-testid="model-card-' + item.id + '"]'), 'list after delete');
  assert.ok(await b.visible('.model-current [data-testid="model-card-' + item.id + '"]'), 'active model in highlighted card');
  assert.ok(await b.visible('.model-others [data-testid="model-card-0"]'), 'other models listed');
  assert.equal(await b.evaluate('document.querySelectorAll(".model-current .model-card").length'), 1);
  // T26：整页唯一 h1 为当前分页标题，左栏无「设置」标题；当前模型名 15px/600。
  assert.deepEqual(await b.evaluate('Array.from(document.querySelectorAll("#settings h1"),e=>e.textContent)'), ['模型配置']);
  assert.equal(await b.evaluate('!!document.querySelector("#settings .v2SettingsSide h1,#settings .v2SettingsSide .page-heading")'), false);
  assert.deepEqual(await b.evaluate(`(()=>{const s=getComputedStyle(document.querySelector('.model-current .model-name'));
    return [s.fontSize,s.fontWeight]})()`), ['15px', '600']);
  for(const [w, h] of [[1536, 900], [1366, 768]])
    await p.shot('models-list', w, h);
  const stats = await b.request('/admin/stats');
  assert.equal((stats.stats || stats).model.name, '本机桩模型');
  await p.route('home');
  const me = await b.request('/auth/me');
  // 修订9规定模拟模式标识为“模拟模式”，不能把它伪装成真实模型。
  await wait(async () => (await b.text('#home-model-label')) === me.settings.model_label, 'home uses auth model label');
  assert.equal(me.settings.model_label, '模拟模式');
}

module.exports = {modelsFlow};
