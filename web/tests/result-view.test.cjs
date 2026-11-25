'use strict';
const test=require('node:test'),a=require('node:assert/strict'),c=require('../core.js');
const marked=require('../vendor/marked/marked.umd.js');
const blocks=text=>c.resultBlocks(text,marked.lexer);
const table='| 项目 | 金额 |\n| --- | ---: |\n| 甲 | 100 |\n| 乙 | 200 |';
test('result blocks distinguish titles, headings, tables and retain exact source offsets',()=>{
 a.equal(blocks('短标题\n正文')[0].type,'title');
 a.equal(blocks('长段落'.repeat(20))[0].type,'text');
 a.equal(blocks('# Markdown 标题')[0].type,'heading');
 a.equal(blocks('一、工作范围\n正文')[0].type,'heading');
 a.deepEqual(blocks(' \r\n\t'),[]);
 for(const text of ['标题\n\n'+table+'\n\n说明文字。','标题\r\n\r\n'+table.replace(/\n/g,'\r\n'),'重复\n\n重复']){
  const items=blocks(text);
  for(const b of items)a.equal(text.slice(b.start,b.end),b.source);
  if(text.includes('|'))a.equal(items.find(b=>b.type==='table').source.trim(),table.replace(/\n/g,text.includes('\r')?'\r\n':'\n'));
 }
 a.equal(blocks('普通正文。\n\n一、安排')[1].type,'heading');
 a.equal(blocks('第一条 工作要求')[0].type,'heading');
 a.equal(blocks('第12条 工作要求')[0].type,'heading');
 a.equal(blocks('第一百零一条 工作要求')[0].type,'heading');
 a.equal(blocks('一句正文。')[0].type,'text');
 a.equal(blocks('# '+'长标题'.repeat(20))[0].type,'heading');
 a.deepEqual(blocks(''),[]);
 a.deepEqual(blocks(null),[]);
 const references='[ref]: /local\n\n正文。';
 for(const b of blocks(references))a.equal(references.slice(b.start,b.end),b.source);
 a.equal(blocks(references).slice(-1)[0].source,'正文。');
});
test('table clipboard contains header and data, tabs and newlines without separator row',()=>{
 const b=blocks(table)[0];
 a.equal(b.type,'table');
 const content={querySelectorAll:()=>[['项目','金额'],['甲','100'],['乙','200']].map(row=>({children:row.map(textContent=>({textContent}))}))};
 a.equal(c.blockCopyText(b,content),'项目\t金额\n甲\t100\n乙\t200');
 a.equal(c.blockCopyText({type:'text'},{textContent:'普通正文。'}),'普通正文。');
 a.equal(blocks('```\n'+table+'\n```')[0].type,'text');
});
test('a detached table row such as 合计 is merged back into the preceding table',()=>{
 const text='标题\n\n'+table+'\n\n合计 |  | 300 |\n\n大写金额：叁佰元整';
 const items=blocks(text);
 a.deepEqual(items.map(b=>b.type),['title','table','text']);
 a.equal(text.slice(items[1].start,items[1].end),table+'\n\n合计 |  | 300 |','edit range spans the detached row');
 a.ok(marked.parser(marked.lexer(items[1].source)).includes('<td>合计</td>'),'row renders inside the table');
 a.deepEqual(blocks(table+'\n\n普通说明，不含竖线。').map(b=>b.type),['table','text'],'prose after a table stays separate');
});
