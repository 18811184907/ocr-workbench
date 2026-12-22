(function(root, factory) {
  'use strict';
  if(typeof module === 'object' && module.exports)
    module.exports = factory(require('./management-common.js'));
  else
    root.OCRManagementCategories = factory(root.OCRManagementCommon);
})(typeof globalThis !== 'undefined' ? globalThis : this, function(common) {
  'use strict';
  const {el, button} = common;
  // 与首页类别卡片同一套图标（web/upload.js）。
  const ICONS = {certificate: 'id-badge-2', bank_statement: 'building-bank', voucher: 'receipt',
    financial_statement: 'report-money', contract: 'license', trade_document: 'ship',
    business_form: 'forms', general_document: 'file-text', other: 'files'};

  function icon(name) {
    const node = el('i', undefined, 'ti ti-' + name);
    node.setAttribute('aria-hidden', 'true');
    return node;
  }

  // 表单控件 → 接口参数；模型选空串表示跟随当前启用模型。
  // 不用 form.name 取控件：HTMLFormElement.name 是表单自身的属性。
  function formValues(form) {
    const model = form.model.value;
    const values = {
      name: form.name.value.trim(),
      description: form.description.value,
      model_id: model === '' ? null : Number(model),
      prompt: form.prompt.value,
      enabled: form.enabled.checked,
      layout_mode: !!(form.layout && form.layout.checked),
      sort: Number(form.sort.value) || 0
    };
    // 契约修订 24：编码与复杂版面服务。
    if(form.code)
      values.code = form.code.value.trim();
    if(form.compareModel)
      values.compare_model_id = form.compareModel.value === '' ? null : Number(form.compareModel.value);
    if(form.layoutModel)
      values.layout_model_id = form.layoutModel.value === '' ? null : Number(form.layoutModel.value);
    return values;
  }

  function mount(host, options) {
    const api = options.api;
    let items = [], models = [], editing = null, serial = 0;
    const head = el('div', undefined, 'v2PaneHead'), headText = el('div', undefined, 'v2PaneTitle');
    headText.appendChild(el('h2', '材料类别'));
    headText.appendChild(el('p', '每类独立配置识别模型、提示词和版面分析；智能识别分类后或上传时手动指定的材料按此识别。' +
      '配置修改只影响之后提交的材料。', 'v2PaneDesc'));
    head.appendChild(headText);
    host.appendChild(head);
    const add = button('', () => open(null), 'btn primary admin-head-btn');
    add.appendChild(icon('plus'));
    add.appendChild(el('span', '新增类别'));
    add.setAttribute('data-testid', 'category-add');
    const status = el('p', '', 'v2Status category-status');
    status.setAttribute('role', 'status');
    host.appendChild(status);

    const layout = el('div', undefined, 'category-layout');
    host.appendChild(layout);
    // 2026-12-04 美化：类别列表卡片（标题行带「新增类别」），表单只在新增/编辑时显示在右侧。
    const card = el('section', undefined, 'admin-card category-card'), cardHead = el('div', undefined, 'admin-card-head');
    const cardTitle = el('div', undefined, 'admin-card-title'), count = el('span', '', 'admin-card-note');
    cardTitle.appendChild(el('h3', '类别列表'));
    cardTitle.appendChild(count);
    cardHead.appendChild(cardTitle);
    cardHead.appendChild(add);
    card.appendChild(cardHead);
    const list = el('div', undefined, 'table-card management-table category-list');
    const tableNode = el('table', undefined, 'v2Table category-table'), thead = el('thead'), headRow = el('tr');
    ['材料类别', '识别模型', '版面分析', '状态', '操作'].forEach(text => headRow.appendChild(el('th', text)));
    thead.appendChild(headRow);
    const body = el('tbody');
    body.setAttribute('data-testid', 'category-table');
    tableNode.appendChild(thead);
    tableNode.appendChild(body);
    list.appendChild(tableNode);
    card.appendChild(list);
    layout.appendChild(card);

    const form = el('form', undefined, 'category-form');
    form.hidden = true;
    form.setAttribute('data-testid', 'category-form');
    form.noValidate = true;
    const formHead = el('div', undefined, 'category-form-head'), formTitle = el('h3', '新增类别');
    formHead.appendChild(formTitle);
    const closeForm = button('', () => close(), 'btn category-form-close');
    closeForm.appendChild(icon('x'));
    closeForm.setAttribute('aria-label', '关闭');
    formHead.appendChild(closeForm);
    form.appendChild(formHead);
    function field(label, node, hint) {
      const wrap = el('label', undefined, 'v2Field');
      wrap.appendChild(el('span', label));
      wrap.appendChild(node);
      if(hint)
        wrap.appendChild(el('small', hint, 'category-hint'));
      form.appendChild(wrap);
      node.fieldWrap = wrap;
      return node;
    }
    const name = field('名称', el('input'));
    name.name = 'category_name';
    name.maxLength = 50;
    const code = field('编码', el('input'), '小写字母开头，可含数字、下划线、短横线，最长 32 位；唯一，供系统和对外接口指定类别。');
    code.name = 'category_code';
    code.maxLength = 32;
    code.setAttribute('data-testid', 'category-code');
    const description = field('说明', el('textarea'), '写清这类材料长什么样、有哪些标志性内容、和相近类别怎么区分。');
    description.name = 'category_description';
    description.maxLength = 2000;
    description.rows = 5;
    const model = field('识别模型', el('select'));
    model.name = 'category_model';
    const compareModel = field('交叉比对模型', el('select'), '每页多识别一次，耗时约增加一倍');
    compareModel.name = 'category_compare_model';
    const prompt = field('识别提示词（选填）', el('textarea'),
      '留空则使用所选模型自己的提示词。默认模型 PaddleOCR-VL 只认「OCR:」指令，请留空；通用视觉模型可填入本类建议提示词。');
    prompt.name = 'category_prompt';
    prompt.maxLength = 2000;
    prompt.rows = 4;
    const suggest = button('填入本类建议提示词', () => {
      if(editing && editing.suggested_prompt)
        prompt.value = editing.suggested_prompt;
    }, 'btn link');
    suggest.setAttribute('data-testid', 'category-suggest');
    form.appendChild(suggest);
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
    layoutWrap.appendChild(el('span', '版面分析：先做版面分析再识别（表格多、多栏的材料）'));
    form.appendChild(layoutWrap);
    const layoutModel = field('复杂版面服务', el('select'), '留空则用「模型配置」页所选的复杂版面服务。');
    layoutModel.name = 'category_layout_model';
    layoutModel.setAttribute('data-testid', 'category-layout-model');
    const layoutModelField = layoutModel.fieldWrap;
    function syncLayout() {
      layoutModelField.hidden = !layoutMode.checked;
    }
    layoutMode.addEventListener('change', syncLayout);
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

    function fillModels(model, selected, placeholder) {
      model.textContent = '';
      const follow = el('option', placeholder);
      follow.value = '';
      model.appendChild(follow);
      models.filter(item => item.protocol !== 'paddlex_layout').forEach(item => {
        const option = el('option', item.name + (item.active ? '（当前启用）' : ''));
        option.value = String(item.id);
        model.appendChild(option);
      });
      model.value = selected === null || selected === undefined ? '' : String(selected);
    }

    function fillLayoutModels(selected) {
      layoutModel.textContent = '';
      const follow = el('option', '默认（模型配置页所选）');
      follow.value = '';
      layoutModel.appendChild(follow);
      models.filter(item => item.protocol === 'paddlex_layout').forEach(item => {
        const option = el('option', item.name);
        option.value = String(item.id);
        layoutModel.appendChild(option);
      });
      layoutModel.value = selected === null || selected === undefined ? '' : String(selected);
    }

    function open(item) {
      editing = item;
      formTitle.textContent = item ? '编辑：' + item.name : '新增类别';
      name.value = item ? item.name : '';
      code.value = item && item.code ? item.code : '';
      suggest.hidden = !(item && item.suggested_prompt);
      description.value = item ? item.description : '';
      prompt.value = item ? item.prompt : '';
      sort.value = String(item ? item.sort : (items.length ? items[items.length - 1].sort + 1 : 0));
      enabled.checked = item ? item.enabled : true;
      layoutMode.checked = !!(item && item.layout_mode);
      fillModels(model, item ? item.model_id : null, '跟随当前启用模型');
      fillModels(compareModel, item ? item.compare_model_id : null, '不比对');
      fillLayoutModels(item ? item.layout_model_id : null);
      syncLayout();
      form.hidden = false;
      layout.className = 'category-layout is-editing';
      name.focus();
    }

    function close() {
      editing = null;
      form.hidden = true;
      layout.className = 'category-layout';
    }

    async function submit() {
      const values = formValues({name, code, description, model, compareModel, prompt, enabled, sort, layout: layoutMode, layoutModel});
      if(!values.layout_mode)
        values.layout_model_id = null;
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
        status.textContent = error.code === 'DUPLICATE_NAME' ? '类别名称已存在' :
          error.code === 'DUPLICATE_CODE' ? '类别编码已存在' :
          error.details && error.details.field === 'code' ? '编码格式不对：小写字母开头，可含数字、下划线、短横线' :
          (error.message || '保存失败，请重试');
      }
      finally {
        save.disabled = false;
      }
    }

    function render() {
      body.textContent = '';
      count.textContent = '共 ' + items.length + ' 个 · 启用 ' + items.filter(item => item.enabled).length + ' 个';
      if(!items.length) {
        const row = el('tr'), cell = el('td', '还没有类别。新增后，经办人上传时可选择类别，系统按类别选模型识别。', 'muted');
        cell.colSpan = 5;
        row.appendChild(cell);
        body.appendChild(row);
        return;
      }
      items.forEach(item => {
        const row = el('tr');
        if(!item.enabled)
          row.className = 'is-off';
        const nameCell = el('td'), nameBox = el('div', undefined, 'category-cell'),
          badge = el('span', undefined, 'category-icon');
        badge.appendChild(icon(ICONS[item.code] || 'folder'));
        nameBox.appendChild(badge);
        const nameText = el('div', undefined, 'category-name');
        // 列表只显示中文名称；编码在编辑表单里查看（2026-12-04 使用者要求）。
        nameText.appendChild(el('span', item.name));
        nameBox.appendChild(nameText);
        nameCell.appendChild(nameBox);
        nameCell.title = item.description || '';
        row.appendChild(nameCell);
        row.appendChild(el('td', item.model_id === null ? '跟随当前启用模型' : (item.model_name || '模型已删除')));
        const layoutCell = el('td');
        if(item.layout_mode) {
          layoutCell.appendChild(el('span', '开启', 'category-tag-layout'));
          layoutCell.appendChild(el('small', item.layout_model_id === null || item.layout_model_id === undefined ?
            '默认服务' : (item.layout_model_name || '服务已删除'), 'category-code'));
        }
        else
          layoutCell.appendChild(el('span', '关闭', 'muted'));
        row.appendChild(layoutCell);
        const stateCell = el('td');
        stateCell.appendChild(el('span', item.enabled ? '启用' : '停用', 'category-state' + (item.enabled ? ' is-on' : '')));
        row.appendChild(stateCell);
        const ops = el('td', undefined, 'category-ops');
        ops.appendChild(button('编辑', () => open(item), 'btn btn-sm'));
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
        }, 'btn btn-sm danger');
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
