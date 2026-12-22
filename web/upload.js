(function(root) {
  'use strict';

  function create(options) {
    const api = options.api, ui = OCRUI, work = options.work;
    let busy = false;
    const pending = new Map();
    const pickers = ['upload-category'];
    const batches = new Map();
    let categories = [], selection = null, refreshSerial = 0, batchKey = '';
    let loadingCategories = Promise.resolve();

    function restoreBatches() {
      const user = options.user && options.user();
      const key = user && 'ocr.upload-batches.' + user.id;
      if(!key || key === batchKey) return;
      batches.clear();
      batchKey = key;
      try {
        const saved = JSON.parse(sessionStorage.getItem(key) || '[]');
        for(const ids of saved) {
          if(Array.isArray(ids) && ids.every(Number.isInteger))
            ids.forEach(id => batches.set(id, ids));
        }
      }
      catch(error) { /* 本机禁用会话存储时仍可确认本次上传。 */ }
    }

    function saveBatch(docId, batch) {
      restoreBatches();
      batch.push(docId);
      batches.set(docId, batch);
      try {
        if(batchKey)
          sessionStorage.setItem(batchKey, JSON.stringify(Array.from(new Set(batches.values()))));
      }
      catch(error) { /* 容量不足时保留内存中的批次。 */ }
    }

    function updateNote() {
      ui.$('upload-note-row').hidden = ui.$('upload-category').value !== '智能识别';
      ui.$('upload-note-count').textContent = Array.from(ui.$('upload-note').value || '').length + ' / 200';
    }
    ui.$('upload-note').addEventListener('input', updateNote);

    // 契约修订 23：复选框默认跟随所选类别；经办人改过才随材料发送 layout，固定为本份材料的设定。
    let layoutTouched = false;
    function updateLayout() {
      const settings = options.settings() || {};
      const available = !!(settings.capabilities && settings.capabilities.layout);
      ui.$('upload-layout-row').hidden = !available;
      if(!available || layoutTouched)
        return;
      const chosen = ui.$('upload-category').value;
      const item = categories.find(c => c.name === chosen);
      ui.$('upload-layout').checked = !!(item && item.layout_mode);
      layoutHint(chosen === '智能识别' ? '默认按分类结果对应类别的设置' :
        item && item.layout_mode ? '该类别默认开启' : '');
      updateModel();
    }
    // 开关旁不放说明文字，说明放进悬停提示。
    function layoutHint(text) {
      ui.$('upload-layout-hint').textContent = text;
      ui.$('upload-layout-row').title = '先做版面分析再识别' + (text ? '；' + text : '');
    }
    ui.$('upload-layout').addEventListener('change', () => {
      layoutTouched = true;
      layoutHint('本次手动设定');
      updateModel();
    });

    // 2026-12-10：管理员上传时可指定识别模型。上传框右下角的模型标签对管理员换成下拉框，默认按类别；
    // 勾选复杂版面时走版面分析服务，下拉框禁用且不发模型。经办人仍只看到标签。
    async function refreshModels() {
      const user = options.user && options.user();
      const select = ui.$('upload-model');
      let items = [];
      if(user && user.role === 'admin') {
        try {
          items = ((await api.listModels()).items || []).filter(m => m.protocol !== 'paddlex_layout');
        }
        catch(error) {
          items = [];
        }
      }
      const keep = select.value;
      select.textContent = '';
      if(items.length) {
        const auto = document.createElement('option');
        auto.value = '';
        auto.textContent = '跟随类别';
        select.appendChild(auto);
        for(const item of items) {
          const option = document.createElement('option');
          option.value = String(item.id);
          // 内置模型名字固定叫「默认模型」，看不出是哪个，改显示实际模型名。
          option.textContent = item.builtin ? (item.model || '未配置') + '（内置）' : item.name;
          option.title = item.model;
          select.appendChild(option);
        }
      }
      select.value = items.some(m => String(m.id) === keep) ? keep : '';
      select.hidden = !items.length;
      ui.$('upload-model-label').hidden = !!items.length;
      updateModel();
    }

    function updateModel() {
      const select = ui.$('upload-model');
      const layout = !ui.$('upload-layout-row').hidden && ui.$('upload-layout').checked;
      select.disabled = layout;
      select.title = layout ? '复杂版面走版面分析服务，不用此处的模型' : select.value ?
        '本次指定，改类别也不变；提示词用模型自带的；类别默认的复杂版面不再生效' : '仅管理员可选；经办人按类别选择模型';
    }
    ui.$('upload-model').addEventListener('change', updateModel);

    function modelChoice() {
      const select = ui.$('upload-model');
      return !ui.$('home').hidden && !select.hidden && !select.disabled && select.value ? Number(select.value) : null;
    }

    function layoutChoice() {
      return layoutTouched && !ui.$('home').hidden && !ui.$('upload-layout-row').hidden ?
        ui.$('upload-layout').checked : null;
    }

    // 首页按启用类别展示图标与名称，仅作能力说明，不可点击。
    const ICONS = {certificate: 'id-badge-2', bank_statement: 'building-bank', voucher: 'receipt',
      financial_statement: 'report-money', contract: 'license', trade_document: 'ship',
      business_form: 'forms', general_document: 'file-text', other: 'files'};
    function renderShowcase(items) {
      const list = ui.$('home-categories');
      list.textContent = '';
      for(const item of items) {
        const li = document.createElement('li');
        const badge = document.createElement('span');
        badge.className = 'category-icon';
        const icon = document.createElement('i');
        icon.className = 'ti ti-' + (ICONS[item.code] || 'folder');
        icon.setAttribute('aria-hidden', 'true');
        badge.appendChild(icon);
        const text = document.createElement('div');
        const name = document.createElement('b');
        name.textContent = item.name;
        text.appendChild(name);
        if(item.description) {
          const note = document.createElement('small');
          note.textContent = item.description;
          text.appendChild(note);
          li.title = item.description;
        }
        li.appendChild(badge);
        li.appendChild(text);
        list.appendChild(li);
      }
      ui.$('home-categories-section').hidden = !items.length;
    }

    // 首页与工作台各有一个类别下拉框，选择互相同步；没有启用类别时隐藏。
    async function refreshCategories() {
      restoreBatches();
      const serial = ++refreshSerial;
      let items = [];
      try {
        items = (await api.listCategories()).items || [];
      }
      catch(error) {
        items = [];
      }
      if(serial !== refreshSerial)
        return;
      categories = items;
      const smart = !!options.settings().classify_enabled && items.length > 0;
      if(selection !== '' && !items.some(item => item.name === selection) && !(smart && selection === '智能识别'))
        selection = smart ? '智能识别' : null;
      for(const id of pickers) {
        const select = ui.$(id);
        select.textContent = '';
        if(smart) {
          const option = document.createElement('option');
          option.value = '智能识别';
          option.textContent = '智能识别（推荐）';
          select.appendChild(option);
        }
        const auto = document.createElement('option');
        auto.value = '';
        auto.textContent = '不指定类别';
        select.appendChild(auto);
        for(const item of items) {
          const option = document.createElement('option');
          option.value = item.name;
          option.textContent = item.name;
          if(item.description)
            option.title = item.description;
          select.appendChild(option);
        }
        select.value = selection || '';
      }
      renderShowcase(items);
      await refreshModels();
      ui.$('upload-category-row').hidden = !items.length;
      updateNote();
      updateLayout();
      if(work.refreshClassification)
        work.refreshClassification();
    }
    for(const id of pickers)
      ui.$(id).addEventListener('change', event => {
        selection = event.target.value;
        for(const other of pickers)
          ui.$(other).value = event.target.value;
        updateNote();
        updateLayout();
      });

    async function uploadPages(doc, total, produce) {
      const state = {
        done: 0,
        total: total,
        failed: 0
      };
      work.uploadProgress(doc, state);
      const failed = [], flights = new Set();

      async function emit(blob, index) {
        const entry = {
          n: index + 1,
          blob: blob
        };
        const flight = (async () => {
          try {
            await api.uploadPage(doc.id, entry.n, blob, blob.type);
            state.done++;
          }
          catch(error) {
            failed.push(entry);
            state.failed++;
            ui.toast(doc.name + ' 第 ' + entry.n + ' 页：' + error.message);
          }
          work.uploadProgress(doc, state);
        })();
        flights.add(flight);
        flight.then(() => flights.delete(flight));
        if(flights.size >= 2)
          await Promise.race(Array.from(flights));
      }
      try {
        await produce(emit);
      }
      finally {
        await Promise.all(Array.from(flights));
      }
      if(failed.length)
        pending.set(doc.id, {
          doc: doc,
          blobs: failed
        });
      else
        pending.delete(doc.id);
      await work.refresh();
      if(!failed.length)
        await work.uploadDone(doc.id);
      return failed.length;
    }

    // 契约修订 20：服务器装有 PDF 拆分组件时，整份上传，由服务器边拆边识别。
    function serverPdf() {
      const settings = options.settings();
      return !!(settings.capabilities && settings.capabilities.server_pdf);
    }

    async function sendPdf(doc, file) {
      const state = {
        done: 0,
        total: 1,
        failed: 0,
        percent: 0
      };
      work.uploadProgress(doc, state);
      try {
        await api.uploadPdf(doc.id, file, (loaded, total) => {
          state.percent = Math.min(99, Math.floor(loaded * 100 / total));
          work.uploadProgress(doc, state);
        });
      }
      catch(error) {
        pending.set(doc.id, {
          doc: doc,
          file: file
        });
        state.failed = 1;
        work.uploadProgress(doc, state);
        throw error;
      }
      pending.delete(doc.id);
      await work.uploadDone(doc.id);
      await work.open(doc.id);
      return doc;
    }

    // 契约修订 46：上传前按文件内容查重。查不了（读取失败、断网）时不拦上传。
    // 返回 {hashes: 文件→SHA-256, skip: 不传的文件, open: 要打开的已有材料, cancel}。
    async function screen(files) {
      const hashes = new Map(), first = new Map(), repeated = [];
      const limits = options.settings().limits, valid = files.filter(file => OCRCore.validateFile(file, limits).ok);
      const none = {hashes: hashes, skip: new Set()};
      try {
        if(valid.reduce((sum, file) => sum + file.size, 0) > 20 * 1048576)
          ui.toast('正在检查是否上传过…');
        for(const file of valid)
          hashes.set(file, await OCRDigest.sha256(file));
        if(!hashes.size)
          return none;
        const found = new Map();
        const all = Array.from(new Set(hashes.values()));
        for(let i = 0;i < all.length;i += 500)
          (await api.checkDuplicates(all.slice(i, i + 500))).duplicates.forEach(item => found.set(item.sha256, item));
        for(const file of valid) {
          const hash = hashes.get(file), old = found.get(hash);
          if(old)
            repeated.push({file: file, old: old});
          else if(first.has(hash))
            repeated.push({file: file, twin: first.get(hash)});
          else
            first.set(hash, file);
        }
      }
      catch(error) {
        return none;
      }
      if(!repeated.length)
        return none;
      const rest = valid.length - repeated.length, known = repeated.find(item => item.old), actions = [
        {text: '取消', value: ''}, {text: valid.length > 1 ? '全部重新上传' : '仍然上传', value: 'all'}];
      if(rest)
        actions.push({text: '只传其余 ' + rest + ' 份', value: 'rest', primary: true});
      else
        actions.push({text: '打开已有材料', value: 'open', primary: true});
      const lines = repeated.slice(0, 6).map(describe);
      if(repeated.length > 6)
        lines.push('等 ' + repeated.length + ' 份');
      const choice = await ui.choose(valid.length > 1 ? repeated.length + ' 份文件重复' : '这份文件已经上传过', lines, actions);
      if(choice === 'all')
        return none;
      if(choice === 'rest')
        return {hashes: hashes, skip: new Set(repeated.map(item => item.file))};
      return {hashes: hashes, skip: new Set(valid), cancel: true, open: choice === 'open' ? known.old.document.id : null};
    }

    function describe(item) {
      if(item.twin)
        return '“' + item.file.name + '”与本次所选的“' + item.twin.name + '”内容相同';
      const doc = item.old.document;
      return '“' + item.file.name + '”已于 ' + ui.time(doc.created_at) + ' 上传' +
        (doc.name === item.file.name ? '' : '，当时名为“' + doc.name + '”') + '（' + doc.category + '，' +
        OCRCore.recognitionName(doc.recognition) + '，' + (doc.review_status === 'reviewed' ? '已核对' : '待核对') + '）' +
        (item.old.count > 1 ? '，共传过 ' + item.old.count + ' 次' : '');
    }

    async function importFiles(files) {
      if(busy) {
        ui.toast('正在上传材料，请等待本次上传完成');
        return;
      }
      busy = true;
      let selected = Array.from(files), known;
      const errors = [];
      let cancelled = false;
      const batch = [];
      let count = 0;
      ui.$('file-input').value = '';
      try {
        await loadingCategories;
        const checked = await screen(selected);
        known = checked.hashes;
        if(checked.cancel) {
          cancelled = true;
          if(checked.open)
            await work.open(checked.open);
          return;
        }
        selected = selected.filter(file => !checked.skip.has(file));
        const chosen = ui.$('upload-category').value;
        const note = chosen === '智能识别' && !ui.$('home').hidden ? (ui.$('upload-note').value || '').trim() : '';
        const layout = layoutChoice(), model = modelChoice();
        await work.flush();
        for(const file of selected) {
          try {
            const limits = options.settings().limits, check = OCRCore.validateFile(
              file, limits);
            if(!check.ok)
              throw new Error(check.reason);
            ui.toast('正在处理 ' + file.name);
            const consume = async (total, produce) => {
              const fileCategory = check.type === 'pdf' ? 'PDF 文档' : '图片';
              const body = {
                name: file.name,
                category: chosen || fileCategory,
                page_count: total
              };
              if(known.has(file)) body.file_sha256 = known.get(file);
              if(layout !== null) body.layout = layout;
              if(model !== null) body.model_id = model;
              if(chosen === '智能识别') {
                body.file_category = fileCategory;
                if(note) body.note = note;
              }
              const doc = (await api.createDocument(body)).document;
              if(selected.length > 1)
                saveBatch(doc.id, batch);
              await work.open(doc.id);
              return uploadPages(doc, total, produce);
            };
            let failures;
            if(check.type === 'pdf' && serverPdf()) {
              const body = {
                name: file.name,
                category: chosen || 'PDF 文档',
                server_split: true
              };
              if(known.has(file)) body.file_sha256 = known.get(file);
              if(layout !== null) body.layout = layout;
              if(model !== null) body.model_id = model;
              if(chosen === '智能识别') {
                body.file_category = 'PDF 文档';
                if(note) body.note = note;
              }
              const doc = (await api.createDocument(body)).document;
              if(selected.length > 1)
                saveBatch(doc.id, batch);
              await sendPdf(doc, file);
              ui.toast(file.name + '：已上传，服务器正在拆页，可以关闭网页');
              count++;
              continue;
            }
            if(check.type === 'pdf')
              failures = await OCRMedia.stream(file, limits, consume);
            else {
              const blobs = await OCRMedia.convert(file, limits);
              failures = await consume(blobs.length, async (emit) => {
                for(let i = 0;i < blobs.length;i++)
                  await emit(blobs[i], i);
              });
            }
            count++;
            if(failures)
              errors.push(file.name + '：' + failures + ' 页上传失败，可点击“重传失败页”');
          }
          catch(error) {
            errors.push(file.name + '：' + error.message);
          }
        }
      }
      finally {
        busy = false;
        if(!errors.length && !cancelled) {      // 取消的留着说明和选项，改选文件后还能用
          ui.$('upload-note').value = '';
          updateNote();
          layoutTouched = false;
          updateLayout();
        }
        renderRetry();
      }
      ui.toast('已处理 ' + count + ' / ' + selected.length + ' 份材料' + (errors.length ? '；' +
        errors.join('；') : ''));
    }

    function renderRetry() {
      const doc = work.current();
      ui.$('retry-upload').hidden = !(doc && pending.has(doc.id));
    }

    async function retry() {
      const doc = work.current(), entry = doc && pending.get(doc.id);
      if(!entry || busy)
        return;
      busy = true;
      try {
        if(entry.file) {
          await sendPdf(entry.doc, entry.file);
          return;
        }
        await uploadPages(entry.doc, entry.blobs.length, async (emit) => {
          for(const item of entry.blobs)
            await emit(item.blob, item.n - 1);
        });
      }
      finally {
        busy = false;
        renderRetry();
      }
    }
    ui.$('retry-upload').onclick = ui.guard(retry);

    // 上传中断后（本次会话里已没有原文件）由用户重新选择 PDF，接着上传到同一份材料。
    function reuploadPdf(doc) {
      return new Promise((resolve, reject) => {
        const input = document.createElement('input');
        input.type = 'file';
        input.accept = '.pdf,application/pdf';
        input.onchange = async () => {
          const file = input.files && input.files[0];
          if(!file) return resolve();
          if(!/\.pdf$/i.test(file.name) && file.type !== 'application/pdf')
            return reject(new Error('请选择 PDF 文件'));
          if(busy)
            return reject(new Error('正在上传其他材料，请稍后再试'));
          busy = true;
          try {
            await sendPdf(doc, file);
            ui.toast(file.name + '：已上传，服务器正在拆页');
            resolve();
          }
          catch(error) {
            reject(error);
          }
          finally {
            busy = false;
            renderRetry();
          }
        };
        input.click();
      });
    }
    // 工作台侧栏的「上传材料」跳转首页上传区（app.js），在首页选好类别等选项后再选文件。
    ui.$('upload-home').onclick = () => ui.$('file-input').click();
    ui.$('file-input').onchange = ui.guard(e => importFiles(e.target.files));
    for(const name of ['dragenter', 'dragover'])
      ui.$('drop-zone').addEventListener(name, e => {
        e.preventDefault();
        ui.$('drop-zone').classList.add('dragging');
      });
    ui.$('drop-zone').addEventListener('dragleave', () => ui.$('drop-zone').classList
      .remove('dragging'));
    ui.$('drop-zone').addEventListener('drop', ui.guard(e => {
      e.preventDefault();
      ui.$('drop-zone').classList.remove('dragging');
      return importFiles(e.dataTransfer.files);
    }));
    root.addEventListener('dragover', e => e.preventDefault());
    root.addEventListener('drop', e => e.preventDefault());
    return {
      importFiles: importFiles,
      renderRetry: renderRetry,
      retry: retry,
      reuploadPdf: reuploadPdf,
      refreshCategories: () => (loadingCategories = refreshCategories()),
      categories: () => categories,
      batchIds: id => batches.get(id) || [],
      busy: () => busy,
      clear: () => {
        pending.clear();
        batches.clear();
        try { if(batchKey) sessionStorage.removeItem(batchKey); } catch(error) {}
        batchKey = '';
        categories = [];
        refreshSerial++;
        selection = null;
        ui.$('upload-note').value = '';
        layoutTouched = false;
        ui.$('upload-model').textContent = '';
        ui.$('upload-model').hidden = true;
        ui.$('upload-model-label').hidden = false;
      }
    };
  }
  root.OCRUpload = {
    create: create
  };
})(window);
