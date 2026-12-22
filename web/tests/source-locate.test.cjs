'use strict';
const assert = require('node:assert/strict');
const core = require('../core.js');
const groundingPreset=core.MODEL_PRESETS.find(p=>p.model==='deepseek-ai/DeepSeek-OCR');
assert.equal(groundingPreset.protocol,'openai');
assert.equal(groundingPreset.base_url,'https://api.siliconflow.cn/v1');
assert.equal(groundingPreset.prompt,'<|grounding|>Convert the document to markdown.');
assert.equal(groundingPreset.description,'返回每块坐标，可点击解析定位原文');
const rows = new Uint32Array(1000);
rows.width = 1000;
rows.fill(20, 100, 110); rows.fill(30, 113, 123); rows[600] = 1;
assert.deepEqual(core.inkBands(rows, 1000), [{top:100,bottom:123,ink:500}]);
assert.deepEqual(core.inkBands(new Uint32Array(100),100), []);
const bands = [{top:10,bottom:20,ink:10},{top:30,bottom:40,ink:10},
  {top:60,bottom:70,ink:10},{top:80,bottom:90,ink:10}];
const mapped = core.locateBlocks([{text:'aa'},{text:'aa'}], bands,100);
assert.deepEqual(mapped,[{top:.1,bottom:.4,exact:false},{top:.6,bottom:.9,exact:false}]);
for(const count of [1,2,4,8]) {
  const ranges=core.locateBlocks(Array.from({length:count},()=>({text:'a'})),bands,100);
  assert.equal(ranges.length,count);
  ranges.forEach((r,i)=>{assert.ok(r.top<r.bottom);if(i)assert.ok(r.top>=ranges[i-1].top&&r.bottom>=ranges[i-1].bottom);});
  bands.forEach(b=>assert.ok(ranges.some(r=>r.top<=b.top/100&&r.bottom>=b.bottom/100)));
}
assert.deepEqual(core.locateBlocks([{text:'| a | b |\n| :--- | ---: |\n| c | d |'},{text:'# abcd'}],bands,100),
  core.locateBlocks([{text:'abcd'},{text:'abcd'}],bands,100));
// 第 3 带上方空隙偏大，视为段首：按比例本应在第 1 带后分界，吸附到第 2 带后。
assert.deepEqual(core.locateBlocks([{source:'a'},{source:'abcdefg'}],bands,100),
  [{top:.1,bottom:.4,exact:false},{top:.6,bottom:.9,exact:false}]);
const even = [10,30,50,70].map(top => ({top, bottom: top + 10, ink: 10}));
assert.deepEqual(core.locateBlocks([{source:'a'},{source:'abcdefg'}],even,100),
  [{top:.1,bottom:.2,exact:false},{top:.3,bottom:.8,exact:false}]);
// 行宽权重与首行缩进：大字号标题一行很宽，正文第二段首行缩进，分界吸附到缩进行。
const lines = new Uint32Array(200); lines.width = 1000;
lines.left = new Int32Array(200).fill(-1); lines.right = new Int32Array(200).fill(-1);
[[10,30,100,900],[40,48,150,950],[52,60,100,950],[64,72,100,500],[76,84,150,950],[88,96,100,600]]
  .forEach(([a,b,l,r]) => { for(let y=a;y<b;y++){lines[y]=r-l;lines.left[y]=l;lines.right[y]=r;} });
const lineBands = core.inkBands(lines, 200);
assert.equal(lineBands.length, 6);
assert.ok(lineBands.every(b => b.width > 0 && b.left >= 100));
const placed = core.locateBlocks([{source:'标题文字'},{source:'甲'.repeat(60)},{source:'乙'.repeat(50)}], lineBands, 200);
assert.deepEqual(placed.map(r => [r.top, r.bottom]), [[.05,.15],[.2,.36],[.38,.48]]);
// 块数多于行带时允许共用，不越界。
assert.equal(core.locateBlocks(Array.from({length:9},()=>({source:'x'})), lineBands, 200).length, 9);
assert.deepEqual(core.locateBlocks([{source:'1234567'},{source:'a'}],bands,100),
  core.locateBlocks([{source:'abcdefg'},{source:'a'}],bands,100));
