(function(root, factory) {
  'use strict';
  if(typeof module === 'object' && module.exports)
    module.exports = factory(require('./management-common.js'));
  else
    root.OCRManagementApiClients = factory(root.OCRManagementCommon);
})(typeof globalThis !== 'undefined' ? globalThis : this, function(common) {
  'use strict';
  const {el, button, table, inputField, localTime} = common;

  function mount(host, api, showKey) {
    let epoch = 0, listRequest = 0, busy = false;
    const head = el('div', undefined, 'v2PaneHead'), title = el('div', undefined, 'v2PaneTitle');
    title.appendChild(el('h2', '对外接口'));
    head.appendChild(title);
    const add = button('新建调用方', () => edit(null), 'btn primary');
    head.appendChild(add);
    host.appendChild(head);
    const status = el('p', '', 'v2Status');
    status.setAttribute('role', 'status');
    host.appendChild(status);
    const form = el('form', undefined, 'api-client-form category-form');
    form.hidden = true;
    host.appendChild(form);
    const body = table(host, ['系统名称', '状态', '今日调用', '今日页数', '今日失败', '最近调用', '操作'], 'api-clients-table');
    body.setAttribute('data-testid', 'api-client-table');

    function closeForm() {
      form.hidden = true;
      form.textContent = '';
      form.onsubmit = null;
    }

    async function load() {
      const token = ++listRequest;
      const result = await api.listApiClients();
      if(token !== listRequest) return;
      body.textContent = '';
      for(const item of result.items) {
        const row = el('tr');
        for(const value of [item.name, item.enabled ? '启用' : '停用', item.requests, item.pages, item.failures, localTime(item.last_used_at)])
          row.appendChild(el('td', value));
        const ops = el('td', undefined, 'v2RowActions');
        ops.appendChild(button('编辑', () => edit(item)));
        ops.appendChild(button('更换密钥', () => {
          if(!busy && window.confirm('更换密钥后，旧密钥将在 24 小时后失效。确认更换？'))
            return save(() => api.rotateApiKey(item.id));
        }));
        ops.appendChild(button(item.enabled ? '停用' : '启用', () => {
          if(!busy && (!item.enabled || window.confirm('停用后，该系统将无法调用接口。确认停用？')))
            return save(() => api.updateApiClient(item.id, {enabled: !item.enabled}));
        }));
        row.appendChild(ops);
        body.appendChild(row);
      }
      if(!result.items.length) {
        const row = el('tr'), message = el('td', '尚未登记调用方');
        message.colSpan = 7;
        row.appendChild(message);
        body.appendChild(row);
      }
    }

    async function save(operation) {
      if(busy) return;
      const token = epoch;
      busy = true;
      status.textContent = '正在保存…';
      try {
        const response = await operation();
        if(token !== epoch) return;
        closeForm();
        status.textContent = '已保存';
        if(response && response.api_key) showKey(response.api_key);
        await load();
      } catch(error) {
        if(token === epoch) status.textContent = error.message || '保存失败，请重试';
      } finally {
        busy = false;
      }
    }

    function edit(item) {
      if(busy) return;
      form.textContent = '';
      form.hidden = false;
      status.textContent = '';
      form.appendChild(el('h3', item ? '编辑调用方' : '新建调用方'));
      const fields = {};
      function field(key, label, type, initial) {
        const input = inputField(form, 'api_' + key, label, type);
        input.value = item && item[key] != null ? item[key] : initial;
        fields[key] = input;
        return input;
      }
      const name = field('name', '系统名称', 'text', '');
      name.required = true;
      name.maxLength = 50;
      const label = el('label', undefined, 'v2Field');
      label.appendChild(el('span', '允许的 IP 或网段（每行一项或用逗号分隔，留空表示不限）'));
      const ips = el('textarea');
      ips.name = 'api_allowed_ips';
      ips.rows = 3;
      ips.value = item && item.allowed_ips || '';
      label.appendChild(ips);
      form.appendChild(label);
      for(const [key, text, initial, min, max] of [
        ['rate_per_minute', '每分钟请求数', 60, 1, 6000], ['daily_pages', '每日页数', 2000, 1, 1000000],
        ['max_inflight_pages', '同时识别页数（0 表示使用默认值）', 0, 0, 128]
      ]) {
        const number = field(key, text, 'number', initial);
        number.min = min;
        number.max = max;
        number.required = true;
      }
      const end = field('expires_at', '到期时间（本地时间，留空表示长期有效）', 'datetime-local', '');
      end.step = '1';
      if(item && item.expires_at) {
        const date = new Date(item.expires_at.length === 10 ? item.expires_at + 'T23:59:59' : item.expires_at);
        if(!Number.isNaN(date.getTime()))
          end.value = new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 19);
      }
      const originalEnd = end.value;
      field('note', '备注', 'text', '');
      const enabled = field('enabled', '启用', 'checkbox', '');
      enabled.checked = !item || !!item.enabled;
      const actions = el('div', undefined, 'category-actions'), submit = el('button', '保存', 'btn primary');
      submit.type = 'submit';
      actions.appendChild(button('取消', closeForm));
      actions.appendChild(submit);
      form.appendChild(actions);
      form.onsubmit = function(event) {
        event.preventDefault();
        const expiration = item && end.value === originalEnd ? item.expires_at : end.value && new Date(end.value).toISOString();
        const data = {name: name.value.trim(), allowed_ips: ips.value.trim(), enabled: enabled.checked, note: fields.note.value,
          expires_at: expiration || null};
        for(const key of ['rate_per_minute', 'daily_pages', 'max_inflight_pages']) data[key] = Number(fields[key].value);
        return save(() => item ? api.updateApiClient(item.id, data) : api.createApiClient(data));
      };
      name.focus();
    }

    return {load, hide: function() {
      epoch++;
      listRequest++;
      closeForm();
      status.textContent = '';
    }};
  }
  return {mount};
});
