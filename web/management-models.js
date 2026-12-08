(function(root, factory) {
  'use strict';
  if(typeof module === 'object' && module.exports)
    module.exports = factory(require('./management-common.js'));
  else
    root.OCRManagementModels = factory(root.OCRManagementCommon);
})(typeof globalThis !== 'undefined' ? globalThis : this, function(common) {
  'use strict';
  const {el, button} = common;

  function icon(name) {
    const node = el('i', undefined, 'ti ' + name);
    node.setAttribute('aria-hidden', 'true');
    return node;
  }

  function hostOf(url) {
    try {
      return new URL(url).host;
    }
    catch(error) {
      return url || '';
    }
  }

  // 契约修订 22：页面分两层——上方按用途（识别、分类、复杂版面，修订 23）各选一个模型，下方模型库登记与编辑，编辑在右侧抽屉。
  function mount(host, options) {
    const api = options.api, core = options.core;
    let serial = 0, editing = null, initial = '', controls = {}, fieldErrors = {};
    let testing = false, saving = false, active = true, opener = null;
    let globals = {timeout: 180, concurrency: 4};
    const testButtons = [];
    const head = el('div', undefined, 'v2PaneHead'), headText = el('div', undefined, 'v2PaneTitle');
    headText.appendChild(el('h2', '模型配置'));
    headText.appendChild(el('p', '先在下方模型库登记模型，再在上方按用途各选一个；复杂版面可不启用。改动立即生效。',
      'v2PaneDesc'));
    head.appendChild(headText);
    host.appendChild(head);
    // 模拟模式提示条只在模拟模式出现。
    const mockHint = el('div', undefined, 'model-mock-hint');
    mockHint.setAttribute('role', 'status');
    mockHint.hidden = true;
    mockHint.appendChild(icon('ti-alert-triangle'));
    const mockText = el('span', '');
    mockHint.appendChild(mockText);
    host.appendChild(mockHint);
    const notice = el('p', '', 'v2Status');
    notice.setAttribute('role', 'status');
    host.appendChild(notice);
    const purpose = el('section', undefined, 'model-purpose');
    purpose.setAttribute('aria-label', '模型用途');
    host.appendChild(purpose);
    const library = el('section', undefined, 'model-library');
    library.setAttribute('aria-label', '模型库');
    const libraryHead = el('div', undefined, 'model-library-head');
    const libraryTitle = el('h3', '模型库');
    const count = el('span', '', 'model-count');
    libraryTitle.appendChild(count);
    libraryHead.appendChild(libraryTitle);
    const add = button('', () => openForm(null, add), 'btn primary');
    add.appendChild(icon('ti-plus'));
    add.appendChild(el('span', '新增模型'));
    add.setAttribute('data-testid', 'model-add');
    libraryHead.appendChild(add);
    library.appendChild(libraryHead);
    const list = el('div', undefined, 'model-list');
    list.setAttribute('data-testid', 'model-list');
    library.appendChild(list);
    host.appendChild(library);
    const mask = el('div', undefined, 'model-drawer-mask');
    mask.hidden = true;
    mask.addEventListener('click', () => requestClose());
    host.appendChild(mask);
    const editor = el('aside', undefined, 'model-editor model-drawer');
    editor.setAttribute('role', 'dialog');
    editor.setAttribute('aria-modal', 'true');
    editor.hidden = true;
    editor.addEventListener('keydown', event => {
      if(event.key === 'Escape') {
        event.preventDefault();
        requestClose();
      }
    });
    host.appendChild(editor);

    function rawValues() {
      const raw = {};
      Object.keys(controls).forEach(key => {
        raw[key] = controls[key].type === 'checkbox' ? controls[key].checked : controls[key].value;
      });
      return raw;
    }

    function dirty() {
      return !editor.hidden && initial !== JSON.stringify(rawValues());
    }

    function canLeave() {
      if(saving || testing) {
        notice.textContent = '正在保存或测试，请等待完成';
        return false;
      }
      return !dirty() || window.confirm('模型配置有未保存的修改，离开将放弃这些修改。是否继续？');
    }

    function closeForm() {
      const back = opener;
      editor.hidden = true;
      mask.hidden = true;
      editor.textContent = '';
      controls = {};
      editing = null;
      initial = '';
      opener = null;
      if(back && back.isConnected !== false)
        back.focus();
    }

    function requestClose() {
      if(canLeave())
        closeForm();
    }

    async function changed() {
      if(options.onSettings) {
        const me = await api.me();
        await options.onSettings(me.settings);
      }
    }

    function markError(error, formNotice) {
      const field = error.field || (error.details || {}).field ||
        (error.data && error.data.error && error.data.error.details || {}).field;
      if(controls[field]) {
        controls[field].setAttribute('aria-invalid', 'true');
        fieldErrors[field].textContent = error.message;
        controls[field].focus();
      }
      (formNotice || notice).textContent = error.status === 429 ? '已有测试在进行，请稍候' : error.message;
    }

    async function test(payload, output) {
      if(testing || saving)
        return;
      testing = true;
      testButtons.forEach(b => b.disabled = true);
      output.textContent = '正在测试连接…';
      try {
        const response = await api.testModelProfile(payload), r = response.result;
        output.textContent = r.passed ? '测试通过，用时 ' + r.latency_ms + ' 毫秒\n' + (r.sample_text || '') :
          ['测试失败', r.code || '', r.http_status ? 'HTTP ' + r.http_status : '', r.upstream_message || '']
            .filter(Boolean).join(' · ');
      }
      catch(error) {
        markError(error, output);
      }
      finally {
        testing = false;
        testButtons.forEach(b => b.disabled = false);
      }
    }

    async function load() {
      active = true;
      const token = ++serial;
      // 只在首次（列表为空）显示加载提示，刷新时不闪。
      if(!list.childElementCount)
        notice.textContent = '加载中…';
      try {
        const results = await Promise.all([api.listModels(), api.getSettings(),
          api.listAdminCategories ? api.listAdminCategories().catch(() => ({items: []})) : {items: []}]);
        if(!active || token !== serial)
          return;
        const config = results[1].settings || results[1];
        let mode = config.mode;
        if(!mode) {
          const response = await api.getStats();
          mode = ((response.stats || response).model || {}).mode;
        }
        if(!active || token !== serial)
          return;
        const setting = key => ((config.items || []).find(item => item.key === key) || {}).value;
        globals = {timeout: setting('timeout_seconds') || globals.timeout,
          concurrency: setting('max_concurrency') || globals.concurrency};
        mockText.textContent = mode === 'mock' ?
          '当前为模拟模式，识别不调用模型；测试连接会真实请求所填地址。' : '';
        mockHint.hidden = mode !== 'mock';
        const listing = results[0], categories = (results[2].items || []).filter(c => c.enabled !== false);
        renderPurpose(listing);
        renderList(listing.items || [], categories);
        notice.textContent = '';
      }
      catch(error) {
        if(active && token === serial)
          markError(error);
      }
    }

    function optionLabel(item) {
      return item.name + ' · ' + item.model + (item.external ? '（外部服务）' : '');
    }

    function paramsText(item) {
      return ['超时 ' + (item.timeout_seconds ? item.timeout_seconds + ' 秒' : '沿用全局 ' + globals.timeout + ' 秒'),
        '并发 ' + (item.max_concurrency ? Math.min(item.max_concurrency, globals.concurrency) :
          '沿用全局 ' + globals.concurrency)];
    }

    function purposeCard(kind, title, hint, select, item, extra) {
      const card = el('article', undefined, 'model-purpose-card model-purpose-' + kind);
      const heading = el('h3', undefined, 'model-purpose-title');
      heading.appendChild(el('i', undefined, 'model-dot'));
      heading.appendChild(el('span', title));
      card.appendChild(heading);
      card.appendChild(el('p', hint, 'model-purpose-hint'));
      card.appendChild(select);
      const meta = el('div', undefined, 'model-purpose-meta');
      // 卡片只标内网或外部服务；超时、并发在下方模型库表格中查看。
      if(item) {
        const tag = el('span', item.external ? '外部服务' : '内网',
          'model-tag ' + (item.external ? 'model-tag-external' : 'model-tag-internal'));
        tag.title = item.external ? '接口地址不在内网，材料图片会发到 ' + hostOf(item.base_url) : '接口地址在内网';
        meta.appendChild(tag);
      }
      card.appendChild(meta);
      if(extra)
        card.appendChild(el('p', extra, 'model-purpose-hint'));
      return card;
    }

    function modelSelect(testid, label, items, value, first) {
      const select = el('select', undefined, 'model-select');
      select.setAttribute('aria-label', label);
      select.setAttribute('data-testid', testid);
      if(first) {
        const option = el('option', first);
        option.value = '-1';
        select.appendChild(option);
      }
      items.forEach(item => {
        const option = el('option', optionLabel(item));
        option.value = String(item.id);
        select.appendChild(option);
      });
      select.value = String(value);
      return select;
    }

    function renderPurpose(listing) {
      purpose.textContent = '';
      const all = listing.items || [], current = all.find(item => item.active);
      // 版面分析服务只能用于复杂版面，不出现在识别模型、分类模型下拉里（契约修订 23）。
      const items = all.filter(item => item.protocol !== 'paddlex_layout');
      const services = all.filter(item => item.protocol === 'paddlex_layout');
      const classifyId = typeof listing.classify_model_id === 'number' ? listing.classify_model_id : -1;
      const recognize = modelSelect('recognize-model', '识别用模型', items, current ? current.id : 0);
      recognize.addEventListener('change', async () => {
        const chosen = items.find(item => item.id === Number(recognize.value));
        if(chosen.external && !window.confirm('当前模型地址为外部服务，材料图片会发送到 ' + hostOf(chosen.base_url) +
          '。确定使用？')) {
          recognize.value = String(current ? current.id : 0);
          return;
        }
        recognize.disabled = true;
        try {
          await api.activateModel(chosen.id);
          await changed();
          await load();
          notice.textContent = '已保存，立即生效';
        }
        catch(error) {
          markError(error);
          recognize.disabled = false;
          recognize.value = String(current ? current.id : 0);
        }
      });
      const recognizeCard = purposeCard('recognize', '识别模型', '逐页识别文字。材料类别单独指定了模型的，按类别走。',
        recognize, current);
      const classify = modelSelect('classify-model', '智能分类模型', items, classifyId,
        '跟随识别模型（当前：' + (current ? current.name : '未设置') + '）');
      const classifyItem = classifyId === -1 ? current : items.find(item => item.id === classifyId);
      classify.addEventListener('change', async () => {
        const id = Number(classify.value);
        const chosen = id === -1 ? current : items.find(item => item.id === id);
        if(chosen && chosen.external && current && !current.external &&
          !window.confirm('首页图片将发往外网。分类模型为「' + chosen.name + '」，确定保存？')) {
          classify.value = String(classifyId);
          return;
        }
        classify.disabled = true;
        try {
          await api.updateSettings({values: {classify_model_id: id}, reset: []});
          await load();
          notice.textContent = '已保存，立即生效';
        }
        catch(error) {
          markError(error);
          classify.disabled = false;
          classify.value = String(classifyId);
        }
      });
      classify.disabled = !!listing.classify_locked;
      const classifyCard = purposeCard('classify', '分类模型',
        '智能识别时看首页判断材料类别。须用通用视觉模型，PaddleOCR-VL 不能用于分类。',
        classify, classifyItem, listing.classify_locked ? '已由环境变量设定，界面不可修改。' : '');
      const layoutId = typeof listing.layout_model_id === 'number' ? listing.layout_model_id : -1;
      const layout = modelSelect('layout-model', '复杂版面服务', services, layoutId, '不启用');
      const layoutItem = services.find(item => item.id === layoutId);
      layout.addEventListener('change', async () => {
        const id = Number(layout.value);
        const chosen = services.find(item => item.id === id);
        if(chosen && chosen.external && !window.confirm('复杂版面材料的页图将发送到 ' + hostOf(chosen.base_url) +
          '。确定使用？')) {
          layout.value = String(layoutId);
          return;
        }
        layout.disabled = true;
        try {
          await api.updateSettings({values: {layout_model_id: id}, reset: []});
          await load();
          notice.textContent = '已保存，立即生效';
        }
        catch(error) {
          markError(error);
          layout.disabled = false;
          layout.value = String(layoutId);
        }
      });
      layout.disabled = !!listing.layout_locked;
      // 它是 PaddleOCR-VL 产线服务（版面检测与逐块识别一次完成），不是单独的模型，故称「复杂版面服务」。
      const layoutCard = purposeCard('layout', '复杂版面服务',
        'PaddleOCR-VL 产线，一次完成版面检测和逐块识别。开启复杂版面的材料走这里，不用上面的识别模型。不选即不启用。',
        layout, layoutItem, listing.layout_locked ? '已由环境变量设定，界面不可修改。' :
          services.length ? '' : '模型库中还没有版面分析服务，请先新增，协议选「PaddleOCR 版面分析服务」。');
      // 卡片顺序：分类模型、识别模型、复杂版面服务（与处理先后一致）。
      [classifyCard, recognizeCard, layoutCard].forEach(card => purpose.appendChild(card));
    }

    function renderList(items, categories) {
      list.textContent = '';
      testButtons.length = 0;
      count.textContent = '共 ' + items.length + ' 个';
      const table = el('div', undefined, 'model-table');
      table.setAttribute('role', 'table');
      const header = el('div', undefined, 'model-row model-row-head');
      header.setAttribute('role', 'row');
      ['名称', '模型名', '接口', '用途', '操作'].forEach(text => {
        const cell = el('span', text);
        cell.setAttribute('role', 'columnheader');
        header.appendChild(cell);
      });
      table.appendChild(header);
      items.forEach(item => table.appendChild(renderModel(item, categories)));
      list.appendChild(table);
    }

    function renderModel(item, categories) {
      const row = el('article', undefined, 'model-row model-card' + (item.active ? ' model-row-active' : ''));
      row.setAttribute('role', 'row');
      row.setAttribute('data-testid', 'model-card-' + item.id);
      const name = el('div', undefined, 'model-cell model-cell-name');
      name.appendChild(el('strong', item.name, 'model-name'));
      const custom = item.timeout_seconds || item.max_concurrency;
      name.appendChild(el('small', item.id === 0 ? '配置文件预置，不可删除' :
        custom ? paramsText(item).join(' · ') : '沿用全局参数', 'model-sub'));
      const output = el('pre', '', 'model-result model-card-result');
      output.setAttribute('role', 'status');
      name.appendChild(output);
      row.appendChild(name);
      row.appendChild(el('div', item.model, 'model-cell model-cell-model'));
      const where = el('div', undefined, 'model-cell model-cell-host');
      where.appendChild(el('span', hostOf(item.endpoint || item.base_url) || '未配置调用地址'));
      where.appendChild(el('span', item.external ? '外部服务' : '内网',
        'model-tag ' + (item.external ? 'model-tag-external' : 'model-tag-internal')));
      row.appendChild(where);
      const uses = el('div', undefined, 'model-cell model-cell-uses');
      if(item.active)
        uses.appendChild(el('span', '识别', 'model-tag model-tag-active'));
      if(item.classify)
        uses.appendChild(el('span', '分类', 'model-tag model-tag-classify'));
      if(item.layout)
        uses.appendChild(el('span', '复杂版面', 'model-tag model-tag-layout'));
      categories.filter(c => c.model_id === item.id).forEach(c => {
        uses.appendChild(el('span', '类别：' + c.name, 'model-tag model-tag-category'));
      });
      if(String(item.prompt || '').includes('<|grounding|>'))
        uses.appendChild(el('span', '带坐标定位', 'model-tag model-tag-ground'));
      if(!uses.children.length)
        uses.appendChild(el('span', '未使用', 'model-sub'));
      row.appendChild(uses);
      const actions = el('div', undefined, 'model-cell model-actions');
      const testButton = button('测试连接', () => test({id: item.id}, output), 'btn btn-sm');
      testButton.setAttribute('data-testid', 'model-test-' + item.id);
      testButton.disabled = testing;
      testButtons.push(testButton);
      actions.appendChild(testButton);
      const edit = button('编辑', () => openForm(item, edit), 'btn btn-sm');
      edit.setAttribute('data-testid', 'model-edit-' + item.id);
      actions.appendChild(edit);
      if(item.id !== 0) {
        const busy = item.active || item.classify || item.layout;
        const remove = button('删除', async () => {
          if(!window.confirm('确定删除模型「' + item.name + '」？'))
            return;
          remove.disabled = true;
          try {
            await api.deleteModel(item.id);
            if(editing && editing.id === item.id)
              closeForm();
            await load();
          }
          catch(error) {
            markError(error);
            remove.disabled = false;
          }
        }, 'btn btn-sm model-delete');
        remove.setAttribute('data-testid', 'model-delete-' + item.id);
        remove.disabled = !!busy;
        remove.title = item.active ? '正用于识别，请先更换识别模型' :
          item.classify ? '正用于分类，请先更换分类模型' :
            item.layout ? '正用于复杂版面，请先更换或停用' : '删除';
        actions.appendChild(remove);
      }
      row.appendChild(actions);
      return row;
    }

    function openForm(item, trigger) {
      if(!canLeave())
        return;
      closeForm();
      editing = item;
      opener = trigger || null;
      editor.hidden = false;
      mask.hidden = false;
      const builtin = item && item.id === 0;
      const defaults = item || {name: '', protocol: 'openai', base_url: '', model: '',
        prompt: core.DEFAULT_MODEL_PROMPT, max_tokens: 4096, temperature: 0, timeout_seconds: null,
        max_concurrency: null, extra_body: {}};
      const locked = item && item.locked || [];
      const top = el('div', undefined, 'model-drawer-head');
      const heading = el('h2', item ? '编辑模型 · ' + item.name : '新增模型');
      heading.id = 'model-drawer-title';
      editor.setAttribute('aria-labelledby', heading.id);
      top.appendChild(heading);
      const close = button('', requestClose, 'btn model-drawer-close');
      close.appendChild(icon('ti-x'));
      close.setAttribute('aria-label', '关闭');
      top.appendChild(close);
      editor.appendChild(top);
      const form = el('form', undefined, 'model-form');
      form.noValidate = true;
      form.setAttribute('data-testid', 'model-form');
      form.setAttribute('aria-label', '模型配置表单');
      editor.appendChild(form);
      const body = el('div', undefined, 'model-drawer-body');
      form.appendChild(body);
      const formNotice = el('p', '', 'setting-error');
      formNotice.setAttribute('role', 'alert');
      const endpoint = el('p', '', 'model-endpoint');
      endpoint.setAttribute('data-testid', 'model-endpoint');
      const warning = el('p', '', 'model-warning');
      warning.setAttribute('data-testid', 'model-external-warning');

      function updateAddress() {
        endpoint.textContent = '实际调用地址：' + (core.modelEndpoint(controls.base_url.value,
          builtin ? 'openai' : controls.protocol.value, item && item.id) || '未配置');
        warning.textContent = core.isExternalModel(controls.base_url.value) ? '材料图片会发送到该外部服务' : '';
      }

      function group(title) {
        body.appendChild(el('h3', title, 'model-group'));
        const grid = el('div', undefined, 'model-grid');
        body.appendChild(grid);
        return grid;
      }

      function field(parent, key, label, type, value, help, wide) {
        const row = el('label', undefined, 'v2Field' + (wide ? ' model-wide' : ''));
        row.appendChild(el('span', label));
        const control = el(type === 'textarea' ? 'textarea' : type === 'select' ? 'select' : 'input');
        if(type !== 'textarea' && type !== 'select')
          control.type = type || 'text';
        if(type === 'select')
          control.className = 'model-select';
        control.name = key;
        control.setAttribute('data-testid', 'model-field-' + key);
        control.value = value == null ? '' : String(value);
        controls[key] = control;
        const isLocked = locked.includes(key) || (key === 'base_url' && locked.includes('api_url'));
        if(isLocked) {
          control.readOnly = true;
          row.appendChild(el('small', '由环境变量锁定（只读）', 'v2Muted'));
        }
        row.appendChild(control);
        if(help)
          row.appendChild(el('small', help, 'model-help'));
        const issue = el('small', '', 'setting-error');
        issue.setAttribute('role', 'alert');
        fieldErrors[key] = issue;
        row.appendChild(issue);
        parent.appendChild(row);
        rows[key] = row;
        control.addEventListener('input', () => {
          issue.textContent = '';
          control.setAttribute('aria-invalid', 'false');
          updateAddress();
        });
        return control;
      }

      const rows = {};
      const layoutNote = el('p', '版面分析服务只收页图，不用提示词、输出上限和温度；超时建议 120 秒以上。',
        'model-help model-wide');

      // 契约修订 23：版面分析服务隐藏对它无意义的参数。
      function syncProtocol() {
        const layout = !!controls.protocol && controls.protocol.value === 'paddlex_layout';
        ['prompt', 'max_tokens', 'temperature'].forEach(k => {
          if(rows[k])
            rows[k].hidden = layout;
        });
        layoutNote.hidden = !layout;
      }

      const basic = group('基本');
      let preset;
      const presetHint = el('small', '', 'model-help');
      if(!item) {
        preset = el('select', undefined, 'model-select');
        preset.setAttribute('aria-label', '服务商预设');
        preset.setAttribute('data-testid', 'model-preset');
        core.MODEL_PRESETS.forEach((p, i) => {
          const option = el('option', p.label);
          option.value = String(i);
          preset.appendChild(option);
        });
        const label = el('label', undefined, 'v2Field model-wide');
        label.appendChild(el('span', '服务商预设'));
        label.appendChild(preset);
        label.appendChild(presetHint);
        label.appendChild(el('small', '模型名称以服务商当前文档为准，可直接修改。', 'model-help'));
        basic.appendChild(label);
      }
      if(!builtin) {
        field(basic, 'name', '名称', 'text', defaults.name);
        const protocol = field(basic, 'protocol', '协议', 'select', defaults.protocol);
        [['openai', 'OpenAI 兼容'], ['anthropic', 'Anthropic'], ['paddlex_layout', 'PaddleOCR 版面分析服务']].forEach(pair => {
          const option = el('option', pair[1]);
          option.value = pair[0];
          protocol.appendChild(option);
        });
        protocol.value = defaults.protocol;
        protocol.addEventListener('change', () => {
          updateAddress();
          syncProtocol();
        });
      }
      field(basic, 'base_url', '接口地址', 'text', defaults.base_url);
      field(basic, 'model', '模型名称', 'text', defaults.model);
      const keyRow = el('div', undefined, 'model-wide model-key-row');
      basic.appendChild(keyRow);
      const key = field(keyRow, 'api_key', item ? '密钥（留空表示不改）' : '密钥', 'password', '');
      key.autocomplete = 'new-password';
      key.placeholder = item && item.key_configured ? '已配置' : '未配置';
      keyRow.appendChild(button('显示', function() {
        key.type = key.type === 'password' ? 'text' : 'password';
        this.textContent = key.type === 'password' ? '显示' : '隐藏';
      }, 'btn model-key-toggle'));
      if(item) {
        const clear = field(basic, 'clear_key', '清除密钥', 'checkbox', '');
        clear.checked = false;
        clear.setAttribute('data-testid', 'model-clear-key');
        clear.disabled = key.readOnly;
      }
      const params = group('调用参数');
      params.appendChild(layoutNote);
      field(params, 'prompt', '提示词', 'textarea', defaults.prompt, '只用于识别；分类时使用系统内置的分类提示词。', true);
      field(params, 'max_tokens', '输出上限（token）', 'number', defaults.max_tokens);
      if(!builtin) {
        const temperature = field(params, 'temperature', '温度', 'number', defaults.temperature, '留空表示不发送');
        temperature.step = 'any';
      }
      const timeout = field(params, 'timeout_seconds', '超时（秒）', 'number', defaults.timeout_seconds,
        '留空沿用全局 ' + globals.timeout + ' 秒');
      timeout.placeholder = String(globals.timeout);
      const concurrency = field(params, 'max_concurrency', '并发上限', 'number', defaults.max_concurrency,
        '留空沿用全局 ' + globals.concurrency + '；不超过全局值');
      concurrency.placeholder = String(globals.concurrency);
      if(!builtin) {
        const advanced = el('details', undefined, 'model-advanced');
        advanced.appendChild(el('summary', '高级：附加请求头、附加请求体'));
        body.appendChild(advanced);
        field(advanced, 'extra_headers', '附加请求头（JSON，留空表示不改，{} 表示清空）', 'textarea', '');
        advanced.appendChild(el('p', '已有请求头：' + ((defaults.extra_header_names || []).join('、') || '无'),
          'v2Muted'));
        field(advanced, 'extra_body', '附加请求体（JSON）', 'textarea', JSON.stringify(defaults.extra_body || {}, null, 2));
      }
      const foot = el('div', undefined, 'model-drawer-foot');
      foot.appendChild(endpoint);
      foot.appendChild(warning);
      foot.appendChild(formNotice);
      const output = el('pre', '', 'model-result');
      output.setAttribute('role', 'status');
      output.setAttribute('data-testid', 'model-result');
      foot.appendChild(output);
      const testButton = button('测试连接', async () => {
        try {
          const values = core.validateModel(rawValues(), editing);
          await test(item ? {id: item.id, values} : {values}, output);
        }
        catch(error) {
          markError(error, formNotice);
        }
      }, 'btn model-test-btn');
      testButton.setAttribute('data-testid', 'model-test');
      testButtons.push(testButton);
      const actions = el('div', undefined, 'model-actions');
      actions.appendChild(testButton);
      actions.appendChild(button('取消', requestClose));
      const save = el('button', '保存', 'btn primary');
      save.type = 'submit';
      save.setAttribute('data-testid', 'model-save');
      actions.appendChild(save);
      foot.appendChild(actions);
      form.appendChild(foot);
      form.addEventListener('submit', async event => {
        event.preventDefault();
        if(saving || testing)
          return;
        try {
          const values = core.validateModel(rawValues(), editing);
          saving = true;
          save.disabled = true;
          if(item)
            await api.updateModel(item.id, values);
          else
            await api.createModel(values);
          saving = false;
          closeForm();
          await changed();
          await load();
          notice.textContent = '模型已保存';
        }
        catch(error) {
          markError(error, formNotice);
        }
        finally {
          saving = false;
          save.disabled = false;
        }
      });
      if(preset) {
        const applyPreset = () => {
          const p = core.MODEL_PRESETS[Number(preset.value)];
          ['protocol', 'base_url', 'model', 'prompt'].forEach(k => controls[k].value = p[k]);
          controls.name.value = p.label;
          controls.base_url.placeholder = p.description;
          presetHint.textContent = p.description;
          updateAddress();
        };
        preset.value = '0';
        preset.addEventListener('change', () => {
          applyPreset();
          syncProtocol();
        });
        applyPreset();
      }
      updateAddress();
      syncProtocol();
      initial = JSON.stringify(rawValues());
      const first = controls.name || controls.base_url;
      first.focus();
    }

    return {
      load,
      dirty,
      canLeave,
      hide: () => {
        active = false;
        serial++;
        opener = null;
        closeForm();
      }
    };
  }
  return {mount};
});
