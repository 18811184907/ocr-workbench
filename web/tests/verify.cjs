'use strict';
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..');
const files=fs.readdirSync(root).filter(x=>x.endsWith('.js'));
for(const file of ['vendor/pdfjs/pdf.min.js','vendor/pdfjs/pdf.worker.min.js'])cp.execFileSync(process.execPath,['--check',path.join(root,file)],{stdio:'inherit'});
for(const file of files)cp.execFileSync(process.execPath,['--check',path.join(root,file)],{stdio:'inherit'});
for(const file of fs.readdirSync(__dirname).filter(x=>x.endsWith('.cjs')))cp.execFileSync(process.execPath,['--check',path.join(__dirname,file)],{stdio:'inherit'});
cp.execFileSync(process.execPath,['--test',...fs.readdirSync(__dirname).filter(x=>x.endsWith('.test.cjs')||/^v2-(?:api-sync|auth|views)\.cjs$/.test(x)).map(x=>path.join(__dirname,x))],{stdio:'inherit'});
const html=fs.readFileSync(path.join(root,'index.html'),'utf8');
const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);assert.equal(ids.length,new Set(ids).size,'HTML id 不得重复');
const declared=new Set(ids);for(const file of files){const source=fs.readFileSync(path.join(root,file),'utf8');for(const m of source.matchAll(/\.id\s*=\s*['"]([^'"]+)['"]/g))declared.add(m[1]);}
for(const file of files){const s=fs.readFileSync(path.join(root,file),'utf8');for(const m of s.matchAll(/(?:\$\(|getElementById\()\s*['"]([^'"]+)['"]/g))assert.ok(declared.has(m[1]),file+' 引用了不存在的 id '+m[1]);assert.ok(!/\.innerHTML\s*=/.test(s),file+' 不允许 innerHTML');}
const styles=fs.readdirSync(root).filter(x=>x.endsWith('.css'));
for(const file of ['index.html',...styles,...files])assert.ok(!/(?:["'`(=]\s*)(?:https?:)?\/\//i.test(fs.readFileSync(path.join(root,file),'utf8')),file+' 不得引用外网 URL');
for(const file of ['index.html',...styles,...files,...fs.readdirSync(__dirname).filter(x=>x.endsWith('.cjs')).map(x=>'tests/'+x)]){
  const source=fs.readFileSync(path.join(root,file),'utf8');assert.ok(!source.includes('\u003f'.repeat(3))&&!source.includes('\ufffd'),file+' UTF-8 或中文文本损坏');
}
for(const m of html.matchAll(/(?:src|href)="([^"]+)"/g))assert.ok(fs.existsSync(path.join(root,m[1])),'资源不可用 '+m[1]);
console.log('通过：完整单元测试、所有自有 JS/CJS 语法、DOM id、资源、外网引用与 innerHTML 检查');
