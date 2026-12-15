'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const core = require('../core.js');
const items = [{name:'开户'}, {name:'合同'}, {name:'证照'}];
const candidates = [{category:'合同', p:0.62, reason:'标题含合同'}, {category:'开户', p:null, reason:''}];
test('确认卡按轮次显示候选、常用类别或完整清单', () => {
  const doc = {category:'智能识别', classification:{status:'awaiting', candidates, question:'应按哪类？', round:1}};
  const first = core.classificationCard(doc, items);
  assert.equal(first.question, '应按哪类？');
  assert.deepEqual(first.options.map(o => [o.name, o.subtitle, o.label]), [
    ['合同','标题含合同','合同 · 62%'], ['开户','','开户']]);
  doc.classification.full_list = true;
  doc.classification.round = 2;
  const second = core.classificationCard(doc, items);
  assert.deepEqual(second.options.map(o => o.name), ['合同','开户','证照']);
  assert.equal(second.options[0].subtitle, '倾向 62%');
  assert.equal(second.round, 2);
  doc.classification.status = 'classifying';
  assert.equal(core.classificationCard(doc, items).busy, true);
  // 第一次判断（无轮次记录）不出卡片，免得显示「正在重新判断」「把握不足」。
  assert.equal(core.classificationCard({classification:{status:'classifying'}}, items), null);
  assert.equal(core.classificationCard({classification:{status:'classifying', round:1}}, items), null);
  doc.classification.status = 'routed';
  assert.equal(core.classificationCard(doc, items), null);
});
test('类别来源标签与等待插画区分模型判断、经办人作答和通用模型', () => {
  const doc = {category:'合同', classification:{status:'routed', source:'model', candidates:[{category:'合同',p:.95}]}};
  const badge = () => core.categoryBadge(doc).text;
  assert.equal(badge(), '合同 · 智能 95%');
  doc.classification.source = 'answered';
  assert.equal(badge(), '合同 · 经办人确认');
  doc.classification.source = 'fallback';
  assert.equal(badge(), '未分类 · 通用模型');
  doc.classification = {};
  assert.equal(badge(), '合同 · 手选');
  for(const [status,label,animated] of [['awaiting','等待确认类别',false],['classifying','正在判断类别…',true]]) {
    doc.classification.status = status;
    const state = core.pendingIllustration({status:'waiting'}, false, status);
    assert.equal(state.label,label);
    assert.equal(state.animated,animated);
    if(!animated)assert.equal(state.detail,'在上方选定类别后开始识别');
  }
});
test('待确认卡带超时倒计时：只在待确认且服务端给了剩余秒数与去向时出现', () => {
  const doc = {category:'智能识别', classification:{status:'awaiting', candidates, round:1, timeout_seconds:42, timeout_category:'其他材料'}};
  assert.deepEqual(core.classificationCard(doc, items).timeout, {seconds:42, category:'其他材料'});
  doc.classification.timeout_seconds = -3;
  assert.equal(core.classificationCard(doc, items).timeout.seconds, 0);
  delete doc.classification.timeout_category;
  assert.equal(core.classificationCard(doc, items).timeout, null);
  doc.classification = {status:'classifying', round:2, timeout_seconds:42, timeout_category:'其他材料'};
  assert.equal(core.classificationCard(doc, items).timeout, null);
});
