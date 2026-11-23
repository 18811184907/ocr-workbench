(function(root) {
  'use strict';

  const DEFAULT_MODEL_PROMPT = '逐字转写图片中的全部文字，保持原文的段落、顺序和用词，' +
    '不要总结、不要改写、不要合并或省略重复内容，不要把段落整理成表格；' +
    '只有原图本身是表格时才输出 Markdown 表格。不要添加任何解释。';
  const MODEL_PRESETS = Object.freeze([
    ['行内 PaddleOCR-VL（vLLM 部署）', 'openai', '', 'PaddleOCR-VL-1.6',
      '填内网地址，如 http://10.x.x.x:8000/v1', 'OCR:'],
    ['阿里云百炼（通义千问 VL）', 'openai', 'https://dashscope.aliyuncs.com/compatible-mode/v1', 'qwen-vl-ocr-latest'],
    ['智谱开放平台', 'openai', 'https://open.bigmodel.cn/api/paas/v4', 'glm-4v-flash'],
    ['硅基流动', 'openai', 'https://api.siliconflow.cn/v1', 'Qwen/Qwen2.5-VL-72B-Instruct'],
    ['火山方舟（豆包）', 'openai', 'https://ark.cn-beijing.volces.com/api/v3', '', '填推理接入点 ID'],
    ['OpenAI', 'openai', 'https://api.openai.com/v1', 'gpt-4o-mini'],
    ['Google Gemini（OpenAI 兼容）', 'openai', 'https://generativelanguage.googleapis.com/v1beta/openai', 'gemini-2.5-flash'],
    ['Anthropic Claude', 'anthropic', 'https://api.anthropic.com', 'claude-haiku-5-5'],
    ['Ollama 本机', 'openai', 'http://127.0.0.1:11434/v1', 'qwen2.5vl:7b', '无需密钥'],
    ['自定义 OpenAI 兼容接口', 'openai', '', '']
  ].map(p => Object.freeze({
    label: p[0], protocol: p[1], base_url: p[2], model: p[3],
    description: p[4] || '', prompt: p[5] || DEFAULT_MODEL_PROMPT
  })));

  function modelEndpoint(base, protocol, id) {
    if(id === 0)
      return String(base || '');
    const value = String(base || '').replace(/\/+$/, '');
    if(!value)
      return '';
    if(protocol !== 'anthropic')
      return value.endsWith('/chat/completions') ? value : value + '/chat/completions';
    if(value.endsWith('/messages'))
      return value;
    return value + (value.endsWith('/v1') ? '/messages' : '/v1/messages');
  }

  function isPrivateIPv4(host) {
    const a = host.split('.').map(Number), n = a[0] * 16777216 + a[1] * 65536 + a[2] * 256 + a[3];
    // 与便携 Python 3.8 ipaddress 的 private/loopback/link-local 范围一致。
    const ranges = [[0, 8], [0x0a000000, 8], [0x7f000000, 8], [0xa9fe0000, 16], [0xac100000, 12],
      [0xc0000000, 29], [0xc00000aa, 31], [0xc0000200, 24], [0xc0a80000, 16], [0xc6120000, 15],
      [0xc6336400, 24], [0xcb007100, 24], [0xf0000000, 4]];
    return ranges.some(r => Math.floor(n / Math.pow(2, 32 - r[1])) === Math.floor(r[0] / Math.pow(2, 32 - r[1])));
  }

  function isExternalModel(address) {
    let host;
    try {
      host = new URL(address).hostname.toLowerCase().replace(/^\[|\]$/g, '');
    }
    catch(error) {
      return false;
    }
    if(host.includes(':')) {
      // URL 已将 IPv4 映射地址规范成十六进制；还原后沿用 IPv4 的判定。
      const parts = host.split('::'), left = parts[0] ? parts[0].split(':') : [];
      const right = parts[1] ? parts[1].split(':') : [];
      const words = parts.length === 1 ? left : left.concat(Array(8 - left.length - right.length).fill('0'), right);
      const nums = words.map(w => parseInt(w, 16));
      if(nums.slice(0, 5).every(n => n === 0) && nums[5] === 65535) {
        return !isPrivateIPv4([nums[6] >> 8, nums[6] & 255, nums[7] >> 8, nums[7] & 255].join('.'));
      }
      const zero = nums.slice(0, 7).every(n => n === 0);
      const first = nums[0], second = nums[1];
      return !((zero && nums[7] <= 1) || (first & 0xfe00) === 0xfc00 || (first & 0xffc0) === 0xfe80 ||
        (first === 0x2001 && second <= 0x1ff) || (first === 0x2001 && second === 0xdb8) ||
        (first === 0x100 && nums.slice(1, 4).every(n => n === 0)));
    }
    if(/^\d+\.\d+\.\d+\.\d+$/.test(host)) {
      return !isPrivateIPv4(host);
    }
    return !(host === 'localhost' || !host.includes('.') || /\.(local|internal|lan)$/.test(host));
  }

  function validateModel(raw, existing) {
    const values = {}, builtin = existing && existing.id === 0;
    const allowed = builtin ? ['base_url', 'api_key', 'model', 'prompt', 'max_tokens'] :
      ['name', 'protocol', 'base_url', 'api_key', 'model', 'prompt', 'max_tokens', 'temperature', 'extra_headers', 'extra_body'];
    function fail(field, message) {
      throw Object.assign(new Error(message), {field});
    }
    allowed.forEach(field => {
      if(raw[field] === undefined)
        return;
      let value = raw[field];
      if(field === 'api_key') {
        // 编辑时空输入不发送；显式清除才发空串。测试接口另有沿用密钥语义。
        if(!raw.clear_key && value === '')
          return;
        value = raw.clear_key ? '' : value;
      }
      else if(['extra_headers', 'extra_body'].includes(field)) {
        if(field === 'extra_headers' && value === '')
          return;
        try {
          value = typeof value === 'string' ? JSON.parse(value || '{}') : value;
        }
        catch(error) {
          fail(field, '请输入有效的 JSON 对象');
        }
        if(!value || Array.isArray(value) || typeof value !== 'object')
          fail(field, '请输入 JSON 对象');
        if(field === 'extra_headers') {
          if(Object.keys(value).length > 20)
            fail(field, '附加请求头最多 20 项');
          Object.keys(value).forEach(key => {
            if(!/^[!#$%&'*+.^_`|~0-9A-Za-z-]+$/.test(key) ||
              /^(host|content-length|transfer-encoding|connection)$/i.test(key) ||
              typeof value[key] !== 'string' || value[key].length > 4096 || /[\x00-\x1f\x7f]/.test(value[key]))
              fail(field, '请求头名称或值无效，不能包含连接控制头');
          });
        }
        else if(Object.prototype.hasOwnProperty.call(value, 'messages') ||
          new TextEncoder().encode(JSON.stringify(value)).length > 8192)
          fail(field, '附加请求体不能含 messages，且不得超过 8 KB');
      }
      else if(field === 'max_tokens' || field === 'temperature') {
        value = field === 'temperature' && (value === null || String(value).trim() === '') ? null : Number(value);
        if(field === 'max_tokens' ? !Number.isInteger(value) || value < 16 || value > 65536 :
          value !== null && (!Number.isFinite(value) || value < 0 || value > 2))
          fail(field, field === 'max_tokens' ? '输出上限应为 16 至 65536 的整数' : '温度应为 0 至 2，或留空');
      }
      else {
        if(typeof value !== 'string')
          fail(field, '请输入文字');
        value = value.trim();
        const maximum = {name: 50, base_url: 500, model: 100, prompt: 2000}[field];
        if(maximum && ((!value && !(builtin && field === 'base_url')) || value.length > maximum))
          fail(field, '该项不能为空，且最长 ' + maximum + ' 字');
        if(field === 'protocol' && !['openai', 'anthropic'].includes(value))
          fail(field, '请选择支持的协议');
        if(field === 'base_url' && value) {
          try {
            const url = new URL(value);
            if(!['http:', 'https:'].includes(url.protocol) || !url.hostname || url.username || url.password)
              fail(field, '接口地址仅支持 HTTP/HTTPS，不能含用户名密码');
          }
          catch(error) {
            fail(field, '接口地址仅支持 HTTP/HTTPS，不能含用户名密码');
          }
        }
      }
      if(existing && value === existing[field])
        return;
      const locked = existing && existing.locked || [];
      if(locked.includes(field) || (field === 'base_url' && locked.includes('api_url')))
        fail(field, '该项由环境变量锁定（只读）');
      values[field] = value;
    });
    return values;
  }

  function exportSource(doc) {
    if(doc.sample)
      return MODEL_PRESETS[0].model + ' 识别结果';
    const labels = (doc.pages || []).map(p => String(p.model_label || '').trim()).filter(Boolean);
    return Array.from(new Set(labels)).join('、') || '模型识别结果';
  }

  function validateFile(file, limits) {
    const match = /\.([^.]+)$/.exec(String(file && file.name || ''));
    const ext = match ? match[1].toLowerCase() : '';
    const type = ext === 'jpg' ? 'jpeg' : ext;
    if(!['png', 'jpeg', 'webp', 'pdf'].includes(type))
      return {
        ok: false,
        type: null,
        reason: '仅支持 PDF、PNG、JPG、WebP 文件'
      };
    if(!Number.isFinite(file.size) || file.size <= 0)
      return {
        ok: false,
        type,
        reason: '文件为空或大小无效'
      };
    const maximum = limits && limits.max_file_bytes;
    if(!Number.isFinite(maximum) || maximum <= 0)
      return {
        ok: false,
        type,
        reason: '服务文件大小限制无效，请刷新重试'
      };
    if(file.size > maximum)
      return {
        ok: false,
        type,
        reason: '文件大小超过服务限制'
      };
    return {
      ok: true,
      type,
      reason: ''
    };
  }

  function sniffType(b) {
    const s = String.fromCharCode.apply(null, Array.from(b.slice(0, 12)));
    if(s.startsWith('%PDF-'))
      return 'pdf';
    if([137, 80, 78, 71, 13, 10, 26, 10].every((v, i) => b[i] === v))
      return 'png';
    if(b[0] === 255 && b[1] === 216 && b[2] === 255)
      return 'jpeg';
    if(s.slice(0, 4) === 'RIFF' && s.slice(8, 12) === 'WEBP')
      return 'webp';
    return null;
  }

  function scaleToFit(w, h, maxSide) {
    if(![w, h, maxSide].every(x => Number.isFinite(x) && x > 0))
      throw new RangeError('尺寸无效');
    const r = Math.min(1, maxSide / Math.max(w, h));
    return {
      width: Math.max(1, Math.round(w * r)),
      height: Math.max(1, Math.round(h * r))
    };
  }
  function splitPoints(rowInk, height, parts) {
    const minimum = Math.ceil(height * .2), width = rowInk && rowInk.width;
    if(!Number.isInteger(height) || height <= 0 || ![2, 3, 4].includes(parts) ||
      !rowInk || rowInk.length !== height || minimum * parts > height ||
      !Number.isFinite(width) || width <= 0 ||
      !Array.from(rowInk).every(n => Number.isFinite(n) && n >= 0))
      throw new RangeError('切片尺寸或墨迹数据无效');
    const points = [], threshold = width * .005;
    let previous = 0;
    for(let part = 1; part < parts; part++) {
      const target = height * part / parts;
      const low = Math.max(previous + minimum, Math.ceil(target - height * .15));
      const high = Math.min(height - (parts - part) * minimum, Math.floor(target + height * .15));
      let best = low, least = low, run = -1, longest = 0;
      for(let y = low; y <= high + 1; y++) {
        if(y <= high && rowInk[y] < rowInk[least])
          least = y;
        if(y <= high && rowInk[y] <= threshold) {
          if(run < 0)
            run = y;
        }
        else if(run >= 0) {
          const length = y - run, middle = Math.floor((run + y - 1) / 2);
          if(length > longest || length === longest && Math.abs(middle - target) < Math.abs(best - target)) {
            longest = length;
            best = middle;
          }
          run = -1;
        }
      }
      previous = longest ? best : least;
      points.push(previous);
    }
    return points;
  }

  const statusNames = {
    waiting: '待识别',
    queued: '排队中',
    recognizing: '识别中',
    done: '识别完成',
    empty: '空结果',

    truncated: '可能截断',
    failed: '识别失败',
    cancelled: '已取消'
  };

  function recognitionStatus(pages) {
    if(!pages.length || pages.every(p => p.status === 'waiting'))
      return 'waiting';
    if(pages.some(p => ['waiting', 'queued', 'recognizing'].includes(p.status)))
      return 'running';
    return pages.every(p => p.status === 'done') ? 'done' : 'needs';
  }

  function recognitionName(value) {
    return {
      waiting: '待识别',
      running: '识别中',
      needs: '需处理',
      done: '识别完成'
    }[value] || '需处理';
  }

  function reviewReadiness(pages) {
    const warnings = [], blocked = [];
    pages.forEach((p, index) => {
      const n = p.page_no || index + 1;
      if(['empty', 'truncated'].includes(p.status) && String(p.text || '').trim())
        warnings.push(n);
      else if(p.status !== 'done' || !String(p.text || '').trim())
        blocked.push(n);
    });
    return {
      allowed: pages.length > 0 && !blocked.length,
      warnings,
      blocked
    };
  }

  function combinedText(doc) {
    const pages = doc.pages || [];
    const header = '材料：' + String(doc.name || '') + '\n来源：' + exportSource(doc) + '\n识别状态：' +
      recognitionName(recognitionStatus(pages)) + '\n人工核对：' + (doc
        .review_status === 'reviewed' ?
        '已核对' : '未核对');
    return header + '\n\n' + pages.map((p, index) => '第 ' + (p.page_no || index + 1) +
      ' 页 · ' + (statusNames[p.status] || '未知状态') + '\n' + String(p.text || '')).join('\n\n');
  }

  function resultJSON(doc, exportedAt) {
    return JSON.stringify({
      filename: doc.name,
      source: exportSource(doc),
      document_id: doc.id,

      exported_at: exportedAt === undefined ? new Date().toISOString() : exportedAt,

      reviewed: doc.review_status === 'reviewed',
      review_status: doc.review_status ||
        'pending',
      pages: (doc.pages || []).map((p, index) => ({
        page: p.page_no || index + 1,
        status: p.status,
        original: p.model_text || '',

        text: p.text || ''
      }))
    }, null, 2);
  }
  // These objects contain text only; callers create the fixed element types and use textContent.

  function readingBlocks(text) {
    const output = [];
    String(text || '').split(/\n\s*\n/).filter(block => block.trim()).forEach((block,
      index) => {
      const lines = block.split('\n');
      const first = lines[0].trim().replace(/^#{1,6}\s+/, '');
      // 只把短句当标题；「一、工作范围。2020年……」这类整段正文含句号或过长，仍按段落显示。
      const short = first.length <= 30 && !/[。；！？;!?]/.test(first);
      const numbered = /^(第[一二三四五六七八九十]+条|[一二三四五六七八九十]+、)/.test(first);
      if(short && (index === 0 || numbered || /^#{1,6}\s+/.test(lines[0].trim()))) {
        lines.shift();
        output.push({
          type: index === 0 ? 'h2' : 'h3',
          text: first
        });
      }
      if(lines.length)
        output.push({
          type: 'p',
          text: lines.join('\n')
        });
    });
    return output;
  }

  function validateSettings(items, raw, reset) {
    const values = {}, resets = Array.from(new Set(reset || [])), byKey = new Map(items.map(
      item => [item.key, item]));

    function fail(key, message) {
      const error = new Error(message);
      error.key = key;
      throw error;
    }

    function itemFor(key) {
      const item = byKey.get(key);
      if(!item)
        fail(key, '未知设置项');
      return item;
    }

    function writable(item) {
      if(item.source === 'env' || item.editable === false)
        fail(item.key, '该项由环境变量或服务配置锁定');
    }
    resets.forEach(key => writable(itemFor(key)));
    Object.keys(raw || {}).forEach(key => {
      const item = itemFor(key);
      if(resets.includes(key))
        return;
      let value = raw[key];
      if(key === 'api_key' && typeof value === 'string' && !value.trim())
        return;
      const bytes = key === 'max_image_bytes' || key === 'max_file_bytes';
      if(item.type === 'bool' || item.type === 'boolean') {
        if(typeof value !== 'boolean')
          fail(key, '请输入有效的开关值');
      }
      else if(bytes || ['int', 'integer', 'number'].includes(item.type)) {
        const unit = bytes ? 1048576 : 1;
        const message = (item.label || key) + '应为 ' + (item.min / unit) + ' 至 ' + (item
          .max / unit) + ' 的整数';
        if((typeof value !== 'number' && typeof value !== 'string') || String(value)
          .trim() === '')
          fail(key, message);
        value = Number(value);
        if(!Number.isInteger(value))
          fail(key, message);
        if(bytes)
          value *= 1024 * 1024;
        if(!Number.isSafeInteger(value) || (item.min !== undefined && value < item
          .min) || (item.max !== undefined && value > item.max))
          fail(key, message);
      }
      else {
        if(typeof value !== 'string')
          fail(key, '请输入文字');
        if(key !== 'api_key')
          value = value.trim();
        if((item.min !== undefined && value.length < item.min) || (item
          .max !== undefined && value.length > item.max))
          fail(key, '文字长度超出允许范围');
        if(key === 'api_key' && /[\x00-\x1f\x7f]/.test(value))
          fail(key, '密钥包含无效字符');
        const maximum = {
          api_url: 500,
          model: 100,
          prompt: 500
        }[key];
        if(maximum && ((!value && !(key === 'api_url' && item.min === 0)) || value
          .length > maximum))
          fail(key, '文字长度超出允许范围');
        if(key === 'api_url' && value) {
          try {
            const url = new URL(value);
            if(!['http:', 'https:'].includes(url.protocol) || !url.hostname || url
              .username || url.password || url.hash || /[\s\x00-\x1f]/.test(value))
              fail(key, '模型地址仅支持 HTTP 或 HTTPS');
          }
          catch(error) {
            fail(key, '模型地址仅支持 HTTP 或 HTTPS');
          }
        }
      }
      if(value === item.value)
        return;
      writable(item);
      values[key] = value;
    });
    return {
      values,
      reset: resets
    };
  }

  function listQuery(options) {
    const o = options || {}, result = {
      page: Number.isInteger(o.page) && o.page > 0 ? o.page : 1,
      page_size: 50
    };
    const q = String(o.q || o.query || '').trim();
    if(q)
      result.q = q;
    if(o.mine === true || o.mine === 1 || o.mine === '1')
      result.mine = 1;
    if(o.favorites || o.favorite === true || o.favorite === 1 || o.favorite === '1')
      result.favorite = 1;
    const kind = o.kind || {
      '文档': 'pdf',
      '图片': 'image'
    }[o.type];
    if(['pdf', 'image'].includes(kind))
      result.kind = kind;
    const state = o.recognition || {
      '待识别': 'waiting',
      '待解析': 'waiting',
      '识别中': 'running',
      '解析中': 'running',
      '需处理': 'needs',
      '解析失败': 'needs',
      '识别完成': 'done',
      '解析完成': 'done'
    }[o.status];
    if(['waiting', 'running', 'needs', 'done'].includes(state))
      result.recognition = state;
    result.order = o.order === 'asc' || o.oldest || o.sort === '时间从旧到新' ? 'asc' : 'desc';
    if(['pending', 'reviewed'].includes(o.review_status))
      result.review_status = o.review_status;
    if(o.category && o.category !== '全部')
      result.category = String(o.category);
    ['from', 'to'].forEach(key => {
      if(/^\d{4}-\d{2}-\d{2}$/.test(o[key] || ''))
        result[key] = o[key];
    });
    if(Number.isInteger(o.user_id) && o.user_id > 0)
      result.user_id = o.user_id;
    return result;
  }

  function mergeDocument(local, remote, dirtyPages) {
    if(!remote)
      return local;
    if(!local || local.id !== remote.id)
      return remote;

    function dirty(n) {
      return dirtyPages instanceof Set ? dirtyPages.has(n) : Array.isArray(dirtyPages) ?
        dirtyPages.includes(n) : !!(dirtyPages && dirtyPages[n]);
    }
    const latest = Number(local.version) > Number(remote.version) ? Object.assign({},
      remote, local) : Object.assign({}, local, remote);
    let hasDirty = false;
    const pages = (remote.pages || []).map((page, index) => {
      const n = page.page_no || index + 1;
      const previous = (local.pages || []).find(p => page.id !== undefined ? p
        .id === page.id : p.page_no === n);
      if(!previous)
        return Object.assign({}, page);
      if(!dirty(n))
        return Object.assign({}, Number(previous.version) > Number(page.version) ?
          previous : page);
      hasDirty = true;
      return Object.assign({}, page, {
        text: previous.text,
        version: previous.version
      });
    });
    if(hasDirty)
      latest.review_status = 'pending';
    return Object.assign(latest, {
      pages
    });
  }

  function validatePassword(username, oldPassword, newPassword, confirm, limits) {
    const policy = limits || {}, minimum = policy.password_min_length || 8;
    if(typeof oldPassword !== 'string' || !oldPassword)
      return '请输入原密码';
    if(typeof newPassword !== 'string' || newPassword.length < minimum)
      return '新密码至少 ' + minimum + ' 位';
    if(newPassword !== confirm)
      return '两次输入的新密码不一致';
    if(newPassword === oldPassword)
      return '新密码不能与原密码相同';
    if(newPassword === username)
      return '新密码不能与用户名相同';
    if(policy.password_require_mix !== false && (!/[a-zA-Z]/.test(newPassword) || !/[0-9]/
      .test(newPassword)))
      return '新密码须同时包含字母和数字';
    return '';
  }
  // 列表行用短时间：今年写「MM-DD HH:mm」，往年写「YYYY-MM-DD」，给行内图标留位置
  function shortTime(value, now) {
    const d = new Date(value), ref = now || new Date();
    if(!value || Number.isNaN(d.getTime()))
      return '—';
    const pad = n => String(n).padStart(2, '0'), day = pad(d.getMonth() + 1) + '-' + pad(d.getDate());
    if(d.getFullYear() !== ref.getFullYear())
      return d.getFullYear() + '-' + day;
    return day + ' ' + pad(d.getHours()) + ':' + pad(d.getMinutes());
  }

  function historyDateRange(preset, today) {
    if(!(today instanceof Date) || Number.isNaN(today.getTime()))
      return {};
    const end = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    const start = new Date(end.getTime());
    if(preset === '3m') {
      start.setDate(1);
      start.setMonth(start.getMonth() - 3);
      const last = new Date(start.getFullYear(), start.getMonth() + 1, 0).getDate();
      start.setDate(Math.min(end.getDate(), last));
    }
    else if(['today', '7d', '30d'].includes(preset))
      start.setDate(start.getDate() - ({today: 0, '7d': 6, '30d': 29}[preset]));
    else
      return {};
    function localDate(date) {
      return date.getFullYear() + '-' + String(date.getMonth() + 1).padStart(2, '0') +
        '-' + String(date.getDate()).padStart(2, '0');
    }
    return {from: localDate(start), to: localDate(end)};
  }

  const api = {
    splitPoints,
    historyDateRange,
    shortTime,
    DEFAULT_MODEL_PROMPT,
    MODEL_PRESETS,
    modelEndpoint,
    isExternalModel,
    validateModel,
    exportSource,
    statusNames,
    recognitionStatus,
    recognitionName,
    reviewReadiness,
    validateFile,

    sniffType,
    scaleToFit,
    combinedText,
    resultJSON,
    readingBlocks,
    validateSettings,
    listQuery,

    mergeDocument,
    validatePassword
  };
  if(typeof module !== 'undefined' && module.exports)
    module.exports = api;
  else
    root.OCRCore = api;
})(typeof window === 'undefined' ? globalThis : window);