assert.deepEqual(core.locateBlocks([],bands,100),[]);
assert.deepEqual(core.locateBlocks([{text:'a'}],[],100),[]);
const blocks=[{start:0,end:4},{start:6,end:10},{start:12,end:16}];
const valid=[{bbox:[0,.1,1,.3],start:0,end:4},{bbox:[.2,.4,.8,.9],start:6,end:10}];
const exact=[{left:0,top:.1,right:1,bottom:.3,exact:true},
  {left:.2,top:.4,right:.8,bottom:.9,exact:true},null];
assert.deepEqual(core.blockRegions(blocks,valid),exact);
assert.deepEqual(core.blockRegions([{start:2,end:8}],valid),[exact[0]],'start-containing region wins');
assert.deepEqual(core.blockRegions([{start:4,end:9}],valid),[exact[1]],'largest overlap fallback');
assert.deepEqual(core.blockRegions([{start:20,end:30}],valid),[null]);
for(const value of [null,{},[],[null], [{bbox:[-1,0,1,1],start:0,end:4}],
  [{bbox:[0,0,2,1],start:0,end:4}],[{bbox:[0,0,'1',1],start:0,end:4}],
  [{bbox:[0,0,NaN,1],start:0,end:4}],[{bbox:[1,0,0,1],start:0,end:4}],
  [{bbox:[0,.5,1,.5],start:0,end:4}],[{bbox:[0,0,1,1]}]])
  assert.equal(core.blockRegions(blocks,value),null);
// Synthetic pages contain no material from the private acceptance fixtures.
function synthetic(width, height, paint) {
  const mask = new Uint8Array(width * height);
  function rect(l, t, r, b) {
    for(let y=t;y<b;y++) for(let x=l;x<r;x++) mask[y*width+x]=1;
  }
  paint(rect);
  const rows = new Uint32Array(height); rows.width=width;
  rows.left=new Int32Array(height).fill(-1); rows.right=new Int32Array(height).fill(-1);
  for(let y=0;y<height;y++) for(let x=0;x<width;x++) if(mask[y*width+x]) {
    rows[y]++; if(rows.left[y]<0) rows.left[y]=x; rows.right[y]=x;
  }
  return {width,height,mask,rows};
}
function textLines(rect, x, y, count, letters) {
  for(let row=0;row<count;row++) for(let col=0;col<letters;col++)
    rect(x+col*5,y+row*9,x+col*5+3,y+row*9+5);
}
const columns=synthetic(200,100,r=>{textLines(r,10,10,4,12);textLines(r,125,10,4,12);});
const two=core.locateLayout([{text:'a'.repeat(48)},{text:'b'.repeat(48)}],columns);
assert.equal(two.length,2);
assert.ok(two[0].right<.5 && two[1].left>.5, 'separate side-by-side columns');
const drawing=synthetic(200,120,r=>{
  r(10,10,11,80);r(10,10,80,11);r(10,79,80,80);r(79,10,80,80);
  r(30,25,65,26);r(30,25,31,60);textLines(r,125,15,4,12);
});
assert.ok(core.locateLayout([{text:'a'.repeat(48)}],drawing)[0].left>.5,'skip long irregular drawing lines');
const irregular=synthetic(200,120,r=>{
  for(let y=10;y<95;y++) {const x=10+Math.abs((y%80)-40);r(x,y,x+2,y+1);}
  textLines(r,125,15,4,12);
});
assert.ok(core.locateLayout([{text:'a'.repeat(48)}],irregular)[0].left>.5,'skip irregular tall connected graphics without grid lines');
const grid=synthetic(200,120,r=>{
  textLines(r,10,10,3,12);
  for(let y=10;y<=100;y+=18) r(125,y,190,y+1);
  for(let x=125;x<=190;x+=13) r(x,10,x+1,101);
});
const table=core.locateLayout([{type:'table',text:'x'.repeat(60)},{type:'paragraph',text:'a'.repeat(36)}],grid);
assert.ok(table[0].left>.5 && table[0].bottom>.8,'prefer grid for table and permit reversed columns');
assert.ok(table[1].right<.5);
const crowded=core.locateLayout(Array.from({length:12},()=>({text:'abcd'})),columns);
assert.equal(crowded.length,12);
crowded.forEach(r=>assert.ok(r.left>=0 && r.right<=1 && r.top>=0 && r.bottom<=1 && r.left<r.right && r.top<r.bottom && r.exact===false));
assert.equal(core.locateLayout([{text:'x'}],synthetic(20,20,()=>{})),null);
assert.equal(core.locateLayout([{text:'x'}],{width:20,height:20,mask:new Uint8Array(1)}),null);
assert.deepEqual(core.locateLayout([],columns),[]);
const fs=require('node:fs'), vm=require('node:vm');
const pixels=new Uint8ClampedArray([200,200,200,200,200,140,141,0].flatMap(v=>[v,v,v,255]));
const mediaContext={window:{},pdfjsLib:{GlobalWorkerOptions:{}},OCRCore:core,
  document:{createElement:()=>({getContext:()=>({fillRect(){},drawImage(){},getImageData:()=>({data:pixels})})})}};
