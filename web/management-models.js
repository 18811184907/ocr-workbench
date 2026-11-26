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

  function iconButton(name, label, handler, cls) {
    const node = button('', handler, 'btn model-icon-btn' + (cls ? ' ' + cls : ''));
    node.appendChild(icon(name));
    node.setAttribute('aria-label', label);
    node.title = label;
    return node;
  }

  function mount(host, options) {
    const api = options.api, core = options.core;
    let serial = 0, editing = null, initial = '', controls = {}, fieldErrors = {};
    let testing = false, saving = false, active = true;
    const testButtons = [];
    const head = el('div', undefined, 'v2PaneHead'), headText = el('div', undefined, 'v2PaneTitle');
    headText.appendChild(el('h2', '模型配置'));
    headText.appendChild(el('p', '模型须支持图片输入。识别并发、超时、重试在运行参数中设置。', 'v2PaneDesc'));
    head.appendChild(headText);
    const add = button('', () => openForm(null), 'btn primary');
    add.appendChild(icon('ti-plus'));
    add.appendChild(el('span', '新增模型'));
    add.setAttribute('data-testid', 'model-add');
    head.appendChild(add);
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
    const list = el('div', undefined, 'model-list');
    list.setAttribute('data-testid', 'model-list');
    host.appendChild(list);
    const editor = el('section', undefined, 'model-editor card');
    editor.hidden = true;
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
      editor.hidden = true;
      editor.textContent = '';
      controls = {};
      editing = null;
      initial = '';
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
          ['测试失败', r.code || '', r.http_status ? 'HTTP ' + r.http_status : '', r.upstream_message || ''].filter(Boolean).join(' · ');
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
      notice.textContent = '加载中…';
      try {
        const results = await Promise.all([api.listModels(), api.getSettings()]);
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
        mockText.textContent = mode === 'mock' ?
          '当前为模拟模式，识别不调用模型；测试连接会真实请求所填地址。' : '';
        mockHint.hidden = mode !== 'mock';
        renderList(results[0].items || []);
        notice.textContent = '';
      }
      catch(error) {
        if(active && token === serial)
          markError(error);
      }
    }

    // 当前使用的模型单独一张突出卡片，其余模型列在一张清单卡片里。
    function renderList(items) {
      list.textContent = '';
      testButtons.length = 0;
      const current = items.filter(item => item.active), others = items.filter(item => !item.active);
      if(current.length) {
        const section = el('section', undefined, 'model-current');
        section.setAttribute('aria-label', '当前使用');
        current.forEach(item => section.appendChild(renderModel(item, true)));
        list.appendChild(section);
      }
      if(others.length) {
        const section = el('section', undefined, 'model-others');
        section.setAttribute('aria-label', '其他模型');
        section.appendChild(el('h3', '其他模型', 'model-others-head'));
        others.forEach(item => section.appendChild(renderModel(item, false)));
        list.appendChild(section);
      }
    }

    function protocolName(item) {
      return item.protocol === 'anthropic' ? 'Anthropic' : 'OpenAI 兼容';
    }

    function renderModel(item, isCurrent) {
      const card = el('article', undefined, isCurrent ? 'model-card model-current-card' : 'model-card model-row');
      card.setAttribute('data-testid', 'model-card-' + item.id);
      const body = el('div', undefined, 'model-card-body');
      const title = el('div', undefined, 'model-card-title');
      title.appendChild(el(isCurrent ? 'h2' : 'h4', item.name, 'model-name'));
      if(item.active) {
        const badge = el('span', undefined, 'model-tag model-tag-active');
        badge.appendChild(el('i', undefined, 'model-dot'));
        badge.appendChild(el('span', '当前使用'));
        title.appendChild(badge);
      }
      if(String(item.prompt || '').includes('<|grounding|>'))
        title.appendChild(el('span', '带坐标定位', 'model-tag model-tag-ground'));
      if(item.external)
        title.appendChild(el('span', '外部服务', 'model-tag model-tag-external'));
      body.appendChild(title);
      const key = item.key_configured ? '已配置' : '未配置', endpoint = item.endpoint || '未配置调用地址';
      const meta = el('div', undefined, 'model-meta');
      if(isCurrent)
        ['协议 ' + protocolName(item), '模型 ' + item.model, '密钥 ' + key, endpoint].forEach(text => {
          meta.appendChild(el('span', text));
        });
      else
        meta.textContent = [protocolName(item), item.model, '密钥' + key, endpoint].join(' · ');
      body.appendChild(meta);
      const output = el('pre', '', 'model-result model-card-result');
      output.setAttribute('role', 'status');
      body.appendChild(output);
      if(isCurrent) {
        const mark = el('div', undefined, 'model-current-icon');
        mark.appendChild(icon('ti-cpu'));
        card.appendChild(mark);
      }
      card.appendChild(body);
      const actions = el('div', undefined, 'model-actions');
      const runTest = () => test({id: item.id}, output);
      const testButton = isCurrent ? button('测试连接', runTest) : iconButton('ti-plug-connected', '测试连接', runTest);
      testButton.setAttribute('data-testid', 'model-test-' + item.id);
      testButton.disabled = testing;
      testButtons.push(testButton);
      const edit = isCurrent ? button('编辑', () => openForm(item)) : iconButton('ti-edit', '编辑', () => openForm(item));
      edit.setAttribute('data-testid', 'model-edit-' + item.id);
      if(!item.active) {
        const activate = button('设为当前', async () => {
          if(item.external) {
            const hostName = new URL(item.base_url).host;
            if(!window.confirm('当前模型地址为外部服务，材料图片会发送到 ' + hostName + '。确定使用？'))
              return;
          }
          activate.disabled = true;
          try {
            await api.activateModel(item.id);
            await changed();
            await load();
          }
          catch(error) {
            markError(error);
          }
          finally {
            activate.disabled = !!item.active;
          }
        }, 'btn model-activate');
        activate.setAttribute('data-testid', 'model-activate-' + item.id);
        actions.appendChild(activate);
      }
      actions.appendChild(testButton);
      actions.appendChild(edit);
      if(item.id !== 0) {
        const remove = iconButton('ti-trash', '删除', async () => {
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
          }
          finally {
            remove.disabled = !!item.active;
          }
        }, 'model-delete');
        remove.setAttribute('data-testid', 'model-delete-' + item.id);
        remove.disabled = !!item.active;
        remove.title = item.active ? '当前使用中的模型不能删除，请先切换模型' : '删除';
        actions.appendChild(remove);
      }
      card.appendChild(actions);
      return card;
    }

    function openForm(item) {
      if(!canLeave())
        return;
      closeForm();
      editing = item;
      editor.hidden = false;
      const builtin = item && item.id === 0;
      const defaults = item || {name: '', protocol: 'openai', base_url: '', model: '',
        prompt: core.DEFAULT_MODEL_PROMPT, max_tokens: 4096, temperature: 0, extra_body: {}};
      const locked = item && item.locked || [];
      editor.appendChild(el('h2', item ? '编辑' + item.name : '新增模型'));
      const form = el('form', undefined, 'model-form');
      form.noValidate = true;
      form.setAttribute('data-testid', 'model-form');
      form.setAttribute('aria-label', '模型配置表单');
      editor.appendChild(form);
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

      function field(parent, key, label, type, value) {
        const row = el('label', undefined, 'v2Field');
        row.appendChild(el('span', label));
        const control = el(type === 'textarea' ? 'textarea' : type === 'select' ? 'select' : 'input');
        if(type !== 'textarea' && type !== 'select')
          control.type = type || 'text';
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
        const issue = el('small', '', 'setting-error');
        issue.setAttribute('role', 'alert');
        fieldErrors[key] = issue;
        row.appendChild(issue);
        parent.appendChild(row);
        control.addEventListener('input', () => {
          issue.textContent = '';
          control.setAttribute('aria-invalid', 'false');
          updateAddress();
        });
        return control;
      }

      let preset;
      const presetHint = el('p', '', 'v2Muted');
      if(!item) {
        preset = el('select');
        preset.setAttribute('aria-label', '服务商预设');
        preset.setAttribute('data-testid', 'model-preset');
        core.MODEL_PRESETS.forEach((p, i) => {
          const option = el('option', p.label);
          option.value = String(i);
          preset.appendChild(option);
        });
        const label = el('label', '服务商预设', 'v2Field');
        label.appendChild(preset);
        form.appendChild(label);
        form.appendChild(presetHint);
        form.appendChild(el('p', '模型名称以服务商当前文档为准，可直接修改。', 'v2Muted'));
      }
      if(!builtin) {
        field(form, 'name', '名称', 'text', defaults.name);
        const protocol = field(form, 'protocol', '协议', 'select', defaults.protocol);
        [['openai', 'OpenAI 兼容'], ['anthropic', 'Anthropic']].forEach(pair => {
          const option = el('option', pair[1]);
          option.value = pair[0];
          protocol.appendChild(option);
        });
        protocol.value = defaults.protocol;
        protocol.addEventListener('change', updateAddress);
      }
      field(form, 'base_url', '接口地址', 'text', defaults.base_url);
      field(form, 'model', '模型名称', 'text', defaults.model);
      const key = field(form, 'api_key', item ? '密钥（留空表示不改）' : '密钥', 'password', '');
      key.autocomplete = 'new-password';
      key.placeholder = item && item.key_configured ? '已配置' : '未配置';
      form.appendChild(button('显示密钥', function() {
        key.type = key.type === 'password' ? 'text' : 'password';
        this.textContent = key.type === 'password' ? '显示密钥' : '隐藏密钥';
      }, 'btn model-key-toggle'));
      if(item) {
        const clear = field(form, 'clear_key', '清除密钥', 'checkbox', '');
        clear.checked = false;
        clear.setAttribute('data-testid', 'model-clear-key');
        clear.disabled = key.readOnly;
      }
      field(form, 'prompt', '提示词', 'textarea', defaults.prompt);
      const advanced = el('details', undefined, 'model-advanced');
      advanced.appendChild(el('summary', '高级'));
      form.appendChild(advanced);
      field(advanced, 'max_tokens', '输出上限', 'number', defaults.max_tokens);
      if(!builtin) {
        const temperature = field(advanced, 'temperature', '温度（留空表示不发送）', 'number', defaults.temperature);
        temperature.step = 'any';
        field(advanced, 'extra_headers', '附加请求头（JSON，留空表示不改，{} 表示清空）', 'textarea', '');
        advanced.appendChild(el('p', '已有请求头：' + ((defaults.extra_header_names || []).join('、') || '无'), 'v2Muted'));
        field(advanced, 'extra_body', '附加请求体（JSON）', 'textarea', JSON.stringify(defaults.extra_body || {}, null, 2));
      }
      form.appendChild(endpoint);
      form.appendChild(warning);
      form.appendChild(formNotice);
      const output = el('pre', '', 'model-result');
      output.setAttribute('role', 'status');
      output.setAttribute('data-testid', 'model-result');
      const testButton = button('测试连接', async () => {
        try {
          const values = core.validateModel(rawValues(), editing);
          await test(item ? {id: item.id, values} : {values}, output);
        }
        catch(error) {
          markError(error, formNotice);
        }
      });
      testButton.setAttribute('data-testid', 'model-test');
      testButtons.push(testButton);
      const actions = el('div', undefined, 'model-actions');
      actions.appendChild(testButton);
      const save = el('button', '保存模型', 'btn primary');
      save.type = 'submit';
      save.setAttribute('data-testid', 'model-save');
      actions.appendChild(save);
      actions.appendChild(button('取消', () => {
        if(canLeave())
          closeForm();
      }));
      form.appendChild(actions);
      form.appendChild(output);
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
        preset.addEventListener('change', applyPreset);
        applyPreset();
      }
      updateAddress();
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
        closeForm();
      }
    };
  }
  return {mount};
});
