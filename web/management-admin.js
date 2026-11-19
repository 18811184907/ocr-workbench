(function(root, factory) {
  "use strict";
  if(typeof module === "object" && module.exports)
    module.exports = factory(require('./management-common.js'), require('./management-models.js'));
  else
    root.OCRManagementAdmin = factory(root.OCRManagementCommon, root.OCRManagementModels);
})(typeof globalThis !== "undefined" ? globalThis : this, function(OCRManagementCommon, OCRManagementModels) {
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
    var heading = el("div", undefined, "page-heading");
    heading.appendChild(el("h1", "设置"));
    host.appendChild(heading);
    var tabs = el("nav", undefined, "v2AdminTabs");
    tabs.setAttribute("aria-label", "管理功能");
    host.appendChild(tabs);
    var status = el("p", "", "v2Status");
    status.setAttribute("role", "status");
    host.appendChild(status);
    var panes = {}, tabButtons = {};
    [["models", "模型配置"], ["settings", "运行参数"], ["users", "账号管理"], ["audit", "审计日志"], ["stats", "运行状态"]].forEach(
      function(pair) {
        tabButtons[pair[0]] = button(pair[1], function() {
          select(pair[0]);
        });
        tabButtons[pair[0]].setAttribute("aria-pressed", "false");
        tabButtons[pair[0]].setAttribute("data-testid", "admin-tab-" + pair[0]);
        tabs.appendChild(tabButtons[pair[0]]);
        panes[pair[0]] = el("section", undefined, "v2AdminPane");
        panes[pair[0]].hidden = true;
        panes[pair[0]].setAttribute("aria-label", pair[1]);
        host.appendChild(panes[pair[0]]);
      });

    var models = OCRManagementModels.mount(panes.models, options);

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

    function temporaryPassword(password) {
      if(!active)
        return;
      if(closeSecret)
        closeSecret();
      var overlay = el("div", undefined, "modal v2PasswordModal");
      overlay.setAttribute("data-testid", "admin-secret-dialog");
      overlay.setAttribute("role", "dialog");
      overlay.setAttribute("aria-modal", "true");
      overlay.setAttribute("aria-label", "一次性临时密码");
      var panel = el("section", undefined, "card");
      panel.appendChild(el("h2", "临时密码"));
      panel.appendChild(el("p", "仅显示一次，请通过行内认可的方式交给使用者。"));
      var output = el("input");
      output.type = "text";
      output.readOnly = true;
      output.value = password || "";
      output.setAttribute("aria-label", "临时密码");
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
          temporaryPassword(response.temporary_password);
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
            temporaryPassword(result.temporary_password);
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
    var settingItems = [], controls = {}, errors = {}, resetKeys = [], settingsSerial = 0,
      savingSettings = false;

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

    function markError(error) {
      var key = error.key || (error.details || {}).key || (error.data && error.data
        .error && error.data.error.details || {}).key;
      if(controls[key]) {
        controls[key].setAttribute('aria-invalid', 'true');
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
        return !['api_url', 'api_key', 'model', 'prompt', 'max_tokens'].includes(item.key);
      });
      controls = {};
      errors = {};
      resetKeys = [];
      settingsForm.textContent = '';
      [['model', '识别调用'], ['image', '页图'], ['quota', '配额'], ['account', '账号与保留']].forEach(
        function(pair) {
          var group = el('fieldset', undefined, 'v2SettingsGroup');
          group.appendChild(el('legend', pair[1]));
          settingsForm.appendChild(group);
          settingItems.filter(function(item) {
            return item.group === pair[0];
          }).forEach(function(item) {
            var row = el('div', undefined, 'v2SettingRow'), label = el('label',
              undefined, 'v2Field');
            label.appendChild(el('span', item.label || settingLabel(item.key)));
            row.appendChild(label);
            var bool = item.type === 'boolean' || item.type === 'bool' || typeof item
              .value === 'boolean', control = el(item.key === 'prompt' ? 'textarea' :
                'input');
            control.name = item.key;
            control.setAttribute('data-testid', 'setting-' + item.key);
            if(item.key !== 'prompt')
              control.type = bool ? 'checkbox' : item.key === 'api_key' ? 'password' :
                typeof item.value === 'number' ? 'number' : 'text';
            if(bool)
              control.checked = item.value;
            else
              control.value = item.key === 'api_key' ? '' : String(displayValue(
                item) == null ? '' : displayValue(item));
            if(item.key === 'api_key') {
              control.placeholder = item.configured ? '已配置' : '未配置';
              control.autocomplete = 'new-password';
            }
            control.disabled = !item.editable || item.source === 'env';
            label.appendChild(control);
            controls[item.key] = control;
            var hint = '';
            if(item.key === 'api_key')
              hint = item.configured ? '已配置' : '未配置';
            else if(item.type === 'string' || typeof item.value === 'string')
              hint = item.max != null ? '最长 ' + item.max + ' 字' : '';
            else {
              var unit = isBytes(item) ? 'MB' : item.unit || '', range = [];
              if(item.min != null)
                range.push('最小 ' + (isBytes(item) ? item.min / 1048576 : item.min));
              if(item.max != null)
                range.push('最大 ' + (isBytes(item) ? item.max / 1048576 : item.max));
              hint = [unit, range.join('，')].filter(Boolean).join(' · ');
            }
            row.appendChild(el('span', hint, 'v2Muted'));
            var source = el('span', ({
              ui: '来源：界面保存',
              file: '来源：配置文件',
              default: '来源：默认值',
              env: '来源：环境变量（只读）'
            })[item.source] || '来源：默认值', 'v2SettingSource');
            source.setAttribute('data-testid', 'source-' + item.key);
            row.appendChild(source);
            if(control.disabled)
              row.appendChild(el('span', '由环境变量锁定或管理员策略限制，不能在界面修改。', 'v2Muted'));
            var reset = button(item.key === 'api_key' ? '清除密钥' : '恢复默认', function() {
              if(resetKeys.indexOf(item.key) < 0)
                resetKeys.push(item.key);
              control.disabled = true;
              control.value = item.key === 'api_key' ? '' : String(isBytes(item) ?
                item.default / 1048576 : item.default);
              if(bool)
                control.checked = item.default;
              reset.textContent = '待保存恢复';
              reset.title = '保存后回落到配置文件或默认值';
            });
            reset.disabled = control.disabled;
            row.appendChild(reset);
            var issue = el('p', '', 'setting-error');
            issue.setAttribute('role', 'alert');
            row.appendChild(issue);
            errors[item.key] = issue;
            control.addEventListener('input', function() {
              control.setAttribute('aria-invalid', 'false');
              issue.textContent = '';
            });
            group.appendChild(row);
          });
        });
      var actions = el('div', undefined, 'v2SettingsActions'), save = el('button', '保存设置',
        'btn primary');
      save.type = 'submit';
      save.setAttribute('data-testid', 'settings-save');
      actions.appendChild(save);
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
      });
      test.setAttribute('data-testid', 'settings-test-model');
      actions.appendChild(test);
      settingsForm.appendChild(actions);
      status.textContent = '设置已载入';
    }
    settingsForm.addEventListener('submit', async function(event) {
      event.preventDefault();
      if(savingSettings)
        return;
      var save;
      try {
        var payload = options.core.validateSettings(settingItems, rawSettings(), resetKeys);
        save = settingsForm.elements ? Array.prototype.find.call(settingsForm.elements,
          function(c) {
            return c.type === 'submit';
          }) : null;
        if(save)
          save.disabled = true;
        savingSettings = true;
        await api.updateSettings(payload);
        await loadSettings();
        if(options.onSettings) {
          var me = await api.me();
          options.onSettings(me.settings);
        }
        status.textContent = '已保存，立即生效';
      }
      catch(e) {
        markError(e);
      }
      finally {
        savingSettings = false;
        if(save)
          save.disabled = false;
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
    panes.stats.appendChild(el("p", "运行状态每 30 秒刷新一次", "v2Muted"));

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
        .model || {};
      statsGrid.textContent = "";
      [["今日材料", stats.documents_today], ["今日页数", stats.pages_today], ["排队中", stats
        .queue_depth], ["正在识别", stats.recognizing], ["今日失败", stats
          .failed_today], ["磁盘可用",
        bytes(disk
          .free_bytes)], ["原件占用", bytes(disk.images_bytes)], ["数据库", bytes(disk
            .db_bytes)], ["模型状态",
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
      status.textContent = "更新于 " + new Date().toLocaleTimeString("zh-CN", {
        hour12: false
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
      selected = name;
      stopStats();
      Object.keys(panes).forEach(function(key) {
        panes[key].hidden = key !== name;
        tabButtons[key].setAttribute("aria-pressed", String(key === name));
      });
      if(!active)
        return;
      var loader = {
        models: models.load,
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
        models.hide();
        host.hidden = true;
        stopStats();
        auditSerial++;
        if(closeSecret)
          closeSecret();
      },
      destroy: function() {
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
