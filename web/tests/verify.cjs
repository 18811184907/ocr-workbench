'use strict';
const fs=require('node:fs'),path=require('node:path'),cp=require('node:child_process'),assert=require('node:assert/strict');
const root=path.resolve(__dirname,'..');
function checkLineLengths(directory){
  for(const entry of fs.readdirSync(directory,{withFileTypes:true})){
    if(['vendor','screenshots'].includes(entry.name))continue;
    const file=path.join(directory,entry.name);
    if(entry.isDirectory())checkLineLengths(file);
    else if(/\.(js|css|html)$/.test(entry.name)){
      fs.readFileSync(file,'utf8').split(/\r?\n/).forEach((line,index)=>{
        assert.ok([...line].length<=160,path.relative(root,file)+':'+(index+1)+' 单行超过 160 字符');
      });
    }
  }
}
checkLineLengths(root);
const files=fs.readdirSync(root).filter(x=>x.endsWith('.js'));
for(const file of ['vendor/pdfjs/pdf.min.js','vendor/pdfjs/pdf.worker.min.js'])cp.execFileSync(process.execPath,['--check',path.join(root,file)],{stdio:'inherit'});
for(const file of files)cp.execFileSync(process.execPath,['--check',path.join(root,file)],{stdio:'inherit'});
for(const file of fs.readdirSync(__dirname).filter(x=>x.endsWith('.cjs')))cp.execFileSync(process.execPath,['--check',path.join(__dirname,file)],{stdio:'inherit'});
const tests=fs.readdirSync(__dirname).filter(x=>x.endsWith('.test.cjs')).sort().map(x=>path.join(__dirname,x));
assert.ok(tests.length,'至少存在一个前端单元测试');
cp.execFileSync(process.execPath,['--test',...tests],{stdio:'inherit'});
const html=fs.readFileSync(path.join(root,'index.html'),'utf8');
assert.ok(!/class="(?:review-bottom|text-foot)"/.test(html),'作业台不应保留底部横栏');
assert.match(html,/<input id="page-input"[^>]*aria-label="跳转页码"/,'页码输入须可访问');
assert.match(html,/<span id="page-label"[^>]*aria-live="polite"/,'保留可读的当前页码');
for(const name of ['workspace.js','workspace.css','responsive.css'])
  assert.ok(html.includes(name+'?v=2026'),'作业台缓存版本 '+name);
// 带 ?v= 的资源长期缓存（immutable）：文件相对上次提交有改动时版本号必须变，否则用户浏览器会一直用旧文件。
// 不在 git 仓库里（如解压的安装包）时跳过。
let headHtml=null;
try{headHtml=cp.execFileSync('git',['show','HEAD:web/index.html'],{cwd:root,encoding:'utf8',stdio:['ignore','pipe','ignore']});}catch(error){}
if(headHtml!==null){
  const versions=h=>Object.fromEntries([...h.matchAll(/(?:src|href)="([^"?]+)\?v=([^"]+)"/g)].map(m=>[m[1],m[2]]));
  const before=versions(headHtml),after=versions(html);
  const changed=cp.execFileSync('git',['diff','--name-only','HEAD','--','.'],{cwd:root,encoding:'utf8'}).split(/\r?\n/);
  for(const [file,version] of Object.entries(after))
    if(before[file]===version&&changed.includes('web/'+file))
      assert.fail(file+' 已修改但 index.html 中 ?v= 未更新（长期缓存会让用户一直用旧文件）');
}
const ids=[...html.matchAll(/\bid="([^"]+)"/g)].map(m=>m[1]);assert.equal(ids.length,new Set(ids).size,'HTML id 不得重复');
const declared=new Set(ids);for(const file of files){const source=fs.readFileSync(path.join(root,file),'utf8');for(const m of source.matchAll(/\.id\s*=\s*['"]([^'"]+)['"]/g))declared.add(m[1]);for(const m of source.matchAll(/\bfield\(\s*[^,]+,\s*['"]([^'"]+)['"]/g))declared.add(m[1]);}
for(const file of files){const s=fs.readFileSync(path.join(root,file),'utf8');for(const m of s.matchAll(/(?:\$\(|getElementById\()\s*['"]([^'"]+)['"]/g))assert.ok(declared.has(m[1]),file+' 引用了不存在的 id '+m[1]);assert.ok(!/\.innerHTML\s*=/.test(s),file+' 不允许 innerHTML');}
const styles=fs.readdirSync(root).filter(x=>x.endsWith('.css'));
for(const file of ['index.html',...styles,...files]){
  let source=fs.readFileSync(path.join(root,file),'utf8');
  if(file==='core.js'){
    // 服务商地址仅为填表数据；core 不得主动发起网络或加载资源。
    assert.ok(!/\b(fetch|XMLHttpRequest|importScripts)\s*\(/.test(source));
    const presets=source.indexOf('  const MODEL_PRESETS =');
    const end=source.indexOf('  function modelEndpoint(',presets);
    assert.ok(presets>=0&&end>presets);
    source=source.slice(0,presets)+source.slice(end);
  }
  assert.ok(!/(?:["'`(=]\s*)(?:https?:)?\/\//i.test(source),file+' 不得引用外网资源 URL');
}
for(const file of ['index.html',...styles,...files,...fs.readdirSync(__dirname).filter(x=>x.endsWith('.cjs')).map(x=>'tests/'+x)]){
  const source=fs.readFileSync(path.join(root,file),'utf8');assert.ok(!source.includes('\u003f'.repeat(3))&&!source.includes('\ufffd'),file+' UTF-8 或中文文本损坏');
}
for(const m of html.matchAll(/(?:src|href)="([^"?]+)/g))assert.ok(fs.existsSync(path.join(root,m[1])),'资源不可用 '+m[1]);
// 图标规则摘进 responsive.css，不加载 vendor 整包样式（整包会额外请求不存在的 WOFF/TTF）。
assert.ok(!html.includes('tabler-icons.min.css'),'不应整包加载图标 CSS');
const responsive=fs.readFileSync(path.join(root,'responsive.css'),'utf8');
const iconSources=['workspace.js','management.js','management-admin.js','management-models.js'].map(f=>fs.readFileSync(path.join(root,f),'utf8')).join(String.fromCharCode(10));
for(const name of (html+iconSources).match(/\bti-[a-z0-9-]+/g)||[])assert.ok(responsive.includes('.'+name+':before'),'缺少图标规则 '+name);
// Override the vendor's unused WOFF/TTF fallbacks: only WOFF2 is shipped and supported targets can load it.
assert.match(responsive,/@font-face\s*\{[^}]*font-family:\s*"tabler-icons";[^}]*src:\s*url\("vendor\/tabler-icons\/fonts\/tabler-icons\.woff2"\)/);
for(const file of styles)for(const m of fs.readFileSync(path.join(root,file),'utf8').matchAll(/url\(["']?([^)'"?]+)["']?\)/g))
  assert.ok(fs.existsSync(path.resolve(root,m[1])),'CSS 资源不可用 '+m[1]);
console.log('通过：完整单元测试、自有 JS/CSS/HTML 行长、JS/CJS 语法、DOM id、资源、外网引用与 innerHTML 检查');
