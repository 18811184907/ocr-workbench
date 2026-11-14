(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.OCRAdmin = api;
}(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  var SETTING_LABELS={"api_url": "模型地址", "model": "模型名称", "api_key": "模型密钥", "prompt": "识别提示词", "max_tokens": "输出上限", "timeout_seconds": "模型超时", "upstream_retries": "上游重试次数", "max_concurrency": "识别并发数", "max_region_concurrency": "局部识别并发数", "pdf_long_edge": "PDF页图长边", "image_long_edge": "图片长边", "max_image_bytes": "单页图片上限", "max_file_bytes": "单文件上限", "max_pages": "单份页数上限", "max_documents_per_batch": "作业材料上限", "max_pages_per_batch": "作业页数上限", "min_free_disk_mb": "最低可用磁盘空间", "image_retention_days": "原件保留天数", "session_idle_minutes": "会话空闲分钟", "password_min_length": "密码最少位数", "password_require_mix": "密码须含字母和数字"};
  function settingLabel(key){return SETTING_LABELS[key]||key;}
  function isBytes(item){return /_bytes$/.test(item.key);}
  function displayValue(item){return isBytes(item)?item.value/1048576:item.value;}
  function settingsPayload(items,raw,reset){
    var result={values:{},reset:reset.slice()};
    items.forEach(function(item){
      if(!item.editable||item.source==='env'||reset.indexOf(item.key)>=0)return;
      var value=raw[item.key],numeric=typeof item.value==='number'||['int','integer','number','float'].indexOf(item.type)>=0;
      function invalid(message){var error=new Error(settingLabel(item.key)+'：'+message);error.key=item.key;throw error;}
      if(item.key==='api_key'&&value==='')return;
      if(item.key!=='api_key'&&(typeof value==='boolean'?value===item.value:String(value)===String(displayValue(item))))return;
      if(numeric){if(String(value).trim()==='')invalid('请填写数值');value=Number(value)*(isBytes(item)?1048576:1);if(!Number.isFinite(value)||!Number.isInteger(value))invalid('须为整数');}
      else if(item.type==='bool'||item.type==='boolean'||typeof item.value==='boolean'){if(typeof value!=='boolean')invalid('请选择是或否');}
      else {value=String(value);if(item.key!=='api_key'&&(!value.trim()||item.min!=null&&value.length<item.min||item.max!=null&&value.length>item.max))invalid('文字长度不符合范围');if(item.key==='api_url'&&!/^https?:\/\/[^\s]+$/i.test(value))invalid('须为有效的 HTTP 或 HTTPS 地址');}
      if(numeric&&(item.min!=null&&value<item.min||item.max!=null&&value>item.max))invalid('数值超出允许范围');
      if(value!==item.value)result.values[item.key]=value;
    });return result;
  }
  var ACTIONS = {
    login:"登录",login_failed:"登录失败",logout:"退出登录",password_change:"修改密码",user_create:"新建账号",user_update:"修改账号",password_reset:"重置密码",settings_update:"修改设置",batch_open:"打开作业",batch_close:"结束作业",document_create:"建立材料",page_upload:"上传原件",page_reorder:"调整页序",recognize_done:"识别完成",recognize_failed:"识别失败",retry:"重试识别",cancel:"取消识别",region_recognize:"框选识别",text_edit:"修改文本",text_restore:"恢复原文",fields_update:"修改字段或清单",category_change:"修改类别",review_confirm:"确认核对",review_reset:"退回待核对",export:"导出",document_delete:"删除材料",view_history_document:"查看历史材料",image_purge:"清理原件",backup:"备份"
  };
  ACTIONS.settings_test_model='测试模型连接';
  ACTIONS.page_reorder='调整页序';
  function actionLabel(action) { return ACTIONS[action] || action || "—"; }
  function localTime(value){if(!value)return '—';var date=new Date(value);return Number.isNaN(date.getTime())?'—':date.toLocaleString('zh-CN',{hour12:false});}
  function formatModelError(error){if(!error)return '无';if(typeof error==='string')return error;var names=typeof OCRApi!=='undefined'?OCRApi.messages:{DISK_FULL:'服务器存储空间不足，请联系管理员',UPSTREAM_TIMEOUT:'模型服务响应超时',UPSTREAM_UNREACHABLE:'暂时无法连接模型服务',UPSTREAM_HTTP:'模型服务返回错误',UPSTREAM_BAD_RESPONSE:'模型服务返回的数据无法读取'};return (names[error.code]||'模型服务异常')+(error.time||error.at||error.timestamp?' · '+localTime(error.time||error.at||error.timestamp):'');} // plain-writing:quote 用户指定的错误提示原文
  function formatDetail(action,detail){
    if(typeof detail==='string'){try{detail=JSON.parse(detail);}catch(e){return detail.replace(/[{}]/g,'');}}
    detail=detail||{};
    if(action==='settings_update'){var parts=(detail.changes||[]).map(function(c){return settingLabel(c.key)+'：'+(c.key==='api_key'?'已更改':String(c.old)+'→'+String(c.new));});if((detail.reset||[]).length)parts.push('恢复默认：'+detail.reset.map(settingLabel).join('、'));return parts.join('；')||'—';}
    if(action==='settings_test_model')return '测试模型连接：'+(detail.passed?'通过':'失败（'+(detail.code||'未知错误')+'）');
    if(action==='text_edit')return '字符 '+(detail.before_chars||0)+'→'+(detail.after_chars||0)+'，增 '+(detail.added_lines||0)+' 行、删 '+(detail.removed_lines||0)+' 行';
    if(action==='export'&&detail.format)return '格式 '+String(detail.format).toUpperCase()+'，'+(detail.masked?'已脱敏':'未脱敏');
    if(action==='login_failed')return '密码错误';
    if(action==='image_purge')return '清理原件 '+(detail.deleted_count||detail.pages||detail.count||0)+' 页';
    if(action==='fields_update'&&Array.isArray(detail.changes)&&detail.changes.length)return detail.changes.map(function(c){return (c.label||({payerAccount:'付款账号',payeeAccount:'收款账号',idcard:'证件号码'}[c.name||c.key])||c.name||c.key||'字段')+'：'+(c.old==null?'空':c.old)+'→'+(c.new==null?'空':c.new);}).join('；');
    var labels={kind:'类型',count:'数量',name:'名称',category:'类别',old:'原值',new:'新值',before:'修改前',after:'修改后',reason:'原因',code:'错误',page_ids:'页序',page_count:'页数',format:'格式',masked:'脱敏',fields:'字段',checklist:'清单',changes:'变更',bytes:'字节数',status:'状态',mode:'模式',latency_ms:'耗时毫秒',finish_reason:'结束原因',attempts:'尝试次数',username:'用户名',role:'角色',disabled:'禁用',force:'强制',message:'说明'};
    function readable(value){if(value==null)return '空';if(typeof value==='boolean')return value?'是':'否';if(Array.isArray(value))return value.map(readable).join('、');if(typeof value==='object')return Object.keys(value).map(k=>(labels[k]||k)+'：'+readable(value[k])).join('；');return String(value).replace(/[{}]/g,'');}
    return readable(detail)||'—';
  }
  // Parse the server CSV, preserving its complete result set and original detail column.
  function formatAuditCSV(text){
    var rows=[],row=[],cell='',quoted=false; text=String(text).replace(/^\ufeff/,'');
    for(var i=0;i<text.length;i++){var c=text[i];if(c==='"'){if(quoted&&text[i+1]==='"'){cell+='"';i++;}else quoted=!quoted;}else if(c===','&&!quoted){row.push(cell);cell='';}else if((c==='\n'||c==='\r')&&!quoted){if(c==='\r'&&text[i+1]==='\n')i++;row.push(cell);rows.push(row);row=[];cell='';}else cell+=c;}
    if(cell||row.length){row.push(cell);rows.push(row);}if(!rows.length)return '\ufeff';
    var header=rows.shift(),action=header.indexOf('action'),detail=header.indexOf('detail_json');if(detail<0)detail=header.indexOf('原始 JSON');
    var columns=header.map((_,i)=>i).filter(i=>i!==detail),labels={id:'记录 ID',time:'时间',user_id:'经办人 ID',username:'用户名',ip:'IP',action:'动作',batch_id:'作业 ID',document_id:'材料 ID',page_no:'页码'};
    function quote(value){value=String(value==null?'':value);if(/^[=+\-@\t\r]/.test(value))value="'"+value;return '"'+value.replace(/"/g,'""')+'"';}
    var output=[columns.map(i=>labels[header[i]]||header[i]).concat(['中文说明','原始 JSON'])];
    rows.forEach(function(r){output.push(columns.map(i=>i===action?actionLabel(r[i]):r[i]).concat([formatDetail(r[action],r[detail]),r[detail]||'']));});
    return '\ufeff'+output.map(r=>r.map(quote).join(',')).join('\r\n');
  }
  function canManage(user) { return !!user && user.role === "admin"; }
  function buildAuditQuery(values) {
    values = values || {}; var query = {};
    ["user_id", "action", "from", "to", "document_id"].forEach(function (key) { var value = String(values[key] || "").trim(); if (value) query[key] = value; });
    var page = Number(values.page), size = Number(values.page_size);
    query.page = Number.isFinite(page) && page >= 1 ? Math.floor(page) : 1;
    query.page_size = Number.isFinite(size) && size >= 1 ? Math.min(100, Math.floor(size)) : 20;
    return query;
  }
  function validateSettings(values) {
    var days = Number(values.image_retention_days), minutes = Number(values.session_idle_minutes);
    if (!Number.isInteger(days) || days < 1 || days > 3650) return "原件保留天数须为 1—3650 的整数";
    if (!Number.isInteger(minutes) || minutes < 5 || minutes > 480) return "会话空闲分钟须为 5—480 的整数";
    return "";
  }
  function el(tag, text, cls) { var node = document.createElement(tag); if (text !== undefined) node.textContent = text; if (cls) node.className = cls; return node; }
  function button(text, handler, cls) { var node = el("button",text,cls || "btn"); node.type="button"; if (handler) node.addEventListener("click",handler); return node; }
  function inputField(host, name, text, type, choices) {
    var label = el("label",undefined,"v2Field"); label.appendChild(el("span",text));
    var input = el(choices ? "select" : "input"); input.name=name;
    if (choices) choices.forEach(function (pair) { var option=el("option",pair[1]); option.value=pair[0]; input.appendChild(option); });
    else input.type=type || "text";
    label.appendChild(input); host.appendChild(label); return input;
  }
  function table(host, columns) {
    var wrap=el("div",undefined,"v2TableScroll"), node=el("table",undefined,"v2Table"), head=el("thead"), row=el("tr"), body=el("tbody");
    columns.forEach(function (column) { row.appendChild(el("th",column)); }); head.appendChild(row); node.appendChild(head); node.appendChild(body); wrap.appendChild(node); host.appendChild(wrap); return body;
  }
  function values(form) { var result={}; Array.prototype.forEach.call(form.elements,function (input) { if (input.name) result[input.name]=input.value; }); return result; }
  function mount(host, options) {
    options=options || {}; var api=options.api || globalThis.OCRApi, active=false, selected="users", timer=null, users=[], auditPage=1, auditTotal=0, auditSerial=0, closeSecret=null;
    host.classList.add("v2View","adminView"); host.hidden=true;
    if (!canManage(options.user)) return {show:function () { host.hidden=true; },hide:function () { host.hidden=true; },destroy:function () {host.textContent="";}};
    var heading=el("div",undefined,"v2ViewHeading"); heading.appendChild(el("h2","系统管理")); host.appendChild(heading);
    var tabs=el("nav",undefined,"v2AdminTabs"); tabs.setAttribute("aria-label","管理功能"); host.appendChild(tabs);
    var status=el("p","","v2Status"); status.setAttribute("role","status"); host.appendChild(status);
    var panes={}, tabButtons={};
    [["users","账号"],["audit","审计"],["settings","设置"],["stats","运行状态"]].forEach(function (pair) {
      tabButtons[pair[0]]=button(pair[1],function () { select(pair[0]); }); tabButtons[pair[0]].setAttribute("aria-pressed","false"); tabButtons[pair[0]].setAttribute("data-testid","admin-tab-"+pair[0]); tabs.appendChild(tabButtons[pair[0]]);
      panes[pair[0]]=el("section",undefined,"v2AdminPane"); panes[pair[0]].hidden=true; panes[pair[0]].setAttribute("aria-label",pair[1]); host.appendChild(panes[pair[0]]);
    });
    function fail(error) { status.textContent=error.message || "操作失败，请重试"; if (options.onError) options.onError(error); }
    async function guard(task) { status.textContent="正在处理…"; try { await task(); } catch(error) { fail(error); } }
    function temporaryPassword(password) {
      if(!active)return;
      if(closeSecret)closeSecret();
      var overlay=el("div",undefined,"modal v2PasswordModal"); overlay.setAttribute("data-testid","admin-secret-dialog"); overlay.setAttribute("role","dialog"); overlay.setAttribute("aria-modal","true"); overlay.setAttribute("aria-label","一次性临时密码");
      var panel=el("section",undefined,"card"); panel.appendChild(el("h2","临时密码")); panel.appendChild(el("p","仅显示一次，请通过行内认可的方式交给使用者。"));
      var output=el("input"); output.type="text"; output.readOnly=true; output.value=password || ""; output.setAttribute("aria-label","临时密码"); output.autocomplete="off"; panel.appendChild(output);
      var notice=el("p","","v2Status"); panel.appendChild(notice);
      panel.appendChild(button("复制",async function () { try { await navigator.clipboard.writeText(output.value); notice.textContent="已复制"; } catch(error) { output.focus(); output.select(); notice.textContent="请按 Ctrl+C 复制"; } }));
      function close() { output.value=""; password=""; overlay.remove(); closeSecret=null; }
      closeSecret=close;
      var closeButton=button("已妥善记录，关闭",close,"btn primary");closeButton.setAttribute("data-testid","admin-secret-close");panel.appendChild(closeButton); overlay.appendChild(panel); document.body.appendChild(overlay); output.focus(); output.select();
      overlay.addEventListener("keydown",function (event) { if(event.key==="Escape") close(); });
    }
    var createForm=el("form",undefined,"v2Filters"); createForm.setAttribute("aria-label","新建账号");
    var username=inputField(createForm,"username","用户名"); username.required=true; username.autocomplete="off";username.setAttribute("data-testid","admin-new-username");
    var displayName=inputField(createForm,"display_name","姓名"); displayName.required=true;displayName.setAttribute("data-testid","admin-new-display-name");
    inputField(createForm,"role","角色",null,[["operator","经办人"],["admin","管理员"]]).setAttribute("data-testid","admin-new-role");
    var create=el("button","新建账号","btn primary"); create.type="submit";create.setAttribute("data-testid","admin-create-user"); createForm.appendChild(create); panes.users.appendChild(createForm);
    var userBody=table(panes.users,["用户名","姓名","角色","状态","最后登录","操作"]);
    createForm.addEventListener("submit",function (event) { event.preventDefault(); guard(async function () { create.disabled=true; try { var response=await api.createUser(values(createForm)); createForm.reset(); await loadUsers(); status.textContent="账号已创建"; temporaryPassword(response.temporary_password); } finally {create.disabled=false;} }); });
    async function loadUsers() {
      var response=await api.listUsers(); users=response.items || response.users || []; userBody.textContent="";
      users.forEach(function (item) {
        var row=el("tr"); row.appendChild(el("td",item.username));
        var nameCell=el("td"), name=el("input"); name.value=item.display_name || ""; name.setAttribute("aria-label",item.username+" 姓名"); nameCell.appendChild(name); row.appendChild(nameCell);
        var roleCell=el("td"), role=el("select"); [["operator","经办人"],["admin","管理员"]].forEach(function(pair) {var opt=el("option",pair[1]); opt.value=pair[0]; role.appendChild(opt);}); role.value=item.role; role.setAttribute("aria-label",item.username+" 角色"); roleCell.appendChild(role); row.appendChild(roleCell);
        var disabledCell=el("td"), disabledLabel=el("label"), disabled=el("input"); disabled.type="checkbox"; disabled.checked=!!item.disabled; disabled.setAttribute("aria-label",item.username+" 禁用"); disabledLabel.appendChild(disabled); disabledLabel.appendChild(el("span"," 禁用")); disabledCell.appendChild(disabledLabel); row.appendChild(disabledCell);
        row.appendChild(el("td",item.last_login_at ? new Date(item.last_login_at).toLocaleString("zh-CN",{hour12:false}) : "未登录"));
        var actions=el("td",undefined,"v2RowActions");
        actions.appendChild(button("保存",function () { guard(async function () { await api.updateUser(item.id,{display_name:name.value.trim(),role:role.value,disabled:disabled.checked}); status.textContent="账号已更新"; if(options.onUserChanged)await options.onUserChanged(item.id,"update"); if(active)await loadUsers(); }); }));
        actions.appendChild(button("重置密码",function () { if(!window.confirm("重置后该账号的其他会话会立即退出登录。继续重置？")) return; guard(async function () { var result=await api.resetPassword(item.id); status.textContent="密码已重置"; temporaryPassword(result.temporary_password); if(options.onUserChanged)await options.onUserChanged(item.id,"reset-password"); if(active)await loadUsers(); }); }));
        row.appendChild(actions); userBody.appendChild(row);
      });
      refreshAuditUsers();
    }
    var auditForm=el("form",undefined,"v2Filters"); auditForm.setAttribute("aria-label","审计查询条件");
    var auditUser=inputField(auditForm,"user_id","经办人",null,[["","全部经办人"]]);
    inputField(auditForm,"action","动作",null,[["","全部动作"]].concat(Object.keys(ACTIONS).map(function(key) {return [key,ACTIONS[key]];})));
    inputField(auditForm,"from","开始日期","date"); inputField(auditForm,"to","结束日期","date"); inputField(auditForm,"document_id","材料 ID","number").setAttribute("data-testid","admin-audit-document");
    var auditSearch=el("button","查询","btn primary"); auditSearch.type="submit";auditSearch.setAttribute("data-testid","admin-audit-query"); auditForm.appendChild(auditSearch);
    auditForm.appendChild(button("导出 CSV",function () { guard(async function () { var query=buildAuditQuery(values(auditForm)); delete query.page; delete query.page_size; var raw=await api.exportAudit(query); var blob=new Blob([formatAuditCSV(await raw.text())],{type:'text/csv;charset=utf-8'}); var url=URL.createObjectURL(blob), link=el("a"); link.href=url; link.download="审计记录.csv"; document.body.appendChild(link); link.click(); link.remove(); setTimeout(function(){URL.revokeObjectURL(url);},1000); status.textContent="审计 CSV 已导出"; }); })); panes.audit.appendChild(auditForm);
    var auditBody=table(panes.audit,["时间","经办人","动作","材料 ID","页码","IP","详情"]);auditBody.setAttribute("data-testid","admin-audit-table");
    var auditPager=el("div",undefined,"v2Pager"), auditCounter=el("span"), auditPrevious=button("上一页",function(){if(auditPage>1){auditPage--;guard(loadAudit);}}), auditNext=button("下一页",function(){if(auditPage*20<auditTotal){auditPage++;guard(loadAudit);}});
    auditPager.appendChild(auditPrevious); auditPager.appendChild(auditCounter); auditPager.appendChild(auditNext); panes.audit.appendChild(auditPager);
    function refreshAuditUsers() { var selectedUser=auditUser.value; auditUser.textContent=""; var all=el("option","全部经办人"); all.value=""; auditUser.appendChild(all); users.forEach(function(item){var option=el("option",(item.display_name || item.username)+"（"+item.username+"）"); option.value=item.id; auditUser.appendChild(option);}); auditUser.value=selectedUser; }
    async function loadAudit() {
      var serial=++auditSerial, query=values(auditForm); query.page=auditPage; query.page_size=20;
      var response=await api.listAudit(buildAuditQuery(query)); if(serial!==auditSerial)return;
      auditBody.textContent=""; auditTotal=Number(response.total || 0);
      (response.items || []).forEach(function(item){ var row=el("tr"); var detail=formatDetail(item.action,item.detail || item.detail_json); [item.time ? new Date(item.time).toLocaleString("zh-CN",{hour12:false}):"—",item.display_name || item.username || "系统",actionLabel(item.action),item.document_id || "—",item.page_no || "—",item.ip || "—",detail].forEach(function(text){row.appendChild(el("td",String(text)));}); auditBody.appendChild(row); });
      auditCounter.textContent="第 "+auditPage+" / "+Math.max(1,Math.ceil(auditTotal/20))+" 页 · 共 "+auditTotal+" 条"; auditPrevious.disabled=auditPage<=1; auditNext.disabled=auditPage*20>=auditTotal; status.textContent=auditTotal ? "审计查询完成" : "没有符合条件的审计记录";
    }
    auditForm.addEventListener("submit",function(event){event.preventDefault();auditPage=1;guard(loadAudit);});
    var settingsForm=el('form',undefined,'v2SettingsForm');settingsForm.noValidate=true;settingsForm.setAttribute('aria-label','系统设置');panes.settings.appendChild(settingsForm);
    var settingItems=[],controls={},resetKeys=[],settingsSerial=0,savingSettings=false;
    function rawSettings(){var raw={};settingItems.forEach(function(item){var c=controls[item.key];raw[item.key]=c.type==='checkbox'?c.checked:c.value;});return raw;}
    function dirtySettings(){if(!settingItems.length)return false;try{var p=settingsPayload(settingItems,rawSettings(),resetKeys);return !!(p.reset.length||Object.keys(p.values).length);}catch(e){return true;}}
    function canLeave(){return selected!=='settings'||!dirtySettings()||window.confirm('设置有未保存的修改，离开将放弃这些修改。是否继续？');}
    function markError(error){var key=error.key||(error.details||{}).key||(error.data&&error.data.error&&error.data.error.details||{}).key;if(controls[key]){controls[key].setAttribute('aria-invalid','true');controls[key].focus();}fail(error);}
    async function loadSettings(){
      var serial=++settingsSerial,response=await api.getSettings();if(serial!==settingsSerial||!active||selected!=='settings')return;
      settingItems=(response.settings||response).items||[];controls={};resetKeys=[];settingsForm.textContent='';
      [['model','模型'],['image','页图'],['quota','配额'],['account','账号与保留']].forEach(function(pair){
        var group=el('fieldset',undefined,'v2SettingsGroup');group.appendChild(el('legend',pair[1]));settingsForm.appendChild(group);
        settingItems.filter(function(item){return item.group===pair[0];}).forEach(function(item){
          var row=el('div',undefined,'v2SettingRow'),label=el('label',undefined,'v2Field');label.appendChild(el('span',settingLabel(item.key)));row.appendChild(label);
          var bool=item.type==='boolean'||item.type==='bool'||typeof item.value==='boolean',control=el(item.key==='prompt'?'textarea':'input');control.name=item.key;control.setAttribute('data-testid','setting-'+item.key);if(item.key!=='prompt')control.type=bool?'checkbox':item.key==='api_key'?'password':typeof item.value==='number'?'number':'text';
          if(bool)control.checked=item.value;else control.value=item.key==='api_key'?'':String(displayValue(item)==null?'':displayValue(item));
          if(item.key==='api_key'){control.placeholder=item.configured?'已配置（不显示）':'未配置';control.autocomplete='new-password';}
          control.disabled=!item.editable||item.source==='env';label.appendChild(control);controls[item.key]=control;
          var unit=isBytes(item)?'MB':item.unit||'',range=[];if(item.min!=null)range.push('最小 '+(isBytes(item)?item.min/1048576:item.min));if(item.max!=null)range.push('最大 '+(isBytes(item)?item.max/1048576:item.max));
          row.appendChild(el('span',[unit,range.join('，')].filter(Boolean).join(' · '),'v2Muted'));
          var source=el('span',({ui:'界面设置',file:'配置文件',default:'默认',env:'环境变量锁定'})[item.source]||'默认','v2SettingSource');source.setAttribute('data-testid','source-'+item.key);row.appendChild(source);
          if(control.disabled)row.appendChild(el('span','由环境变量锁定或管理员策略限制，不能在界面修改。','v2Muted'));
          var reset=button(item.key==='api_key'?'清除密钥':'恢复默认',function(){if(resetKeys.indexOf(item.key)<0)resetKeys.push(item.key);control.disabled=true;control.value=item.key==='api_key'?'':String(isBytes(item)?item.default/1048576:item.default);if(bool)control.checked=item.default;reset.textContent='待保存恢复';reset.title='保存后回落到配置文件或默认值';});reset.disabled=control.disabled;row.appendChild(reset);
          control.addEventListener('input',function(){control.setAttribute('aria-invalid','false');});group.appendChild(row);
        });
      });
      var actions=el('div',undefined,'v2SettingsActions'),save=el('button','保存设置','btn primary');save.type='submit';save.setAttribute('data-testid','settings-save');actions.appendChild(save);
      var test=button('测试连接',async function(){test.disabled=true;try{var payload=settingsPayload(settingItems.filter(function(i){return i.group==='model';}),rawSettings(),resetKeys),response=await api.testModel({values:payload.values}),r=response.result;status.textContent=r.passed?'连接正常，用时 '+r.latency_ms+' 毫秒':'连接失败：'+formatModelError({code:r.code});}catch(e){markError(e);status.textContent='连接失败：'+formatModelError({code:e.code});}finally{test.disabled=false;}});test.setAttribute('data-testid','settings-test-model');actions.appendChild(test);settingsForm.appendChild(actions);status.textContent='设置已载入';
    }
    settingsForm.addEventListener('submit',async function(event){event.preventDefault();if(savingSettings)return;var save;try{var payload=settingsPayload(settingItems,rawSettings(),resetKeys);save=settingsForm.elements?Array.prototype.find.call(settingsForm.elements,function(c){return c.type==='submit';}):null;if(save)save.disabled=true;savingSettings=true;await api.updateSettings(payload);await loadSettings();if(options.onSettings){var me=await api.me();options.onSettings(me.settings);}status.textContent='已保存，立即生效';}catch(e){markError(e);}finally{savingSettings=false;if(save)save.disabled=false;}});
    function beforeUnload(event){if(active&&selected==='settings'&&dirtySettings()){event.preventDefault();event.returnValue='';}}
    if(typeof window!=='undefined'&&window.addEventListener)window.addEventListener('beforeunload',beforeUnload);
    var statsGrid=el("div",undefined,"v2StatsGrid");panes.stats.appendChild(statsGrid);panes.stats.appendChild(el("p","运行状态每 30 秒刷新一次","v2Muted"));
    function bytes(n){n=Number(n || 0);return n>=1073741824?(n/1073741824).toFixed(2)+" GB":(n/1048576).toFixed(1)+" MB";}
    async function loadStats(){var response=await api.getStats();if(!active || selected!=="stats")return;var stats=response.stats || response,disk=stats.disk || {},model=stats.model || {};statsGrid.textContent="";[["今日材料",stats.documents_today],["今日页数",stats.pages_today],["排队中",stats.queue_depth],["正在识别",stats.recognizing],["今日失败",stats.failed_today],["磁盘可用",bytes(disk.free_bytes)],["原件占用",bytes(disk.images_bytes)],["数据库",bytes(disk.db_bytes)],["模型状态",model.mode==="mock"?"模拟模式":model.upstream_configured ? (model.last_error ? "连接异常":"已配置"):"未配置"],["模型",model.model || "—"],["最近成功",localTime(model.last_ok_at)],["最近错误",formatModelError(model.last_error)]].forEach(function(pair){var card=el("div",undefined,"card v2StatCard");card.appendChild(el("span",pair[0]));card.appendChild(el("strong",String(pair[1]==null?"—":pair[1])));statsGrid.appendChild(card);});status.textContent="更新于 "+new Date().toLocaleTimeString("zh-CN",{hour12:false});}
    function stopStats(){if(timer!==null){clearInterval(timer);timer=null;}}
    function select(name){if(active&&name==='settings'&&selected===name&&dirtySettings())return;if(name!==selected&&!canLeave())return;selected=name;stopStats();Object.keys(panes).forEach(function(key){panes[key].hidden=key!==name;tabButtons[key].setAttribute("aria-pressed",String(key===name));});if(!active)return;var loader={users:loadUsers,audit:async function(){if(!users.length)await loadUsers();await loadAudit();},settings:loadSettings,stats:loadStats}[name];guard(loader);if(name==="stats")timer=setInterval(function(){if(active && selected==="stats")guard(loadStats);},30000);}
    return {canLeave:canLeave,show:function(){active=true;host.hidden=false;select(selected);},hide:function(){active=false;host.hidden=true;stopStats();auditSerial++;if(closeSecret)closeSecret();},destroy:function(){if(typeof window!=='undefined'&&window.removeEventListener)window.removeEventListener('beforeunload',beforeUnload);active=false;stopStats();auditSerial++;if(closeSecret)closeSecret();host.textContent="";}};
  }
  return {SETTING_LABELS:SETTING_LABELS,displayValue:displayValue,settingsPayload:settingsPayload,formatDetail:formatDetail,formatModelError:formatModelError,formatAuditCSV:formatAuditCSV,localTime:localTime,ACTIONS:ACTIONS,actionLabel:actionLabel,canManage:canManage,buildAuditQuery:buildAuditQuery,validateSettings:validateSettings,mount:mount};
}));
