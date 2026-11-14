(function(root,factory){
  'use strict';
  const value=factory();
  if(typeof module==='object'&&module.exports)module.exports=value;
  else root.OCRAuth=value;
})(typeof globalThis!=='undefined'?globalThis:this,function(){
  'use strict';
  function passwordError(username,password,confirmation,limits){
    limits=limits||{};const min=limits.password_min_length||8,mix=limits.password_require_mix!==false;
    if(password.length<min)return '密码至少需要 '+min+' 位';
    if(mix&&(!/[A-Za-z]/.test(password)||!/[0-9]/.test(password)))return '密码须同时包含字母和数字';
    if(password===username)return '密码不能与用户名相同';
    if(password!==confirmation)return '两次输入的新密码不一致';
    return '';
  }
  function userLabel(user){return (user.display_name||user.username)+' · '+(user.role==='admin'?'管理员':'经办');}
  function sameAccount(previous,next){return !previous||previous.username===next.username;}
  function create(options){
    const api=options.api;let current=null,pending=null,returnFocus=null,initial=true;
    const overlay=document.createElement('section');overlay.id='authOverlay';overlay.className='authOverlay';overlay.hidden=true;
    overlay.setAttribute('role','dialog');overlay.setAttribute('aria-modal','true');overlay.setAttribute('aria-label','账号验证');
    const card=document.createElement('div');card.className='authCard';overlay.append(card);document.body.append(overlay);
    const menu=document.createElement('details');menu.className='authUserMenu';menu.hidden=true;
    const label=document.createElement('summary');label.id='accountMenu';label.className='btn';menu.append(label);
    const items=document.createElement('div');items.className='authMenuItems';menu.append(items);
    const password=document.createElement('button');password.id='changePassword';password.type='button';password.textContent='修改密码';
    const logout=document.createElement('button');logout.id='logout';logout.type='button';logout.textContent='退出登录';items.append(password,logout);
    const header=document.querySelector('header');if(header)header.append(menu);
    function notify(me){current=me;initial=false;label.textContent=userLabel(me.user);menu.hidden=false;if(options.onUser)options.onUser(me);return me;}
    function clear(){card.textContent='';}
    function brand(title,description){
      const logo=document.createElement('span');logo.className='authLogo';logo.textContent='OCR';
      const kicker=document.createElement('p');kicker.className='authEyebrow';kicker.textContent='智能识别 · 人工核对';
      const heading=document.createElement('h1');heading.textContent=title;
      const detail=document.createElement('p');detail.className='authDescription';detail.textContent=description;
      card.append(logo,kicker,heading,detail);
    }
    function input(form,id,title,type,autocomplete){
      const field=document.createElement('label');field.className='authField';field.textContent=title;
      const control=document.createElement('input');control.id=id;control.type=type;control.autocomplete=autocomplete;control.required=true;
      control.className='form-control';control.setAttribute('aria-label',title);field.append(control);form.append(field);return control;
    }
    function errorNode(form){const error=document.createElement('p');error.id='authError';error.className='authError';error.setAttribute('role','alert');error.setAttribute('aria-live','polite');form.append(error);return error;}
    function submitButton(form,title,id){const submit=document.createElement('button');submit.id=id;submit.type='submit';submit.className='btn primary';submit.textContent=title;form.append(submit);return submit;}
    function show(){returnFocus=document.activeElement;overlay.hidden=false;document.body.classList.add('authBlocked');}
    function hide(){overlay.hidden=true;card.textContent='';document.body.classList.remove('authBlocked');if(returnFocus&&returnFocus.isConnected)returnFocus.focus();}
    function focusLater(el){setTimeout(()=>{if(el.isConnected)el.focus();},0);}
    function loginForm(resolve){
      clear();brand('文档识别核对台',initial?'使用工作账号登录，继续处理与核对材料。':'会话已过期。当前编辑仍在，请使用原账号重新登录。');
      const form=document.createElement('form');form.id='loginForm';card.append(form);
      const username=input(form,'loginUsername','用户名','text','username'),secret=input(form,'loginPassword','密码','password','current-password');
      if(current){username.value=current.user.username;username.readOnly=true;}
      const error=errorNode(form),submit=submitButton(form,'登录','loginSubmit');
      const footer=document.createElement('p');footer.className='authFootnote';footer.textContent='请使用本人账号。连续 5 次密码错误将锁定 15 分钟。';card.append(footer);
      form.onsubmit=async event=>{
        event.preventDefault();error.textContent='';submit.disabled=true;
        try{
          const result=await api.login({username:username.value.trim(),password:secret.value});secret.value='';
          if(!sameAccount(current&&current.user,result.user)){await api.logout();throw new Error('请使用原账号重新登录，以免把当前编辑保存到其他账号');}
          if(result.user.must_change_password){current=await api.me({reauth:false});passwordForm(result.user,true,resolve);return;}
          const me=await api.me({reauth:false});notify(me);hide();resolve(me);
        }catch(e){secret.value='';error.textContent=e.message||'登录失败，请稍后重试';focusLater(secret);}finally{submit.disabled=false;}
      };
      focusLater(current?secret:username);
    }
    function passwordForm(user,forced,resolve){
      clear();brand(forced?'首次登录，请修改密码':'修改密码',forced?'为保护账号，请先设置新密码，再进入作业台。':'修改后，其他设备需重新登录。');
      const form=document.createElement('form');form.id='passwordForm';card.append(form);
      const old=input(form,'oldPassword','当前密码','password','current-password');
      const next=input(form,'newPassword','新密码','password','new-password'),again=input(form,'confirmPassword','确认新密码','password','new-password');
      const policy=document.createElement('p');policy.className='authPolicy';const limits=current&&current.settings&&current.settings.limits||{};policy.textContent='至少 '+(limits.password_min_length||8)+' 位'+(limits.password_require_mix!==false?'，须同时包含字母和数字':'')+'，且不能与用户名相同。';form.append(policy);
      const error=errorNode(form),submit=submitButton(form,'保存新密码','passwordSubmit');
      if(!forced){const cancel=document.createElement('button');cancel.type='button';cancel.textContent='取消';cancel.onclick=()=>{hide();resolve(current);};form.append(cancel);}
      form.onsubmit=async event=>{
        event.preventDefault();error.textContent=passwordError(user.username,next.value,again.value,limits);if(error.textContent)return;submit.disabled=true;
        try{await api.changePassword({old_password:old.value,new_password:next.value});old.value='';next.value='';again.value='';const me=await api.me({reauth:false});notify(me);hide();resolve(me);}
        catch(e){error.textContent=e.message||'修改密码失败，请重试';}
        finally{submit.disabled=false;}
      };
      focusLater(old);
    }
    function reauthenticate(){
      if(pending)return pending;
      show();pending=new Promise(resolve=>loginForm(resolve)).finally(()=>{pending=null;});return pending;
    }
    async function start(){
      try{
        const me=await api.me({reauth:false});
        if(me.user.must_change_password){current=me;show();pending=new Promise(resolve=>passwordForm(me.user,true,resolve)).finally(()=>{pending=null;});return pending;}
        return notify(me);
      }catch(e){if(e.status===401||e.code==='UNAUTHORIZED')return reauthenticate();if(options.onError)options.onError(e.message||'无法连接认证服务');show();return reauthenticate();}
    }
    password.onclick=async()=>{menu.open=false;if(pending)return;try{current=await api.me({reauth:false});show();pending=new Promise(resolve=>passwordForm(current.user,false,resolve)).finally(()=>{pending=null;});}catch(e){if(options.onError)options.onError(e.message||'无法读取密码规则，请重试');}};
    logout.onclick=async()=>{
      menu.open=false;logout.disabled=true;
      try{if(options.beforeLogout)await options.beforeLogout();await api.logout();current=null;menu.hidden=true;initial=true;if(options.onLogout)await options.onLogout();await reauthenticate();}
      catch(e){if(options.onError)options.onError(e.message||'退出失败，请重试');}
      finally{logout.disabled=false;}
    };
    overlay.addEventListener('keydown',event=>{
      event.stopPropagation();
      if(event.key!=='Tab')return;
      const controls=Array.from(overlay.querySelectorAll('input,button')).filter(el=>!el.disabled);
      const first=controls[0],last=controls[controls.length-1];
      if(event.shiftKey&&document.activeElement===first){event.preventDefault();last.focus();}
      else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}
    });
    return {start,reauthenticate,user:()=>current&&current.user};
  }
  return {create,passwordError,userLabel,sameAccount};
});
