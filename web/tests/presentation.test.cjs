'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const C=require('../core.js');
// Minimal DOM tree for text-node behavior; real sanitizer/parser are exercised in CDP.
class Node {
  constructor(text,tag){this.nodeType=tag?1:3;this.nodeValue=text;this.tagName=tag;this.childNodes=[];this.dataset={};}
  append(...nodes){nodes.forEach(n=>{n.parentNode=this;this.childNodes.push(n);});}
  replaceChild(fragment,old){const i=this.childNodes.indexOf(old);this.childNodes.splice(i,1,...fragment.childNodes);}
  replaceChildren(fragment){this.childNodes=[];this.append(fragment);}
  set textContent(v){this.childNodes=[];this.append(new Node(v));}
  get textContent(){return this.nodeType===3?this.nodeValue:this.childNodes.map(n=>n.textContent).join('');}
}
const dom={createElement:t=>new Node(null,t.toUpperCase()),createTextNode:t=>new Node(t),createDocumentFragment:()=>new Node(null,'FRAGMENT')};
test('Markdown is sanitized into a fragment before insertion; rendered table nodes retain number highlights',()=>{
  const P=require('../presentation.js'),target=dom.createElement('div'),table=dom.createElement('table'),cell=dom.createElement('td');
  cell.append(dom.createTextNode('人民币 128,600.00 元'));table.append(cell);const fragment=dom.createDocumentFragment();fragment.append(table);
  let sanitized=false;P.renderMarkdown(target,'| 原文 |',{document:dom,core:C,marked:{parse:s=>{assert.equal(s,'| 原文 |');return '<table>unsafe</table>';}},purifier:{sanitize:(html,options)=>{assert.equal(html,'<table>unsafe</table>');assert.equal(options.RETURN_DOM_FRAGMENT,true);sanitized=true;return fragment;}}});
  assert.ok(sanitized);assert.equal(cell.childNodes[0].tagName,'MARK');assert.equal(cell.childNodes[0].className,'hl-amount');assert.equal(target.textContent,'人民币 128,600.00 元');
});
test('highlights span formatted text nodes without touching attributes or losing text',()=>{
  const P=require('../presentation.js'),root=dom.createElement('div'),strong=dom.createElement('strong');
  root.append(dom.createTextNode('日期：2026年'));strong.append(dom.createTextNode('11月13日'));root.append(strong,dom.createTextNode('，账号：6222021234567890123'));
  P.highlightNodes(root,dom,C);assert.equal(root.textContent,'日期：2026年11月13日，账号：6222021234567890123');assert.equal(strong.childNodes[0].className,'hl-date');assert.equal(root.childNodes.at(-1).className,'hl-account');
});
test('empty text works; unavailable sanitizer fails closed as plain text',()=>{
  const P=require('../presentation.js'),root=dom.createElement('div');P.renderMarkdown(root,'<img onerror=evil()>',{document:dom,core:C});assert.equal(root.textContent,'<img onerror=evil()>');P.highlightNodes(dom.createElement('div'),dom,C);
});
test('repeated values in rendered paragraphs retain distinct source locations',()=>{
  const P=require('../presentation.js'),root=dom.createElement('div');
  for(let i=0;i<2;i++){const p=dom.createElement('p');p.append(dom.createTextNode('人民币 128.00'));root.append(p);}
  const source='**金额** 人民币 128.00\n\n**金额** 人民币 128.00',hints=C.findHints(source);
  P.highlightNodes(root,dom,C,hints);assert.equal(Number(root.childNodes[0].childNodes[0].dataset.start),hints[0].start);assert.equal(Number(root.childNodes[1].childNodes[0].dataset.start),hints[1].start);
});
