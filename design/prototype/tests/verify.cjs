const {spawnSync}=require('node:child_process');
const assert=require('node:assert/strict'),fs=require('node:fs');
for(const args of [['--test','tests/core.test.cjs'],['--check','core.js'],['--check','app.js'],['--check','pdf-preview.js']]){const r=spawnSync(process.execPath,args,{stdio:'inherit'});if(r.status!==0)process.exit(r.status||1);}
const html=fs.readFileSync('index.html','utf8'),app=fs.readFileSync('app.js','utf8');
for(const match of app.matchAll(/\$\('([^']+)'\)/g))assert.ok(html.includes(`id="${match[1]}"`),`缺少页面元素 ${match[1]}`);
for(const f of ['core.js','app.js','style.css','pdf-preview.js','vendor/pdfjs/pdf.min.js','vendor/pdfjs/pdf.worker.min.js','vendor/pdfjs/LICENSE'])assert.ok(fs.existsSync(f));
assert.ok(html.includes("connect-src 'none'"));
assert.ok(!/\b(fetch|XMLHttpRequest|WebSocket)\s*\(/.test(app));
assert.ok(!/\blocalStorage\b|\bsessionStorage\b/.test(app));
console.log('脚本语法、页面元素、资源引用、禁止网络请求及无持久存储检查通过。');