vm.runInNewContext(fs.readFileSync(require.resolve('../media.js'),'utf8'),mediaContext);
const media=mediaContext.window.OCRMedia;
const sampled=media.rowInk(pixels,4,2);
assert.deepEqual(Array.from(sampled),[0,2]);
assert.deepEqual(Array.from(sampled.left),[-1,1]);
assert.deepEqual(Array.from(sampled.right),[-1,3]);
// Execute the actual workspace handlers with a small DOM substitute.
function workspaceHarness(page, data, exactOnly) {
  const nodes={}, counts={ink:0,layout:0,fallback:0};
  class Element {
    constructor() {
      this.children=[];this.style={};this.dataset={};this.attributes={};this.value='';
      this.classList={toggle(){}};this.complete=true;this.naturalWidth=200;
      this.clientWidth=200;this.clientHeight=100;this.scrollTop=0;
    }
    set textContent(value){this.text=value;this.children=[];}
    get textContent(){return this.text||'';}
    get childNodes(){return this.children;}
    get firstElementChild(){return this.children[0];}
    append(...items){items.forEach(item=>{item.parent=this;this.children.push(item);});}
    after(){} focus(){} scrollTo(){}
    setAttribute(key,value){this.attributes[key]=value;}
    remove(){this.parent.children=this.parent.children.filter(item=>item!==this);}
    getBoundingClientRect(){return {left:0,top:0,width:200,height:100};}
  }
  const $=id=>nodes[id]||(nodes[id]=new Element());
  const el=(tag,text,cls)=>{const e=new Element();e.tagName=tag;e.className=cls||'';if(text!==undefined)e.textContent=text;return e;};
  const doc={id:1,name:'synthetic.png',editable:false,pages:[page]};
  const context={window:{},Map,Set,setTimeout,clearTimeout,setInterval(){},Blob,
    document:{addEventListener(){},querySelectorAll:()=>[],activeElement:null,createElementNS:(ns,tag)=>el(tag)},
    marked:require('../vendor/marked/marked.umd.js'),DOMPurify:{sanitize:()=>el('div')},
    OCREditor:require('../editor.js'),OCRMerge:require('../merge.js'),OCRSamples:[],
    OCRUI:{$,el,button:(text,onclick)=>Object.assign(el('button',text),{onclick}),guard:f=>f,time:()=>'',toast(){}},
    OCRMedia:{imageInk:()=>{counts.ink++;if(exactOnly)assert.fail('exact regions must bypass pixels');return data;}},
    OCRCore:Object.assign({},core,{
      locateLayout:(...args)=>{counts.layout++;return core.locateLayout(...args);},
      locateBlocks:(...args)=>{counts.fallback++;return core.locateBlocks(...args);}
    })};
  vm.runInNewContext(fs.readFileSync(require.resolve('../workspace.js'),'utf8'),context);
  let work;
  work=context.window.OCRWorkspace.create({api:{getDocument:async()=>({document:doc}),listDocuments:async()=>({items:[],total:0})},
    user:()=>({id:1,role:'operator'}),route:async()=>work.show()});
  return {work,nodes,counts};
}
// 页框还含页脚（T28），只按类名统计高亮框。
const highlights=frame=>frame.children.filter(x=>/source-highlight/.test(x.className));
require('node:test')('ordinary page never samples pixels or locates',async()=>{
  const h=workspaceHarness({page_no:1,status:'done',image_url:'/api/pages/1/image',text:'a\n\nb'},columns);
  await h.work.open(1);
  const frame=h.nodes['original-stage'].children[0];
  frame.children[0].onclick?.({clientX:150,clientY:20});
  const card=h.nodes['parsed-text'].children[0];
  card.onclick?.({target:{closest:()=>null}});
  assert.equal(highlights(frame).length,0);
  assert.ok(!card.className.includes('source-locatable'));
  assert.deepEqual(h.counts,{ink:0,layout:0,fallback:0});
});
require('node:test')('local edits cannot reuse model coordinates',async()=>{
  const h=workspaceHarness({page_no:1,status:'done',image_url:'/api/pages/1/image',text:'edited',model_text:'a',
    regions:[{bbox:[0,0,1,1],start:0,end:1}]},null,true);
  await h.work.open(1);
  const frame=h.nodes['original-stage'].children[0],card=h.nodes['parsed-text'].children[0];
  card.onclick?.({target:{closest:()=>null}});
  assert.equal(highlights(frame).length,0);
  assert.ok(!card.className.includes('source-locatable'));
});
require('node:test')('partial exact regions locate only matched blocks and contained points',async()=>{
  const h=workspaceHarness({page_no:1,status:'done',image_url:'/api/pages/2/image',text:'a\n\nb\n\nc',
    regions:[{bbox:[.05,.1,.4,.5],start:0,end:1},{bbox:[.6,.1,.95,.5],start:3,end:4}]},null,true);
  await h.work.open(1);
  const frame=h.nodes['original-stage'].children[0],cards=h.nodes['parsed-text'].children;
  frame.children[0].onclick({clientX:150,clientY:20});
  assert.equal(cards[1].attributes['aria-current'],'true');
  assert.equal(highlights(frame).length,1);
  assert.equal(highlights(frame)[0].className,'source-highlight exact');
  assert.equal(highlights(frame)[0].children.length,0);
  assert.ok(cards[0].className.includes('source-locatable'));
  assert.ok(!cards[2].className.includes('source-locatable'));
  cards[0].onclick({target:{closest:()=>null}});
  assert.equal(cards[0].attributes['aria-current'],'true');
  let prevented=false;
  cards[1].onkeydown({key:'Enter',target:cards[1],preventDefault(){prevented=true;}});
  assert.ok(prevented);
  assert.equal(cards[1].attributes['aria-current'],'true');
  cards[2].onclick?.({target:{closest:()=>null}});
  assert.equal(cards[1].attributes['aria-current'],'true');
  frame.children[0].onclick({clientX:1,clientY:1});
  assert.equal(cards[1].attributes['aria-current'],'true');
  assert.deepEqual(h.counts,{ink:0,layout:0,fallback:0});
});
require('node:test')('model character offsets survive supplementary Unicode',async()=>{
  const h=workspaceHarness({page_no:1,status:'done',image_url:'/api/pages/2/image',text:'😀\n\nb\n\nc',
    regions:[{bbox:[.6,.1,.95,.5],start:3,end:4}]},null,true);
  await h.work.open(1);
  const frame=h.nodes['original-stage'].children[0];
  frame.children[0].onclick({clientX:150,clientY:20});
  assert.equal(h.nodes['parsed-text'].children[1].attributes['aria-current'],'true');
});
console.log('PASS source location');
