(function(root, factory) {
  "use strict";
  if(typeof module === "object" && module.exports)
    module.exports = factory();
  else
    root.OCRManagementCommon = factory();
})(typeof globalThis !== "undefined" ? globalThis : this, function() {
  "use strict";
  var SETTING_LABELS = {
    "api_url": "模型地址",
    "model": "模型名称",
    "api_key": "模型密钥",
    "prompt": "识别提示词",
    "max_tokens": "输出上限",
    "timeout_seconds": "模型超时",
    "upstream_retries": "上游重试次数",
    "max_concurrency": "识别并发数",

    "max_region_concurrency": "局部识别并发数",
    "pdf_long_edge": "PDF页图长边",
    "pdf_split_concurrency": "PDF 同时拆分数",
    "image_long_edge": "图片长边",

    "max_image_bytes": "单页图片上限",
    "max_file_bytes": "单文件上限",
    "max_pages": "单份页数上限",

    "max_documents_per_batch": "每人每日材料数上限",
    "max_pages_per_batch": "每人每日页数上限",

    "export_merge_limit": "每次合并导出材料数上限",
    "min_free_disk_mb": "最低可用磁盘空间",
    "image_retention_days": "原件保留天数",
    "session_idle_minutes": "会话空闲分钟",

    "password_min_length": "密码最少位数",
    "password_require_mix": "密码须含字母和数字"
  };

  function settingLabel(key) {
    return SETTING_LABELS[key] || key;
  }

  function isBytes(item) {
    return /_bytes$/.test(item.key);
  }

  function displayValue(item) {
    return isBytes(item) ? item.value / 1048576 : item.value;
  }
  var ACTIONS = {
    model_create: '新增模型',
    model_update: '修改模型',
    model_delete: '删除模型',
    model_activate: '切换当前模型',
    model_test: '测试模型连接',
    login: "登录",
    login_failed: "登录失败",
    logout: "退出登录",
    password_change: "修改密码",
    user_create: "新建账号",
    user_update: "修改账号",
    password_reset: "重置密码",
    settings_update: "修改设置",
    batch_open: "打开作业",
    batch_close: "结束作业",
    document_create: "建立材料",
    page_upload: "上传原件",
    pdf_upload: "上传 PDF（服务器拆页）",
    pdf_split_failed: "PDF 拆页失败",
    page_reorder: "调整页序",
    recognize_done: "识别完成",
    recognize_failed: "识别失败",
    retry: "重试识别",
    cancel: "取消识别",

    region_recognize: "框选识别",
    text_edit: "修改文本",
    text_restore: "恢复原文",
    fields_update: "修改字段或清单",

    category_change: "修改类别",
    category_create: "新增材料类别",
    api_client_create: "新建接口调用方",
    api_client_update: "修改接口调用方",
    api_key_rotate: "更换接口密钥",
    api_job_create: "接口提交材料",
    api_job_cancel: "接口取消任务",
    api_job_delete: "接口删除任务",
    category_update: "修改材料类别",
    category_delete: "删除材料类别",
    category_presets: "预置材料类别",
    classify_auto: "智能分类自动路由",
    classify_awaiting: "智能分类待确认",
    classify_answer: "确认材料类别",
    classify_timeout: "待确认超时改用通用模型",
    classify_corrected: "改正智能分类结果",
    review_confirm: "确认核对",
    review_reset: "退回待核对",
    export: "导出",

    document_delete: "删除材料",
    view_history_document: "查看历史材料",
    image_purge: "清理原件",
    backup: "备份"
  };
  ACTIONS.favorite = '收藏';
  ACTIONS.recognize_request = '重新识别';
  ACTIONS.settings_test_model = '测试模型连接';
  ACTIONS.page_reorder = '调整页序';

  function actionLabel(action) {
    return ACTIONS[action] || action || "—";
  }

  function localTime(value) {
    if(!value)
      return '—';
    var date = new Date(value);
    return Number.isNaN(date.getTime()) ? '—' : date.toLocaleString('zh-CN', {
      hour12: false
    });
  }

  function formatModelError(error) {
    if(!error)
      return '无';
    if(typeof error === 'string')
      return error;
    var names = typeof OCRApi !== 'undefined' ? OCRApi.messages : {
      DISK_FULL: '服务器存储空间不足，请联系管理员', // plain-writing:quote 保留既有错误提示
      UPSTREAM_TIMEOUT: '模型服务响应超时',
      UPSTREAM_UNREACHABLE: '暂时无法连接模型服务',
      UPSTREAM_HTTP: '模型服务返回错误',
      UPSTREAM_BAD_RESPONSE: '模型服务返回的数据无法读取'
    };
    return (names[error.code] || '模型服务异常') + (error.time || error.at || error.timestamp ?
      ' · ' + localTime(error.time || error.at || error.timestamp) : '');
  }

  function formatDetail(action, detail) {
    if(typeof detail === 'string') {
      try {
        detail = JSON.parse(detail);
      }
      catch(e) {
        return detail.replace(/[{}]/g, '');
      }
    }
    detail = detail || {};
    if(action === 'settings_update') {
      var parts = (detail.changes || []).map(function(c) {
        return settingLabel(c.key) + '：' + (c.key === 'api_key' ? '已更改' : String(c
          .old) + '→' + String(c.new));
      });
      if((detail.reset || []).length)
        parts.push('恢复默认：' + detail.reset.map(settingLabel).join('、'));
      return parts.join('；') || '—';
    }
    if(action === 'settings_test_model')
      return '测试模型连接：' + (detail.passed ? '通过' : '失败（' + (detail.code || '未知错误') + '）');
    if(action === 'text_edit')
      return '字符 ' + (detail.before_chars || 0) + '→' + (detail.after_chars || 0) +
        '，增 ' + (detail.added_lines || 0) + ' 行、删 ' + (detail.removed_lines || 0) + ' 行';
    if(action === 'export' && detail.format)
      return '格式 ' + String(detail.format).toUpperCase() + '，' + (detail.masked ? '已脱敏' :
        '未脱敏') + (detail.merged ? '，' + detail.merged + ' 份合并导出' : '');
    if(action === 'login_failed')
      return '密码错误';
    if(action === 'image_purge')
      return '清理原件 ' + (detail.deleted_count || detail.pages || detail.count || 0) + ' 页';
    if(action === 'fields_update' && Array.isArray(detail.changes) && detail.changes.length)
      return detail.changes.map(function(c) {
        return (c.label || ({
          payerAccount: '付款账号',
          payeeAccount: '收款账号',
          idcard: '证件号码'
        }[c.name || c.key]) || c.name || c.key || '字段') + '：' + (c.old == null ? '空' :
          c.old) + '→' + (c.new == null ? '空' : c.new);
      }).join('；');
    var labels = {
      kind: '类型',
      count: '数量',
      name: '名称',
      category: '类别',
      old: '原值',
      new: '新值',
      before: '修改前',
      after: '修改后',
      reason: '原因',
      code: '错误',
      page_ids: '页序',
      page_count: '页数',
      format: '格式',

      masked: '脱敏',
      fields: '字段',
      checklist: '清单',
      changes: '变更',
      bytes: '字节数',
      status: '状态',
      mode: '模式',
      latency_ms: '耗时毫秒',
      finish_reason: '结束原因',
      attempts: '尝试次数',
      username: '用户名',

      role: '角色',

      disabled: '禁用',
      force: '强制',
      message: '说明'
    };

    function readable(value) {
      if(value == null)
        return '空';
      if(typeof value === 'boolean')
        return value ? '是' : '否';
      if(Array.isArray(value))
        return value.map(readable).join('、');
      if(typeof value === 'object')
        return Object.keys(value).map(k => (labels[k] || k) + '：' + readable(value[k]))
          .join('；');
      return String(value).replace(/[{}]/g, '');
    }
    return readable(detail) || '—';
  }
  // Parse the server CSV, preserving its complete result set and original detail column.

  function formatAuditCSV(text) {
    var rows = [], row = [], cell = '', quoted = false;
    text = String(text).replace(/^\ufeff/, '');
    for(var i = 0;i < text.length;i++) {
      var c = text[i];
      if(c === '"') {
        if(quoted && text[i + 1] === '"') {
          cell += '"';
          i++;
        }
        else
          quoted = !quoted;
      }
      else if(c === ',' && !quoted) {
        row.push(cell);
        cell = '';
      }
      else if((c === '\n' || c === '\r') && !quoted) {
        if(c === '\r' && text[i + 1] === '\n')
          i++;
        row.push(cell);
        rows.push(row);
        row = [];
        cell = '';
      }
      else
        cell += c;
    }
    if(cell || row.length) {
      row.push(cell);
      rows.push(row);
    }
    if(!rows.length)
      return '\ufeff';
    var header = rows.shift(), action = header.indexOf('action'), detail = header.indexOf(
      'detail_json');
    if(detail < 0)
      detail = header.indexOf('原始 JSON');
    var columns = header.map((_, i) => i).filter(i => i !== detail), labels = {
      id: '记录 ID',
      time: '时间',
      user_id: '经办人 ID',
      username: '用户名',
      ip: 'IP',
      action: '动作',

      batch_id: '作业 ID',
      document_id: '材料 ID',
      page_no: '页码'
    };

    function quote(value) {
      value = String(value == null ? '' : value);
      if(/^[=+\-@\t\r]/.test(value))
        value = "'" + value;
      return '"' + value.replace(/"/g, '""') + '"';
    }
    var output = [columns.map(i => labels[header[i]] || header[i]).concat(['中文说明', '原始 JSON'])];
    rows.forEach(function(r) {
      output.push(columns.map(i => i === action ? actionLabel(r[i]) : r[i]).concat(
        [formatDetail(r[action], r[detail]), r[detail] || '']));
    });
    return '\ufeff' + output.map(r => r.map(quote).join(',')).join('\r\n');
  }

  function canManage(user) {
    return !!user && user.role === "admin";
  }

  function buildAuditQuery(values) {
    values = values || {};
    var query = {};
    ["user_id", "action", "from", "to", "document_id"].forEach(function(key) {
      var value = String(values[key] || "").trim();
      if(value)
        query[key] = value;
    });
    var page = Number(values.page), size = Number(values.page_size);
    query.page = Number.isFinite(page) && page >= 1 ? Math.floor(page) : 1;
    query.page_size = Number.isFinite(size) && size >= 1 ? Math.min(100, Math.floor(size)) : 20;
    return query;
  }

  function el(tag, text, cls) {
    var node = document.createElement(tag);
    if(text !== undefined)
      node.textContent = text;
    if(cls)
      node.className = cls;
    return node;
  }

  function button(text, handler, cls) {
    var node = el("button", text, cls || "btn");
    node.type = "button";
    if(handler)
      node.addEventListener("click", handler);
    return node;
  }

  function inputField(host, name, text, type, choices) {
    var label = el("label", undefined, "v2Field");
    label.appendChild(el("span", text));
    var input = el(choices ? "select" : "input");
    input.name = name;
    if(choices)
      choices.forEach(function(pair) {
        var option = el("option", pair[1]);
        option.value = pair[0];
        input.appendChild(option);
      });
    else
      input.type = type || "text";
    label.appendChild(input);
    host.appendChild(label);
    return input;
  }

  function table(host, columns, extraClass) {
    var wrap = el("div", undefined, "table-card management-table"), node = el("table",
      undefined, "v2Table" + (extraClass ? " " + extraClass : "")), head = el("thead"), row = el("tr"), body = el("tbody");
    columns.forEach(function(column) {
      row.appendChild(el("th", column));
    });
    head.appendChild(row);
    node.appendChild(head);
    node.appendChild(body);
    wrap.appendChild(node);
    host.appendChild(wrap);
    return body;
  }

  function values(form) {
    var result = {};
    Array.prototype.forEach.call(form.elements, function(input) {
      if(input.name)
        result[input.name] = input.value;
    });
    return result;
  }
  return {
    ACTIONS,

    settingLabel,

    isBytes,

    displayValue,

    actionLabel,

    localTime,

    formatModelError,

    formatDetail,

    formatAuditCSV,

    canManage,

    buildAuditQuery,

    el,

    button,

    inputField,

    table,

    values
  };
});
