"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const historyFile = path.join(__dirname, "../history.js");
const adminFile = path.join(__dirname, "../admin.js");
assert.ok(fs.existsSync(historyFile), "history module must provide server query behavior");
assert.ok(fs.existsSync(adminFile), "admin module must provide role visibility behavior");
const H = require(historyFile);
const A = require(adminFile);
assert.deepEqual(H.buildQuery({q:"  合同  ",category:"合同",review_status:"reviewed",recognition:"needs",from:"2026-01-01",to:"2026-01-31",user_id:"7",page:2,page_size:20}, {role:"operator"}), {q:"合同",category:"合同",review_status:"reviewed",recognition:"needs",from:"2026-01-01",to:"2026-01-31",page:2,page_size:20});
assert.equal(H.buildQuery({user_id:"7"}, {role:"admin"}).user_id,"7");
assert.deepEqual(H.buildQuery({q:" ",review_status:"bad",recognition:"bad",page:-2,page_size:999}, null), {page:1,page_size:100});
assert.deepEqual(H.buildQuery({page:"abc",page_size:0}, null), {page:1,page_size:20});
assert.equal(H.canManage({role:"admin"}),true);
assert.equal(H.canManage({role:"operator"}),false);
assert.equal(H.canManage(null),false);
assert.equal(A.canManage({role:"admin"}),true);
assert.equal(A.canManage({role:"operator"}),false);
assert.equal(A.actionLabel("review_confirm"),"确认核对");
assert.equal(A.actionLabel("future_action"),"future_action");
const actions = "login login_failed logout password_change user_create user_update password_reset settings_update batch_open batch_close document_create page_upload recognize_done recognize_failed retry cancel region_recognize text_edit text_restore page_reorder fields_update category_change review_confirm review_reset export document_delete view_history_document image_purge backup".split(" ");
actions.forEach(action => assert.notEqual(A.actionLabel(action),action));
assert.deepEqual(A.buildAuditQuery({user_id:"2",action:"text_edit",from:"2026-01-01",to:"2026-02-01",document_id:"8",page:3,page_size:200,ignored:"no"}),{user_id:"2",action:"text_edit",from:"2026-01-01",to:"2026-02-01",document_id:"8",page:3,page_size:100});
assert.equal(A.validateSettings({image_retention_days:1,session_idle_minutes:5}),"");
assert.equal(A.validateSettings({image_retention_days:3650,session_idle_minutes:480}),"");
assert.ok(A.validateSettings({image_retention_days:0,session_idle_minutes:5}));
assert.ok(A.validateSettings({image_retention_days:90,session_idle_minutes:481}));
assert.ok(A.validateSettings({image_retention_days:1.2,session_idle_minutes:30}));
assert.ok(A.validateSettings({image_retention_days:NaN,session_idle_minutes:30}));
console.log("v2 history/admin query, role, action and settings tests passed");

// A small DOM adapter isolates the browser while exercising the actual views.
class Element {
  constructor(tag) { this.tagName=tag;this.children=[];this.attrs={};this.handlers={};this.classList={add(){}};this.value="";this.hidden=false;this._text=""; }
  appendChild(child) { child.parent=this;this.children.push(child);return child; }
  setAttribute(k,v) { this.attrs[k]=v; }
  addEventListener(k,fn) { this.handlers[k]=fn; }
  get textContent() { return this._text+this.children.map(c=>c.textContent).join(""); }
  set textContent(v) { this._text=String(v);this.children=[]; }
  get options() { return this.children; }
  get elements() { return flatten(this).filter(x=>["input","select","button"].includes(x.tagName)); }
  click() { if(this.handlers.click)return this.handlers.click({preventDefault(){}}); }
  focus() {} select() {}
  remove() { if(this.parent)this.parent.children=this.parent.children.filter(c=>c!==this); }
  reset() { this.elements.forEach(e=>{e.value="";}); }
}
function flatten(node) { return [node].concat(node.children.flatMap(flatten)); }
async function settle() { for(let i=0;i<12;i++)await Promise.resolve(); }
(async()=>{
  const oldDocument=global.document,oldInterval=global.setInterval,oldClear=global.clearInterval;
  const intervals=[],cleared=[];
  global.document={createElement:tag=>new Element(tag),body:new Element("body")};
  global.setInterval=(fn,delay)=>{intervals.push({fn,delay});return intervals.length;};
  global.clearInterval=id=>cleared.push(id);
  try {
    const operatorHost=new Element("div");
    let illegalCalls=0;
    const forbidden=A.mount(operatorHost,{user:{role:"operator"},api:new Proxy({}, {get(){illegalCalls++;}})});
    forbidden.show();assert.equal(operatorHost.hidden,true);assert.equal(operatorHost.children.length,0);assert.equal(illegalCalls,0);
    const host=new Element("div"),queries=[],opened=[];
    const h=H.mount(host,{user:{role:"operator"},api:{listDocuments:async q=>{queries.push(q);return {total:1,items:[{id:8,name:"<img src=x onerror=alert(1)>",category:"合同",page_count:2,recognition:"done",review_status:"reviewed",display_name:"测试经办",created_at:"2026-01-01T08:00:00+08:00"}]};},getDocument:async id=>({document:{id,pages:[]}})},onOpen:d=>opened.push(d)});
    await h.show();assert.deepEqual(queries[0],{page:1,page_size:20});
    assert.equal(flatten(host).some(e=>e.name==="user_id"),false);
    const materialLink=flatten(host).find(e=>e.className==="v2TextButton");
    assert.equal(materialLink.textContent,"<img src=x onerror=alert(1)>");assert.equal(materialLink.children.length,0);
    materialLink.click();await settle();assert.equal(opened[0].id,8);h.hide();assert.equal(host.hidden,true);
    const adminHost=new Element("div");
    const a=A.mount(adminHost,{user:{role:"admin"},api:{createUser:async()=>({temporary_password:"FictionalOnly42"}),listUsers:async()=>({items:[]}),getStats:async()=>({documents_today:3,pages_today:9,disk:{},model:{mode:"mock"}})}});
    a.show();await settle();flatten(adminHost).find(e=>e.tagName==="button" && e.textContent==="运行状态").click();await settle();
    assert.equal(intervals[0].delay,30000);assert.ok(adminHost.textContent.includes("今日材料"));assert.ok(adminHost.textContent.includes("模拟模式"));
    const createForm=flatten(adminHost).find(e=>e.tagName==="form" && e.attrs["aria-label"]==="新建账号");
    createForm.handlers.submit({preventDefault(){}});await settle();
    assert.ok(document.body.textContent.includes("仅显示一次"));
    a.hide();assert.ok(cleared.includes(1));assert.equal(adminHost.hidden,true);
    assert.equal(document.body.children.length,0,"temporary password must be removed when admin view is hidden");a.destroy();
  } finally {global.document=oldDocument;global.setInterval=oldInterval;global.clearInterval=oldClear;}
  console.log("v2 history/admin DOM role, text safety, open and refresh tests passed");
})().catch(error=>{console.error(error);process.exitCode=1;});
