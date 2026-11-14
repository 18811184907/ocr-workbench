(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.OCRAdmin = api;
}(typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";
  var ACTIONS = {
    login:"登录",login_failed:"登录失败",logout:"退出登录",password_change:"修改密码",user_create:"新建账号",user_update:"修改账号",password_reset:"重置密码",settings_update:"修改设置",batch_open:"打开作业",batch_close:"结束作业",document_create:"建立材料",page_upload:"上传原件",page_reorder:"调整页序",recognize_done:"识别完成",recognize_failed:"识别失败",retry:"重试识别",cancel:"取消识别",region_recognize:"框选识别",text_edit:"修改文本",text_restore:"恢复原文",fields_update:"修改字段或清单",category_change:"修改类别",review_confirm:"确认核对",review_reset:"退回待核对",export:"导出",document_delete:"删除材料",view_history_document:"查看历史材料",image_purge:"清理原件",backup:"备份"
  };
  ACTIONS.page_reorder='调整页序';
  function actionLabel(action) { return ACTIONS[action] || action || "—"; }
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
    auditForm.appendChild(button("导出 CSV",function () { guard(async function () { var query=buildAuditQuery(values(auditForm)); delete query.page; delete query.page_size; var blob=await api.exportAudit(query); var url=URL.createObjectURL(blob), link=el("a"); link.href=url; link.download="审计记录.csv"; document.body.appendChild(link); link.click(); link.remove(); setTimeout(function(){URL.revokeObjectURL(url);},1000); status.textContent="审计 CSV 已导出"; }); })); panes.audit.appendChild(auditForm);
    var auditBody=table(panes.audit,["时间","经办人","动作","材料 ID","页码","IP","详情"]);auditBody.setAttribute("data-testid","admin-audit-table");
    var auditPager=el("div",undefined,"v2Pager"), auditCounter=el("span"), auditPrevious=button("上一页",function(){if(auditPage>1){auditPage--;guard(loadAudit);}}), auditNext=button("下一页",function(){if(auditPage*20<auditTotal){auditPage++;guard(loadAudit);}});
    auditPager.appendChild(auditPrevious); auditPager.appendChild(auditCounter); auditPager.appendChild(auditNext); panes.audit.appendChild(auditPager);
    function refreshAuditUsers() { var selectedUser=auditUser.value; auditUser.textContent=""; var all=el("option","全部经办人"); all.value=""; auditUser.appendChild(all); users.forEach(function(item){var option=el("option",(item.display_name || item.username)+"（"+item.username+"）"); option.value=item.id; auditUser.appendChild(option);}); auditUser.value=selectedUser; }
    async function loadAudit() {
      var serial=++auditSerial, query=values(auditForm); query.page=auditPage; query.page_size=20;
      var response=await api.listAudit(buildAuditQuery(query)); if(serial!==auditSerial)return;
      auditBody.textContent=""; auditTotal=Number(response.total || 0);
      (response.items || []).forEach(function(item){ var row=el("tr"); var detail=item.detail || item.detail_json || ""; if(typeof detail!=="string") detail=JSON.stringify(detail); [item.time ? new Date(item.time).toLocaleString("zh-CN",{hour12:false}):"—",item.display_name || item.username || "系统",actionLabel(item.action),item.document_id || "—",item.page_no || "—",item.ip || "—",detail].forEach(function(text){row.appendChild(el("td",String(text)));}); auditBody.appendChild(row); });
      auditCounter.textContent="第 "+auditPage+" / "+Math.max(1,Math.ceil(auditTotal/20))+" 页 · 共 "+auditTotal+" 条"; auditPrevious.disabled=auditPage<=1; auditNext.disabled=auditPage*20>=auditTotal; status.textContent=auditTotal ? "审计查询完成" : "没有符合条件的审计记录";
    }
    auditForm.addEventListener("submit",function(event){event.preventDefault();auditPage=1;guard(loadAudit);});
    var settingsForm=el("form",undefined,"v2SettingsForm"); settingsForm.setAttribute("aria-label","系统设置");
    var retention=inputField(settingsForm,"image_retention_days","原件保留天数（1—3650）","number"); retention.min="1";retention.max="3650";retention.required=true;
    var idle=inputField(settingsForm,"session_idle_minutes","会话空闲分钟（5—480）","number");idle.min="5";idle.max="480";idle.required=true;
    var saveSettings=el("button","保存设置","btn primary");saveSettings.type="submit";settingsForm.appendChild(saveSettings);panes.settings.appendChild(settingsForm);
    panes.settings.appendChild(el("h3","模型信息（只读）"));var modelInfo=el("dl",undefined,"v2ModelInfo");panes.settings.appendChild(modelInfo);
    async function loadSettings(){var response=await api.getSettings(), settings=response.settings || response;retention.value=settings.image_retention_days;idle.value=settings.session_idle_minutes;modelInfo.textContent="";[["模式",settings.mode],["模型",settings.model],["上游配置",settings.upstream_configured ? "已配置":"未配置"]].forEach(function(pair){modelInfo.appendChild(el("dt",pair[0]));modelInfo.appendChild(el("dd",pair[1] == null ? "—":String(pair[1])));});status.textContent="设置已载入";}
    settingsForm.addEventListener("submit",function(event){event.preventDefault();var payload={image_retention_days:Number(retention.value),session_idle_minutes:Number(idle.value)},error=validateSettings(payload);if(error){status.textContent=error;return;}guard(async function(){saveSettings.disabled=true;try{await api.updateSettings(payload);status.textContent="设置已保存";if(options.onSettings)options.onSettings(payload);}finally{saveSettings.disabled=false;}});});
    var statsGrid=el("div",undefined,"v2StatsGrid");panes.stats.appendChild(statsGrid);panes.stats.appendChild(el("p","运行状态每 30 秒刷新一次","v2Muted"));
    function bytes(n){n=Number(n || 0);return n>=1073741824?(n/1073741824).toFixed(2)+" GB":(n/1048576).toFixed(1)+" MB";}
    async function loadStats(){var response=await api.getStats();if(!active || selected!=="stats")return;var stats=response.stats || response,disk=stats.disk || {},model=stats.model || {};statsGrid.textContent="";[["今日材料",stats.documents_today],["今日页数",stats.pages_today],["排队中",stats.queue_depth],["正在识别",stats.recognizing],["今日失败",stats.failed_today],["磁盘可用",bytes(disk.free_bytes)],["原件占用",bytes(disk.images_bytes)],["数据库",bytes(disk.db_bytes)],["模型状态",model.mode==="mock"?"模拟模式":model.upstream_configured ? (model.last_error ? "连接异常":"已配置"):"未配置"],["模型",model.model || "—"],["最近成功",model.last_ok_at || "—"],["最近错误",model.last_error || "无"]].forEach(function(pair){var card=el("div",undefined,"card v2StatCard");card.appendChild(el("span",pair[0]));card.appendChild(el("strong",String(pair[1]==null?"—":pair[1])));statsGrid.appendChild(card);});status.textContent="更新于 "+new Date().toLocaleTimeString("zh-CN",{hour12:false});}
    function stopStats(){if(timer!==null){clearInterval(timer);timer=null;}}
    function select(name){selected=name;stopStats();Object.keys(panes).forEach(function(key){panes[key].hidden=key!==name;tabButtons[key].setAttribute("aria-pressed",String(key===name));});if(!active)return;var loader={users:loadUsers,audit:async function(){if(!users.length)await loadUsers();await loadAudit();},settings:loadSettings,stats:loadStats}[name];guard(loader);if(name==="stats")timer=setInterval(function(){if(active && selected==="stats")guard(loadStats);},30000);}
    return {show:function(){active=true;host.hidden=false;select(selected);},hide:function(){active=false;host.hidden=true;stopStats();auditSerial++;if(closeSecret)closeSecret();},destroy:function(){active=false;stopStats();auditSerial++;if(closeSecret)closeSecret();host.textContent="";}};
  }
  return {ACTIONS:ACTIONS,actionLabel:actionLabel,canManage:canManage,buildAuditQuery:buildAuditQuery,validateSettings:validateSettings,mount:mount};
}));
