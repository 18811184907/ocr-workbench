(function(root, factory) {
  "use strict";
  if(typeof module === "object" && module.exports)
    module.exports = factory(require('./management-common.js'), require('./management-models.js'),
      require('./management-categories.js'), require('./management-api-clients.js'));
  else
    root.OCRManagementAdmin = factory(root.OCRManagementCommon, root.OCRManagementModels, root.OCRManagementCategories, root.OCRManagementApiClients);
})(typeof globalThis !== "undefined" ? globalThis : this, function(OCRManagementCommon, OCRManagementModels,
  OCRManagementCategories, OCRManagementApiClients) {
  "use strict";
  var common = OCRManagementCommon;
  var { ACTIONS, settingLabel, isBytes, displayValue, actionLabel, localTime,
    formatModelError, formatDetail, formatAuditCSV, canManage, buildAuditQuery, el, button,
    inputField, table, values } = common;

  function mount(host, options) {
    options = options || {};
    var api = options.api || globalThis.OCRApi, active = false, selected = "models",
      timer = null, users = [], auditPage = 1, auditTotal = 0, auditSerial = 0, closeSecret = null;
    host.classList.add("management-view");
    host.hidden = true;
    if(!canManage(options.user))
      return {
        show: function() {
          host.hidden = true;
        },
        hide: function() {
          host.hidden = true;
        },
        destroy: function() {
          host.textContent = "";
        }
      };
    // 左侧竖向导航（窄屏改为内容上方的横向滚动行），右侧为状态行和各分页；左栏不再放「设置」标题。
    var side = el("aside", undefined, "v2SettingsSide");
    var tabs = el("nav", undefined, "v2AdminTabs");
    tabs.setAttribute("aria-label", "管理功能");
    side.appendChild(tabs);
    host.appendChild(side);
    var status = el("p", "", "v2Status");
    status.setAttribute("role", "status");
    host.appendChild(status);
    var panes = {}, tabButtons = {};
    [["models", "模型配置", "ti-cpu"], ["categories", "材料类别", "ti-tags"],
      ["api-clients", "对外接口", "ti-plug-connected"],
      ["settings", "运行参数", "ti-adjustments-horizontal"],
      ["users", "账号管理", "ti-users"], ["audit", "审计日志", "ti-file-text"], ["stats", "运行状态", "ti-activity"]].forEach(
      function(pair) {
        var tab = button("", function() {
          select(pair[0]);
        }, "v2AdminTab");
        var icon = el("i", undefined, "ti " + pair[2]);
        icon.setAttribute("aria-hidden", "true");
        tab.appendChild(icon);
        tab.appendChild(el("span", pair[1]));
        tab.setAttribute("aria-current", "false");
        tab.setAttribute("data-testid", "admin-tab-" + pair[0]);
        tabButtons[pair[0]] = tab;
        tabs.appendChild(tab);
        panes[pair[0]] = el("section", undefined, "v2AdminPane");
        panes[pair[0]].hidden = true;
        panes[pair[0]].setAttribute("aria-label", pair[1]);
        host.appendChild(panes[pair[0]]);
      });

    function paneHead(pane, title, description) {
      var head = el("div", undefined, "v2PaneHead"), text = el("div", undefined, "v2PaneTitle");
      text.appendChild(el("h2", title));
      text.appendChild(el("p", description, "v2PaneDesc"));
      head.appendChild(text);
      pane.appendChild(head);
      return head;
    }
    paneHead(panes.settings, "运行参数", "保存后立即生效，不需要重启服务。被环境变量锁定的项不可修改。");
    paneHead(panes.users, "账号管理", "新建账号后系统生成一次性临时密码；重置密码会让该账号的其他会话退出登录。");
    paneHead(panes.audit, "审计日志", "按经办人、动作、日期或材料查询操作记录，可导出 CSV。");
    paneHead(panes.stats, "运行状态", "运行状态每 30 秒刷新一次。");

    var models = OCRManagementModels.mount(panes.models, options);
    var categories = OCRManagementCategories.mount(panes.categories, options);
    var clients = OCRManagementApiClients.mount(panes['api-clients'], api, function(key) {
      showSecret(key, true);
    });

    // 整页只留一个 h1：当前分页的栏目标题为 h1，隐藏分页的标题降为 h2。
    function child(node, cls) {
      return node && Array.prototype.filter.call(node.children || [], function(item) {
        return String(item.className || "").split(" ").indexOf(cls) >= 0;
      })[0];
    }

    function titleLevel(pane, on) {
      var box = child(child(pane, "v2PaneHead"), "v2PaneTitle"), old = box && box.children[0];
      var tag = on ? "h1" : "h2";
      if(!old || String(old.tagName).toLowerCase() === tag)
        return;
      var fresh = el(tag, old.textContent);
      box.replaceChild(fresh, old);
    }

    function fail(error) {
      status.textContent = error.message || "操作失败，请重试";
      if(options.onError)
        options.onError(error);
    }

    async function guard(task) {
      status.textContent = "正在处理…";
      try {
        await task();
        // 成功后撤掉「正在处理…」，任务自己写的结果提示保留。
        if(status.textContent === "正在处理…")
          status.textContent = "";
      }
      catch(error) {
        fail(error);
      }
    }

    function showSecret(password, isApiKey) {
      if(!active)
        return;
      if(closeSecret)
        closeSecret();
      var overlay = el("div", undefined, "modal v2PasswordModal");
      overlay.setAttribute("data-testid", "admin-secret-dialog");
      overlay.setAttribute("role", "dialog");
      overlay.setAttribute("aria-modal", "true");
      var label = isApiKey ? "接口密钥" : "临时密码";
      overlay.setAttribute("aria-label", "一次性" + label);
      var panel = el("section", undefined, "card");
      panel.appendChild(el("h2", label));
      panel.appendChild(el("p", isApiKey ? "关闭后无法再次查看，请复制并妥善保存密钥。" : "仅显示一次，请通过行内认可的方式交给使用者。"));
      var output = el("input");
      output.type = "text";
      output.readOnly = true;
      output.value = password || "";
      output.setAttribute("aria-label", label);
      output.autocomplete = "off";
      panel.appendChild(output);
      var notice = el("p", "", "v2Status");
      panel.appendChild(notice);
      panel.appendChild(button("复制", async function() {
        try {
          await navigator.clipboard.writeText(output.value);
          notice.textContent = "已复制";
        }
        catch(error) {
          output.focus();
          output.select();
          notice.textContent = "请按 Ctrl+C 复制";
        }
      }));

      function close() {
        output.value = "";
        password = "";
        overlay.remove();
        closeSecret = null;
      }
      closeSecret = close;
      var closeButton = button("已妥善记录，关闭", close, "btn primary");
      closeButton.setAttribute("data-testid", "admin-secret-close");
      panel.appendChild(closeButton);
      overlay.appendChild(panel);
      document.body.appendChild(overlay);
      output.focus();
      output.select();
      overlay.addEventListener("keydown", function(event) {
        if(event.key === "Escape")
          close();
      });
    }
    var createForm = el("form", undefined, "v2Filters");
    createForm.setAttribute("aria-label", "新建账号");
    var username = inputField(createForm, "username", "用户名");
    username.required = true;
    username.autocomplete = "off";
    username.setAttribute("data-testid", "admin-new-username");
    var displayName = inputField(createForm, "display_name", "姓名");
    displayName.required = true;
    displayName.setAttribute("data-testid", "admin-new-display-name");
    inputField(createForm, "role", "角色", null, [["operator", "经办人"], ["admin", "管理员"]])
      .setAttribute("data-testid", "admin-new-role");
    var create = el("button", "新建账号", "btn primary");
    create.type = "submit";
    create.setAttribute("data-testid", "admin-create-user");
    createForm.appendChild(create);
    panes.users.appendChild(createForm);
    var userBody = table(panes.users, ["用户名", "姓名", "角色", "状态", "最后登录", "操作"]);
    createForm.addEventListener("submit", function(event) {
      event.preventDefault();
      guard(async function() {
        create.disabled = true;
        try {
          var response = await api.createUser(values(createForm));
          createForm.reset();
          await loadUsers();
          status.textContent = "账号已创建";
          showSecret(response.temporary_password);
        }
        finally {
          create.disabled = false;
        }
      });
    });

    async function loadUsers() {
      var response = await api.listUsers();
      users = response.items || response.users || [];
      userBody.textContent = "";
      users.forEach(function(item) {
        var row = el("tr");
        row.appendChild(el("td", item.username));
        var nameCell = el("td"), name = el("input");
        name.value = item.display_name || "";
        name.setAttribute("aria-label", item.username + " 姓名");
        nameCell.appendChild(name);
        row.appendChild(nameCell);
        var roleCell = el("td"), role = el("select");
        [["operator", "经办人"], ["admin", "管理员"]].forEach(function(pair) {
          var opt = el("option", pair[1]);
          opt.value = pair[0];
          role.appendChild(opt);
        });
        role.value = item.role;
        role.setAttribute("aria-label", item.username + " 角色");
        roleCell.appendChild(role);
        row.appendChild(roleCell);
        var disabledCell = el("td"), disabledLabel = el("label"), disabled = el("input");
        disabled.type = "checkbox";
        disabled.checked = !!item.disabled;
        disabled.setAttribute("aria-label", item.username + " 禁用");
        disabledLabel.appendChild(disabled);
        disabledLabel.appendChild(el("span", " 禁用"));
        disabledCell.appendChild(disabledLabel);
        row.appendChild(disabledCell);
        row.appendChild(el("td", item.last_login_at ? new Date(item.last_login_at)
          .toLocaleString("zh-CN", {
            hour12: false
          }) : "未登录"));
        var actions = el("td", undefined, "v2RowActions");
        actions.appendChild(button("保存", function() {
          guard(async function() {
            await api.updateUser(item.id, {
              display_name: name.value.trim(),
              role: role.value,
              disabled: disabled.checked
            });
            status.textContent = "账号已更新";
            if(options.onUserChanged)
              await options.onUserChanged(item.id, "update");
            if(active)
              await loadUsers();
          });
        }));
        actions.appendChild(button("重置密码", function() {
          if(!window.confirm("重置后该账号的其他会话会立即退出登录。继续重置？"))
            return;
          guard(async function() {
            var result = await api.resetPassword(item.id);
            status.textContent = "密码已重置";
            showSecret(result.temporary_password);
            if(options.onUserChanged)
              await options.onUserChanged(item.id, "reset-password");
            if(active)
              await loadUsers();
          });
        }));
        row.appendChild(actions);
        userBody.appendChild(row);
      });
      refreshAuditUsers();
    }
    var auditForm = el("form", undefined, "v2Filters");
    auditForm.setAttribute("aria-label", "审计查询条件");
    var auditUser = inputField(auditForm, "user_id", "经办人", null, [["", "全部经办人"]]);
    inputField(auditForm, "action", "动作", null, [["", "全部动作"]].concat(Object.keys(ACTIONS)
      .map(function(key) {
        return [key, ACTIONS[key]];
      })));
    inputField(auditForm, "from", "开始日期", "date");
    inputField(auditForm, "to", "结束日期", "date");
    inputField(auditForm, "document_id", "材料 ID", "number").setAttribute("data-testid",
      "admin-audit-document");
    var auditSearch = el("button", "查询", "btn primary");
    auditSearch.type = "submit";
    auditSearch.setAttribute("data-testid", "admin-audit-query");
    auditForm.appendChild(auditSearch);
    auditForm.appendChild(button("导出 CSV", function() {
      guard(async function() {
        var query = buildAuditQuery(values(auditForm));
        delete query.page;
        delete query.page_size;
        var raw = await api.exportAudit(query);
        var blob = new Blob([formatAuditCSV(await raw.text())], {
          type: 'text/csv;charset=utf-8'
        });
        var url = URL.createObjectURL(blob), link = el("a");
        link.href = url;
        link.download = "审计记录.csv";
        document.body.appendChild(link);
        link.click();
        link.remove();
        setTimeout(function() {
          URL.revokeObjectURL(url);
        }, 1000);
        status.textContent = "审计 CSV 已导出";
      });
    }));
    panes.audit.appendChild(auditForm);
    var auditBody = table(panes.audit, ["时间", "经办人", "动作", "材料 ID", "页码", "IP", "详情"]);
    auditBody.setAttribute("data-testid", "admin-audit-table");
    var auditPager = el("div", undefined, "v2Pager"), auditCounter = el("span"),
      auditPrevious = button("上一页", function() {
        if(auditPage > 1) {
          auditPage--;
          guard(loadAudit);
        }
      }), auditNext = button("下一页", function() {
        if(auditPage * 20 < auditTotal) {
          auditPage++;
          guard(loadAudit);
        }
      });
    auditPager.appendChild(auditPrevious);
    auditPager.appendChild(auditCounter);
    auditPager.appendChild(auditNext);
    panes.audit.appendChild(auditPager);

    function refreshAuditUsers() {
      var selectedUser = auditUser.value;
      auditUser.textContent = "";
      var all = el("option", "全部经办人");
      all.value = "";
      auditUser.appendChild(all);
      users.forEach(function(item) {
        var option = el("option", (item.display_name || item.username) + "（" + item
          .username + "）");
        option.value = item.id;
        auditUser.appendChild(option);
      });
      auditUser.value = selectedUser;
    }

    async function loadAudit() {
      var serial = ++auditSerial, query = values(auditForm);
      query.page = auditPage;
      query.page_size = 20;
      var response = await api.listAudit(buildAuditQuery(query));
      if(serial !== auditSerial)
        return;
      auditBody.textContent = "";
      auditTotal = Number(response.total || 0);
      (response.items || []).forEach(function(item) {
        var row = el("tr");
        var detail = formatDetail(item.action, item.detail || item.detail_json);
        [item.time ? new Date(item.time).toLocaleString("zh-CN", {
          hour12: false
        }) : "—", item.display_name || item.username || "系统", actionLabel(item
          .action), item.document_id || "—", item.page_no || "—", item.ip || "—",
          detail].forEach(function(text) {
            row.appendChild(el("td", String(text)));
          });
        auditBody.appendChild(row);
      });
      auditCounter.textContent = "第 " + auditPage + " / " + Math.max(1, Math.ceil(
        auditTotal / 20)) + " 页 · 共 " + auditTotal + " 条";
      auditPrevious.disabled = auditPage <= 1;
      auditNext.disabled = auditPage * 20 >= auditTotal;
      status.textContent = auditTotal ? "审计查询完成" : "没有符合条件的审计记录";
    }
    auditForm.addEventListener("submit", function(event) {
      event.preventDefault();
      auditPage = 1;
      guard(loadAudit);
    });
    var settingsForm = el('form', undefined, 'v2SettingsForm');
    settingsForm.noValidate = true;
    settingsForm.setAttribute('aria-label', '系统设置');
    panes.settings.appendChild(settingsForm);
    var classifyModelId = -1, settingItems = [], controls = {}, errors = {}, rows = {}, resetKeys = [], settingsSerial = 0,
      savingSettings = false, saveButton = null, discardButton = null, saveSummary = null;
    var SETTING_GROUPS = [['model', '识别调用', '影响每次调用模型的方式'], ['image', '页图与文件', '上传时的转换与大小限制'],
      ['classify', '智能识别', ''], ['quota', '用量限额', '按账号每日计算'], ['account', '账号与安全', '']];
    var SOURCES = {
      ui: '来源：界面保存',
      file: '来源：配置文件',
      default: '来源：默认值',
      env: '来源：环境变量（只读）'
    };

    function rawSettings() {
      var raw = {};
      settingItems.forEach(function(item) {
        var c = controls[item.key];
        raw[item.key] = c.type === 'checkbox' ? c.checked : c.value;
      });
      return raw;
    }

    function dirtySettings() {
      if(!settingItems.length)
        return false;
      try {
        var p = options.core.validateSettings(settingItems, rawSettings(), resetKeys);
        return !!(p.reset.length || Object.keys(p.values).length);
      }
      catch(e) {
        return true;
      }
    }

    function canLeave() {
      if(active && selected === 'models')
        return models.canLeave();
      return !active || selected !== 'settings' || !dirtySettings() || window.confirm(
        '设置有未保存的修改，离开将放弃这些修改。是否继续？');
    }

    // 按当前输入刷新每行「已修改」标记和底部保存栏。
    function refreshSettings() {
      if(!saveSummary)
        return;
      var changed = options.core.changedSettings(settingItems, rawSettings(), resetKeys);
      settingItems.forEach(function(item) {
        var row = rows[item.key], on = changed.indexOf(item.key) >= 0;
        if(!row)
          return;
        row.node.setAttribute('data-changed', String(on));
        row.tag.hidden = !on;
      });
      saveSummary.textContent = changed.length ? '已修改 ' + changed.length + ' 项：' + changed.map(function(key) {
        var item = settingItems.find(function(i) {
          return i.key === key;
        });
        return item.label || settingLabel(key);
      }).join('、') : '没有未保存的修改';
      saveButton.disabled = savingSettings || !changed.length;
      discardButton.disabled = savingSettings || !changed.length;
    }

    function markError(error) {
      var key = error.key || (error.details || {}).key || (error.data && error.data
        .error && error.data.error.details || {}).key;
      if(controls[key]) {
        controls[key].setAttribute('aria-invalid', 'true');
        if(rows[key])
          rows[key].node.setAttribute('data-invalid', 'true');
        controls[key].focus();
        if(errors[key])
          errors[key].textContent = error.message;
      }
      fail(error);
    }

    async function loadSettings() {
      var serial = ++settingsSerial, response = await api.getSettings();
      if(serial !== settingsSerial || !active || selected !== 'settings')
        return;
      settingItems = ((response.settings || response).items || []).filter(function(item) {
        if(item.key === 'classify_model_id')
          classifyModelId = item.value;
        // 分类模型、复杂版面服务改在「模型配置」页单独指定（契约修订 21、23）。
        return !['api_url', 'api_key', 'model', 'prompt', 'max_tokens', 'classify_model_id',
          'layout_model_id'].includes(item.key);
      });
      renderSettings();
    }

    function settingRow(item) {
      var bool = item.type === 'boolean' || item.type === 'bool' || typeof item.value === 'boolean',
        locked = !item.editable || item.source === 'env';
      var row = el('div', undefined, 'v2SettingRow'), info = el('div', undefined, 'v2SettingInfo'),
        name = el('div', undefined, 'v2SettingName'), control = el('input');
      var label = el('label', item.label || settingLabel(item.key));
      control.id = 'setting-field-' + item.key;
      label.htmlFor = control.id;
      name.appendChild(label);
      var tag = el('span', '已修改', 'v2Tag v2TagChanged');
      tag.hidden = true;
      name.appendChild(tag);
      if(locked)
        name.appendChild(el('span', item.source === 'env' ? '环境变量锁定' : '不可修改', 'v2Tag v2TagLocked'));
      info.appendChild(name);
      // 校验错误显示在灰字位置，有错误时由样式隐藏范围提示。
      var issue = el('p', '', 'setting-error');
      issue.setAttribute('role', 'alert');
      info.appendChild(issue);
      var hint = el('span', undefined, 'v2SettingHint'), range = options.core.settingRangeText(item);
      if(item.key === 'api_key')
        range = item.configured ? '已配置' : '未配置';
      if(range)
        hint.appendChild(el('span', range));
      var source = el('span', SOURCES[item.source] || SOURCES.default, 'v2SettingSource');
      source.setAttribute('data-testid', 'source-' + item.key);
      hint.appendChild(source);
      info.appendChild(hint);
      row.appendChild(info);
      control.name = item.key;
      control.setAttribute('data-testid', 'setting-' + item.key);
      if(bool) {
        control.type = 'checkbox';
        control.className = 'v2Switch';
        control.setAttribute('role', 'switch');
        control.checked = !!item.value;
        control.setAttribute('aria-checked', String(!!item.value));
        row.appendChild(control);
      }
      else {
        control.type = item.key === 'api_key' ? 'password' : typeof item.value === 'number' ? 'number' : 'text';
        control.value = item.key === 'api_key' ? '' : String(displayValue(item) == null ? '' : displayValue(item));
        if(item.key === 'api_key') {
          control.placeholder = item.configured ? '已配置' : '未配置';
          control.autocomplete = 'new-password';
        }
        var box = el('div', undefined, 'v2InputBox'), unit = options.core.settingUnit(item);
        box.appendChild(control);
        if(unit)
          box.appendChild(el('span', unit, 'v2InputUnit'));
        row.appendChild(box);
      }
      control.disabled = locked;
      row.setAttribute('data-locked', String(locked));
      if(locked)
        control.title = SOURCES[item.source] || '由管理员策略限制，不能在界面修改';
      var resetLabel = item.key === 'api_key' ? '清除密钥' : '恢复默认';
      var reset = button('', function() {
        if(resetKeys.indexOf(item.key) < 0)
          resetKeys.push(item.key);
        control.disabled = true;
        if(bool) {
          control.checked = !!item.default;
          control.setAttribute('aria-checked', String(!!item.default));
        }
        else
          control.value = item.key === 'api_key' || item.default == null ? '' : String(isBytes(item) ?
            item.default / 1048576 : item.default);
        control.setAttribute('aria-invalid', 'false');
        row.setAttribute('data-invalid', 'false');
        issue.textContent = '';
        reset.disabled = true;
        reset.title = '保存后回落到配置文件或默认值';
        refreshSettings();
      }, 'btn v2IconBtn');
      var resetIcon = el('i', undefined, 'ti ti-restore');
      resetIcon.setAttribute('aria-hidden', 'true');
      reset.appendChild(resetIcon);
      reset.setAttribute('aria-label', resetLabel);
      reset.title = resetLabel;
      reset.disabled = locked;
      row.appendChild(reset);

      function edited() {
        control.setAttribute('aria-invalid', 'false');
        row.setAttribute('data-invalid', 'false');
        issue.textContent = '';
        if(bool)
          control.setAttribute('aria-checked', String(control.checked));
        if(!savingSettings)
          status.textContent = '';
        refreshSettings();
      }
      control.addEventListener('input', edited);
      control.addEventListener('change', edited);
      controls[item.key] = control;
      errors[item.key] = issue;
      rows[item.key] = {
        node: row,
        tag: tag
      };
      return row;
    }

    function modelTestButton() {
      var test = button('测试连接', async function() {
        test.disabled = true;
        try {
          var modelItems = settingItems.filter(function(i) {
            return i.group === 'model';
          }), raw = rawSettings(), modelRaw = {}, modelReset = resetKeys.filter(
            function(key) {
              return modelItems.some(function(i) {
                return i.key === key;
              });
            });
          modelItems.forEach(function(item) {
            modelRaw[item.key] = raw[item.key];
          });
          var payload = options.core.validateSettings(modelItems, modelRaw,
            modelReset), response = await api.testModel({
              values: payload.values
            }), r = response.result;
          status.textContent = r.passed ? '连接正常，用时 ' + r.latency_ms + ' 毫秒' :
            '连接失败：' + formatModelError({
              code: r.code
            });
        }
        catch(e) {
          markError(e);
          status.textContent = '连接失败：' + formatModelError({
            code: e.code
          });
        }
        finally {
          test.disabled = false;
        }
      }, 'btn v2GroupAction');
      test.setAttribute('data-testid', 'settings-test-model');
      return test;
    }

    function renderSettings() {
      controls = {};
      errors = {};
      rows = {};
      resetKeys = [];
      settingsForm.textContent = '';
      SETTING_GROUPS.forEach(function(pair) {
        var groupItems = settingItems.filter(function(item) {
          return item.group === pair[0];
        });
        if(!groupItems.length)
          return;
        var group = el('section', undefined, 'v2SettingsGroup'), head = el('div', undefined, 'v2GroupHead');
        group.setAttribute('aria-label', pair[1]);
        head.appendChild(el('h3', pair[1]));
        if(pair[2])
          head.appendChild(el('span', pair[2], 'v2GroupNote'));
        if(pair[0] === 'model')
          head.appendChild(modelTestButton());
        group.appendChild(head);
        groupItems.forEach(function(item) {
          group.appendChild(settingRow(item));
        });
        settingsForm.appendChild(group);
      });
      var bar = el('div', undefined, 'v2SaveBar');
      saveSummary = el('span', '', 'v2SaveSummary');
      saveSummary.setAttribute('data-testid', 'settings-dirty-summary');
      saveSummary.setAttribute('aria-live', 'polite');
      bar.appendChild(saveSummary);
      discardButton = button('放弃修改', function() {
        renderSettings();
        status.textContent = '';
      });
      discardButton.setAttribute('data-testid', 'settings-discard');
      bar.appendChild(discardButton);
      saveButton = el('button', '保存设置', 'btn primary');
      saveButton.type = 'submit';
      saveButton.setAttribute('data-testid', 'settings-save');
      bar.appendChild(saveButton);
      settingsForm.appendChild(bar);
      refreshSettings();
    }
    settingsForm.addEventListener('submit', async function(event) {
      event.preventDefault();
      if(savingSettings)
        return;
      var saved = false;
      try {
        var payload = options.core.validateSettings(settingItems, rawSettings(), resetKeys);
        if(saveButton)
          saveButton.disabled = true;
        savingSettings = true;
        var routingChanged = 'classify_enabled' in payload.values || payload.reset.includes('classify_enabled');
        if(routingChanged && controls.classify_enabled && controls.classify_enabled.checked) {
          var modelId = Number(classifyModelId);
          var profiles = (await api.listModels()).items;
          var activeModel = profiles.find(function(profile) { return profile.active; });
          var selectedModel = profiles.find(function(profile) {
            return modelId === -1 ? profile.active : profile.id === modelId;
          });
          if(selectedModel && selectedModel.external && activeModel && !activeModel.external &&
            !window.confirm('首页图片将发往外网。分类模型为「' + selectedModel.name + '」，确定保存？'))
            return;
        }
        await api.updateSettings(payload);
        await loadSettings();
        if(options.onSettings) {
          var me = await api.me();
          options.onSettings(me.settings);
        }
        status.textContent = '已保存，立即生效';
        saved = true;
      }
      catch(e) {
        markError(e);
      }
      finally {
        savingSettings = false;
        refreshSettings();
        if(saved && saveSummary)
          saveSummary.textContent = '已保存，立即生效';
      }
    });

    function beforeUnload(event) {
      if(active && ((selected === 'settings' && dirtySettings()) || (selected === 'models' && models.dirty()))) {
        event.preventDefault();
        event.returnValue = '';
      }
    }
    if(typeof window !== 'undefined' && window.addEventListener)
      window.addEventListener('beforeunload', beforeUnload);
    var statsGrid = el("div", undefined, "v2StatsGrid");
    panes.stats.appendChild(statsGrid);
    var classifyBox = el("div", undefined, "classify-stats");
    classifyBox.setAttribute("data-testid", "classify-stats");
    panes.stats.appendChild(classifyBox);

    function bytes(n) {
      n = Number(n || 0);
      return n >= 1073741824 ? (n / 1073741824).toFixed(2) + " GB" : (n / 1048576)
        .toFixed(1) + " MB";
    }

    async function loadStats() {
      var response = await api.getStats();
      if(!active || selected !== "stats")
        return;
      var stats = response.stats || response, disk = stats.disk || {}, model = stats
        .model || {}, pdf = stats.pdf;
      statsGrid.textContent = "";
      [["今日材料", stats.documents_today], ["今日页数", stats.pages_today], ["排队中", stats
        .queue_depth], ["正在识别", stats.recognizing], ["今日失败", stats
          .failed_today], ["磁盘可用",
        bytes(disk
          .free_bytes)], ["原件占用", bytes(disk.images_bytes)], ["数据库", bytes(disk
            .db_bytes)], ["服务器拆分 PDF", !pdf ? "—" : pdf.available ? "可用" + (pdf.queued ?
              "（拆分中 " + pdf.queued + " 份）" : "") : "不可用（缺少组件）"], ["模型状态",
        model.mode === "mock" ? "模拟模式" : model.upstream_configured ? (model
          .last_error ? "连接异常" :
          "已配置") : "未配置"], ["当前模型名称", model.name || "—"],
      ["协议", model.protocol === 'anthropic' ? 'Anthropic' : 'OpenAI 兼容'],
      ["外部服务", model.external ? '是' : '否'], ["模型", model.model || "—"], ["最近成功", localTime(model
            .last_ok_at)],
      ["最近错误",
        formatModelError(model.last_error)]].forEach(function(pair) {
          var card = el("div", undefined, "card v2StatCard");
          card.appendChild(el("span", pair[0]));
          card.appendChild(el("strong", String(pair[1] == null ? "—" : pair[1])));
          statsGrid.appendChild(card);
        });
      renderClassifyStats(stats.classification);
      status.textContent = "更新于 " + new Date().toLocaleTimeString("zh-CN", {
        hour12: false
      });
    }

    // 智能分类近 30 天按类别统计；改正率 = 事后被改类别 / (自动路由 + 问答确认)。
    function renderClassifyStats(data) {
      classifyBox.textContent = "";
      if(!data)
        return;
      var head = el("div", undefined, "classify-stats-head");
      head.appendChild(el("h3", "智能分类（近 " + data.days + " 天）"));
      head.appendChild(el("span", "当前待确认类别 " + data.awaiting + " 份", "v2PaneDesc"));
      classifyBox.appendChild(head);
      var body = table(classifyBox, ["类别", "自动路由", "问答确认", "事后改类别", "改正率"]);
      if(!data.items.length) {
        var row = el("tr"), cell = el("td", "暂无智能分类记录", "muted");
        cell.colSpan = 5;
        row.appendChild(cell);
        body.appendChild(row);
        return;
      }
      data.items.forEach(function(item) {
        var row = el("tr"), base = item.auto + item.answered;
        [item.category, item.auto, item.answered, item.corrected,
          base ? Math.round(item.corrected / base * 100) + "%" : "—"].forEach(function(value) {
          row.appendChild(el("td", String(value)));
        });
        body.appendChild(row);
      });
    }

    function stopStats() {
      if(timer !== null) {
        clearInterval(timer);
        timer = null;
      }
    }

    function select(name) {
      if(active && name === 'settings' && selected === name && dirtySettings())
        return;
      if(name !== selected && !canLeave())
        return;
      if(name !== selected && selected === 'models')
        models.hide();
      if(name !== selected && selected === 'categories')
        categories.hide();
      if(name !== selected && selected === 'api-clients') {
        clients.hide();
        if(closeSecret) closeSecret();
      }
      selected = name;
      stopStats();
      Object.keys(panes).forEach(function(key) {
        panes[key].hidden = key !== name;
        titleLevel(panes[key], key === name);
        tabButtons[key].setAttribute("aria-current", key === name ? "page" : "false");
      });
      if(!active)
        return;
      var loader = {
        models: models.load,
        categories: categories.load,
        'api-clients': clients.load,
        users: loadUsers,
        audit: async function() {
          if(!users.length)
            await loadUsers();
          await loadAudit();
        },
        settings: loadSettings,
        stats: loadStats
      }[name];
      guard(loader);
      if(name === "stats")
        timer = setInterval(function() {
          if(active && selected === "stats")
            guard(loadStats);
        }, 30000);
    }
    return {
      canLeave: canLeave,
      show: function() {
        active = true;
        host.hidden = false;
        select(selected);
      },
      hide: function() {
        active = false;
        clients.hide();
        models.hide();
        host.hidden = true;
        stopStats();
        auditSerial++;
        if(closeSecret)
          closeSecret();
      },
      destroy: function() {
        clients.hide();
        models.hide();
        if(typeof window !== 'undefined' && window.removeEventListener)
          window.removeEventListener('beforeunload', beforeUnload);
        active = false;
        stopStats();
        auditSerial++;
        if(closeSecret)
          closeSecret();
        host.textContent = "";
      }
    };
  }
  return {
    mount: mount
  };
});
