'use strict';
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict'),test=require('node:test');
const web=path.resolve(__dirname,'..');
test('正式入口无演示说明、内联脚本和新浏览器专用弹层',()=>{
 const html=fs.readFileSync(path.join(web,'index.html'),'utf8');assert.doesNotMatch(html,/交互原型|模拟|演示限制|参考与设计说明|http-equiv="Content-Security-Policy"|\bpopover|\son\w+=/);
 for(const id of ['upload-limits','retention-hint','display-toggle','retry-upload','work-empty','work-detail'])assert.ok(html.includes('id="'+id+'"'),id);
 for(const match of html.matchAll(/(?:src|href)="([^"#]+)"/g))assert.ok(fs.existsSync(path.join(web,match[1])),match[1]);
});
test('前端无不安全HTML写入及Chrome80不支持的样式',()=>{
 for(const f of fs.readdirSync(web).filter(f=>/\.(js|css)$/.test(f))){const s=fs.readFileSync(path.join(web,f),'utf8');assert.doesNotMatch(s,/\.innerHTML\s*=|insertAdjacentHTML\s*\(|:has\(|\.showPopover\(|\.hidePopover\(/,f);}
});
