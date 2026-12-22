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
    ['硅基流动 DeepSeek-OCR（带坐标）', 'openai', 'https://api.siliconflow.cn/v1', 'deepseek-ai/DeepSeek-OCR',
      '返回每块坐标，可点击解析定位原文', '<|grounding|>Convert the document to markdown.'],
    ['火山方舟（豆包）', 'openai', 'https://ark.cn-beijing.volces.com/api/v3', '', '填推理接入点 ID'],
    ['OpenAI', 'openai', 'https://api.openai.com/v1', 'gpt-4o-mini'],
    ['Google Gemini（OpenAI 兼容）', 'openai', 'https://generativelanguage.googleapis.com/v1beta/openai', 'gemini-2.5-flash'],
    ['Anthropic Claude', 'anthropic', 'https://api.anthropic.com', 'claude-haiku-5-5'],
    ['Ollama 本机', 'openai', 'http://127.0.0.1:11434/v1', 'qwen2.5vl:7b', '无需密钥'],
    // 契约修订 23：复杂版面模式用的 PaddleOCR-VL 产线服务，部署见 docs/deploy-layout-service.md。
    ['PaddleOCR 版面分析服务（本地部署）', 'paddlex_layout', '', 'PaddleOCR-VL-1.6',
      '填产线服务根地址，如 http://10.x.x.x:8090；用于复杂版面，不能作识别模型或分类模型'],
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
    if(protocol === 'paddlex_layout')
      return value.endsWith('/layout-parsing') ? value : value + '/layout-parsing';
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
    // 契约修订 22：超时、并发按模型设置，留空（null）沿用运行参数的全局值。
    const allowed = builtin ? ['base_url', 'api_key', 'model', 'prompt', 'max_tokens', 'timeout_seconds', 'max_concurrency'] :
      ['name', 'protocol', 'base_url', 'api_key', 'model', 'prompt', 'max_tokens', 'temperature',
        'timeout_seconds', 'max_concurrency', 'extra_headers', 'extra_body'];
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
      else if(field === 'timeout_seconds' || field === 'max_concurrency') {
        const range = field === 'timeout_seconds' ? [10, 1800] : [1, 128];
        value = value === null || String(value).trim() === '' ? null : Number(value);
        if(value !== null && (!Number.isInteger(value) || value < range[0] || value > range[1]))
          fail(field, (field === 'timeout_seconds' ? '超时' : '并发上限') + '应为 ' + range[0] + ' 至 ' +
            range[1] + ' 的整数，或留空沿用全局');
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
        if(field === 'protocol' && !['openai', 'anthropic', 'paddlex_layout'].includes(value))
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
      if(existing && (value === existing[field] || value === null && existing[field] == null))
        return;
      const locked = existing && existing.locked || [];
      if(locked.includes(field) || (field === 'base_url' && locked.includes('api_url')))
        fail(field, '该项由环境变量锁定（只读）');
      values[field] = value;
    });
    return values;
  }

  // 状态栏用的短模型名：标签为「显示名 · 模型 ID」，显示名已含模型 ID 时只留显示名。
  function shortModelLabel(label) {
    const text = String(label || '').trim();
    const cut = text.lastIndexOf(' · ');
    if(cut < 0)
      return text;
    const squash = s => s.toLowerCase().replace(/[\s._-]/g, '');
    const name = text.slice(0, cut), id = text.slice(cut + 3);
    return squash(id) && squash(name).includes(squash(id)) ? name : text;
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

  // Placeholder for a page without displayable text: animated while work is pending,
  // static for abnormal pages, null when the plain hint is enough.
  function pendingIllustration(page, splitting, classificationStatus) {
    if(!page || String(page.text || '').trim())
      return null;
    if(classificationStatus === 'awaiting')
      return {label: '等待确认类别', detail: '在上方选定类别后开始识别', animated: false};
    if(classificationStatus === 'classifying')
      return {label: '正在判断类别…', animated: true};
    if(splitting)
      return {label: '分段重识别中…', animated: true};
    const label = {waiting: '等待识别…', queued: '排队中…', recognizing: '识别中…'}[page.status];
    if(label)
      return {label, animated: true};
    if(['failed', 'empty', 'truncated', 'cancelled'].includes(page.status))
      return {label: '', animated: false};
    return null;
  }

  function probabilityLabel(p) {
    return typeof p === 'number' && Number.isFinite(p) ? Math.round(p * 100) + '%' : '';
  }

  function classificationCard(doc, categories) {
    const c = doc.classification || {};
    // 第一次判断（没有轮次记录）不出卡片：标题旁的「判断中」和右侧插画已说明状态；
    // 只有经办人回答或补充描述后的再判断（第 2 轮起）才显示「正在重新判断」。
    if(c.status !== 'awaiting' && !(c.status === 'classifying' && (c.round || 1) >= 2))
      return null;
    const candidates = c.candidates || [], best = candidates[0], full = !!c.full_list;
    let options = candidates.map(candidate => {
      const percent = probabilityLabel(candidate.p);
      return {name: candidate.category, label: candidate.category + (percent ? ' · ' + percent : ''), subtitle: candidate.reason || ''};
    });
    if(full) {
      options = categories.map(item => {
        const percent = best && best.category === item.name ? probabilityLabel(best.p) : '';
        return {name: item.name, label: item.name, subtitle: percent ? '倾向 ' + percent : ''};
      });
      const first = best && options.find(item => item.name === best.category);
      if(first)
        options = [first].concat(options.filter(item => item !== first));
    }
    // 待确认倒计时（2026-12-07）：服务端给剩余秒数与超时去向，界面按本机时间倒数。
    const timeout = c.status === 'awaiting' && typeof c.timeout_seconds === 'number' && c.timeout_category ?
      {seconds: Math.max(0, c.timeout_seconds), category: c.timeout_category} : null;
    return {question: c.question || '请选择这份材料的类别', round: c.round || 1, full, busy: c.status === 'classifying', options,
      timeout};
  }

  function categoryBadge(doc) {
    const c = doc.classification || {}, name = doc.category || '未分类';
    if(c.status === 'awaiting') return {text: '待确认类别', tone: 'awaiting'};
    if(c.status === 'classifying') return {text: '判断中', tone: 'accent'};
    if(c.source === 'answered') return {text: name + ' · 经办人确认', tone: 'accent'};
    if(c.source === 'fallback') return {text: '未分类 · 通用模型', tone: 'neutral'};
    if(c.source === 'model') {
      const first = (c.candidates || [])[0], percent = first && probabilityLabel(first.p);
      return {text: name + ' · 智能' + (percent ? ' ' + percent : ''), tone: 'model'};
    }
    return {text: doc.sample ? name : name + ' · 手选', tone: 'neutral'};
  }

  // 原件页脚状态标签：识别完成返回 null（不显示），其余给出文案与色调（warn/run/idle）。
  function pageStateLabel(page, splitting) {
    if(!page)
      return null;
    if(splitting)
      return {text: '分段重识别中', tone: 'run'};
    if(page.status === 'done')
      return null;
    const tone = page.status === 'recognizing' ? 'run' : ['waiting', 'queued'].includes(page.status) ?
      'idle' : 'warn';
    return {text: statusNames[page.status] || '未知状态', tone};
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
      if((['empty', 'truncated'].includes(p.status) || (p.status === 'done' &&
          (p.warnings || []).some(w => w.code.startsWith('check_')))) && String(p.text || '').trim())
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

  // 修订 25：合并单元格表格以精简 HTML 保存；导出纯文本时转成每行一条、单元格以制表符分隔。
  function plainTables(text) {
    const entity = {'&lt;': '<', '&gt;': '>', '&amp;': '&', '&quot;': '"', '&#39;': "'"};
    return String(text).replace(/<table>[\s\S]*?<\/table>/gi, table => (table.match(/<tr>[\s\S]*?<\/tr>/gi) || [])
      .map(row => (row.match(/<td[^>]*>[\s\S]*?<\/td>/gi) || [])
        .map(cell => cell.replace(/<br\s*\/?>/gi, ' ').replace(/<[^>]+>/g, '').replace(/&(lt|gt|amp|quot|#39);/g, m => entity[m])).join('\t'))
      .join('\n'));
  }

  function combinedText(doc) {
    const pages = doc.pages || [];
    const header = '材料：' + String(doc.name || '') + '\n来源：' + exportSource(doc) + '\n识别状态：' +
      recognitionName(recognitionStatus(pages)) + '\n人工核对：' + (doc
        .review_status === 'reviewed' ?
        '已核对' : '未核对');
    return header + '\n\n' + pages.map((p, index) => '第 ' + (p.page_no || index + 1) +
      ' 页 · ' + (statusNames[p.status] || '未知状态') + '\n' + plainTables(p.text || '')).join('\n\n');
  }

  // 契约修订 32：合并流水 → CSV（UTF-8 BOM 由调用方加）。文本格以 = + - @ 等开头时前置单引号，防公式注入；
  // 纯数字（金额、日期）不加。
  function ledgerCSV(ledger) {
    const cell = value => {
      let text = value === null || value === undefined ? '' : String(value);
      if(/^[=+\-@\t\r\n]/.test(text.trimStart()) && !/^-?\d+(\.\d+)?$/.test(text))
        text = "'" + text;
      return /[",\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
    };
    return [ledger.columns || [], ...(ledger.rows || [])].map(row => row.map(cell).join(',')).join('\r\n') + '\r\n';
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
      // 修订 26：类别及其来源（user 上传时指定或人工改过，model 模型判定，answered 人工答复确认），p 为模型置信度。
      category: doc.category || null,
      classification: {
        source: (doc.classification || {}).source || null,
        p: (((doc.classification || {}).candidates || [])[0] || {}).p ?? null
      },
      pages: (doc.pages || []).map((p, index) => ({
        page: p.page_no || index + 1,
        status: p.status,
        warnings: p.warnings || [],
        original: p.model_text || '',

        text: p.text || ''
      }))
    }, null, 2);
  }
  function resultBlocks(value, lexer) {
    const source = String(value || ''), offsets = [0];
    let text = '';
    // marked normalizes CRLF; keep a map back to the textarea's original offsets.
    for(let i = 0; i < source.length; i++) {
      if(source[i] === '\r' && source[i + 1] === '\n')
        i++;
      text += source[i] === '\r' ? '\n' : source[i];
      offsets.push(i + 1);
    }
    const blocks = [];
    function add(type, start, end) {
      while(end > start && /\s/.test(text[end - 1]))
        end--;
      if(!text.slice(start, end).trim())
        return;
      blocks.push({type, start: offsets[start], end: offsets[end],
        source: source.slice(offsets[start], offsets[end])});
    }
    let cursor = 0;
    for(const token of lexer(text, {gfm: true})) {
      // Locate each token in order, including repeated content and reference definitions.
      const start = text.indexOf(token.raw, cursor);
      cursor = start + token.raw.length;
      if(token.type === 'space')
        continue;
      // 版面分析的合并单元格表格以精简 HTML 保存（修订 25），同样按表格渲染。
      const htmlTable = token.type === 'html' && /^\s*<table[\s>]/i.test(token.raw);
      if(token.type === 'table' || token.type === 'heading' || htmlTable) {
        add(token.type === 'heading' ? 'heading' : 'table', start, cursor);
        continue;
      }
      const first = token.raw.split('\n')[0].trim();
      const short = first.length <= 30 && !/[。；！？;!?]/.test(first);
      const numbered = /^(第[零〇一二三四五六七八九十百千万两\d]+条|[一二三四五六七八九十]+、)/.test(first);
      if(token.type === 'paragraph' && short && (numbered || blocks.length === 0)) {
        const end = start + token.raw.split('\n')[0].length;
        add(numbered ? 'heading' : 'title', start, end);
        add('text', end + 1, cursor);
      }
      else
        add('text', start, cursor);
    }
    // 模型常把表格末行（如「合计」）用空行隔开，单独成段后不再按表格渲染；紧跟表格且每行都像表格行的段并回表格。
    for(let i = blocks.length - 1; i > 0; i--) {
      const table = blocks[i - 1], row = blocks[i];
      const lines = row.source.split(/\r\n?|\n/).filter(line => line.trim());
      if(table.type !== 'table' || row.type === 'table' || !lines.length ||
        !lines.every(line => (line.match(/\|/g) || []).length >= 2))
        continue;
      table.end = row.end;
      table.source = table.source + '\n' + lines.join('\n');
      blocks.splice(i, 1);
    }
    return blocks;
  }

  function resultFragment(block, marked, purifier) {
    // Return a sanitized fragment, so no caller can insert untrusted HTML directly.
    return purifier.sanitize(marked.parser(marked.lexer(block.source, {gfm: true})), {
      ALLOWED_TAGS: ['table', 'thead', 'tbody', 'tr', 'th', 'td', 'br', 'strong', 'em', 'code',
        'p', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'ul', 'ol', 'li', 'blockquote', 'pre', 'hr', 'del', 'a'],
      ALLOWED_ATTR: ['rowspan', 'colspan'],
      FORBID_TAGS: ['script', 'style', 'img', 'iframe', 'form', 'input', 'object', 'embed', 'svg', 'math'],
      FORBID_ATTR: ['style', 'href', 'src', 'srcset', 'onerror', 'onclick'],
      ALLOW_DATA_ATTR: false,
      ALLOW_ARIA_ATTR: false,
      RETURN_DOM_FRAGMENT: true
    });
  }

  function blockCopyText(block, content) {
    if(block.type === 'table')
      return Array.from(content.querySelectorAll('tr'), row => Array.from(row.children,
        cell => cell.textContent.replace(/[\t\r\n]+/g, ' ').trim()).join('\t')).join('\n');
    return content.innerText === undefined ? content.textContent : content.innerText;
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

  // 契约修订 41：合并导出前的提醒；没有需要提醒的内容时返回空串。
  // 契约修订 45：流水账户信息的一行说明，没读到的项不写。
  function accountText(account) {
    const item = account || {}, parts = [];
    if(item.name)
      parts.push('户名 ' + item.name);
    if(item.number)
      parts.push('账号 ' + item.number);
    if(item.bank || item.issuer)
      parts.push(item.bank || item.issuer);
    if(item.currency)
      parts.push(item.currency);
    if(item.start && item.end)
      parts.push(item.start + ' 至 ' + item.end);
    return parts.join(' · ');
  }

  function mergeNotice(documents, accounts) {
    const names = items => items.slice(0, 3).map(item => '“' + item.name + '”').join('、') + (items.length > 3 ? ' 等' : '');
    const pick = test => documents.filter(test), parts = [];
    const pending = pick(item => !item.reviewed), noted = pick(item => item.notes), partial = pick(item => item.incomplete),
      repeated = pick(item => item.repeats);
    if(pending.length)
      parts.push(pending.length + ' 份还没有人工核对：' + names(pending) + '。');
    if(noted.length)
      parts.push(noted.length + ' 份有核验疑点，共 ' + noted.reduce((sum, item) => sum + item.notes, 0) + ' 处：' + names(noted) + '。');
    if(partial.length)
      parts.push(partial.length + ' 份有页面没有完整识别：' + names(partial) + '。');
    if(repeated.length)
      parts.push('有 ' + repeated.reduce((sum, item) => sum + item.repeats, 0) +
        ' 笔交易疑似在不同材料中重复，已在表中标出，没有删除，直接求和会重复计算。');
    const noticed = (accounts || []).filter(item => item.notes.length);
    if(noticed.length)
      parts.push(noticed.slice(0, 3).map(item => (item.number ? '尾号 ' + item.number.slice(-4) + ' 的账户' : '未读到账号的流水') + '：' +
        item.notes.slice(0, 2).join('；') + (item.notes.length > 2 ? ' 等 ' + item.notes.length + ' 处' : '') + '。').join(''));
    return parts.join('');
  }

  // 设置页显示用：字节项按 MB 展示；服务端未给单位的计数项补一个量词。
  const SETTING_UNITS = {
    upstream_retries: '次', max_concurrency: '页', max_region_concurrency: '块', max_pages: '页',
    max_documents_per_batch: '份', max_pages_per_batch: '页', password_min_length: '位'
  };

  function settingBytes(item) {
    return /_bytes$/.test(item.key);
  }

  function settingUnit(item) {
    if(settingBytes(item))
      return 'MB';
    return item.unit || SETTING_UNITS[item.key] || '';
  }

  function settingRangeText(item) {
    if(item.type === 'bool' || item.type === 'boolean' || typeof item.value === 'boolean')
      return '';
    if(item.type === 'string' || typeof item.value === 'string')
      return item.max != null ? '最长 ' + item.max + ' 字' : '';
    const scale = value => settingBytes(item) ? value / 1048576 : value, parts = [];
    if(item.min != null && item.max != null)
      parts.push(scale(item.min) + '–' + scale(item.max));
    if(item.default != null && typeof item.default !== 'object')
      parts.push('默认 ' + scale(item.default));
    return parts.join('，');
  }

  // 与已保存值不同的设置项（含待恢复默认的项），按 items 顺序返回 key。
  function changedSettings(items, raw, reset) {
    const resets = reset || [];
    return items.filter(item => {
      if(resets.includes(item.key))
        return true;
      if(!raw || !Object.prototype.hasOwnProperty.call(raw, item.key))
        return false;
      const value = raw[item.key];
      if(typeof value === 'boolean' || typeof item.value === 'boolean')
        return value !== item.value;
      if(item.key === 'api_key')
        return String(value || '') !== '';
      const saved = settingBytes(item) && typeof item.value === 'number' ? item.value / 1048576 : item.value;
      return String(value == null ? '' : value).trim() !== String(saved == null ? '' : saved);
    }).map(item => item.key);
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

  // 历史页上传时间：「MM/DD HH:mm」，不是今年的加年份「YYYY/MM/DD HH:mm」。
  function historyTime(value, now) {
    const d = new Date(value), ref = now || new Date();
    if(!value || Number.isNaN(d.getTime()))
      return '—';
    const pad = n => String(n).padStart(2, '0');
    const text = pad(d.getMonth() + 1) + '/' + pad(d.getDate()) + ' ' + pad(d.getHours()) + ':' +
      pad(d.getMinutes());
    return d.getFullYear() === ref.getFullYear() ? text : d.getFullYear() + '/' + text;
  }

  // 历史页识别标签：文案与色调（ok/run/warn/idle），数字来自 DocumentSummary 的页计数。
  function historyRecognition(item) {
    const doc = item || {}, total = Math.max(0, Number(doc.page_count) || 0);
    const done = Math.max(0, Number(doc.pages_done) || 0), failed = Math.max(0, Number(doc.pages_failed) || 0);
    if(doc.recognition === 'done')
      return {text: '识别完成', tone: 'ok'};
    if(doc.recognition === 'running')
      return {text: '识别中' + (total ? ' ' + Math.min(done, total) + '/' + total : ''), tone: 'run'};
    if(doc.recognition === 'waiting')
      return {text: '待识别', tone: 'idle'};
    return {text: failed ? failed + ' 页失败' : '需处理', tone: 'warn'};
  }

  // 核对列进度条：已核对满格；否则按识别完成页数占比，取 0–100 的整数。
  function historyProgress(item) {
    const doc = item || {}, total = Number(doc.page_count) || 0;
    if(doc.review_status === 'reviewed')
      return 100;
    if(total <= 0)
      return 0;
    return Math.max(0, Math.min(100, Math.round((Number(doc.pages_done) || 0) / total * 100)));
  }

  // 文件类型色块：扩展名大写（最多 4 位），PDF 与图片两类配色。
  function fileBadge(name, kind) {
    const match = /\.([a-z0-9]{1,4})$/i.exec(String(name || ''));
    const ext = match ? match[1].toUpperCase() : (kind === 'pdf' ? 'PDF' : 'IMG');
    return {ext: ext, kind: ext === 'PDF' || (!match && kind === 'pdf') ? 'pdf' : 'image'};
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

  // 图像估算会错位，当前不接入界面；保留算法供后续漏识别提示使用。
  function inkBands(rowInk, height) {
    if(!rowInk || !Number.isFinite(height) || height <= 0)
      return [];
    const bands = [], gap = Math.max(1, height * .004);
    const threshold = Math.max(1, (rowInk.width || 0) * .002);
    let band = null;
    for(let y = 0; y < Math.min(height, rowInk.length); y++) {
      if(rowInk[y] <= threshold)
        continue;
      if(!band || y - band.bottom >= gap) {
        band = {top: y, bottom: y + 1, ink: rowInk[y]};
        bands.push(band);
      }
      else {
        band.bottom = y + 1;
        band.ink += rowInk[y];
      }
    }
    const kept = bands.filter(b => b.bottom - b.top >= Math.max(2, height * .001));
    // 有逐行左右边界时记下行宽：字数与行宽成正比，比墨迹量（受笔画繁简影响）更稳。
    if(rowInk.left && rowInk.right)
      for(const b of kept) {
        let left = Infinity, right = -1;
        for(let y = b.top; y < b.bottom; y++)
          if(rowInk.left[y] >= 0) {
            left = Math.min(left, rowInk.left[y]);
            right = Math.max(right, rowInk.right[y]);
          }
        if(right >= left) {
          b.left = left;
          b.width = right - left + 1;
        }
      }
    return kept;
  }

  function locateBlocks(blocks, bands, height) {
    if(!blocks.length || !bands.length || !Number.isFinite(height) || height <= 0)
      return [];
    const weights = blocks.map(b => Math.max(1, String(b.source || b.text || '')
      .replace(/^\s*\|?\s*:?-{3,}.*$/gm, '')
      .replace(/<[^>]*>/g, '').replace(/!?(\[([^\]]*)\])\([^)]*\)/g, '$2')
      .replace(/^\s*(?:[-+]|\d+[.)])\s+/gm, '').replace(/[|#*_`~>\s]/g, '').length));
    const total = weights.reduce((a, b) => a + b, 0);
    // 表格等多行合成的高带按「几行高」放大，免得整张表只算一行宽。
    const heights = bands.map(b => b.bottom - b.top).sort((a, b) => a - b);
    const line = heights[Math.floor(heights.length / 2)];
    const mass = bands.map(b => b.width ? b.width * Math.max(1, (b.bottom - b.top) / line) : b.ink);
    const ink = mass.reduce((a, b) => a + b, 0);
    const lefts = bands.filter(b => b.width).map(b => b.left).sort((a, b) => a - b);
    const margin = lefts[Math.floor(lefts.length * .2)];
    const gaps = bands.slice(1).map((b, i) => b.top - bands[i].bottom).sort((a, b) => a - b);
    const gap = gaps[Math.floor(gaps.length / 2)];
    const starts = bands.map((b, i) => i > 0 && (b.width && b.left > margin + line * .8 ||
      b.top - bands[i - 1].bottom > gap * 1.4));
    const edges = [0], spare = bands.length >= blocks.length;
    let consumed = 0, cumulative = 0, edge = 0;
    for(let i = 0; i < blocks.length - 1; i++) {
      consumed += weights[i];
      const target = consumed / total * ink;
      while(edge < bands.length && cumulative + mass[edge] / 2 <= target) {
        cumulative += mass[edge];
        edge++;
      }
      // 行带够用时每块至少一带，且给后面的块留足，避免相邻小块叠在同一行。
      if(spare) {
        const low = edges[i] + 1, high = bands.length - (blocks.length - 1 - i);
        let fixed = Math.min(Math.max(edge, low), high);
        // 两带以内有段首（首行缩进或上方空隙偏大）时吸附过去，抵消大字号标题等带来的比例误差。
        for(const step of [0, 1, -1, 2, -2]) {
          const at = fixed + step;
          if(at >= low && at <= high && starts[at]) {
            fixed = at;
            break;
          }
        }
        for(; edge < fixed; edge++)
          cumulative += mass[edge];
        for(; edge > fixed; edge--)
          cumulative -= mass[edge - 1];
      }
      edges.push(edge);
    }
    edges.push(bands.length);
    return blocks.map((b, i) => {
      const start = Math.min(edges[i], bands.length - 1);
      const end = Math.max(start, edges[i + 1] - 1);
      return {top: bands[start].top / height, bottom: bands[end].bottom / height, exact: false};
    });
  }

  // XY-cut operates on ink rather than OCR text. No document coordinates or identities are used.
  function locateLayout(blocks, ink) {
    if(!Array.isArray(blocks))
      return null;
    if(!blocks.length)
      return [];
    if(!ink || !Number.isInteger(ink.width) || !Number.isInteger(ink.height) ||
      ink.width <= 0 || ink.height <= 0 || !ink.mask || ink.mask.length !== ink.width * ink.height)
      return null;
    const width = ink.width, height = ink.height, mask = ink.mask;
    const median = values => {
      values.sort((a, b) => a - b);
      return values.length ? values[Math.floor(values.length / 2)] : 1;
    };
    // Connected glyph heights give a line scale even when a table spans the page projection.
    // Run-length components avoid a per-pixel queue and eight neighbour visits per dark pixel.
    const glyphs = [], components = [], labels = [];
    let previous = [];
    function root(id) {
      while(labels[id].parent !== id) {
        labels[id].parent = labels[labels[id].parent].parent;
        id = labels[id].parent;
      }
      return id;
    }
    for(let y = 0; y < height; y++) {
      const current = [];
      let cursor = 0;
      for(let x = 0; x < width;) {
        if(!mask[y * width + x]) { x++; continue; }
        const left = x;
        while(x < width && mask[y * width + x]) x++;
        const id = labels.length;
        labels.push({left, right:x, top:y, bottom:y + 1, area:x - left, parent:id});
        current.push(id);
        while(cursor < previous.length && labels[previous[cursor]].right < left) cursor++;
        for(let p = cursor; p < previous.length && labels[previous[p]].left <= x; p++) {
          const a = root(id), b = root(previous[p]);
          if(a !== b) labels[a].parent = b;
        }
      }
      previous = current;
    }
    const merged = new Map();
    labels.forEach((part, id) => {
      const key = root(id), c = merged.get(key);
      if(c) {
        c.left = Math.min(c.left, part.left); c.right = Math.max(c.right, part.right);
        c.top = Math.min(c.top, part.top); c.bottom = Math.max(c.bottom, part.bottom); c.area += part.area;
      }
      else merged.set(key, {left:part.left,right:part.right,top:part.top,bottom:part.bottom,area:part.area});
    });
    merged.forEach(c => {
      if(c.area >= 4 && c.bottom - c.top >= 3 && c.bottom - c.top < height * .06 && c.right - c.left < width * .15) {
        glyphs.push(c.bottom - c.top);
        components.push(c);
      }
    });
    const line = Math.max(3, median(glyphs));
    function runs(values, threshold) {
      const result = [];
      let start = -1;
      for(let i = 0; i <= values.length; i++) {
        if(i < values.length && values[i] > threshold) {
          if(start < 0) start = i;
        }
        else if(start >= 0) {
          result.push([start, i]);
          start = -1;
        }
      }
      return result;
    }
    let leafCount = 0;
    function cut(l, t, r, b, depth) {
      const rows = new Uint32Array(b - t), cols = new Uint32Array(r - l);
      for(let y = t; y < b; y++) for(let x = l; x < r; x++) if(mask[y * width + x]) {
        rows[y - t]++; cols[x - l]++;
      }
      const ys = runs(rows, 0), xs = runs(cols, 0);
      if(!ys.length || !xs.length) return null;
      const left = l + xs[0][0], right = l + xs[xs.length - 1][1];
      const top = t + ys[0][0], bottom = t + ys[ys.length - 1][1];
      function parts(spans, gap) {
        const out = [], first = spans[0][0];
        let begin = first;
        for(let i = 1; i < spans.length; i++) if(spans[i][0] - spans[i - 1][1] >= gap) {
          out.push([begin, spans[i - 1][1]]); begin = spans[i][0];
        }
        out.push([begin, spans[spans.length - 1][1]]);
        return out;
      }
      const horizontal = parts(ys, line * .9), vertical = parts(xs, Math.max(line * 3, width * .035));
      if(depth < 12 && leafCount < 120 && (horizontal.length > 1 || vertical.length > 1)) {
        const axis = horizontal.length > 1 ? 'y' : 'x', spans = axis === 'y' ? horizontal : vertical;
        return {axis, children: spans.map(s => axis === 'y' ? cut(left, t + s[0], right, t + s[1], depth + 1) :
          cut(l + s[0], top, l + s[1], bottom, depth + 1)).filter(Boolean)};
      }
      const local = new Uint32Array(height);
      local.width = right - left;
      local.left = new Int32Array(height).fill(-1); local.right = new Int32Array(height).fill(-1);
      for(let y = top; y < bottom; y++) for(let x = left; x < right; x++) if(mask[y * width + x]) {
        local[y]++;
        if(local.left[y] < 0) local.left[y] = x;
        local.right[y] = x;
      }
      const bands = inkBands(local, height);
      if(!bands.length) return null;
      const rowLines = new Uint32Array(bottom - top), colLines = new Uint32Array(right - left);
      const verticalRun = new Uint32Array(right - left);
      for(let y = top; y < bottom; y++) {
        let horizontalRun = 0;
        for(let x = left; x < right; x++) {
          if(mask[y * width + x]) {
            horizontalRun++;
            verticalRun[x - left]++;
            rowLines[y - top] = Math.max(rowLines[y - top], horizontalRun);
            colLines[x - left] = Math.max(colLines[x - left], verticalRun[x - left]);
          }
          else { horizontalRun = 0; verticalRun[x - left] = 0; }
        }
      }
      const horizontalLines = runs(rowLines, (right - left) * .7).length;
      const verticalLines = runs(colLines, (bottom - top) * .7).length;
      const table = horizontalLines >= 3 && verticalLines >= 3;
      const graphic = !table && bottom - top > line * 3 &&
        (horizontalLines >= 1 || verticalLines >= 1);
      const capacity = table ? Math.max(horizontalLines * verticalLines, components.filter(c => c.left >= left && c.right <= right &&
        c.top >= top && c.bottom <= bottom).reduce((n, c) => n + (c.right - c.left) / Math.max(line * .7, c.bottom - c.top), 0)) :
        bands.reduce((n, band) => n + (band.bottom - band.top > line * 2 ?
          components.filter(c => c.left >= left && c.right <= right && c.top >= band.top && c.bottom <= band.bottom)
            .reduce((sum, c) => sum + (c.right - c.left) / Math.max(line * .7, c.bottom - c.top), 0) :
          band.width / Math.max(line, band.bottom - band.top)), 0);
      leafCount++;
      return {left, top, right, bottom, bands, capacity, type: table ? 'table' : graphic ? 'graphic' : 'text'};
    }
    const tree = cut(0, 0, width, height, 0);
    if(!tree) return null;
    function orders(node) {
      if(!node.children) return [[node]];
      const childOrders = node.children.map(orders);
      let permutations = [node.children.map((_, i) => i)];
      if(node.axis === 'x' && node.children.length <= 3) {
        function permute(prefix, rest) {
          if(!rest.length) { permutations.push(prefix); return; }
          rest.forEach(i => permute(prefix.concat(i), rest.filter(j => j !== i)));
        }
        permutations = []; permute([], node.children.map((_, i) => i));
      }
      const result = [];
      for(const permutation of permutations) {
        let combined = [[]];
        for(const i of permutation) {
          const next = [];
          for(const a of combined) for(const b of childOrders[i]) {
            if(next.length < 24) next.push(a.concat(b));
          }
          combined = next;
        }
        for(const sequence of combined) if(result.length < 24) result.push(sequence);
      }
      return result;
    }
    const weights = blocks.map(block => {
      const text = String(block.source || block.text || '').replace(/^\s*\|?\s*:?-{3,}.*$/gm, '')
        .replace(/<[^>]*>/g, '').replace(/!?(\[([^\]]*)\])\([^)]*\)/g, '$2')
        .replace(/^\s*(?:[-+]|\d+[.)])\s+/gm, '').replace(/[|#*_`~>\s]/g, '');
      return Math.max(1, Array.from(text).reduce((n, c) => n + (c.charCodeAt(0) < 256 ? .55 : 1), 0));
    });
    function align(leaves) {
      const n = blocks.length, m = leaves.length, stride = m + 1;
      const cost = new Float64Array((n + 1) * stride).fill(Infinity), back = [];
      const weightSum = [0], blockTables = [0];
      weights.forEach((w, i) => {
        weightSum.push(weightSum[i] + w);
        blockTables.push(blockTables[i] + (blocks[i].type === 'table' ? 1 : 0));
      });
      const groups = Array.from({length:m}, () => []);
      const fonts = leaves.map(v => median(v.bands.map(b => b.bottom - b.top)));
      for(let j = 0; j < m; j++) {
        let capacity = 0, tables = 0, graphics = 0, spatial = 0, font = 0;
        for(let end = j; end < m; end++) {
          const leaf = leaves[end];
          capacity += leaf.capacity;
          tables += leaf.type === 'table' ? 1 : 0;
          graphics += leaf.type === 'graphic' ? 1 : 0;
          font = Math.max(font, fonts[end]);
          if(end > j) {
            const a = leaves[end - 1], b = leaf;
            const xgap = Math.max(a.left - b.right, b.left - a.right, 0);
            const ygap = Math.max(a.top - b.bottom, b.top - a.bottom, 0);
            spatial += Math.max(0, xgap / width - .15) * 5 + (xgap > 0 && ygap > 0 ? 2 : 0);
          }
          groups[j].push({capacity, tables, graphics, spatial, font});
        }
      }
      cost[0] = 0;
      function update(i, j, ni, nj, extra, assignment) {
        const end = ni * stride + nj, value = cost[i * stride + j] + extra;
        if(value < cost[end] - 1e-9) {
          cost[end] = value; back[end] = {i, j, assignment};
        }
      }
      for(let i = 0; i <= n; i++) for(let j = 0; j < m; j++) {
        if(!Number.isFinite(cost[i * stride + j])) continue;
        const leaf = leaves[j];
        update(i, j, i, j + 1, leaf.type === 'graphic' ? .03 : .5 + Math.log1p(leaf.capacity) * .25, false);
        if(i === n) continue;
        // One leaf can hold consecutive blocks; one block can cover consecutive leaves.
        for(let nb = 1; nb <= n - i; nb++) for(let nl = 1; nl <= (nb === 1 ? m - j : 1); nl++) {
          const group = groups[j][nl - 1], weight = weightSum[i + nb] - weightSum[i];
          const capacity = group.capacity, isTable = blockTables[i + nb] > blockTables[i];
          const tables = group.tables, graphics = group.graphics;
          let extra = Math.abs(Math.log((weight + 3) / (capacity + 3)));
          extra += graphics * 3 + (isTable ? (tables ? 0 : 1.1) : tables * 2.5);
          if(blocks[i].type === 'title')
            extra += Math.max(0, Math.log(line * 1.7 / group.font)) * 3;
          extra += group.spatial + (nb - 1) * .15 + (nl - 1) * .12;
          update(i, j, i + nb, j + nl, extra, true);
        }
      }
      let i = n, j = m;
      const regions = new Array(n);
      while(i || j) {
        const prev = back[i * stride + j];
        if(!prev) return null;
        if(prev.assignment) {
          const selected = leaves.slice(prev.j, j);
          const bands = selected.reduce((all, leaf) => all.concat(leaf.bands), []).sort((a, b) => a.top - b.top);
          const ranges = i - prev.i === 1 ? [{top: Math.min(...selected.map(v => v.top)) / height,
            bottom: Math.max(...selected.map(v => v.bottom)) / height}] :
            locateBlocks(weights.slice(prev.i, i).map(w => ({text:'x'.repeat(Math.max(1, Math.round(w)))})), bands, height);
          // OCR may split one printed line across two blocks: include the boundary line in both.
          if(i - prev.i > 1 && bands.length > 1) {
            const mass = bands.map(b => b.width), totalMass = mass.reduce((a, b) => a + b, 0);
            const groupWeights = weights.slice(prev.i, i), totalWeight = groupWeights.reduce((a, b) => a + b, 0);
            let consumed = 0;
            for(let k = 0; k < ranges.length - 1; k++) {
              consumed += groupWeights[k];
              const target = consumed / totalWeight * totalMass;
              let cumulative = 0, at = 0;
              while(at < bands.length - 1 && cumulative + mass[at] < target) cumulative += mass[at++];
              ranges[k].bottom = Math.max(ranges[k].bottom, bands[at].bottom / height);
              ranges[k + 1].top = Math.min(ranges[k + 1].top, bands[at].top / height);
            }
          }
          for(let k = prev.i; k < i; k++) {
            const range = ranges[k - prev.i];
            const used = bands.filter(b => b.top / height < range.bottom && b.bottom / height > range.top);
            regions[k] = {left: Math.max(0, Math.min(...used.map(b => b.left)) / width - .004),
              top: Math.max(0, range.top - .004),
              right: Math.min(1, Math.max(...used.map(b => b.left + b.width)) / width + .004),
              bottom: Math.min(1, range.bottom + .004), exact: false};
          }
        }
        i = prev.i; j = prev.j;
      }
      return {cost: cost[n * stride + m], regions};
    }
    let best = null;
    for(const sequence of orders(tree)) {
      const result = align(sequence);
      if(result && (!best || result.cost < best.cost - 1e-9)) best = result;
    }
    return best ? best.regions : null;
  }

  function blockRegions(blocks, regions) {
    if(!Array.isArray(regions) || !regions.length || !regions.every(r =>
      r && Array.isArray(r.bbox) && r.bbox.length === 4 &&
      r.bbox.every(n => typeof n === 'number' && Number.isFinite(n) && n >= 0 && n <= 1) &&
      r.bbox[0] < r.bbox[2] && r.bbox[1] < r.bbox[3] &&
      Number.isInteger(r.start) && Number.isInteger(r.end) && r.start >= 0 && r.end > r.start))
      return null;
    return blocks.map(block => {
      let region = regions.find(r => r.start <= block.start && block.start < r.end);
      if(!region) {
        let most = 0;
        for(const r of regions) {
          const overlap = Math.min(block.end, r.end) - Math.max(block.start, r.start);
          if(overlap > most) {
            most = overlap;
            region = r;
          }
        }
      }
      return region ? {left: region.bbox[0], top: region.bbox[1], right: region.bbox[2],
        bottom: region.bbox[3], exact: true} : null;
    });
  }


  // 等结果时的轮询间隔：进度有变化就回到起始间隔，连续没变化就每次放慢 1.5 倍，直到上限。
  function nextPollDelay(previous, changed, base, max) {
    if(changed || !previous)
      return base;
    return Math.min(max, Math.round(previous * 1.5));
  }

  // 判断进度是否变化用的指纹：页面状态、完成页数、拆分与分类进度。
  function progressKey(doc) {
    if(!doc)
      return '';
    return JSON.stringify([doc.id, doc.version, doc.recognition, doc.pages_done, doc.pages_failed,
      doc.split_status, doc.split_done, doc.classification || null,
      (doc.pages || []).map(page => page.status)]);
  }

  const api = {
    inkBands,
    locateBlocks,
    locateLayout,
    blockRegions,
    splitPoints,
    historyDateRange,
    historyTime,
    historyRecognition,
    historyProgress,
    fileBadge,
    shortTime,
    DEFAULT_MODEL_PROMPT,
    MODEL_PRESETS,
    modelEndpoint,
    isExternalModel,
    validateModel,
    exportSource,
    shortModelLabel,
    statusNames,
    recognitionStatus,
    recognitionName,
    pendingIllustration,
    categoryBadge,
    classificationCard,
    pageStateLabel,
    reviewReadiness,
    validateFile,

    sniffType,
    scaleToFit,
    combinedText,
    resultJSON,
    ledgerCSV,
    resultBlocks,
    blockCopyText,
    resultFragment,
    validateSettings,
    accountText,
    mergeNotice,
    settingUnit,
    settingRangeText,
    changedSettings,
    listQuery,

    mergeDocument,
    validatePassword,
    nextPollDelay,
    progressKey
  };
  if(typeof module !== 'undefined' && module.exports)
    module.exports = api;
  else
    root.OCRCore = api;
})(typeof window === 'undefined' ? globalThis : window);
