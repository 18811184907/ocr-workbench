'use strict';
// 旋转原件（2026-12-08）：常规识别不会自动转正，横躺、倒置的页由人工旋转原件后按新方向重识别本页。
const fs = require('node:fs');
const path = require('node:path');
const assert = require('node:assert/strict');
const {start, wait} = require('./e2e-proto-driver.cjs');

async function rotateFlow(b, p, temp) {
  const name = '旋转原件-横躺.png';
  const file = path.join(temp, name);
  fs.copyFileSync(path.join(__dirname, 'fixtures', 'sample.png'), file); // 500×650
  // 总走查里此前已启用智能分类：选「不指定类别」直接识别，不等分类确认。
  await b.evaluate(`(()=>{const s=document.querySelector('#upload-category');if(!s)return;
    const o=Array.from(s.options).find(x=>x.textContent==='不指定类别');if(o){s.value=o.value;
    s.dispatchEvent(new Event('change',{bubbles:true}));}})()`);
  await p.importFile(file);
  let doc = await p.finished(name);
  const page = doc.pages[0];
  const size = () => b.evaluate(`(async()=>{const r=await fetch('/api/pages/${page.id}/image',{cache:'no-store'});
    const im=await createImageBitmap(await r.blob());return [im.width,im.height]})()`);
  assert.deepEqual(await size(), [500, 650]);
  await b.click('#rotate-source');
  await wait(() => b.visible('#rotate-dialog'), '旋转对话框');
  assert.equal(await b.text('#rotate-page-label'), '第 1 页');
  assert.ok(await b.evaluate('document.querySelector("#apply-rotate").disabled'), '未旋转时不能确认');
  await b.click('#rotate-right');
  assert.equal(await b.evaluate('document.querySelector("#rotate-preview").style.transform'), 'rotate(90deg)');
  await b.click('#rotate-left');
  await b.click('#rotate-left');
  assert.equal(await b.evaluate('document.querySelector("#rotate-preview").style.transform'), 'rotate(270deg)');
  await b.send('Emulation.setDeviceMetricsOverride', {width: 1536, height: 900, deviceScaleFactor: 1, mobile: false});
  await wait(() => b.evaluate('document.fonts.status==="loaded"'), '字体加载完成');
  await new Promise(resolve => setTimeout(resolve, 300));
  const image = await b.send('Page.captureScreenshot', {format: 'png'});
  const dir = path.join(__dirname, 'screenshots', 'proto');
  fs.mkdirSync(dir, {recursive: true});
  fs.writeFileSync(path.join(dir, 'rotate-dialog-1536x900.png'), Buffer.from(image.data, 'base64'));
  await b.click('#apply-rotate');
  await wait(async () => (await b.text('#toast')).includes('已旋转原件'), '旋转提示');
  // 宽高互换，本页按新图重新识别完成，原件区换成新图（地址带时间戳）。
  await wait(async () => JSON.stringify(await size()) === '[650,500]', '原件已替换为旋转后的图');
  doc = await p.finished(name);
  assert.ok(doc.pages[0].version > page.version);
  await wait(() => b.evaluate(`(()=>{const im=document.querySelector('#original-stage img');
    return !!im&&/[?]r=\\d+$/.test(im.src)&&im.naturalWidth===650&&im.naturalHeight===500})()`), '原件区显示新图');
  // 含人工修改的页不旋转，提示先恢复模型原文。
  await p.edit('人工改过的文字');
  await b.click('#rotate-source');
  await wait(async () => (await b.text('#toast')).includes('本页含人工修改'), '人工修改拦截提示');
  assert.equal(await b.visible('#rotate-dialog'), false);
  assert.deepEqual(await size(), [650, 500]);
}

async function main() {
  const session = await start();
  try {
    await session.page.login('protoadmin', 'AdminTemp1234', 'AdminFinal1234');
    await rotateFlow(session.browser, session.page, session.temp);
    assert.deepEqual(session.browser.errors, []);
    console.log('PASS 旋转原件：预览方向、替换原件并重识别本页、人工修改拦截');
  } finally {
    await session.close();
  }
}
module.exports = {rotateFlow};
if(require.main === module) main().catch(error => { console.error(error.stack); process.exitCode = 1; });
