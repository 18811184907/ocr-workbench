'use strict';
const test=require('node:test'),assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const source=path.join(__dirname,'../auth.js');
const Auth=fs.existsSync(source)?require(source):{};
test('密码策略：长度、字母数字、用户名与两次输入均校验',()=>{
  assert.equal(typeof Auth.passwordError,'function');
  assert.equal(Auth.passwordError('operator','Secret123','Secret123'),'');
  assert.match(Auth.passwordError('operator','Ab123','Ab123'),/8/);
  assert.match(Auth.passwordError('operator','abcdefgh','abcdefgh'),/字母和数字/);
  assert.match(Auth.passwordError('operator','12345678','12345678'),/字母和数字/);
  assert.match(Auth.passwordError('User1234','User1234','User1234'),/用户名/);
  assert.match(Auth.passwordError('operator','Secret123','Secret124'),/不一致/);
});
test('顶栏姓名与角色，未知角色不给管理员称谓',()=>{
  assert.equal(typeof Auth.userLabel,'function');
  assert.equal(Auth.userLabel({display_name:'测试管理员',role:'admin'}),'测试管理员 · 管理员');
  assert.equal(Auth.userLabel({username:'operator',role:'operator'}),'operator · 经办');
  assert.equal(Auth.userLabel({username:'unknown',role:'other'}),'unknown · 经办');
});
test('重放限制相同账号，首次登录允许，大小写不擅自归一',()=>{
  assert.equal(typeof Auth.sameAccount,'function');
  assert.equal(Auth.sameAccount(null,{username:'demo'}),true);
  assert.equal(Auth.sameAccount({id:1,username:'demo'},{id:1,username:'demo'}),true);
  assert.equal(Auth.sameAccount({id:1,username:'demo'},{id:2,username:'other'}),false);
});
function fakeDocument(){
  const nodes=[];
  function createElement(tag){const element={tagName:tag,children:[],textContent:'',value:'',hidden:false,disabled:false,isConnected:true,classList:{add(){},remove(){}},append(...children){this.children.push(...children);},setAttribute(){},addEventListener(){},focus(){},querySelectorAll(){return [];}};nodes.push(element);return element;}
  const header=createElement('header'),body=createElement('body');
  return {createElement,body,activeElement:null,querySelector:selector=>selector==='header'?header:null,node:id=>nodes.slice().reverse().find(node=>node.id===id)};
}
test('退出先保存再注销，注销后回调完成并允许新账号登录',async()=>{
  const previous=global.document,dom=fakeDocument(),calls=[];global.document=dom;
  let user={id:1,username:'first',role:'operator'},release;
  const blocked=new Promise(resolve=>{release=resolve;});
  const api={me:async()=>({ok:true,user,settings:{}}),logout:async()=>{calls.push('logout');},login:async()=>{calls.push('login');user={id:2,username:'second',role:'operator'};return {ok:true,user};}};
  try{
    const auth=Auth.create({api,beforeLogout:async()=>{calls.push('save');await blocked;},onLogout:async()=>{calls.push('clear');}});
    await auth.start();const work=dom.node('logout').onclick();await Promise.resolve();
    assert.deepEqual(calls,['save'],'保存尚未完成时不能注销会话');assert.equal(auth.user().username,'first');
    release();for(let i=0;i<8&&!dom.node('loginForm');i++)await Promise.resolve();
    assert.deepEqual(calls,['save','logout','clear']);assert.equal(auth.user(),null);assert.equal(dom.node('loginUsername').readOnly,undefined,'主动退出后允许换账号');
    dom.node('loginUsername').value='second';dom.node('loginPassword').value='Password123';await dom.node('loginForm').onsubmit({preventDefault(){}});await work;
    assert.equal(auth.user().username,'second');assert.deepEqual(calls,['save','logout','clear','login']);
  }finally{global.document=previous;}
});
test('退出前保存失败保持当前账号，不调用注销与清理',async()=>{
  const previous=global.document,dom=fakeDocument(),calls=[];global.document=dom;
  const user={username:'first',role:'operator'};
  try{
    const auth=Auth.create({api:{me:async()=>({ok:true,user}),logout:async()=>{calls.push('logout');}},beforeLogout:async()=>{throw new Error('保存冲突');},onLogout:async()=>{calls.push('clear');},onError:message=>calls.push(message)});
    await auth.start();await dom.node('logout').onclick();
    assert.deepEqual(calls,['保存冲突']);assert.equal(auth.user().username,'first');assert.equal(dom.node('logout').disabled,false);
  }finally{global.document=previous;}
});
test('会话重登锁定原账号，拒绝其他账号并保留等待中的原请求',async()=>{
  const previous=global.document,dom=fakeDocument(),calls=[];global.document=dom;
  let user={id:1,username:'first',role:'operator'};
  const api={me:async()=>({ok:true,user}),login:async data=>{user={username:data.username,role:'operator'};return {ok:true,user};},logout:async()=>{calls.push('reject-other');}};
  try{
    const auth=Auth.create({api});await auth.start();const pending=auth.reauthenticate();
    assert.equal(dom.node('loginUsername').value,'first');assert.equal(dom.node('loginUsername').readOnly,true);
    dom.node('loginUsername').value='second';dom.node('loginPassword').value='Password123';await dom.node('loginForm').onsubmit({preventDefault(){}});
    assert.deepEqual(calls,['reject-other']);assert.equal(auth.user().username,'first');assert.equal(dom.node('authOverlay').hidden,false);assert.match(dom.node('authError').textContent,/原账号/);
    dom.node('loginUsername').value='first';dom.node('loginPassword').value='Password123';await dom.node('loginForm').onsubmit({preventDefault(){}});await pending;
    assert.equal(auth.user().username,'first');assert.equal(dom.node('authOverlay').hidden,true);
  }finally{global.document=previous;}
});
