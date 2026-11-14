/* Session and navigation binding; the workbench controller stays DOM independent. */
function setupV2UI(A){
'use strict';
const api=OCRApi,server=A.controller,$=id=>document.getElementById(id);
let account=null,view='work',history=null,admin=null,started=false,loggedOut=false,openingDetail=false;
const main=document.querySelector('main'),results=$('resultsPane');
const auth=OCRAuth.create({api,onUser(me){const previous=account;account=me;settings(me.settings);$('adminView').hidden=me.user.role!=='admin';if(previous&&previous.user.role!==me.user.role){if(admin){admin.hide();admin.destroy();admin=null;}if(history){history.destroy();history=null;}show('work');}if(loggedOut){loggedOut=false;server.resume();server.load().catch(e=>A.message(e.message));}},onError:A.message,
 async beforeLogout(){if(view==='admin'&&admin&&admin.canLeave&&!admin.canLeave())throw new Error('请先保存设置或确认放弃修改');if(server.pending())throw new Error('还有材料正在上传，请先完成或取消上传后退出');await server.flush();},
 async onLogout(){server.reset();A.reset();loggedOut=true;account=null;history&&history.destroy();admin&&admin.destroy();history=admin=null;$('historyPane').textContent='';$('adminPane').textContent='';show('work');}
});
api.setReauthenticate(()=>auth.reauthenticate());
function settings(value){if(!value)return;const old=A.getHealth()||{};A.setHealth({...old,limits:value.limits});$('retentionNotice').textContent='数据保存在服务器，原件保留 '+value.image_retention_days+' 天。支持 Ctrl+V 粘贴截图。';}
function canWork(){const overlay=document.querySelector('[data-ocr-auth]')||document.getElementById('authOverlay');return !!account&&(!overlay||overlay.hidden)&&view==='work';}
function renderSave(){
 const d=A.doc(),entries=d?Array.from(server.states).filter(([key])=>key==='d:'+d.id||key.startsWith('p:'+d.id+':')):[];
 const priority=['conflict','error','saving','dirty','saved'],state=priority.find(value=>entries.some(([,s])=>s===value))||'saved';
 $('saveStatus').textContent=!d?'':d.editable===false?'只读':({dirty:'等待保存',saving:'保存中',saved:'已保存',error:'保存失败',conflict:'冲突：本地修改尚未保存'})[state];
 $('saveRetry').hidden=state!=='error';$('loadLatest').hidden=state!=='conflict';
 $('saveStatus').className=state==='conflict'||state==='error'?'error':state==='saved'?'success':'';
}
function render(){
 const d=A.doc(),p=d&&d.pages&&d.pages[Number($('pageNumber').textContent.split(' / ')[0])-1],readonly=!!d&&d.editable===false;
 $('readOnlyNotice').hidden=!readonly;$('returnToHistory').hidden=!readonly;$('readOnlyNotice').textContent=readonly?'只读：已结束作业（或无编辑权限）':'';
 if(readonly){$('editor').readOnly=true;['category','retry','cancel','remove','restore','editToggle','confirm','supplemented','recognizeRotation','regionSelect'].forEach(id=>{const node=document.getElementById(id);if(node)node.disabled=true;});document.querySelectorAll('#fieldsPanel input,#fieldsPanel > button,#checklist input').forEach(node=>node.disabled=true);}
 ['pageUp','pageDown'].forEach(id=>{if(readonly)$(id).disabled=true;$(id).title='调整材料页序并保存到服务器';});
 if(p&&p.image_purged){$('regionSelect').disabled=true;$('recognizeRotation').disabled=true;}
 ['import','importMerge','entrySingle','entryBatch','entryMerge','files'].forEach(id=>$(id).disabled=!canWork()||!A.getHealth());
 document.querySelectorAll('.overview').forEach(node=>node.hidden=['history','admin'].includes(view));
 // 只在历史/管理视图强制隐藏；作业台视图下的显隐由 r5.js 按剩余上传数决定，这里不能强制显示。
 ['pauseQueue','remainingTime'].forEach(id=>{const node=document.getElementById(id);if(node&&['history','admin'].includes(view))node.hidden=true;});
 $('endSession').disabled=!account||readonly;
 if(view==='history'||view==='admin'){main.hidden=true;if(results)results.hidden=true;}
 $('historyPane').hidden=view!=='history';$('adminPane').hidden=view!=='admin';
 renderSave();
}
function show(next){if(view==='admin'&&next!=='admin'&&admin&&admin.canLeave&&!admin.canLeave())return;view=next;if(history)history.hide();if(admin)admin.hide();if(next!=='detail')A.leaveHistory();
 if(next==='history'){
  if(!history)history=OCRHistory.mount($('historyPane'),{api,user:account.user,onError:e=>A.message(e.message||e),onOpen:async detail=>{A.openHistory(detail);view='detail';history.hide();openingDetail=true;$('workView').click();openingDetail=false;A.render();}});
  history.show();
 }else if(next==='admin'&&account.user.role==='admin'){
  if(!admin)admin=OCRAdmin.mount($('adminPane'),{api,user:account.user,onError:e=>A.message(e.message||e),onSettings:value=>{account.settings={...account.settings,...value};settings(account.settings);},async onUserChanged(id,action){if(id!==account.user.id||action==='reset-password')return;const me=await api.me();account=me;settings(me.settings);$('adminView').hidden=me.user.role!=='admin';if(me.user.role!=='admin'){admin.hide();admin.destroy();admin=null;if(history){history.destroy();history=null;}show('work');}}});
  admin.show();
 }
 A.render(false);
}
$('historyView').onclick=()=>{if(account)show('history');};$('adminView').onclick=()=>{if(account&&account.user.role==='admin')show('admin');};
['workView','resultsView'].forEach(id=>{ $(id).addEventListener('click',event=>{if(view==='admin'&&admin&&admin.canLeave&&!admin.canLeave()){event.stopImmediatePropagation();event.preventDefault();}else if(view==='admin'){view='leaving-admin';}},true);$(id).addEventListener('click',()=>{if(openingDetail)return;show('work');});});
$('returnToHistory').onclick=()=>show('history');
$('saveRetry').onclick=async()=>{const d=A.doc();if(!d)return;try{for(const [key,state] of server.states)if(state==='error'&&(key==='d:'+d.id||key.startsWith('p:'+d.id+':')))await server.saves.retry(key);}catch(e){A.message(e.message);}renderSave();};
$('loadLatest').onclick=async()=>{const d=A.doc();if(d&&window.confirm('载入最新将放弃本材料尚未保存的本地修改，是否继续？')){try{await server.reload(d);A.checklistState.clear();A.render();}catch(e){A.message(e.message);}}};
async function probe(){try{const h=await api.health();const previous=A.getHealth();A.setHealth({...h,limits:account&&account.settings.limits||previous&&previous.limits});$('health').className='connection '+(h.mode==='mock'?'amber':'success');$('health').textContent=h.mode==='mock'?'模拟模式':'服务已连接';$('healthHint').textContent=h.mode==='mock'?'当前仅用于流程体验':'识别队列由服务器处理';$('mockBanner').hidden=h.mode!=='mock';$('emptyMode').textContent=h.mode==='mock'?'模拟模式下结果非模型输出':'导入后逐页上传，请对照原件核对';const limits=A.getHealth().limits;if(limits)$('fileLimits').textContent='PNG / JPEG / WEBP / PDF · 单文件 ≤ '+Math.round(limits.max_file_bytes/1024/1024*10)/10+' MB · 材料 ≤ '+limits.max_pages+' 页';}catch(e){$('health').textContent='服务不可达';$('healthHint').textContent=e.message;}render();}
return {leaveDetail(){if(view==='detail')show('work');},canWork,render,renderSave,probe,async start(){if(started)return;started=true;await auth.start();await probe();await server.load();A.render();}};
}
