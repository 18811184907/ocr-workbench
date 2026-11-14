(function(root){
'use strict';
function highlightNodes(target,dom,core,sourceHints){
  const blocks=[];
  const used=new Set();
  // Keep inline emphasis contiguous, but do not join numbers across paragraphs/cells.
  function collect(element,current){
    for(const node of Array.from(element.childNodes)){
      if(node.nodeType===3){current.push(node);continue;}
      if(node.nodeType!==1||['SCRIPT','STYLE','MARK'].includes(node.tagName))continue;
      if(['P','DIV','TD','TH','LI','PRE','H1','H2','H3','BR'].includes(node.tagName)){
        if(current.length)blocks.push(current.splice(0));
        const nested=[];collect(node,nested);if(nested.length)blocks.push(nested);
      }else collect(node,current);
    }
  }
  const tail=[];collect(target,tail);if(tail.length)blocks.push(tail);
  let base=0;
  for(const nodes of blocks){
    const text=nodes.map(n=>n.nodeValue).join(''),hints=core.findHints(text);let offset=0;
    for(const hint of hints){
      const source=sourceHints&&sourceHints.find(h=>!used.has(h)&&h.type===hint.type&&h.value===hint.value);
      if(source){used.add(source);hint.sourceStart=source.start;}
    }
    for(const node of nodes){
      const value=node.nodeValue,end=offset+value.length,fragment=dom.createDocumentFragment();let cursor=0;
      for(const hint of hints){
        const start=Math.max(offset,hint.start),stop=Math.min(end,hint.end);
        if(start>=stop||start-offset<cursor)continue;
        if(start-offset>cursor)fragment.append(dom.createTextNode(value.slice(cursor,start-offset)));
        const mark=dom.createElement('mark');mark.textContent=value.slice(start-offset,stop-offset);
        mark.className='hl-'+hint.type+(hint.warning?' warning':'');mark.dataset.start=String(hint.sourceStart===undefined?base+hint.start:hint.sourceStart);
        mark.dataset.value=hint.value;mark.tabIndex=-1;mark.title=hint.warning||'请对照原件核对';fragment.append(mark);cursor=stop-offset;
      }
      if(cursor){if(cursor<value.length)fragment.append(dom.createTextNode(value.slice(cursor)));node.parentNode.replaceChild(fragment,node);}
      offset=end;
    }
    base+=text.length+1;
  }
}
function renderMarkdown(target,text,options){
  const dom=options.document,core=options.core;
  if(!options.marked||!options.purifier){target.textContent=text;highlightNodes(target,dom,core);return;}
  try{
    const html=options.marked.parse(text,{gfm:true,breaks:true});
    const fragment=options.purifier.sanitize(html,{RETURN_DOM_FRAGMENT:true,ALLOWED_TAGS:['p','br','hr','strong','b','em','i','del','s','ul','ol','li','blockquote','pre','code','h1','h2','h3','h4','h5','h6','table','thead','tbody','tr','th','td','span'],FORBID_ATTR:['style','id','name'],ALLOW_DATA_ATTR:false});
    target.textContent='';target.append(fragment);highlightNodes(target,dom,core,core.findHints(text));
    if(target.querySelectorAll){target.querySelectorAll('table').forEach(t=>t.classList.add('table','table-striped'));target.querySelectorAll('a').forEach(a=>{a.removeAttribute('href');a.removeAttribute('target');});}
  }catch(e){target.textContent=text;highlightNodes(target,dom,core);}
}
const api={renderMarkdown,highlightNodes};
if(typeof module!=='undefined'&&module.exports)module.exports=api;else root.OCRPresentation=api;
})(typeof window==='undefined'?globalThis:window);
