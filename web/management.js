(function(root, factory) {
  "use strict";
  if(typeof module === "object" && module.exports)
    module.exports = factory(require('./management-common.js'), require(
      './management-admin.js'));
  else
    root.OCRManagement = factory(root.OCRManagementCommon, root.OCRManagementAdmin);
})(typeof globalThis !== "undefined" ? globalThis : this, function(OCRManagementCommon,
  OCRManagementAdmin) {
  "use strict";
  var common = OCRManagementCommon;
  var { ACTIONS, settingLabel, isBytes, displayValue, actionLabel, localTime,
    formatModelError, formatDetail, formatAuditCSV, canManage, buildAuditQuery, el, button,
    inputField, table, values } = common;
  var mount = OCRManagementAdmin.mount;

  function create(options) {
    var api = options.api, core = options.core, history = document.getElementById(
      'history'), settings = document.getElementById('settings');
    var make = options.el || el, btn = options.button || button, isAdmin = canManage(
      options.user), active = false, serial = 0, page = 1, total = 0;
    history.textContent = '';
    settings.textContent = '';
    history.hidden = true;
    settings.hidden = true;
    var heading = make('div', undefined, 'page-heading');
    heading.appendChild(make('h1', '历史记录'));
    history.appendChild(heading);
    var filters = make('form', undefined, 'v2Filters');
    filters.setAttribute('aria-label', '历史查询条件');
    inputField(filters, 'q', '材料名称');
    inputField(filters, 'category', '类别');
    var review = inputField(filters, 'review_status', '核对状态', null, [['reviewed', '已核对'],
    ['', '全部'], ['pending', '待核对']]);
    review.value = 'reviewed';
    inputField(filters, 'recognition', '识别状态', null, [['', '全部'], ['waiting', '待识别'],
    ['running', '识别中'], ['needs', '需处理'], ['done', '识别完成']]);
    inputField(filters, 'from', '开始日期', 'date');
    inputField(filters, 'to', '结束日期', 'date');
    var userSelect = isAdmin ? inputField(filters, 'user_id', '经办人', null, [['',
      '全部经办人']]) : null;
    var search = make('button', '查询', 'primary');
    search.type = 'submit';
    search.setAttribute('data-testid', 'history-query');
    filters.appendChild(search);
    history.appendChild(filters);
    var notice = make('p', '', 'v2Status');
    notice.setAttribute('role', 'status');
    history.appendChild(notice);
    var columns = ['材料名称'];
    if(isAdmin)
      columns.push('经办人');
    columns = columns.concat(['类别', '页数', '识别状态', '核对状态', '时间', '操作']);
    var body = table(history, columns), pager = make('div', undefined, 'v2Pager'), counter =
      make('span');
    var previous = btn('上一页', function() {
      if(page > 1) {
        page--;
        return load();
      }
    }, 'secondary'), next = btn('下一页', function() {
      if(page * 50 < total) {
        page++;
        return load();
      }
    }, 'secondary');
    pager.appendChild(previous);
    pager.appendChild(counter);
    pager.appendChild(next);
    history.appendChild(pager);

    function query() {
      var q = values(filters);
      q.page = page;
      q.page_size = 50;
      if(!isAdmin)
        delete q.user_id;
      else {
        var id = Number(q.user_id);
        if(Number.isSafeInteger(id) && id > 0)
          q.user_id = id;
        else
          delete q.user_id;
      }
      return core.listQuery(q);
    }

    async function load() {
      var token = ++serial;
      notice.textContent = '正在查询…';
      try {
        var response = await api.listDocuments(query());
        if(!active || token !== serial)
          return;
        total = Number(response.total || 0);
        body.textContent = '';
        (response.items || []).forEach(function(item) {
          var row = make('tr'), texts = [item.name];
          if(isAdmin)
            texts.push(item.display_name || item.username || '—');
          texts = texts.concat([item.category || '未分类', String(item.page_count || 0),
          core.recognitionName(item.recognition), item
            .review_status === 'reviewed' ? '已核对' : '待核对',
          localTime(item.created_at)]);
          texts.forEach(function(text) {
            row.appendChild(make('td', text));
          });
          var actions = make('td');
          var open = btn('打开', function() {
            if(options.onOpen)
              return options.onOpen(item.id);
          }, 'secondary');
          open.setAttribute('data-testid', 'history-open-' + item.id);
          actions.appendChild(open);
          row.appendChild(actions);
          body.appendChild(row);
        });
        if(!total) {
          var empty = make('tr'), cell = make('td', '没有符合条件的材料');
          cell.colSpan = columns.length;
          empty.appendChild(cell);
          body.appendChild(empty);
        }
        counter.textContent = '第 ' + page + ' / ' + Math.max(1, Math.ceil(total / 50)) +
          ' 页 · 共 ' + total + ' 份';
        previous.disabled = page <= 1;
        next.disabled = page * 50 >= total;
        notice.textContent = '查询完成';
      }
      catch(error) {
        if(token === serial && active) {
          notice.textContent = error.message || '查询失败，请重试';
          if(options.toast)
            options.toast(notice.textContent);
        }
      }
    }
    filters.addEventListener('submit', function(event) {
      event.preventDefault();
      page = 1;
      return load();
    });
    var admin = mount(settings, options);

    function hide() {
      active = false;
      serial++;
      history.hidden = true;
      admin.hide();
    }
    return {
      showHistory: async function() {
        admin.hide();
        active = true;
        history.hidden = false;
        settings.hidden = true;
        if(isAdmin) {
          try {
            var response = await api.listUsers();
            if(!active)
              return;
            var selected = userSelect.value;
            userSelect.textContent = '';
            var all = make('option', '全部经办人');
            all.value = '';
            userSelect.appendChild(all);
            (response.items || response.users || []).forEach(function(user) {
              var option = make('option', user.display_name || user.username);
              option.value = String(user.id);
              userSelect.appendChild(option);
            });
            userSelect.value = selected;
          }
          catch(error) {
            if(options.toast)
              options.toast(error.message);
          }
        }
        return load();
      },
      showSettings: function() {
        active = false;
        serial++;
        history.hidden = true;
        if(isAdmin)
          admin.show();
        else
          settings.hidden = true;
      },
      hide: hide,
      destroy: function() {
        hide();
        if(admin.destroy)
          admin.destroy();
        history.textContent = "";
      },
      canLeave: function() {
        return !isAdmin || admin.canLeave();
      }
    };
  }
  return {
    create: create
  };
});
