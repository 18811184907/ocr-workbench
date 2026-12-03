(function(root, factory) {
  'use strict';
  if(typeof module === 'object' && module.exports)
    module.exports = factory(require('./management-common.js'));
  else
    root.OCRManagementCategories = factory(root.OCRManagementCommon);
})(typeof globalThis !== 'undefined' ? globalThis : this, function(common) {
  'use strict';
  const {el, button} = common;

  // 表单控件 → 接口参数；模型选空串表示跟随当前启用模型。
  // 不用 form.name 取控件：HTMLFormElement.name 是表单自身的属性。
  function formValues(form) {
    const model = form.model.value;
    return {
      name: form.name.value.trim(),
      description: form.description.value,
      model_id: model === '' ? null : Number(model),
      prompt: form.prompt.value,
      enabled: form.enabled.checked,
      layout_mode: !!(form.layout && form.layout.checked),
      sort: Number(form.sort.value) || 0
    };
  }

  function mount(host, options) {
    const api = options.api;
    let items = [], models = [], editing = null, serial = 0;
    const head = el('div', undefined, 'v2PaneHead'), headText = el('div', undefined, 'v2PaneTitle');
    headText.appendChild(el('h2', '材料类别'));
    headText.appendChild(el('p', '每类可指定识别模型和专用提示词；上传时选了该类别的材料按此识别。', 'v2PaneDesc'));
    head.appendChild(headText);
    const add = button('新增类别', () => open(null), 'btn primary');
    add.setAttribute('data-testid', 'category-add');
    head.appendChild(add);
    host.appendChild(head);
    const status = el('p', '', 'v2Status category-status');
    status.setAttribute('role', 'status');
    host.appendChild(status);

    const layout = el('div', undefined, 'category-layout');
    host.appendChild(layout);
    const list = el('div', undefined, 'table-card management-table category-list');
    const tableNode = el('table', undefined, 'v2Table'), thead = el('thead'), headRow = el('tr');
    ['类别', '说明', '识别方式', '启用', '操作'].forEach(text => headRow.appendChild(el('th', text)));
    thead.appendChild(headRow);
    const body = el('tbody');
    body.setAttribute('data-testid', 'category-table');
    tableNode.appendChild(thead);
    tableNode.appendChild(body);
    list.appendChild(tableNode);
    layout.appendChild(list);

    const form = el('form', undefined, 'category-form');
    form.hidden = true;
    form.setAttribute('data-testid', 'category-form');
    form.noValidate = true;
    const formTitle = el('h3', '新增类别');
    form.appendChild(formTitle);
    function field(label, node, hint) {
      const wrap = el('label', undefined, 'v2Field');
      wrap.appendChild(el('span', label));
      wrap.appendChild(node);
      if(hint)
        wrap.appendChild(el('small', hint, 'category-hint'));
      form.appendChild(wrap);
      return node;
    }
    const name = field('名称', el('input'));
    name.name = 'category_name';
    name.maxLength = 50;
    const description = field('说明', el('textarea'), '写清这类材料长什么样、有哪些标志性内容、和相近类别怎么区分。');
    description.name = 'category_description';
    description.maxLength = 2000;
    description.rows = 5;
    const model = field('识别模型', el('select'));
    model.name = 'category_model';
    const prompt = field('专用提示词（选填）', el('textarea'), '留空则使用所选模型自己的提示词。');
    prompt.name = 'category_prompt';
    prompt.maxLength = 2000;
    prompt.rows = 3;
    const sort = field('排序', el('input'), '数字小的排前面。');
    sort.name = 'category_sort';
    sort.type = 'number';
    // 契约修订 23：复杂类别默认先做版面分析再识别；上传时经办人可对单份材料改。
    const layoutWrap = el('label', undefined, 'category-check');
    const layoutMode = el('input');
    layoutMode.type = 'checkbox';
    layoutMode.name = 'category_layout';
    layoutMode.setAttribute('data-testid', 'category-layout');
    layoutWrap.appendChild(layoutMode);
    layoutWrap.appendChild(el('span', '复杂版面：默认先做版面分析再识别（表格多、多栏、表单类材料）'));
    form.appendChild(layoutWrap);
    const enabledWrap = el('label', undefined, 'category-check');
    const enabled = el('input');
    enabled.type = 'checkbox';
    enabled.name = 'category_enabled';
    enabledWrap.appendChild(enabled);
    enabledWrap.appendChild(el('span', '启用'));
    form.appendChild(enabledWrap);
    const actions = el('div', undefined, 'category-actions');
    const cancel = button('取消', close, 'btn');
    const save = button('保存', submit, 'btn primary');
    save.setAttribute('data-testid', 'category-save');
    actions.appendChild(cancel);
    actions.appendChild(save);
    form.appendChild(actions);
    form.addEventListener('submit', event => {
      event.preventDefault();
      submit();
    });
    layout.appendChild(form);

    function fillModels(selected) {
      model.textContent = '';
      const follow = el('option', '跟随当前启用模型');
      follow.value = '';
      model.appendChild(follow);
      models.filter(item => item.protocol !== 'paddlex_layout').forEach(item => {
        const option = el('option', item.name + (item.active ? '（当前启用）' : ''));
        option.value = String(item.id);
        model.appendChild(option);
      });
      model.value = selected === null || selected === undefined ? '' : String(selected);
    }

    function open(item) {
      editing = item;
      formTitle.textContent = item ? '编辑：' + item.name : '新增类别';
      name.value = item ? item.name : '';
      description.value = item ? item.description : '';
      prompt.value = item ? item.prompt : '';
      sort.value = String(item ? item.sort : (items.length ? items[items.length - 1].sort + 1 : 0));
      enabled.checked = item ? item.enabled : true;
      layoutMode.checked = !!(item && item.layout_mode);
      fillModels(item ? item.model_id : null);
      form.hidden = false;
      name.focus();
    }

    function close() {
      editing = null;
      form.hidden = true;
    }

    async function submit() {
      const values = formValues({name, description, model, prompt, enabled, sort, layout: layoutMode});
      if(!values.name) {
        status.textContent = '请填写类别名称';
        name.focus();
        return;
      }
      save.disabled = true;
      try {
        if(editing)
          await api.updateCategory(editing.id, values);
        else
          await api.createCategory(values);
        status.textContent = '已保存类别「' + values.name + '」';
        close();
        await load();
      }
      catch(error) {
        status.textContent = error.code === 'DUPLICATE_NAME' ? '类别名称已存在' : (error.message || '保存失败，请重试');
      }
      finally {
        save.disabled = false;
      }
    }

    function render() {
      body.textContent = '';
      if(!items.length) {
        const row = el('tr'), cell = el('td', '还没有类别。新增后，经办人上传时可选择类别，系统按类别选模型识别。', 'muted');
        cell.colSpan = 5;
        row.appendChild(cell);
        body.appendChild(row);
        return;
      }
      items.forEach(item => {
        const row = el('tr');
        row.appendChild(el('td', item.name, 'category-name'));
        const desc = el('td', item.description || '—', 'category-desc');
        desc.title = item.description;
        row.appendChild(desc);
        const how = el('td');
        how.appendChild(el('span', item.model_id === null ? '跟随当前启用模型' : (item.model_name || '模型已删除')));
        if(item.layout_mode)
          how.appendChild(el('span', '复杂版面', 'category-tag-layout'));
        row.appendChild(how);
        row.appendChild(el('td', item.enabled ? '启用' : '停用', item.enabled ? '' : 'muted'));
        const ops = el('td', undefined, 'category-ops');
        ops.appendChild(button('编辑', () => open(item), 'btn link'));
        const remove = button('删除', async () => {
          if(!window.confirm('确定删除类别「' + item.name + '」？已上传材料的类别文字保留，但不再按该类别选模型。'))
            return;
          remove.disabled = true;
          try {
            await api.deleteCategory(item.id);
            if(editing && editing.id === item.id)
              close();
            await load();
          }
          catch(error) {
            status.textContent = error.message || '删除失败，请重试';
            remove.disabled = false;
          }
        }, 'btn link danger');
        ops.appendChild(remove);
        row.appendChild(ops);
        body.appendChild(row);
      });
    }

    async function load() {
      const mine = ++serial;
      const results = await Promise.all([api.listAdminCategories(), api.listModels()]);
      if(mine !== serial)
        return;
      items = results[0].items || [];
      models = results[1].items || [];
      render();
    }

    return {
      load: load,
      hide: close
    };
  }

  return {
    mount: mount,
    formValues: formValues
  };
});
