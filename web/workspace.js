(function(root) {
  'use strict';

  function create(options) {
    const api = options.api, core = OCRCore, ui = OCRUI, $ = ui.$, el = ui.el, button = ui
      .button;
    let current = null, pageIndex = 0, mode = 'parsed', zoom = 1, list = [], total = 0,
      listPage = 1, favorites = false, query = '', filter = {
        order: 'desc'
      }, listSerial = 0, pollBusy = false, listBusy = false, active = false;
    let listLoading = false, listLoaded = false, listError = false;
    const samples = [], cache = new Map(), uploadStates = new Map();
    const splitQueue = [], splitPending = new Set(), splitSeen = new Set();
    let splitRunning = false, splitEpoch = 0;
    let searchTimer, deleteTarget = null;
    $('mobile-pane-switch').onclick = event => {
      const target = event.target.closest('button[data-mobile-pane]');
      if(!target)
        return;
      const pane = target.dataset.mobilePane;
      $('work-detail').dataset.mobilePane = pane;
      $('mobile-original').setAttribute('aria-pressed', String(pane === 'original'));
      $('mobile-text').setAttribute('aria-pressed', String(pane === 'text'));
    };
    const editor = OCREditor.create({
      api: api,
      onState: () => {
        if(current) {
          renderMeta();
          if(mode !== 'edit')
            renderText();
        }
      }
    });
    const splitButton = button('分段重新识别', ui.guard(async () => {
      if(current && p())
        queueSplit(current, p(), false);
    }), 'secondary');
    splitButton.id = 'split-recognize';
    splitButton.hidden = true;
    $('retry').after(splitButton);
    const more = button('加载更多', ui.guard(async () => {
      listPage++;
      await loadList(true);
    }), 'small-primary');
    more.id = 'load-more';
    $('document-list').after(more);

    function p() {
      return current && current.pages[pageIndex];
    }

    function splitKey(doc, page) {
      return 'ocr-split:' + (options.user() || {}).id + ':' + doc.id + ':' + page.id;
    }

    function seenSplit(key) {
      try {
        return splitSeen.has(key) || sessionStorage.getItem(key) === '1';
      }
      catch(error) {
        return splitSeen.has(key);
      }
    }

    function queueSplit(doc, page, automatic) {
      const key = splitKey(doc, page);
      if(doc.sample || !doc.editable || !page.image_url || page.image_purged ||
        splitPending.has(key) || automatic && seenSplit(key))
        return;
      splitSeen.add(key);
      try {
        sessionStorage.setItem(key, '1');
      }
      catch(error) {
      }
      splitPending.add(key);
      splitQueue.push({doc, pageId: page.id, key, automatic, epoch: splitEpoch});
      Promise.resolve().then(drainSplits);
    }

    function autoSplit(doc) {
      if(!active || !doc || doc.sample || !doc.editable)
        return;
      for(const page of doc.pages)
        if(page.status === 'truncated' && page.finish_reason !== 'split')
          queueSplit(doc, page, true);
    }

    function pageStatus(doc, page) {
      return splitPending.has(splitKey(doc, page)) ? '分段重识别中' : core.statusNames[page.status];
    }

    async function drainSplits() {
      if(splitRunning)
        return;
      splitRunning = true;
      try {
        while(splitQueue.length) {
          const item = splitQueue.shift(), doc = item.doc;
          try {
            if(item.epoch !== splitEpoch || !options.user())
              continue;
            await editor.flush(doc);
            applyRemote(doc, (await api.getDocument(doc.id)).document);
            const page = doc.pages.find(x => x.id === item.pageId);
            if(!page || !doc.editable || !page.image_url || page.image_purged ||
              item.automatic && (page.status !== 'truncated' || page.finish_reason === 'split'))
              continue;
            if(current === doc)
              render();
            const response = await api.request('/auth/me');
            const parts = item.automatic && page.finish_reason === 'length' ? 3 : 2;
            const strips = await OCRMedia.split(page.image_url, parts, response.settings.limits);
            await editor.flush(doc);
            if(item.epoch !== splitEpoch || !options.user())
              continue;
            const result = await api.request('/documents/' + doc.id + '/pages/' + page.page_no + '/split', {
              method: 'POST', body: {strips, version: page.version}
            });
            if(item.epoch !== splitEpoch)
              continue;
            applyRemote(doc, Object.assign({}, doc, {review_status: 'pending',
              pages: doc.pages.map(x => x.id === item.pageId ? result.page : x)}));
            applyRemote(doc, (await api.getDocument(doc.id)).document);
          }
          catch(error) {
            if(item.epoch === splitEpoch)
              ui.toast(error.message);
          }
          finally {
            splitPending.delete(item.key);
            if(item.epoch === splitEpoch && current === doc)
              render();
          }
        }
      }
      finally {
        splitRunning = false;
      }
    }

    function dirtyAny() {
      return editor.dirty();
    }

    async function flush() {
      await editor.flush();
    }
    // 轮询按页版本合并；本地尚未保存的页由编辑器脏标记保护。

    function applyRemote(doc, remote) {
      const dirty = editor.dirtyPages(doc), merged = core.mergeDocument(doc, remote,
        dirty), old = doc.pages || [];
      const pages = merged.pages.map(fresh => {
        const previous = old.find(x => x.page_no === fresh.page_no);
        if(previous) {
          Object.assign(previous, fresh);
          return previous;
        }
        return fresh;
      });
      Object.assign(doc, merged, {
        pages: pages
      });
      return doc;
    }

    async function loadList(append) {
      const serial = ++listSerial;
      listLoading = true;
      listError = false;
      renderList();
      try {
        const result = await api.listDocuments(core.listQuery(Object.assign({
          mine: favorites ? undefined : 1,
          favorite: favorites ? 1 : undefined,
          q: query,
          page: listPage,
          page_size: 50
        }, filter)));
        if(serial !== listSerial)
          return;
        list = append ? list.concat(result.items) : result.items;
        total = result.total;
        listLoaded = true;
      }
      catch(error) {
        if(serial === listSerial)
          listError = true;
        throw error;
      }
      finally {
        if(serial === listSerial) {
          listLoading = false;
          renderList();
        }
      }
    }

    function sampleMatches(d) {
      return (!favorites || d.favorite) && (!query || d.name.toLowerCase().includes(query
        .toLowerCase())) && (!filter.kind || d.kind === filter.kind) && (!filter
          .recognition || core
            .recognitionStatus(d.pages) === filter.recognition);
    }

    function renderList() {
      $('document-list').textContent = '';
      const visible = samples.filter(sampleMatches).slice().reverse().concat(list);
      for(const d of visible) {
        const row = el('div', undefined, 'doc-row' + (current &&
          current.id === d.id ? ' active' : ''));
        const b = button('', ui.guard(() => open(d.id)), 'doc-open'), main =
          el('div', undefined, 'doc-row-main');
        row.dataset.documentId = String(d.id);
        main.append(el('b', d.name));
        // 识别完成是常态，列表行不再写出，只提示上传进度和需要关注的状态
        const progress = uploadStates.get(d.id), status = d.pages ? core.recognitionStatus(
          d.pages) : d.recognition, state = progress ? '上传 ' + progress.done + '/' +
            progress.total + (progress.failed ? ' · ' + progress.failed + ' 页失败' : '') :
            status === 'done' ? '' : core.recognitionName(status);
        const pages = (d.page_count || d.pages && d.pages.length || 0) + ' 页';
        main.append(el('small', (d.sample ? '示例 · ' : core.shortTime(d.created_at) + ' · ') +
          pages + (state ? ' · ' + state : '')));
        b.append(el('span', d.kind === 'pdf' ? 'PDF' : 'IMG', 'doc-symbol'), main);
        const actions = el('div', undefined, 'doc-actions');
        const favorite = button(d.favorite ? '★' : '☆', ui.guard(() => toggleFavorite(d)),
          'doc-action doc-favorite' + (d.favorite ? ' is-favorite' : ''));
        const label = d.favorite ? '取消收藏' : '收藏';
        favorite.setAttribute('aria-label', label);
        favorite.title = label;
        actions.append(favorite);
        if(d.editable !== false) {
          const remove = button('', () => {
            deleteTarget = d;
            $('delete-message').textContent = '删除后「' + d.name +
              '」将从列表和历史记录中移除，原件 7 天后清理。确定删除？';
            $('delete-dialog').showModal();
          }, 'doc-action doc-delete');
          const icon = document.createElementNS('http:' + '/' + '/www.w3.org/2000/svg', 'svg');
          icon.setAttribute('viewBox', '0 0 24 24');
          icon.setAttribute('aria-hidden', 'true');
          const path = document.createElementNS(icon.namespaceURI, 'path');
          path.setAttribute('d', 'M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7M14 10v7');
          icon.append(path);
          remove.append(icon);
          remove.setAttribute('aria-label', '删除');
          remove.title = '删除';
          actions.append(remove);
        }
        row.append(b, actions);
        $('document-list').append(row);
      }
      if(!visible.length || listLoading || listError) {
        const message = listLoading || !listLoaded && !listError ? '加载中…' : listError ?
          '加载失败，请重试' : '未找到匹配材料';
        $('document-list').append(el('p', message, 'muted list-message'));
      }
      more.hidden = listLoading || listError || list.length >= total;
    }

    async function open(id) {
      await flush();
      const sample = samples.find(d => d.id === id);
      let doc = sample;
      if(!doc) {
        const response = await api.getDocument(id);
        doc = cache.has(id) ? applyRemote(cache.get(id), response.document) : response
          .document;
        cache.set(id, doc);
      }
      current = doc;
      pageIndex = 0;
      zoom = 1;
      mode = 'parsed';
      await options.route('workspace');
      render();
    }

    async function addSample(index) {
      const s = OCRSamples[index], id = 'sample-' + index;
      let doc = samples.find(d => d.id === id);
      if(!doc) {
        doc = {
          id: id,
          name: s.name,
          title: s.title,
          category: s.category,
          sample: true,

          editable: true,
          kind: /\.pdf$/i.test(s.name) ? 'pdf' : 'image',
          created_at: new Date()
            .toISOString(),
          page_count: s.pages.length,
          review_status: 'pending',

          version: 1,

          pages: s
            .pages.map((text, i) => ({
              page_no: i + 1,
              version: 1,
              text: s.exception && i === 1 ? text.slice(0, 36) : text,
              model_text: s.exception && i === 1 ? text.slice(0, 36) : text,

              source: text,

              status: s.exception && i === 1 ? 'truncated' : 'done'
            }))
        };
        samples.push(doc);
      }
      await open(id);
    }

    function renderSource() {
      const page = p(), stage = $('original-stage');
      stage.textContent = '';
      if(!page)
        return;
      if(current.sample) {
        const paper = el('article', undefined, 'document-paper');
        paper.append(el('div', '虚构样张 / DEMONSTRATION', 'sample-mark'), el('h2', current
          .title), el('pre', page.source), el('div', '第 ' + page.page_no + ' 页 / 共 ' +
            current.pages
              .length + ' 页', 'paper-page'));
        stage.append(paper);
      }
      else if(page.image_purged) {
        stage.append(el('p', '原件已按保留期清理', 'muted'));
      }
      else if(page.image_url) {
        const image = el('img');
        image.alt = current.name + ' 第 ' + page.page_no + ' 页';
        image.src = page.image_url;
        image.onerror = () => {
          stage.textContent = '';
          stage.append(el('p', '原件暂时无法显示，请刷新材料后重试', 'muted'));
        };
        stage.append(image);
      }
      else
        stage.append(el('p', '页图尚未上传，请等待上传完成或重传失败页', 'muted'));
      updateZoom();
    }

    function updateZoom() {
      const item = $('original-stage').firstElementChild;
      $('zoom-label').textContent = Math.round(zoom * 100) + '%';
      if(item)
        item.style.width = (zoom * 100) + '%';
      $('zoom-in').disabled = zoom >= 2;
      $('zoom-out').disabled = zoom <= .6;
    }

    function renderText() {
      if(!p())
        return;
      const page = p();
      $('parsed-text').textContent = '';
      for(const block of core.readingBlocks(page.text || ''))
        $('parsed-text').append(el(['h2', 'h3', 'p'].includes(block.type) ? block.type :
          'p', block.text));
      if(!$('parsed-text').childNodes.length)
        $('parsed-text').append(el('p', '暂无识别结果，请等待识别完成或处理异常页。', 'muted'));
      if(mode !== 'edit' || document.activeElement !== $('text-editor'))
        $('text-editor').value = page.text || '';
      $('json-text').textContent = core.resultJSON(current);
      $('original-text').textContent = page.model_text || '暂无模型原文';
      $('parsed-text').hidden = mode !== 'parsed';
      $('json-text').hidden = mode !== 'json';
      $('text-editor').hidden = mode !== 'edit';
      $('original-text').hidden = mode !== 'original';
      for(const t of document.querySelectorAll('[data-mode]'))
        t.classList.toggle('active', t.dataset.mode === (mode === 'json' ? 'json' :
          'parsed'));
      $('edit-toggle').textContent = mode === 'edit' ? '完成编辑' : '编辑本页';
      $('original-toggle').textContent = mode === 'original' ? '返回解析' : '模型原文';
    }

    function renderMeta() {
      if(!current || !p())
        return;
      const doc = current, page = p(), ready = core.reviewReadiness(doc.pages), busy =
        doc.pages.some(x => ['waiting', 'queued', 'recognizing'].includes(x.status));
      $('current-name').textContent = doc.name;
      $('current-meta').textContent = doc.category + ' · ' + doc.pages.length + ' 页 · ' +
        (doc.sample ? '示例，不保存' : ui.time(doc.created_at)) + (options.user()
          .role === 'admin' && !doc
            .editable ? ' · 经办：' + (doc.display_name || doc.username || '—') : '');
      const state = core.recognitionStatus(doc.pages);
      $('doc-status').textContent = core.recognitionName(state);
      $('doc-status').className = 'status' + (state === 'needs' ? ' warn' :
        state === 'done' ? ' good' : '');
      $('review-status').textContent = doc.review_status === 'reviewed' ? '已核对' : '待核对';
      $('favorite-current').textContent = doc.favorite ? '★ 已收藏' : '☆ 收藏';
      $('page-status').textContent = '第 ' + page.page_no + ' 页 · ' + pageStatus(doc, page);
      $('text-origin').textContent = doc.sample ? '示例，不保存' : !doc.editable ?
        '只读：仅可查看与导出' : page.text !== page.model_text ? '人工修改' : '模型识别结果';
      $('page-model-label').textContent = doc.sample ? '原型样张' : page.model_label || '';
      const abnormal = doc.pages.filter(x => ['empty', 'truncated', 'failed',
        'cancelled'].includes(x.status));
      $('warning').hidden = !abnormal.length;
      $('warning').textContent = '存在空内容、截断、失败或取消页（' + abnormal.map(x => x.page_no).join(
        '、') + '）。请先处理异常，再确认整份核对。';
      const upload = uploadStates.get(doc.id);
      $('source-note').textContent = upload ? '上传 ' + upload.done + '/' + upload.total + (
        upload.failed ? ' · 失败页可重传' : '') : doc.sample ? '虚构原件样张' : page.image_purged ?
          '原件已按保留期清理' : '';
      $('char-count').textContent = '本页 ' + (page.text || '').length + ' 字符';
      const stateText = {
        pending: '等待保存',
        saving: '保存中',
        saved: '已保存',
        failed: '保存失败（点击重试）',
        conflict: '内容已被修改（载入最新）'
      };
      $('save-hint').textContent = doc.sample ? '示例，不保存' : stateText[editor.state(doc, page)];
      $('save-hint').disabled = !['failed', 'conflict'].includes(editor.state(doc, page));
      for(const id of ['edit-toggle', 'reset-text', 'recognize', 'retry', 'confirm-review'])
        $(id).hidden = !doc.editable || (id === 'retry' && !abnormal.length);
      const splitting = doc.pages.some(x => splitPending.has(splitKey(doc, x)));
      splitButton.hidden = !doc.editable || doc.sample || page.status !== 'truncated';
      splitButton.disabled = busy || splitPending.has(splitKey(doc, page)) || !page.image_url || page.image_purged;
      $('text-editor').readOnly = !doc.editable || ['waiting', 'queued', 'recognizing']
        .includes(page.status) || splitPending.has(splitKey(doc, page));
      $('edit-toggle').disabled = $('text-editor').readOnly;
      $('reset-text').disabled = busy || splitting;
      $('recognize').disabled = busy || splitting;
      $('retry').disabled = busy || splitting;
      $('confirm-review').disabled = !ready.allowed || doc.review_status === 'reviewed' ||
        editor.dirty(doc) || splitting;
      $('review-message').textContent = !doc.editable ? '只读：不能修改他人材料或确认核对。' : doc
        .review_status === 'reviewed' ? '已完成人工核对；再次修改后需重新确认。' : '请逐页对照原件，核实数字、遗漏及文字顺序。';
      $('prev-page').disabled = pageIndex === 0;
      $('next-page').disabled = pageIndex === doc.pages.length - 1;
      $('page-label').textContent = (pageIndex + 1) + ' / ' + doc.pages.length;
    }

    function render() {
      $('work-empty').hidden = !!current;
      $('work-detail').hidden = !current;
      renderList();
      if(!current)
        return;
      $('page-thumbs').textContent = '';
      current.pages.forEach((page, i) => {
        const b = button(String(i + 1), ui.guard(() => switchPage(i)), 'thumb' + (
          i === pageIndex ? ' active' : ''));
        b.setAttribute('aria-label', '查看第' + (i + 1) + '页');
        b.append(el('small', pageStatus(current, page)));
        $('page-thumbs').append(b);
      });
      renderMeta();
      renderText();
      renderSource();
      autoSplit(current);
    }

    async function switchPage(index) {
      if(!current || index < 0 || index >= current.pages.length)
        return;
      await flush();
      pageIndex = index;
      zoom = 1;
      render();
    }

    async function recognize(scope) {
      await flush();
      if(!current)
        return;
      if(current.sample) {
        const targets = current.pages.filter(x => scope === 'all' || ['empty',
          'truncated', 'failed', 'cancelled'].includes(x.status));
        if(targets.some(x => x.text !== x.model_text)) {
          ui.toast('目标页含人工修改。请先导出，或恢复模型原文后重试。');
          return;
        }
        for(const page of targets) {
          page.status = 'recognizing';
        }
        render();
        await new Promise(resolve => setTimeout(resolve, 500));
        for(const page of targets) {
          page.text = page.model_text = page.source;
          page.status = 'done';
        }
        current.review_status = 'pending';
        render();
        return;
      }
      try {
        const response = await api.request('/documents/' + current.id + '/recognize', {
          method: 'POST',
          body: {
            scope: scope
          }
        });
        applyRemote(current, response.document);
        render();
        await loadList();
      }
      catch(error) {
        if(error.code === 'MANUAL_EDIT')
          ui.toast('目标页含人工修改。请先导出，或恢复模型原文后重试；不会直接替换人工文本。');
        else
          throw error;
      }
    }
    // 未完成或空文本页不能确认；空结果与截断页需另行确认警告。

    async function confirmReview() {
      await flush();
      if(!current.sample)
        applyRemote(current, (await api.getDocument(current.id)).document);
      const ready = core.reviewReadiness(current.pages);
      if(!ready.allowed) {
        render();
        return;
      }
      let acknowledged = false;
      if(ready.warnings.length) {
        acknowledged = await ui.confirm('第 ' + ready.warnings.join('、') +
          ' 页为空结果或可能截断。请确认已对照原件补全内容，再确认整份核对。', '确认异常页已补全');
        if(!acknowledged)
          return;
      }
      if(current.sample) {
        current.review_status = 'reviewed';
      }
      else {
        const result = await api.reviewDocument(current.id, {
          version: current.version,
          acknowledged_warnings: acknowledged
        });
        if(result.document)
          applyRemote(current, result.document);
        else
          applyRemote(current, (await api.getDocument(current.id)).document);
      }
      render();
      ui.toast(current.sample ? '示例核对完成，不保存' : '已确认整份核对');
    }

    async function exportResult() {
      await flush();
      const json = mode === 'json', text = json ? core.resultJSON(current) : core
        .combinedText(current);
      ui.download(new Blob([json ? text : '\ufeff' + text], {
        type: json ? 'application/json' : 'text/plain;charset=utf-8'
      }), current.name.replace(/\.[^.]+$/, '') + (json ? '_识别结果.json' : '_全文.txt'));
      if(!current.sample)
        await api.registerExport(current.id, {
          format: json ? 'json' : 'txt',
          masked: false
        });
      ui.toast('已导出' + (json ? ' JSON' : ' TXT'));
    }
    async function toggleFavorite(doc) {
      const value = doc.sample ? !doc.favorite :
        (await api.request('/documents/' + doc.id + '/favorite', {
          method: 'PUT',
          body: {
            favorite: !doc.favorite
          }
        })).favorite;
      doc.favorite = value;
      if(cache.has(doc.id))
        cache.get(doc.id).favorite = value;
      for(const item of list)
        if(item.id === doc.id)
          item.favorite = value;
      if(current && current.id === doc.id) {
        current.favorite = value;
        renderMeta();
      }
      renderList();
      if(!doc.sample)
        await loadList();
    }
    $('favorite-current').onclick = ui.guard(async () => {
      if(current)
        await toggleFavorite(current);
    });
    $('cancel-delete').onclick = () => {
      deleteTarget = null;
      $('delete-dialog').close();
    };
    $('delete-dialog').oncancel = () => {
      deleteTarget = null;
    };
    $('apply-delete').onclick = ui.guard(async () => {
      const doc = deleteTarget;
      if(!doc || doc.editable === false)
        return;
      $('apply-delete').disabled = true;
      try {
        if(current && current.id === doc.id)
          await flush();
        if(!doc.sample)
          await api.deleteDocument(doc.id);
        const index = samples.findIndex(item => item.id === doc.id);
        if(index !== -1)
          samples.splice(index, 1);
        list = list.filter(item => item.id !== doc.id);
        cache.delete(doc.id);
        uploadStates.delete(doc.id);
        if(current && current.id === doc.id)
          current = null;
        deleteTarget = null;
        $('delete-dialog').close();
        render();
        ui.toast('已删除');
        if(!doc.sample)
          await loadList();
      }
      finally {
        $('apply-delete').disabled = false;
      }
    });
    $('recent-tab').onclick = ui.guard(() => selectList(false));
    $('favorite-tab').onclick = ui.guard(() => selectList(true));

    async function selectList(value) {
      favorites = value;
      listPage = 1;
      $('recent-tab').classList.toggle('selected', !value);
      $('favorite-tab').classList.toggle('selected', value);
      await loadList();
    }
    $('find-doc').onclick = () => {
      $('search-row').hidden = !$('search-row').hidden;
      if(!$('search-row').hidden)
        $('doc-search').focus();
    };
    $('doc-search').oninput = () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(ui.guard(async () => {
        query = $('doc-search').value.trim();
        listPage = 1;
        await loadList();
      }), 300);
    };
    $('filter-doc').onclick = () => {
      const form = $('list-filter');
      form.hidden = !form.hidden;
      if(!form.hidden)
        for(const key of ['order', 'kind', 'recognition'])
          if(form.elements[key])
            form.elements[key].value = filter[key] || '';
    };
    $('cancel-filter').onclick = () => {
      $('list-filter').hidden = true;
    };
    $('list-filter').onsubmit = ui.guard(async (event) => {
      event.preventDefault();
      const values = new FormData($('list-filter'));
      filter = {
        order: values.get('order') || 'desc',
        kind: values.get('kind') || '',

        recognition: values.get('recognition') || ''
      };
      $('list-filter').hidden = true;
      listPage = 1;
      await loadList();
    });
    $('edit-toggle').onclick = ui.guard(async () => {
      await flush();
      mode = mode === 'edit' ? 'parsed' : 'edit';
      renderText();
      if(mode === 'edit')
        $('text-editor').focus();
    });
    $('original-toggle').onclick = ui.guard(async () => {
      await flush();
      mode = mode === 'original' ? 'parsed' : 'original';
      renderText();
    });
    for(const b of document.querySelectorAll('[data-mode]'))
      b.onclick = ui.guard(async () => {
        await flush();
        mode = b.dataset.mode;
        renderText();
      });
    $('text-editor').oninput = e => {
      if(current && current.editable && !e.target.readOnly) {
        editor.change(current, p(), e.target.value);
        renderMeta();
      }
    };
    $('save-hint').onclick = ui.guard(async () => {
      if(!current)
        return;
      if(editor.state(current, p()) === 'conflict') {
        if(await ui.confirm('载入最新内容会替换本页尚未保存的修改。请先复制保留所需内容。', '载入最新'))
          await editor.loadLatest(current, p());
      }
      else
        await flush();
      render();
    });
    $('reset-text').onclick = ui.guard(async () => {
      await flush();
      $('reset-dialog').showModal();
    });
    $('cancel-reset').onclick = () => $('reset-dialog').close();
    $('apply-reset').onclick = ui.guard(async () => {
      if(current.sample) {
        p().text = p().model_text;
        current.review_status = 'pending';
      }
      else {
        await api.restorePage(current.id, p().page_no);
        applyRemote(current, (await api.getDocument(current.id)).document);
      }
      $('reset-dialog').close();
      render();
      ui.toast('已恢复本页模型原文');
    });
    $('recognize').onclick = ui.guard(() => recognize('all'));
    $('retry').onclick = ui.guard(() => recognize('abnormal'));
    $('confirm-review').onclick = ui.guard(confirmReview);
    $('export-txt').onclick = ui.guard(exportResult);
    $('copy-text').onclick = ui.guard(async () => {
      await flush();
      await ui.copy(mode === 'json' ? core.resultJSON(current) : core.combinedText(current));
    });
    $('prev-page').onclick = ui.guard(() => switchPage(pageIndex - 1));
    $('next-page').onclick = ui.guard(() => switchPage(pageIndex + 1));
    $('zoom-in').onclick = () => {
      zoom = Math.min(2, Math.round((zoom + .1) * 10) / 10);
      updateZoom();
    };
    $('zoom-out').onclick = () => {
      zoom = Math.max(.6, Math.round((zoom - .1) * 10) / 10);
      updateZoom();
    };
    $('zoom-reset').onclick = () => {
      zoom = 1;
      updateZoom();
    };
    $('display-toggle').onclick = () => {
      $('display-options').hidden = !$('display-options').hidden;
    };
    let font = '15';
    try {
      font = localStorage.getItem('ocr-font-size') || '15';
    }
    catch(error) {
    }
    // 须与 index.html 里 #font-size 的选项一致。
    if(!['12', '13', '14', '15', '16', '18', '20', '22', '24'].includes(font))
      font = '15';
    $('font-size').value = font;

    function setFont() {
      const size = $('font-size').value;
      for(const id of ['parsed-text', 'text-editor', 'original-text'])
        $(id).style.fontSize = size + 'px';
      try {
        localStorage.setItem('ocr-font-size', size);
      }
      catch(error) {
      }
    }
    $('font-size').onchange = setFont;
    setFont();
    setInterval(async () => {
      if(!active || !current || current.sample || pollBusy || !current.pages.some(x =>
        ['waiting', 'queued', 'recognizing'].includes(x.status)))
        return;
      const doc = current;
      pollBusy = true;
      try {
        applyRemote(doc, (await api.getDocument(doc.id)).document);
        autoSplit(doc);
        if(current === doc) {
          if(mode === 'edit' && document.activeElement === $('text-editor')) {
            renderMeta();
          }
          else
            render();
        }
      }
      catch(error) {
        ui.toast(error.message);
      }
      finally {
        pollBusy = false;
      }
    }, 2000);
    setInterval(async () => {
      if(!options.user() || listBusy || !list.some(d => ['waiting', 'running'].includes(
        d.recognition)))
        return;
      listBusy = true;
      try {
        const limit = listPage;
        listPage = 1;
        await loadList();
        for(let n = 2;n <= limit;n++) {
          listPage = n;
          await loadList(true);
        }
      }
      catch(error) {
        ui.toast(error.message);
      }
      finally {
        listBusy = false;
      }
    }, 5000);
    return {
      show: async () => {
        active = true;
        render();
        await loadList();
      },
      hide: () => {
        active = false;
      },
      flush: flush,
      dirty: dirtyAny,
      keepalive: editor.keepalive,
      open: open,

      addSample: addSample,
      current: () => current,
      refresh: async () => {
        if(current && !current.sample) {
          applyRemote(current, (await api.getDocument(current.id)).document);
          render();
        }
        await loadList();
      },
      uploadProgress: (doc, progress) => {
        if(!cache.has(doc.id))
          cache.set(doc.id, doc);
        uploadStates.set(doc.id, progress);
        if(current && current.id === doc.id)
          renderMeta();
        renderList();
      },
      uploadDone: async (id) => {
        uploadStates.delete(id);
        await loadList();
        if(current && current.id === id)
          await options.onUploadRefresh(id);
      },
      clear: () => {
        splitEpoch++;
        splitQueue.length = 0;
        splitPending.clear();
        current = null;
        list = [];
        listSerial++;
        listLoading = false;
        listLoaded = false;
        listError = false;
        samples.length = 0;
        cache.clear();
        uploadStates.clear();
        render();
      }
    };
  }
  root.OCRWorkspace = {
    create: create
  };
})(window);
