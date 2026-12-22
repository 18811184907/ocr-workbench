(function(root, factory) {
  "use strict";
  if(typeof module === "object" && module.exports)
    module.exports = factory(require('./management-common.js'), require(
      './management-admin.js'), require('./merge.js'));
  else
    root.OCRManagement = factory(root.OCRManagementCommon, root.OCRManagementAdmin, root.OCRMerge);
})(typeof globalThis !== "undefined" ? globalThis : this, function(OCRManagementCommon,
  OCRManagementAdmin, OCRMerge) {
  "use strict";
  var common = OCRManagementCommon;
  var { canManage, el, button, values } = common;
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
    // 历史记录页：标题行、筛选条、材料表格（手机为卡片列表）与分页同在一张卡片内。
    function icon(name) {
      var node = make('i', undefined, 'ti ' + name);
      node.setAttribute('aria-hidden', 'true');
      return node;
    }

    function field(host, name, text, choices, cls, type) {
      var label = make('label', undefined, cls || 'hxInline');
      label.appendChild(make('span', text, 'hxLabel'));
      var input = make(choices ? 'select' : 'input');
      input.name = name;
      if(choices)
        choices.forEach(function(pair) {
          var option = make('option', pair[1]);
          option.value = pair[0];
          input.appendChild(option);
        });
      else
        input.type = type || 'text';
      label.appendChild(input);
      host.appendChild(label);
      return input;
    }
    var heading = make('div', undefined, 'hxHead'), titles = make('div', undefined, 'hxTitles');
    titles.appendChild(make('h1', '历史记录'));
    // 摘要：共 N 份 · 待核对 M 份；加载中或出错时清空，不显示旧数字。
    var summary = make('span', '', 'hxSummary');
    summary.setAttribute('data-testid', 'history-summary');
    titles.appendChild(summary);
    heading.appendChild(titles);
    var upload = btn('', function() {
      // 复用顶部导航的首页路由，上传入口在首页。
      var home = typeof document.querySelector === 'function' ? document.querySelector(
        '.nav-link[data-route="home"]') : null;
      if(home)
        home.click();
    }, 'primary hxUpload');
    upload.appendChild(icon('ti-plus'));
    upload.appendChild(make('span', '上传新材料'));
    upload.setAttribute('data-testid', 'history-upload');
    heading.appendChild(upload);
    history.appendChild(heading);

    var filters = make('form', undefined, 'hxFilters hx-collapsed');
    filters.setAttribute('aria-label', '历史查询条件');
    var searchRow = make('div', undefined, 'hxSearchRow'), searchLabel = make('label', undefined,
      'hxSearch');
    searchLabel.appendChild(make('span', '材料名称', 'hxSr'));
    searchLabel.appendChild(icon('ti-search'));
    var nameInput = make('input');
    nameInput.type = 'search';
    nameInput.name = 'q';
    nameInput.placeholder = '搜索材料名称';
    searchLabel.appendChild(nameInput);
    searchRow.appendChild(searchLabel);
    var collapsed = true, toggleText = make('span', '筛选');
    var filterToggle = btn('', function() {
      collapsed = !collapsed;
      filters.className = 'hxFilters' + (collapsed ? ' hx-collapsed' : '');
      filterToggle.setAttribute('aria-expanded', String(!collapsed));
    }, 'hxToggle');
    filterToggle.appendChild(icon('ti-adjustments-horizontal'));
    filterToggle.appendChild(toggleText);
    filterToggle.setAttribute('data-testid', 'history-filter-toggle');
    filterToggle.setAttribute('aria-expanded', 'false');
    searchRow.appendChild(filterToggle);
    filters.appendChild(searchRow);

    var review = make('input'), segment = make('div', undefined, 'hxSeg');
    review.type = 'hidden';
    review.name = 'review_status';
    review.value = 'reviewed';
    segment.setAttribute('role', 'group');
    segment.setAttribute('aria-label', '核对状态');
    var segments = [['', '全部'], ['pending', '待核对'], ['reviewed', '已核对']].map(function(pair) {
      var node = btn(pair[1], function() {
        review.value = pair[0];
        updateFilters();
        page = 1;
        return load();
      }, 'hxSegBtn');
      node.setAttribute('data-testid', 'history-review-' + (pair[0] || 'all'));
      segment.appendChild(node);
      return {value: pair[0], node: node};
    });
    segment.appendChild(review);
    filters.appendChild(segment);

    // 桌面端 hxBox 为「标签在框内」的 36px 描边框；手机端仍按 hxInline 上下排列。
    var more = make('div', undefined, 'hxMore');
    var recognition = field(more, 'recognition', '识别', [['', '全部'], ['waiting', '待识别'],
    ['running', '识别中'], ['needs', '需处理'], ['done', '识别完成']], 'hxInline hxBox');
    var category = field(more, 'category', '类别', null, 'hxInline hxBox hxCategory');
    category.placeholder = '全部';
    var datePreset = field(more, 'date_preset', '时间', [
      ['all', '全部'], ['today', '今天'], ['7d', '近 7 天'], ['30d', '近 30 天'],
      ['3m', '近 3 个月'], ['custom', '自定义']], 'hxInline hxBox');
    datePreset.value = 'all';
    var dates = make('div', undefined, 'hxDates');
    dates.hidden = true;
    var dateFrom = field(dates, 'from', '开始日期', null, 'hxInline hxDate', 'date');
    dates.appendChild(make('span', '至', 'hxTo'));
    var dateTo = field(dates, 'to', '结束日期', null, 'hxInline hxDate', 'date');
    more.appendChild(dates);
    var userSelect = isAdmin ? field(more, 'user_id', '经办人', [['', '全部']], 'hxInline hxBox') : null;
    var divider = make('span', undefined, 'hxDivider');
    divider.setAttribute('aria-hidden', 'true');
    more.appendChild(divider);
    var reset = btn('重置', function() {
      nameInput.value = '';
      category.value = '';
      recognition.value = '';
      review.value = '';
      datePreset.value = 'all';
      if(userSelect)
        userSelect.value = '';
      updateFilters();
      page = 1;
      return load();
    }, 'hxReset');
    reset.setAttribute('data-testid', 'history-reset');
    more.appendChild(reset);
    var search = make('button', '查询', 'primary hxQuery');
    search.type = 'submit';
    search.setAttribute('data-testid', 'history-query');
    more.appendChild(search);
    filters.appendChild(more);
    history.appendChild(filters);

    function updateFilters() {
      dates.hidden = datePreset.value !== 'custom';
      if(dates.hidden) {
        dateFrom.value = '';
        dateTo.value = '';
      }
      segments.forEach(function(item) {
        var on = item.value === review.value;
        item.node.className = 'hxSegBtn' + (on ? ' is-active' : '');
        item.node.setAttribute('aria-pressed', String(on));
      });
      // 计数只统计「筛选」里收起的条件；核对状态分段按钮在手机上始终可见，不计入。
      var current = values(filters), count = 0;
      ['category', 'recognition', 'user_id'].forEach(function(key) {
        if(String(current[key] || '').trim())
          count++;
      });
      if(current.date_preset !== 'all')
        count++;
      toggleText.textContent = '筛选' + (count ? ' · ' + count : '');
    }
    filters.addEventListener('change', updateFilters);
    filters.addEventListener('input', updateFilters);
    updateFilters();

    // 契约修订 41：勾选多份材料合并导出一个 Excel。勾选跨页、跨筛选条件保留；手机卡片列表不提供。
    var boxes = [], merge = OCRMerge.create({
      api: api, core: core, confirm: options.confirm, save: options.save, toast: options.toast, limits: options.limits,
      onChange: updatePicks
    }), pickAll = make('input');
    pickAll.type = 'checkbox';
    pickAll.className = 'hxPick';
    pickAll.setAttribute('aria-label', '全选本页');
    pickAll.setAttribute('data-testid', 'history-pick-all');
    var pickBar = make('div', undefined, 'hxPickBar'), pickText = make('span', '');
    pickBar.hidden = true;
    pickBar.setAttribute('data-testid', 'history-pick-bar');
    pickText.setAttribute('role', 'status');
    var pickClear = btn('清空', merge.clear, 'secondary'), pickExport = btn('合并导出 Excel', merge.run, 'primary');
    pickClear.setAttribute('data-testid', 'history-pick-clear');
    pickExport.setAttribute('data-testid', 'history-merge');
    [pickText, pickClear, pickExport].forEach(function(node) { pickBar.appendChild(node); });

    function updatePicks() {
      boxes.forEach(function(entry) { entry.box.checked = merge.has(entry.item.id); });
      var ready = boxes.filter(function(entry) { return !entry.box.disabled; }), count = ready.filter(function(entry) {
        return entry.box.checked;
      }).length;
      pickAll.disabled = !ready.length;
      pickAll.checked = ready.length > 0 && count === ready.length;
      pickAll.indeterminate = count > 0 && count < ready.length;
      pickBar.hidden = !merge.size();
      pickText.textContent = merge.text() + (merge.size() < 2 ? '，再选一份即可合并' : '');
      pickExport.disabled = merge.busy() || merge.size() < 2;
      pickClear.disabled = merge.busy();
    }
    pickAll.addEventListener('change', function() {
      merge.pick(boxes.filter(function(entry) { return !entry.box.disabled; }).map(function(entry) {
        return entry.item.id;
      }), pickAll.checked);
    });

    function pickBox(item) {
      var box = make('input'), ready = merge.ready(item);
      box.type = 'checkbox';
      box.className = 'hxPick';
      box.disabled = !ready;
      box.setAttribute('aria-label', '选择 ' + (item.name || '未命名'));
      box.setAttribute('title', merge.hint(item));
      box.setAttribute('data-testid', 'history-pick-' + item.id);
      box.addEventListener('change', function() {
        merge.pick([item.id], box.checked);
      });
      boxes.push({box: box, item: item});
      return box;
    }

    var columns = ['材料', '类别'].concat(isAdmin ? ['经办人'] : [], ['页数', '识别', '核对', '上传时间', '操作']);
    var card = make('section', undefined, 'hxCard'), scroll = make('div', undefined, 'hxScroll');
    card.setAttribute('aria-label', '材料列表');
    var tableNode = make('table', undefined, 'hxTable'), head = make('thead'), headRow = make('tr'),
      body = make('tbody');
    columns.forEach(function(column, index) {
      // 列宽与对齐按列名定（management.css 的 hxCol*），短内容列固定宽度，材料列占满剩余空间。
      var cell = make('th', index ? column : undefined, {'操作': 'hxActions', '类别': 'hxColCategory', '经办人': 'hxColUser', '页数': 'hxColNum',
        '识别': 'hxColStatus', '核对': 'hxColReview', '上传时间': 'hxColTime'}[column]);
      if(!index) {
        var first = make('div', undefined, 'hxMaterial');
        first.appendChild(pickAll);
        first.appendChild(make('span', column));
        cell.appendChild(first);
      }
      headRow.appendChild(cell);
    });
    head.appendChild(headRow);
    tableNode.appendChild(head);
    tableNode.appendChild(body);
    scroll.appendChild(tableNode);
    card.appendChild(scroll);
    var list = make('div', undefined, 'hxList');
    card.appendChild(list);
    var notice = make('p', '', 'v2Status hxStatus');
    notice.setAttribute('role', 'status');
    card.appendChild(notice);
    var empty = make('p', '没有符合条件的材料', 'hxEmpty');
    empty.hidden = true;
    card.appendChild(empty);
    var pager = make('div', undefined, 'hxPager'), counter = make('span', '', 'hxCount'), nav = make(
      'div', undefined, 'hxNav'), numbers = make('span', undefined, 'hxNumbers');

    function pageButton(text, iconName, handler, testid) {
      var node = btn('', handler, 'hxPageBtn');
      node.appendChild(icon(iconName));
      node.appendChild(make('span', text, 'hxSr'));
      node.setAttribute('data-testid', testid);
      return node;
    }
    var previous = pageButton('上一页', 'ti-chevron-left', function() {
      if(page > 1) {
        page--;
        return load();
      }
    }, 'history-prev'), next = pageButton('下一页', 'ti-chevron-right', function() {
      if(page * 50 < total) {
        page++;
        return load();
      }
    }, 'history-next');
    nav.appendChild(previous);
    nav.appendChild(numbers);
    nav.appendChild(next);
    pager.appendChild(counter);
    pager.appendChild(nav);
    card.appendChild(pager);
    history.appendChild(card);
    history.appendChild(pickBar);

    function badge(item) {
      var info = core.fileBadge(item.name, item.kind);
      return make('span', info.ext, 'hxBadge is-' + info.kind);
    }

    function nameBlock(item, sub) {
      var box = make('span', undefined, 'hxNameBox'), name = make('span', item.name || '未命名',
        'hxName');
      name.setAttribute('title', item.name || '');
      box.appendChild(name);
      if(sub)
        box.appendChild(make('span', sub, 'hxSub'));
      return box;
    }

    function tag(item) {
      var state = core.historyRecognition(item), node = make('span', undefined, 'hxTag is-' + state.tone);
      node.appendChild(make('span', undefined, 'hxDot'));
      node.appendChild(make('span', state.text));
      return node;
    }

    function progress(item, done) {
      var percent = core.historyProgress(item), bar = make('span', undefined, 'hxBar'), fill = make(
        'span', undefined, 'hxFill' + (done ? ' is-done' : ''));
      bar.setAttribute('role', 'progressbar');
      bar.setAttribute('aria-label', done ? '已核对' : '识别进度');
      bar.setAttribute('aria-valuemin', '0');
      bar.setAttribute('aria-valuemax', '100');
      bar.setAttribute('aria-valuenow', String(percent));
      fill.style.width = percent + '%';
      bar.appendChild(fill);
      return bar;
    }

    function reviewText(item) {
      var done = item.review_status === 'reviewed';
      return make('span', done ? '已核对' : '待核对', 'hxReviewText' + (done ? ' is-done' : ''));
    }

    function operator(item) {
      return item.api_client || item.display_name || item.username || '—';
    }

    function tableRow(item) {
      var row = make('tr'), done = item.review_status === 'reviewed', material = make('div', undefined,
        'hxMaterial');
      material.appendChild(pickBox(item));
      material.appendChild(badge(item));
      material.appendChild(nameBlock(item));
      // 类别单列显示，样式与工作台标题旁的类别标签一致（智能判断 / 手选 / 经办人确认）。
      var info = core.categoryBadge(item), category = make('span', info.text, 'category-badge ' + info.tone);
      category.setAttribute('title', info.text);
      var reviewBox = make('div', undefined, 'hxReview');
      reviewBox.appendChild(reviewText(item));
      reviewBox.appendChild(progress(item, done));
      var cells = [material, category].concat(isAdmin ? [operator(item)] : [], [String(item.page_count || 0),
        tag(item), reviewBox, core.historyTime(item.created_at)]);
      cells.forEach(function(content, index) {
        var cell = make('td', typeof content === 'string' ? content : undefined);
        if(typeof content !== 'string')
          cell.appendChild(content);
        cell.setAttribute('data-label', columns[index]);
        row.appendChild(cell);
      });
      var actions = make('td', undefined, 'hxActions');
      actions.setAttribute('data-label', '操作');
      var open = btn('打开', function() {
        if(options.onOpen)
          return options.onOpen(item.id);
      }, 'hxOpen');
      open.setAttribute('data-testid', 'history-open-' + item.id);
      actions.appendChild(open);
      row.appendChild(actions);
      return row;
    }

    function mobileCard(item) {
      var done = item.review_status === 'reviewed', meta = (item.page_count || 0) + ' 页 · ' + core
        .historyTime(item.created_at) + (isAdmin ? ' · ' + operator(item) : '');
      var node = btn('', function() {
        if(options.onOpen)
          return options.onOpen(item.id);
      }, 'hxItem'), top = make('span', undefined, 'hxItemTop'), bottom = make('span', undefined,
        'hxItemBottom');
      node.setAttribute('data-testid', 'history-card-' + item.id);
      top.appendChild(badge(item));
      top.appendChild(nameBlock(item, core.categoryBadge(item).text + ' · ' + meta));
      top.appendChild(icon('ti-chevron-right'));
      bottom.appendChild(tag(item));
      bottom.appendChild(reviewText(item));
      bottom.appendChild(progress(item, done));
      node.appendChild(top);
      node.appendChild(bottom);
      return node;
    }

    function renderPager() {
      var last = Math.max(1, Math.ceil(total / 50));
      counter.textContent = '第 ' + page + ' / ' + last + ' 页';
      previous.disabled = page <= 1;
      next.disabled = page * 50 >= total;
      numbers.textContent = '';
      var first = Math.max(1, Math.min(page - 2, last - 4));
      for(var n = first;n <= Math.min(last, first + 4);n++)
        numbers.appendChild(numberButton(n));
    }

    function numberButton(n) {
      var node = btn(String(n), function() {
        if(n !== page) {
          page = n;
          return load();
        }
      }, 'hxPageBtn hxNumber' + (n === page ? ' is-current' : ''));
      node.setAttribute('aria-label', '第 ' + n + ' 页');
      if(n === page)
        node.setAttribute('aria-current', 'page');
      return node;
    }

    function status(text, quiet) {
      notice.textContent = text;
      notice.className = 'v2Status hxStatus' + (quiet ? ' is-quiet' : '');
    }

    // 摘要数字用 textContent 写入；pending 为 null 时只显示「共 N 份」。
    function renderSummary(count, pending) {
      summary.textContent = '';
      if(count === null)
        return;
      summary.appendChild(make('span', '共 '));
      summary.appendChild(make('b', String(count), 'hxSumTotal'));
      summary.appendChild(make('span', ' 份'));
      if(pending === null)
        return;
      summary.appendChild(make('span', ' · 待核对 '));
      summary.appendChild(make('b', String(pending), 'hxSumPending'));
      summary.appendChild(make('span', ' 份'));
    }

    function query(overrides) {
      var q = Object.assign(values(filters), overrides || {});
      if(q.date_preset !== 'custom') {
        delete q.from;
        delete q.to;
        Object.assign(q, core.historyDateRange(q.date_preset, new Date()));
      }
      delete q.date_preset;
      q.page = page;
      q.page_size = 50;
      if(!isAdmin)
        delete q.user_id;
      else {
        // 「经办人」下拉框兼作来源筛选：web = 网页上传，c:<id> = 某个接口调用方，数字 = 经办人。
        var who = String(q.user_id || ''), client = /^c:(\d+)$/.exec(who);
        var source = who === 'web' ? 0 : (client ? Number(client[1]) : null);
        var id = Number(who);
        if(/^\d+$/.test(who) && Number.isSafeInteger(id) && id > 0)
          q.user_id = id;
        else
          delete q.user_id;
      }
      var result = core.listQuery(q);
      if(isAdmin && source !== null && Number.isSafeInteger(source))
        result.api_client_id = source;
      return result;
    }

    async function load() {
      var token = ++serial, mode = review.value, pendingTask = null;
      status('正在查询…', false);
      renderSummary(null);
      try {
        // 核对为「全部」时另取同条件的待核对总数；先发出它，主查询仍是最后一次请求。
        if(mode === '') {
          var pendingQuery = query({review_status: 'pending'});
          pendingQuery.page = 1;
          pendingQuery.page_size = 1;
          pendingTask = api.listDocuments(pendingQuery).then(function(result) {
            var value = Number(result && result.total);
            return Number.isFinite(value) && value >= 0 ? value : null;
          }, function() { return null; });
        }
        var response = await api.listDocuments(query());
        if(!active || token !== serial)
          return;
        total = Number(response.total || 0);
        var pendingTotal = mode === 'pending' ? total : mode === '' ? await pendingTask : null;
        if(!active || token !== serial)
          return;
        body.textContent = '';
        list.textContent = '';
        boxes = [];
        var items = response.items || [];
        items.forEach(function(item) {
          body.appendChild(tableRow(item));
          list.appendChild(mobileCard(item));
        });
        updatePicks();
        empty.hidden = items.length > 0;
        renderPager();
        renderSummary(total, pendingTotal);
        status('查询完成', true);
      }
      catch(error) {
        if(token === serial && active) {
          empty.hidden = true;
          status(error.message || '查询失败，请重试', false);
          if(options.toast)
            options.toast(notice.textContent);
        }
      }
    }
    renderPager();
    filters.addEventListener('submit', function(event) {
      event.preventDefault();
      page = 1;
      return load();
    });
    var admin = mount(settings, options);
    if(isAdmin) {
      var databaseStatus = make('p', '数据库：—');
      settings.querySelector('[aria-label="运行状态"]').appendChild(databaseStatus);
      api.health().then(function(health) {
        databaseStatus.textContent = '数据库：' + (health.db === 'mysql' ? 'MySQL' : 'SQLite');
      }).catch(function() { databaseStatus.textContent = '数据库：暂时无法获取'; });
    }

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
            var results = await Promise.all([api.listUsers(), api.listApiClients()]);
            if(!active)
              return;
            var response = results[0], selected = userSelect.value;
            userSelect.textContent = '';
            [['', '全部'], ['web', '网页上传']].concat((response.items || response.users || []).map(function(user) {
              return [String(user.id), user.display_name || user.username];
            }), ((results[1] && results[1].items) || []).map(function(item) {
              return ['c:' + item.id, '接口：' + item.name];
            })).forEach(function(pair) {
              var option = make('option', pair[1]);
              option.value = pair[0];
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
