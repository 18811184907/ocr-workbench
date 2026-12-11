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
  assert.match(await b.text('#settings'), /当前为模拟模式/);
  // 修订 22、23：上方三张用途卡片（分类模型、识别模型、复杂版面服务，依此顺序），下方模型库表格。
  assert.equal(await b.evaluate('document.querySelectorAll(".model-purpose-card").length'), 3);
  assert.ok(await b.visible('[data-testid="recognize-model"]'));
  assert.deepEqual(await b.evaluate('Array.from(document.querySelectorAll(".model-purpose-title"),e=>e.textContent)'),
    ['分类模型', '识别模型', '复杂版面服务']);
  assert.ok(await b.visible('[data-testid="classify-model"]'));
  await b.click('[data-testid="model-add"]');
  await wait(() => b.visible('aside.model-drawer [data-testid="model-form"]'), 'drawer open');
  await b.fill('[data-testid="model-preset"]', '9');
  await b.fill('[data-testid="model-field-name"]', '本机桩模型');
  await b.fill('[data-testid="model-field-base_url"]', base_url);
  await b.fill('[data-testid="model-field-model"]', 'stub-vision');
  await b.fill('[data-testid="model-field-api_key"]', 'wrong-stub-key');
  assert.equal(await b.text('[data-testid="model-external-warning"]'), '');
  assert.match(await b.text('[data-testid="model-endpoint"]'), /\/v1\/chat\/completions$/);
  await b.fill('[data-testid="model-field-timeout_seconds"]', '90');
  await b.fill('[data-testid="model-field-max_concurrency"]', '2');
  for(const [w, h] of [[1536, 900], [1366, 768], [390, 844]])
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
  assert.equal(item.timeout_seconds, 90);
  assert.equal(item.max_concurrency, 2);
  // 额外登记一个可删除模型，保证当前模型的删除保护也得到验证。
  const spare = await b.request('/admin/models', 'POST', {
    name: '待删除桩模型', protocol: 'openai', base_url, model: 'stub-spare', api_key: 'proto-stub-key'
  });
  b.handlers.set('Page.javascriptDialogOpening', () => {
    b.send('Page.handleJavaScriptDialog', {accept: true}).catch(() => {});
  });
  await b.fill('[data-testid="recognize-model"]', String(item.id));
  await wait(async () => (await b.request('/admin/models')).active_id === item.id, 'active model changed');
  await wait(() => b.visible('[data-testid="model-delete-' + spare.model.id + '"]'), 'refreshed models');
  assert.equal(await b.evaluate('document.querySelector("[data-testid=model-delete-' + item.id + ']").disabled'), true);
  await b.click('[data-testid="model-delete-' + spare.model.id + '"]');
  await wait(async () => !(await b.request('/admin/models')).items.some(m => m.id === spare.model.id), 'spare deleted');
  b.handlers.delete('Page.javascriptDialogOpening');
  await wait(() => b.visible('[data-testid="model-card-' + item.id + '"]'), 'list after delete');
  // 契约修订 23：登记版面分析服务，在「复杂版面服务」中选中；它不出现在识别模型下拉里。
  const layout = await b.request('/admin/models', 'POST', {
    name: '版面分析服务', protocol: 'paddlex_layout', base_url, model: 'PaddleOCR-VL-1.6'
  });
  await b.click('[data-testid="admin-tab-categories"]');
  await b.click('[data-testid="admin-tab-models"]');
  await wait(() => b.visible('[data-testid="model-card-' + layout.model.id + '"]'), 'layout service listed');
  assert.equal(await b.evaluate('Array.from(document.querySelectorAll("[data-testid=recognize-model] option"))' +
    '.some(o=>o.value==="' + layout.model.id + '")'), false);
  await b.fill('[data-testid="layout-model"]', String(layout.model.id));
  await wait(async () => (await b.request('/admin/models')).layout_model_id === layout.model.id, 'layout saved');
  await wait(async () => /复杂版面/.test(await b.text('[data-testid="model-card-' + layout.model.id + '"]')),
    'layout tag');
  assert.equal(await b.evaluate('document.querySelector("[data-testid=model-delete-' + layout.model.id + ']").disabled'),
    true);
  assert.match(await b.text('[data-testid="model-card-' + item.id + '"]'), /识别/);
  assert.match(await b.text('[data-testid="model-card-' + item.id + '"]'), /超时 90 秒/);
  assert.ok(await b.visible('[data-testid="model-card-0"]'), 'builtin model listed');
  assert.equal(await b.evaluate('document.querySelector("[data-testid=recognize-model]").value'), String(item.id));
  // T26：整页唯一 h1 为当前分页标题，左栏无「设置」标题。
  assert.deepEqual(await b.evaluate('Array.from(document.querySelectorAll("#settings h1"),e=>e.textContent)'), ['模型配置']);
  assert.equal(await b.evaluate('!!document.querySelector("#settings .v2SettingsSide h1,#settings .v2SettingsSide .page-heading")'), false);
  for(const [w, h] of [[1536, 900], [1366, 768], [900, 768], [390, 844]]) {
    await p.shot('models-list', w, h);
    if(w > 760) // 用途卡片并排时，同一行的下拉框须在同一水平线上。
      assert.equal(await b.evaluate(`(()=>{const tops=['recognize-model','classify-model','layout-model'].map(id=>
        document.querySelector('[data-testid='+id+']').getBoundingClientRect().top);
        const row=tops.filter(t=>Math.abs(t-tops[0])<120);return row.every(t=>Math.abs(t-tops[0])<1)})()`), true,
      'purpose selects aligned at ' + w);
  }
  // 材料类别表单的「复杂版面」开关（修订 23）。
  const report = await b.request('/admin/categories', 'POST', {name: '对公报表', description: '多表格报表', layout_mode: true});
  await b.click('[data-testid="admin-tab-categories"]');
  await wait(async () => /开启/.test(await b.text('[data-testid="category-table"]')), 'category layout tag');
  for(const [w, h] of [[1536, 900], [1366, 768]]) await p.shot('categories-list', w, h);
  await b.click('[data-testid="category-add"]');
  await wait(() => b.visible('[data-testid="category-layout"]'), 'category layout toggle');
  await p.shot('categories-form', 1366, 768);
  // 后续流程按「无类别」上传，删掉临时类别，避免触发智能识别。
  await b.request('/admin/categories/' + report.category.id, 'DELETE');
  await b.click('[data-testid="admin-tab-models"]');
  const stats = await b.request('/admin/stats');
  assert.equal((stats.stats || stats).model.name, '本机桩模型');
  await p.route('home');
  const me = await b.request('/auth/me');
  // 修订9规定模拟模式标识为“模拟模式”，不能把它伪装成真实模型。
  await wait(async () => (await b.text('#upload-model-label')) === me.settings.model_label, 'home uses auth model label');
  assert.equal(me.settings.model_label, '模拟模式');
}

module.exports = {modelsFlow};
