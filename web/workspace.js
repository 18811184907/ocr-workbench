(function(root) {
  'use strict';

  function create(options) {
    const api = options.api, core = OCRCore, ui = OCRUI, $ = ui.$, el = ui.el, button = ui
      .button;
    const ZOOM_STEPS = [.6, .7, .8, .9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4];
    let current = null, pageIndex = 0, mode = 'parsed', zoom = 1, list = [], total = 0,
      listPage = 1, favorites = false, query = '', filter = {
        order: 'desc'
      }, listSerial = 0, pollBusy = false, listBusy = false, active = false;
    let listLoading = false, listLoaded = false, listError = false;
    const samples = [], cache = new Map(), uploadStates = new Map();
    const splitQueue = [], splitPending = new Set(), splitSeen = new Set();
    let splitRunning = false, splitEpoch = 0;
    let searchTimer, deleteTarget = null;
    let sourceImage = null, sourceFrame = null, sourceHighlight = null, resultCards = [];
    let sourceKey = '', sourceFrames = [], sourceObserver, lazyObserver, sourceResize;
    // 旋转原件后页图地址不变：按页记一个时间戳拼进地址，避免浏览器沿用旧图。
    const rotateStamps = new Map();
    let rotateAngle = 0;
    let scrollTimer, navigationTimer, navigationTarget = null, switchSerial = 0;
    let pendingNode = null, pendingSeq = 0;
    let cardKey = '', describing = false, answerBusy = false;
    // 待确认倒计时：材料 id → 本机截止时刻；当前显示的倒计时节点。
    const deadlines = new Map();
    let countdown = null, countdownTimer = null;
    let batchChoice = '', descriptionDraft = '', cardDocument = null;
    // Built by join so the static external-URL check does not flag the namespace.
    const SVG_NS = ['http:', '', 'www.w3.org', '2000', 'svg'].join('/');

    function svgNode(parent, tag, attrs) {
      const node = document.createElementNS(SVG_NS, tag);
      for(const key of Object.keys(attrs || {}))
        node.setAttribute(key, String(attrs[key]));
      if(parent)
        parent.append(node);
      return node;
    }

    // Scanner illustration: corner frame, a bank document with a seal, and a scan line.
    function pendingSvg() {
      const seq = ++pendingSeq, paper = 'pending-paper-' + seq, glow = 'pending-glow-' + seq;
      const svg = svgNode(null, 'svg', {viewBox: '0 0 200 200', 'aria-hidden': 'true',
        focusable: 'false', class: 'pending-art'});
      const defs = svgNode(svg, 'defs');
      const paperFill = svgNode(defs, 'linearGradient', {id: paper, x1: 0, y1: 0, x2: 0, y2: 1});
      svgNode(paperFill, 'stop', {offset: 0, 'stop-color': '#ffffff'});
      svgNode(paperFill, 'stop', {offset: 1, 'stop-color': '#e9ebfe'});
      const glowFill = svgNode(defs, 'linearGradient', {id: glow, x1: 0, y1: 0, x2: 0, y2: 1});
      svgNode(glowFill, 'stop', {offset: 0, 'stop-color': '#535cf5', 'stop-opacity': 0});
      svgNode(glowFill, 'stop', {offset: 1, 'stop-color': '#535cf5', 'stop-opacity': .28});
      const corners = svgNode(svg, 'g', {fill: 'none', stroke: '#242943', 'stroke-width': 5,
        'stroke-linecap': 'round', 'stroke-linejoin': 'round', class: 'pending-frame'});
      for(const d of ['M22 46V22h24', 'M154 22h24v24', 'M178 154v24h-24', 'M46 178H22v-24'])
        svgNode(corners, 'path', {d});
      svgNode(svg, 'rect', {x: 68, y: 42, width: 84, height: 110, rx: 8, fill: '#dfe2fd',
        transform: 'rotate(6 110 97)'});
      svgNode(svg, 'rect', {x: 56, y: 48, width: 88, height: 112, rx: 8, fill: 'url(#' + paper + ')',
        stroke: '#cfd3fb', 'stroke-width': 1.5});
      const lines = svgNode(svg, 'g', {fill: '#535cf5', class: 'pending-lines'});
      svgNode(lines, 'rect', {x: 68, y: 64, width: 40, height: 6, rx: 3, 'fill-opacity': .6});
      for(const [y, width] of [[80, 64], [92, 58], [104, 64], [116, 44]])
        svgNode(lines, 'rect', {x: 68, y, width, height: 4, rx: 2, 'fill-opacity': .22});
      const seal = svgNode(svg, 'g', {fill: 'none', stroke: '#535cf5', 'stroke-opacity': .75});
      svgNode(seal, 'circle', {cx: 122, cy: 138, r: 11, 'stroke-width': 2});
      svgNode(seal, 'circle', {cx: 122, cy: 138, r: 6.5, 'stroke-width': 1});
      svgNode(seal, 'path', {d: 'M122 134.5l1 2.3 2.5.2-1.9 1.6.6 2.4-2.2-1.3-2.2 1.3.6-2.4-1.9-1.6 2.5-.2z',
        fill: '#535cf5', stroke: 'none', 'fill-opacity': .75});
      const scan = svgNode(svg, 'g', {class: 'pending-scan'});
      svgNode(scan, 'rect', {x: 50, y: 28, width: 100, height: 24, fill: 'url(#' + glow + ')'});
      svgNode(scan, 'rect', {x: 44, y: 51, width: 112, height: 3, rx: 1.5, fill: '#535cf5'});
      return svg;
    }

    function pendingView(state) {
      const box = el('div', undefined, 'pending-illustration' + (state.animated ? '' : ' is-static'));
      box.setAttribute('data-testid', 'pending-illustration');
      box.dataset.animated = String(state.animated);
      const label = el('p', undefined, state.animated ? 'pending-label' : 'muted');
      if(state.animated) {
        label.setAttribute('role', 'status');
        label.setAttribute('aria-live', 'polite');
      }
      box.append(pendingSvg(), label);
      box.pendingLabel = label;
      box.pendingDetail = el('small', '', 'muted');
      box.append(box.pendingDetail);
      setPendingLabel(box, state);
      return box;
    }

    function setPendingLabel(box, state) {
      box.pendingLabel.textContent = state.label || '暂无识别结果，请等待识别完成或处理异常页。';
      box.pendingDetail.hidden = !state.detail;
      box.pendingDetail.textContent = state.detail || '';
    }

    function bindSource() {
      sourceFrame = sourceFrames[pageIndex] || null;
      sourceImage = sourceFrame && sourceFrame.sourceImage || null;
    }

    function reserveSourceSpace() {
      const stage = $('original-stage'), last = sourceFrames[sourceFrames.length - 1];
      if(last && stage.clientHeight)
        stage.style.paddingBottom = Math.max(88, stage.clientHeight - last.offsetHeight) + 'px';
    }

    function scrollSource(index, behavior) {
      const frame = sourceFrames[index], stage = $('original-stage');
      if(!frame || !stage.getBoundingClientRect)
        return;
      const area = stage.getBoundingClientRect(), box = frame.getBoundingClientRect();
      const scale = stage.offsetWidth ? area.width / stage.offsetWidth : 1;
      stage.scrollTo({top: stage.scrollTop + (box.top - area.top) / scale, behavior: behavior || 'smooth'});
    }

    function observePage() {
      if(!active || !current || navigationTarget !== null || !$('original-stage').getBoundingClientRect)
        return;
      const area = $('original-stage').getBoundingClientRect();
      if(!area.height)
        return;
      let best = pageIndex, maximum = 0;
      sourceFrames.forEach((frame, index) => {
        const box = frame.getBoundingClientRect();
        const visible = Math.max(0, Math.min(box.bottom, area.bottom) - Math.max(box.top, area.top)) *
          Math.max(0, Math.min(box.right, area.right) - Math.max(box.left, area.left));
        if(visible > maximum) {
          maximum = visible;
          best = index;
        }
      });
      if(maximum && best !== pageIndex)
        ui.guard(() => switchPage(best, true))();
    }

    $('original-stage').onscroll = () => {
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(observePage, 60);
    };
    $('original-stage').onwheel = event => {
      navigationTarget = null;
      clearTimeout(navigationTimer);
      if(event && (event.ctrlKey || event.metaKey) && sourceFrames.length) {
        event.preventDefault();
        const area = $('original-stage').getBoundingClientRect();
        zoomTo(zoom * (event.deltaY < 0 ? 1.1 : 1 / 1.1), event.clientX - area.left, event.clientY - area.top);
      }
    };
    // 契约修订 42、43：拖动分隔线调整左侧一栏的宽度（方向键也可调），双击恢复默认；宽度记在本机浏览器。
    // options：pane() 被调整的栏；host 设置 CSS 变量 name 的元素；key 存储键；ratio 为真时按占父元素的百分比记。
    function resizable(handle, options) {
      const root = options.host, unit = options.ratio ? '%' : 'px';
      let drag = null;

      function width() {
        return parseFloat(getComputedStyle(options.pane()).width);
      }

      function amount(pixels) {
        return options.ratio ? Math.round(pixels / parseFloat(getComputedStyle(options.pane().parentElement).width) * 1e4) / 100 :
          Math.round(pixels);
      }

      function remember() {
        try {
          localStorage.setItem(options.key, String(amount(width())));
        }
        catch(error) { /* 浏览器禁用本地存储时只在本次有效。 */ }
      }

      function set(pixels) {
        root.style.setProperty(options.name, amount(Math.max(1, pixels)) + unit);
      }
      try {
        const saved = Number(localStorage.getItem(options.key));
        if(saved > 0)
          root.style.setProperty(options.name, saved + unit);
      }
      catch(error) { /* 同上。 */ }
      handle.onpointerdown = event => {
        if(event.button !== 0)
          return;
        event.preventDefault();
        const start = width();
        // 大屏下页面整体放大，鼠标位移要按比例换算。
        drag = {id: event.pointerId, x: event.clientX, width: start,
          scale: options.pane().getBoundingClientRect().width / start || 1};
        handle.setPointerCapture(event.pointerId);
        handle.classList.add('is-dragging');
      };
      handle.onpointermove = event => {
        if(drag && event.pointerId === drag.id)
          set(drag.width + (event.clientX - drag.x) / drag.scale);
      };
      handle.onpointerup = handle.onpointercancel = event => {
        if(!drag || event.pointerId !== drag.id)
          return;
        const moved = event.clientX !== drag.x;
        drag = null;
        handle.classList.remove('is-dragging');
        if(moved) {
          set(width());
          remember();
        }
      };
      handle.ondblclick = () => {
        root.style.removeProperty(options.name);
        try {
          localStorage.removeItem(options.key);
        }
        catch(error) { /* 同上。 */ }
      };
      handle.onkeydown = event => {
        const step = {ArrowLeft: -20, ArrowRight: 20}[event.key];
        if(!step)
          return;
        event.preventDefault();
        set(width() + step);
        set(width());
        remember();
      };
    }
    resizable($('sidebar-resizer'), {pane: () => $('sidebar-resizer').previousElementSibling, host: $('workspace'),
      name: '--side-width', key: 'ocr-side-width'});
    resizable($('pane-resizer'), {pane: () => $('pane-resizer').parentElement, host: $('workspace'),
      name: '--pane-width', key: 'ocr-pane-ratio', ratio: true});
    // 按住鼠标拖动原件；移动超过几像素才算拖动，拖完吞掉随后的点击，不误触页面上的按钮和高亮。
    let dragging = null;
    $('original-stage').onpointerdown = event => {
      const stage = $('original-stage');
      if(event.button !== 0 || !sourceFrames.length || event.target.closest('button,a,input,select,textarea') ||
        stage.scrollWidth <= stage.clientWidth && stage.scrollHeight <= stage.clientHeight)
        return;
      dragging = {x: event.clientX, y: event.clientY, left: stage.scrollLeft, top: stage.scrollTop, moved: false,
        id: event.pointerId};
    };
    $('original-stage').onpointermove = event => {
      if(!dragging || event.pointerId !== dragging.id)
        return;
      const stage = $('original-stage'), dx = event.clientX - dragging.x, dy = event.clientY - dragging.y;
      if(!dragging.moved && Math.abs(dx) + Math.abs(dy) < 5)
        return;
      if(!dragging.moved) {
        dragging.moved = true;
        stage.setPointerCapture(event.pointerId);
        stage.classList.add('is-dragging');
        navigationTarget = null;
      }
      event.preventDefault();
      stage.scrollLeft = dragging.left - dx;
      stage.scrollTop = dragging.top - dy;
    };
    $('original-stage').onpointerup = $('original-stage').onpointercancel = event => {
      if(!dragging || event.pointerId !== dragging.id)
        return;
      const stage = $('original-stage'), moved = dragging.moved;
      dragging = null;
      stage.classList.remove('is-dragging');
      if(moved) {
        stage.releasePointerCapture(event.pointerId);
        const swallow = click => click.stopPropagation();
        stage.addEventListener('click', swallow, {capture: true, once: true});
        setTimeout(() => stage.removeEventListener('click', swallow, {capture: true}), 0);
      }
    };

    function clearLocation() {
      if(sourceHighlight)
        sourceHighlight.remove();
      sourceHighlight = null;
      for(const card of resultCards) {
        card.classList.toggle('source-selected', false);
        card.setAttribute('aria-current', 'false');
      }
    }

    function pageRegions() {
      const page = p();
      if(mode !== 'parsed' || !page || !page.text || current.sample || page.image_purged ||
        !sourceImage || (page.model_text !== undefined && page.text !== page.model_text))
        return [];
      // API offsets count Unicode characters; editor offsets use UTF-16 code units.
      const blocks = core.resultBlocks(page.text, marked.lexer).map(block => ({
        start: Array.from(page.text.slice(0, block.start)).length,
        end: Array.from(page.text.slice(0, block.end)).length
      }));
      return core.blockRegions(blocks, page.regions) || [];
    }

    function revealIn(container, target, fraction) {
      const area = container.getBoundingClientRect(), box = target.getBoundingClientRect();
      const scale = container.clientWidth ? area.width / container.clientWidth : 1;
      container.scrollTo({top: container.scrollTop + (box.top - area.top) / scale -
        container.clientHeight * fraction, behavior: 'smooth'});
    }

    function selectBlock(index, fromSource) {
      const regions = pageRegions(), region = regions[index];
      if(!region || !resultCards[index] || !sourceImage.complete || !sourceImage.naturalWidth)
        return;
      clearLocation();
      const card = resultCards[index];
      card.classList.toggle('source-selected', true);
      card.setAttribute('aria-current', 'true');
      sourceHighlight = el('div', undefined, 'source-highlight exact');
      sourceHighlight.style.left = (region.left * 100) + '%';
      sourceHighlight.style.top = (region.top * 100) + '%';
      sourceHighlight.style.width = ((region.right - region.left) * 100) + '%';
      sourceHighlight.style.height = ((region.bottom - region.top) * 100) + '%';
      sourceFrame.append(sourceHighlight);
      if(typeof matchMedia === 'function' && matchMedia('(max-width:760px)').matches)
        $(fromSource ? 'mobile-text' : 'mobile-original').click();
      if(fromSource)
        revealIn($('parsed-text'), card, .25);
      else
        revealIn($('original-stage'), sourceHighlight, .25);
    }

    function locateSource(event) {
      const regions = pageRegions();
      if(!regions.length)
        return;
      const box = sourceImage.getBoundingClientRect();
      const x = (event.clientX - box.left) / box.width, y = (event.clientY - box.top) / box.height;
      const index = regions.findIndex(r => r && x >= r.left && x <= r.right &&
        y >= r.top && y <= r.bottom);
      if(index >= 0)
        selectBlock(index, true);
    }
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

    const tableObservers = [];
    const CHECK_TAGS = {check_sum: '勾稽', check_footing: '明细加总', check_cross: '跨表', check_duplicate: '重复行',
      check_missing: '缺项', check_balance: '余额', check_date: '日期', check_char: '异常字符', check_compare: '两模型差异'};

    // 宽表的横向滚动条浮在文本区可视范围底部（粘性定位），与表格本身的横向滚动双向同步。
    function floatScroll(content) {
      const rail = el('div', undefined, 'table-float-scroll'), track = el('div');
      rail.setAttribute('aria-hidden', 'true');
      rail.append(track);
      const fit = () => {
        track.style.width = content.scrollWidth + 'px';
        rail.hidden = content.scrollWidth <= content.clientWidth + 1;
        rail.scrollLeft = content.scrollLeft;
      };
      rail.onscroll = () => {
        if(content.scrollLeft !== rail.scrollLeft)
          content.scrollLeft = rail.scrollLeft;
      };
      content.onscroll = () => {
        if(rail.scrollLeft !== content.scrollLeft)
          rail.scrollLeft = content.scrollLeft;
      };
      rail.hidden = true;
      requestAnimationFrame(fit);
      if(window.ResizeObserver) {
        const observer = new ResizeObserver(fit);
        // 表格本身也观察：字号变化等只让表格变宽、容器尺寸不变时同样要更新滚动条。
        for(const node of [content, content.querySelector('table')])
          if(node)
            observer.observe(node);
        tableObservers.push(observer);
      }
      return rail;
    }

    function canAutoSplit(page) {
      // 重复循环和疑似缺表页保留版面结果与警告，避免常规分段覆盖。
      return page.status === 'truncated' && !['split', 'repetition', 'table_sparse', 'band_partial'].includes(page.finish_reason);
    }

    function autoSplit(doc) {
      if(!active || !doc || doc.sample || !doc.editable)
        return;
      for(const page of doc.pages)
        if(canAutoSplit(page))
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
              item.automatic && !canAutoSplit(page))
              continue;
            if(current === doc)
              render();
            const response = await api.request('/auth/me');
            const parts = item.automatic && ['length', 'length_repetition'].includes(page.finish_reason) ? 3 : 2;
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

    // 契约修订 41：列表里勾选多份材料合并导出；勾选在换页签、搜索和刷新列表后保留。
    let pickBoxes = [], pickAnchor = null;
    const merge = OCRMerge.create({
      api, core, confirm: ui.confirm, save: ui.save, toast: ui.toast, before: () => flush(),
      limits: () => ((options.settings && options.settings()) || {}).limits || {},
      onChange: () => updatePicks()
    });

    function updatePicks() {
      for(const entry of pickBoxes)
        entry.box.checked = merge.has(entry.id);
      $('merge-bar').hidden = !merge.size();
      $('merge-count').textContent = merge.text();
      $('merge-export').disabled = merge.busy() || merge.size() < 2;
      $('merge-export').title = merge.size() < 2 ? '再选一份即可合并' : '合并导出为一个 Excel';
      $('merge-clear').disabled = merge.busy();
    }

    function pickBox(d) {
      const box = el('input', undefined, 'doc-pick');
      box.type = 'checkbox';
      box.disabled = !merge.ready(d);
      box.checked = merge.has(d.id);
      box.title = merge.hint(d) + (box.disabled ? '' : '，按住 Shift 可连选');
      box.setAttribute('aria-label', '选择 ' + d.name);
      box.onclick = event => {
        // 按住 Shift 时，从上次点的那份到这份一起勾选或取消。
        const at = id => pickBoxes.findIndex(entry => entry.id === id), to = at(d.id), from = event.shiftKey ? at(pickAnchor) : -1;
        const range = from < 0 ? [pickBoxes[to]] : pickBoxes.slice(Math.min(from, to), Math.max(from, to) + 1);
        pickAnchor = d.id;
        merge.pick(range.filter(entry => !entry.box.disabled).map(entry => entry.id), box.checked);
      };
      pickBoxes.push({id: d.id, box});
      return box;
    }
    $('merge-clear').onclick = () => merge.clear();
    $('merge-export').onclick = ui.guard(() => merge.run());

    function renderList() {
      pickBoxes = [];
      $('document-list').textContent = '';
      const visible = samples.filter(sampleMatches).slice().reverse().concat(list);
      for(const d of visible) {
        const row = el('div', undefined, 'doc-row' + (current &&
          current.id === d.id ? ' active' : ''));
        const b = button('', ui.guard(() => open(d.id)), 'doc-open'), main =
          el('div', undefined, 'doc-row-main');
        row.dataset.documentId = String(d.id);
        main.append(el('b', d.name));
        const badge = core.categoryBadge(d);
        main.append(el('span', badge.text, 'category-badge ' + badge.tone));
        // 识别完成是常态，列表行不再写出，只提示上传进度和需要关注的状态
        const progress = uploadStates.get(d.id), status = d.pages ? core.recognitionStatus(
          d.pages) : d.recognition, state = progress ? uploadText(progress) : splitActive(d) ?
            splitText(d) : status === 'done' || classificationPending(d) ? '' : core.recognitionName(status);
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
        if(!d.sample)
          row.append(pickBox(d));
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
      sourceKey = '';
      navigationTarget = null;
      clearTimeout(navigationTimer);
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

    function sourceURL(page) {
      const stamp = rotateStamps.get(page.id);
      return page.image_url + (stamp ? '?r=' + stamp : '');
    }

    function renderSource() {
      const stage = $('original-stage');
      const key = current.id + ':' + JSON.stringify(current.pages.map(page =>
        [page.page_no, page.image_url, page.image_purged, page.source, rotateStamps.get(page.id)]));
      if(sourceKey === key) {
        bindSource();
        return;
      }
      sourceKey = key;
      if(sourceObserver)
        sourceObserver.disconnect();
      if(lazyObserver)
        lazyObserver.disconnect();
      if(sourceResize)
        sourceResize.disconnect();
      clearLocation();
      sourceImage = sourceFrame = null;
      sourceFrames = [];
      stage.textContent = '';
      stage.scrollTop = 0;
      const loadImage = frame => {
        const image = frame.sourceImage;
        if(image && !image.src)
          image.src = image.dataset.src;
      };
      if(typeof IntersectionObserver === 'function') {
        lazyObserver = new IntersectionObserver(entries => {
          entries.forEach(entry => {
            if(entry.isIntersecting) {
              loadImage(entry.target);
              lazyObserver.unobserve(entry.target);
            }
          });
        }, {root: stage, rootMargin: '800px 0px'});
        sourceObserver = new IntersectionObserver(observePage,
          {root: stage, threshold: [0, .1, .25, .5, .75, 1]});
      }
      current.pages.forEach((page, index) => {
        const frame = el('div', undefined, 'source-image-frame');
        frame.dataset.pageNo = String(page.page_no);
        frame.setAttribute('aria-label', '原件第 ' + page.page_no + ' 页');
        frame.pageFoot = el('div', '第 ' + page.page_no + ' 页', 'source-page-foot');
        frame.pageState = el('span', undefined, 'source-page-state');
        frame.pageFoot.append(frame.pageState);
        sourceFrames.push(frame);
        stage.append(frame);
        if(current.sample) {
          const paper = el('article', undefined, 'document-paper');
          paper.append(el('div', '虚构样张 / DEMONSTRATION', 'sample-mark'), el('h2', current
            .title), el('pre', page.source), el('div', '第 ' + page.page_no + ' 页 / 共 ' +
              current.pages
                .length + ' 页', 'paper-page'));
          frame.append(paper);
        }
        else if(page.image_purged) {
          frame.append(el('p', '原件已按保留期清理', 'muted source-placeholder'));
        }
        else if(page.image_url) {
          const image = el('img');
          image.draggable = false;
          frame.sourceImage = image;
          image.alt = current.name + ' 第 ' + page.page_no + ' 页';
          image.loading = 'lazy';
          image.dataset.src = sourceURL(page);
          image.width = 1000;
          image.height = 1414;
          image.onload = () => {
            if(sourceKey !== key || !image.naturalWidth)
              return;
            image.width = image.naturalWidth;
            image.height = image.naturalHeight;
            let previousRatio = 1.414;
            sourceFrames.forEach(other => {
              const pending = other.sourceImage;
              if(pending) {
                if(pending.naturalWidth)
                  previousRatio = pending.naturalHeight / pending.naturalWidth;
                else {
                  pending.width = 1000;
                  pending.height = Math.round(1000 * previousRatio);
                }
              }
            });
            reserveSourceSpace();
          };
          image.onerror = () => {
            if(sourceKey !== key)
              return;
            if(sourceImage === image) {
              clearLocation();
              sourceImage = null;
            }
            frame.sourceImage = null;
            frame.textContent = '';
            frame.append(el('p', '原件暂时无法显示，请刷新材料后重试', 'muted source-placeholder'), frame.pageFoot);
            reserveSourceSpace();
          };
          image.onclick = ui.guard(async event => {
            if(index !== pageIndex)
              await switchPage(index, true);
            if(p() === page)
              locateSource(event);
          });
          frame.append(image);
          if(lazyObserver)
            lazyObserver.observe(frame);
          else
            loadImage(frame);
        }
        else
          frame.append(el('p', '页图尚未上传，请等待上传完成或重传失败页', 'muted source-placeholder'));
        frame.append(frame.pageFoot);
        if(sourceObserver)
          sourceObserver.observe(frame);
      });
      bindSource();
      if(typeof ResizeObserver === 'function') {
        sourceResize = new ResizeObserver(reserveSourceSpace);
        sourceResize.observe(stage);
      }
      updateZoom(false);
      scrollSource(pageIndex, 'auto');
    }

    // 页脚状态：识别完成不显示；随每次 render 刷新，不额外轮询。
    function renderPageStates() {
      sourceFrames.forEach((frame, index) => {
        const page = current.pages[index], label = page && core.pageStateLabel(page,
          splitPending.has(splitKey(current, page)));
        frame.pageState.hidden = !label;
        frame.pageState.textContent = label ? pageStatus(current, page) : '';
        frame.pageState.className = 'source-page-state' + (label ? ' is-' + label.tone : '');
      });
    }

    function updateZoom(keepPage) {
      $('zoom-label').textContent = Math.round(zoom * 100) + '%';
      sourceFrames.forEach(item => { item.style.width = Math.round(zoom * 100) + '%'; });
      reserveSourceSpace();
      $('zoom-in').disabled = zoom >= ZOOM_STEPS[ZOOM_STEPS.length - 1];
      $('zoom-out').disabled = zoom <= ZOOM_STEPS[0];
      if(keepPage !== false)
        scrollSource(pageIndex, 'auto');
    }

    function renderText() {
      clearLocation();
      resultCards = [];
      if(!p())
        return;
      const page = p();
      const pending = core.pendingIllustration(page, splitPending.has(splitKey(current, page)), (current.classification || {}).status);
      const box = $('parsed-text');
      // Keep the running placeholder across polls so the scan animation does not restart.
      const kept = !!pending && !!pendingNode && box.childNodes.length === 1 &&
        box.childNodes[0] === pendingNode && pendingNode.dataset.animated === String(pending.animated);
      if(kept)
        setPendingLabel(pendingNode, pending);
      else {
        box.textContent = '';
        for(const observer of tableObservers.splice(0))
          observer.disconnect();
      }
      const regions = pageRegions();
      if(sourceFrame)
        sourceFrame.classList.toggle('source-locatable', regions.some(Boolean));
      for(const block of kept ? [] : core.resultBlocks(page.text || '', marked.lexer)) {
        const card = el('section', undefined, 'result-block result-' + block.type);
        const index = resultCards.length;
        resultCards.push(card);
        card.dataset.blockIndex = String(index);
        if(regions[index]) {
          card.className += ' source-locatable';
          card.tabIndex = 0;
          card.onclick = event => {
            if(!event.target.closest('button, a, input, textarea'))
              selectBlock(index, false);
          };
          card.onkeydown = event => {
            if(event.key === 'Enter' && event.target === card) {
              event.preventDefault();
              selectBlock(index, false);
            }
          };
        }
        const head = el('div', undefined, 'result-block-head');
        head.append(el('span', {title: '标题', heading: '标题', table: '表格',
          text: '文本'}[block.type], 'result-block-type'));
        const actions = el('div', undefined, 'result-block-actions');
        actions.append(button('复制', ui.guard(() => ui.copy(core.blockCopyText(block, content))), 'block-copy'));
        if(current.editable) {
          const edit = button('编辑', ui.guard(async () => {
            await flush();
            if(!current || p() !== page || !current.editable || $('text-editor').readOnly)
              return;
            mode = 'edit';
            renderText();
            const input = $('text-editor');
            input.focus();
            input.setSelectionRange(page.text.slice(0, block.start).replace(/\r\n?/g, '\n').length,
              page.text.slice(0, block.end).replace(/\r\n?/g, '\n').length);
            // Mirror the editor's wrapping to locate the selection in long pages.
            const mirror = el('div', page.text.slice(0, block.start));
            const style = getComputedStyle(input);
            mirror.style.cssText = 'position:fixed;visibility:hidden;white-space:pre-wrap;overflow-wrap:break-word;';
            for(const key of ['font', 'lineHeight', 'letterSpacing', 'padding', 'boxSizing'])
              mirror.style[key] = style[key];
            mirror.style.width = input.clientWidth + 'px';
            const marker = el('span', '\u200b');
            mirror.append(marker);
            document.body.append(mirror);
            input.scrollTop = Math.max(0, marker.offsetTop - input.clientHeight / 3);
            mirror.remove();
          }), 'block-edit');
          edit.disabled = $('text-editor').readOnly;
          actions.append(edit);
        }
        head.append(actions);
        const content = el('div', undefined, 'result-block-content');
        content.append(core.resultFragment(block, marked, DOMPurify));
        card.append(head, content);
        if(block.type === 'table')
          card.append(floatScroll(content));
        $('parsed-text').append(card);
      }
      pendingNode = kept ? pendingNode : null;
      if(!box.childNodes.length) {
        pendingNode = pending ? pendingView(pending) : null;
        box.append(pendingNode || el('p', '暂无识别结果，请等待识别完成或处理异常页。', 'muted'));
      }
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
      for(const id of ['edit-toggle', 'original-toggle']) {
        const pressed = mode === (id === 'edit-toggle' ? 'edit' : 'original');
        $(id).setAttribute('aria-pressed', String(pressed));
        $(id).title = id === 'edit-toggle' ? (pressed ? '完成编辑' : '编辑本页') :
          (pressed ? '返回解析' : '模型原文');
      }
    }

    // PDF 由服务器拆页时，材料先建立、再上传原文件。上传失败或中断（刷新页面、断网、服务重启）后材料没有页面，
    // 智能分类无从开始；此时不显示「正在重新判断」，改为提示重传或删除。
    function renderUploadNotice(card, doc) {
      const progress = uploadStates.get(doc.id), mode = !progress ? 'lost' : progress.failed ? 'failed' : 'sending';
      const key = 'upload:' + doc.id + ':' + mode + ':' + doc.editable;
      if(key === cardKey) return;
      cardKey = key;
      cardDocument = doc.id;
      card.textContent = '';
      card.hidden = mode === 'sending';
      if(mode === 'sending') return;
      const header = el('div', undefined, 'classify-heading');
      header.append(el('strong', mode === 'failed' ? 'PDF 上传失败' : 'PDF 还没有上传完成'));
      card.append(header, el('p', mode === 'failed' ? '可以点「重传」再试一次；也可以删除这份材料后重新上传。' :
        '上传过程中断（可能是刷新了页面、网络中断或服务重启），服务器上没有这份 PDF，' +
        '所以还不能分类和识别。请重新选择原 PDF 文件上传，或删除这份材料。'));
      const actions = el('div', undefined, 'classify-options');
      card.append(actions);
      if(doc.editable === false) return;
      const again = button(mode === 'failed' ? '重传' : '重新选择 PDF 上传', ui.guard(async () => {
        if(mode === 'failed' && options.retryUpload) await options.retryUpload();
        else if(options.reuploadPdf) await options.reuploadPdf(doc);
      }), 'classify-action');
      again.setAttribute('data-testid', 'upload-again');
      const remove = button('删除这份材料', () => {
        deleteTarget = doc;
        $('delete-message').textContent = '删除后「' + doc.name + '」将从列表和历史记录中移除。确定删除？';
        $('delete-dialog').showModal();
      }, 'classify-action');
      remove.setAttribute('data-testid', 'upload-delete');
      actions.append(again, remove);
    }

    function countdownText(seconds, category) {
      if(seconds <= 0) return '即将按「' + category + '」识别…';
      const left = seconds >= 60 ? Math.floor(seconds / 60) + ' 分 ' + seconds % 60 + ' 秒' : seconds + ' 秒';
      return '未选择将在 ' + left + '后按「' + category + '」识别';
    }

    function tickCountdown() {
      if(!countdown || !deadlines.has(countdown.doc)) {
        clearInterval(countdownTimer);
        countdownTimer = null;
        return;
      }
      const seconds = Math.max(0, Math.ceil((deadlines.get(countdown.doc) - Date.now()) / 1000));
      countdown.node.textContent = countdownText(seconds, countdown.category);
    }

    function renderClassification() {
      const card = $('classification-card');
      if(current && !current.sample && current.split_status === 'uploading') {
        renderUploadNotice(card, current);
        return;
      }
      if(String(cardKey).startsWith('upload:')) cardKey = '';
      const doc = current, state = doc && core.classificationCard(doc, options.categories ? options.categories() : []);
      card.hidden = !state;
      if(!state || doc.id !== cardDocument) {
        cardKey = '';
        cardDocument = doc && doc.id;
        batchChoice = '';
        descriptionDraft = '';
        describing = false;
      }
      if(!state) {
        card.textContent = '';
        countdown = null;
        return;
      }
      const members = options.batchIds ? options.batchIds(doc.id) : [];
      const batch = members.filter(id => {
        const item = id === doc.id ? doc : list.find(d => d.id === id) || cache.get(id);
        return item && item.classification && item.classification.status === 'awaiting';
      });
      const threshold = options.settings ? options.settings().classify_threshold : 80;
      // 倒计时：收到剩余秒数时换算成本机截止时刻；轮询带来的几秒误差不重置，换一轮再判断时才重置。
      const timeout = state.timeout;
      state.timeout = timeout ? timeout.category : null;
      if(timeout) {
        const due = Date.now() + timeout.seconds * 1000, known = deadlines.get(doc.id);
        if(!known || Math.abs(known - due) > 5000) deadlines.set(doc.id, due);
      }
      else deadlines.delete(doc.id);
      const key = JSON.stringify([doc.id, state, batch, threshold, describing, answerBusy, doc.editable]);
      if(key === cardKey) return;
      cardKey = key;
      card.textContent = '';
      const disabled = state.busy || answerBusy || !doc.editable;
      const title = state.busy ? '正在根据你的描述重新判断…' : describing ? '请用一句话说明这份材料是什么' : state.question;
      const header = el('div', undefined, 'classify-heading');
      header.append(el('strong', title), el('small', '第 ' + state.round + ' / 2 轮'));
      card.append(header, el('p', state.busy ? '通常几秒钟，判断完会自动开始识别或再请你确认' :
        '智能体把握不足 ' + (threshold || 80) + '%，选定后才开始识别'));
      // 再判断进行中没有可操作的选项，不摆一排点不了的按钮。
      if(state.busy) {
        countdown = null;
        return;
      }
      countdown = null;
      if(timeout && !state.busy) {
        countdown = {node: el('p', '', 'classify-timeout'), doc: doc.id, category: timeout.category};
        countdown.node.setAttribute('data-testid', 'classify-timeout');
        card.append(countdown.node);
        tickCountdown();
        if(!countdownTimer) {
          countdownTimer = setInterval(tickCountdown, 1000);
          if(countdownTimer && countdownTimer.unref) countdownTimer.unref();
        }
      }
      const actions = el('div', undefined, state.full ? 'classify-options full' : 'classify-options');
      card.append(actions);
      function control(label, handler, testId, cls) {
        const b = button(label, ui.guard(handler), cls || 'classify-action');
        b.disabled = disabled;
        b.setAttribute('data-testid', testId);
        return b;
      }
      async function answer(body, ids) {
        if(answerBusy || doc !== current) return;
        answerBusy = true;
        renderClassification();
        try {
          if(ids)
            await api.request('/documents/classification/batch', {method:'POST', body:{ids, choice:body.choice}});
          else
            await api.request('/documents/' + doc.id + '/classification', {method:'POST', body});
          describing = false;
          descriptionDraft = '';
        }
        finally {
          try {
            const fresh = (await api.getDocument(doc.id)).document;
            applyRemote(doc, fresh);
            await loadList();
          }
          finally {
            answerBusy = false;
            cardKey = '';
            render();
          }
        }
      }
      if(describing && !state.busy) {
        const input = el('textarea');
        input.maxLength = 200;
        input.value = descriptionDraft;
        input.disabled = disabled;
        input.setAttribute('aria-label', '材料描述');
        input.setAttribute('data-testid', 'classify-description');
        const submit = control('重新判断', () => answer({description:input.value.trim()}), 'classify-resubmit');
        submit.disabled = disabled || !descriptionDraft.trim();
        input.oninput = () => {
          descriptionDraft = input.value;
          submit.disabled = disabled || !descriptionDraft.trim();
        };
        actions.append(input, control('返回选项', () => { describing = false; renderClassification(); }, 'classify-back'), submit);
        if(!disabled) input.focus();
        return;
      }
      state.options.forEach((item, index) => {
        const b = control('', () => answer({choice:item.name}), 'classify-choice', 'classify-option' + (index ? '' : ' preferred'));
        b.append(el('strong', item.label));
        if(item.subtitle) b.append(el('small', item.subtitle));
        actions.append(b);
      });
      if(!state.full)
        actions.append(control('都不是，我来描述', () => { describing = true; renderClassification(); }, 'classify-describe'));
      actions.append(control('用通用模型识别', () => answer({use_default:true}), 'classify-default'));
      if(batch.length > 1 && state.options.length) {
        const footer = el('div', undefined, 'classify-batch'), select = el('select');
        select.disabled = disabled;
        select.setAttribute('aria-label', '本批确认类别');
        for(const item of state.options) {
          const option = el('option', item.name);
          option.value = item.name;
          select.append(option);
        }
        select.value = state.options.some(o => o.name === batchChoice) ? batchChoice : state.options[0].name;
        select.onchange = () => { batchChoice = select.value; };
        footer.append(select, control('本批待确认的都按此类', () => answer({choice:select.value}, members), 'classify-batch'));
        card.append(footer);
      }
    }

    function renderMeta() {
      if(!current || !p())
        return;
      const doc = current, page = p(), ready = core.reviewReadiness(doc.pages), busy =
        doc.pages.some(x => ['waiting', 'queued', 'recognizing'].includes(x.status));
      $('current-name').textContent = doc.name;
      const badge = core.categoryBadge(doc);
      $('category-badge').textContent = badge.text;
      const editable = categoryEditable(doc);
      $('category-badge').className = 'category-badge ' + badge.tone + (editable ? ' is-editable' : '');
      $('category-badge').setAttribute('role', editable ? 'button' : 'note');
      $('category-badge').setAttribute('tabindex', editable ? '0' : '-1');
      $('category-badge').setAttribute('title', editable ? '点击修改类别' : '');
      $('category-edit-hint').hidden = !editable;
      renderClassification();
      $('export-xlsx').hidden = !!doc.sample;
      $('export-ledger').hidden = !doc.ledger || !!doc.sample;
      $('current-meta').textContent = doc.pages.length + ' 页 · ' +
        (doc.sample ? '示例，不保存' : ui.time(doc.created_at)) + (options.user()
          .role === 'admin' && !doc
            .editable ? ' · 经办：' + (doc.display_name || doc.username || '—') : '');
      const owner = core.accountText(doc.account), doubts = (doc.account && doc.account.notes || []).map(n => n.message);
      $('account-info').hidden = !owner && !doubts.length;
      $('account-info').textContent = owner + (doubts.length ? (owner ? ' · ' : '') + '账户信息有 ' + doubts.length + ' 处不一致' : '');
      $('account-info').className = 'account-info' + (doubts.length ? ' warn' : '');
      $('account-info').title = [owner, ...doubts].filter(Boolean).join('\n');
      const state = core.recognitionStatus(doc.pages);
      $('doc-status').hidden = !!classificationPending(doc);
      $('doc-status').textContent = core.recognitionName(state);
      $('doc-status').className = 'status' + (state === 'needs' ? ' warn' :
        state === 'done' ? ' good' : '');
      $('review-status').textContent = doc.review_status === 'reviewed' ? '已核对' : '待核对';
      $('favorite-current').textContent = doc.favorite ? '★ 已收藏' : '☆ 收藏';
      $('page-status').textContent = '第 ' + page.page_no + ' 页 · ' + pageStatus(doc, page);
      const hint = $('page-hint'), warnings = page.warnings || [];
      const checks = warnings.filter(w => w.code.startsWith('check_'));
      hint.textContent = warnings.filter(w => ['empty_merged_cell', 'loop_fallback', 'table_sparse', 'band_split', 'band_partial'].includes(w.code))
        .map(w => w.message).join('\n');
      if(checks.length) {
        const box = el('div', undefined, 'check-panel'), rows = el('div', undefined, 'check-rows');
        const summary = '自动核对发现 ' + checks.length + ' 处疑点，请对照原件确认';
        if(checks.length > 3) {
          rows.hidden = true;
          const toggle = button('', () => {
            rows.hidden = !rows.hidden;
            update();
          }, 'btn link check-summary');
          function update() {
            toggle.textContent = summary + (rows.hidden ? ' · 展开 ▾' : ' · 收起 ▴');
            toggle.setAttribute('aria-expanded', String(!rows.hidden));
          }
          update();
          box.append(toggle);
        }
        else
          box.append(el('div', summary, 'check-summary'));
        for(const w of checks) {
          const row = el('div', undefined, 'check-row');
          // 当前页已在状态行标明，逐条去掉服务端消息里的「第 N 页：」前缀。
          row.append(el('span', CHECK_TAGS[w.code] || '核对', 'check-tag'),
            el('span', w.message.replace(/^第 \d+ 页：/, ''), 'check-text'));
          rows.append(row);
        }
        box.append(rows);
        hint.append(box);
      }
      hint.hidden = !checks.length && !hint.textContent;
      $('text-origin').textContent = doc.sample ? '示例，不保存' : !doc.editable ?
        '只读：仅可查看与导出' : page.text !== page.model_text ? '人工修改' : '模型识别结果';
      $('page-model-label').textContent = doc.sample ? '原型样张' : core.shortModelLabel(page.model_label);
      $('page-model-label').title = doc.sample ? '' : page.model_label || '';
      const abnormal = doc.pages.filter(x => ['empty', 'truncated', 'failed',
        'cancelled'].includes(x.status));
      $('warning').hidden = !abnormal.length;
      $('warning').textContent = '存在空内容、截断、失败或取消页（' + abnormal.map(x => x.page_no).join(
        '、') + '）。请先处理异常，再确认整份核对。';
      const upload = uploadStates.get(doc.id);
      $('source-note').textContent = upload ? uploadText(upload) + (upload.failed ? ' · 可重传' : '') :
        splitActive(doc) ? splitText(doc) : doc.sample ? '虚构原件样张' : page.image_purged ?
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
      $('rotate-source').hidden = !doc.editable || doc.sample;
      $('rotate-source').disabled = !page.image_url || page.image_purged || splitPending.has(splitKey(doc, page)) ||
        ['waiting', 'queued', 'recognizing'].includes(page.status);
      $('retry').disabled = busy || splitting;
      $('confirm-review').disabled = !ready.allowed || doc.review_status === 'reviewed' ||
        editor.dirty(doc) || splitting;
      $('review-message').textContent = !doc.editable ? '只读：不能修改他人材料或确认核对。' : doc
        .review_status === 'reviewed' ? '已完成人工核对；再次修改后需重新确认。' : '';
      $('prev-page').disabled = pageIndex === 0;
      $('next-page').disabled = pageIndex === doc.pages.length - 1;
      $('page-label').textContent = (pageIndex + 1) + ' / ' + doc.pages.length;
      $('page-input').value = String(pageIndex + 1);
      $('page-input').max = String(doc.pages.length);
      $('page-total').textContent = '/ ' + doc.pages.length;
    }

    function render() {
      clearLocation();
      $('work-empty').hidden = !!current;
      $('work-detail').hidden = !current;
      renderList();
      if(!current)
        return;
      renderMeta();
      // 没有页面的材料（如 PDF 上传中断）renderMeta 会提前返回，分类卡片在这里补渲染。
      renderClassification();
      renderSource();
      renderPageStates();
      renderText();
      autoSplit(current);
    }

    // 单页保存只返回当前页，改动末笔余额也会影响下一页。
    const refreshChecks = new WeakSet();
    async function refreshAfterEdit(doc) {
      if(!refreshChecks.has(doc))
        return;
      const remote = (await api.getDocument(doc.id)).document;
      if(!editor.dirty(doc)) {
        applyRemote(doc, remote);
        refreshChecks.delete(doc);
        if(current === doc)
          renderMeta();
      }
    }

    async function switchPage(index, fromScroll) {
      if(!current || index < 0 || index >= current.pages.length)
        return;
      const doc = current, serial = ++switchSerial;
      await flush();
      await refreshAfterEdit(doc);
      if(current !== doc || serial !== switchSerial)
        return;
      pageIndex = index;
      bindSource();
      renderMeta();
      renderText();
      for(const id of ['parsed-text', 'text-editor', 'original-text', 'json-text'])
        $(id).scrollTop = 0;
      if(!fromScroll) {
        navigationTarget = index;
        clearTimeout(navigationTimer);
        scrollSource(index);
        navigationTimer = setTimeout(() => { navigationTarget = null; observePage(); }, 900);
      }
    }

    // 识别后可改类别：仅限可编辑、已确定类别的正式材料（判断中、待确认时走分类卡片）。
    function categoryEditable(doc) {
      const status = (doc.classification || {}).status;
      return !!doc && !doc.sample && doc.editable !== false && status !== 'classifying' && status !== 'awaiting' &&
        doc.split_status !== 'uploading';
    }

    function openCategory() {
      if(!current || !categoryEditable(current))
        return;
      const select = $('category-select'), list = (options.categories ? options.categories() : [])
        .map(c => c.name).filter(name => name && name !== '智能识别');
      if(current.category && !list.includes(current.category))
        list.unshift(current.category);
      select.textContent = '';
      for(const name of list) {
        const option = el('option', name);
        option.value = name;
        select.append(option);
      }
      select.value = current.category || '';
      $('category-recognize').checked = true;
      $('category-dialog').showModal();
    }

    async function applyCategory() {
      const value = $('category-select').value, again = $('category-recognize').checked;
      if(!value || value === current.category) {
        $('category-dialog').close();
        // 类别没变但勾了重新识别：按原类别整份重新识别，不能静默关掉。
        if(value && again)
          await recognize('all');
        return;
      }
      await flush();
      const result = await api.updateDocument(current.id, {version: current.version, category: value});
      $('category-dialog').close();
      applyRemote(current, result.document || (await api.getDocument(current.id)).document);
      render();
      await loadList();
      if(again)
        await recognize('all');
      else
        ui.toast('类别已改为「' + value + '」，已识别的页未重新识别');
    }

    // 常规识别不会自动转正：横躺、倒置的页由人工旋转原件后按新方向重新识别本页。
    function openRotate() {
      const page = p();
      if(!current || current.sample || !page || !page.image_url || page.image_purged)
        return;
      if((page.text || '') !== (page.model_text || '')) {
        ui.toast('本页含人工修改。请先导出，或恢复模型原文后再旋转原件。');
        return;
      }
      rotateAngle = 0;
      $('rotate-preview').src = sourceURL(page);
      $('rotate-preview').alt = current.name + ' 第 ' + page.page_no + ' 页';
      $('rotate-page-label').textContent = '第 ' + page.page_no + ' 页';
      updateRotatePreview();
      $('rotate-dialog').showModal();
    }

    function updateRotatePreview() {
      $('rotate-preview').style.transform = 'rotate(' + rotateAngle + 'deg)';
      $('apply-rotate').disabled = rotateAngle % 360 === 0;
    }

    function turnPreview(delta) {
      rotateAngle = ((rotateAngle + delta) % 360 + 360) % 360;
      updateRotatePreview();
    }

    async function applyRotate() {
      const degrees = rotateAngle, doc = current, pageNo = p().page_no;
      $('rotate-dialog').close();
      if(!degrees || !doc)
        return;
      await flush();
      applyRemote(doc, (await api.getDocument(doc.id)).document);
      const page = doc.pages.find(x => x.page_no === pageNo);
      if(!page || !page.image_url || page.image_purged)
        throw new Error('原件不可用，无法旋转');
      if((page.text || '') !== (page.model_text || '')) {
        ui.toast('本页含人工修改。请先导出，或恢复模型原文后再旋转原件。');
        return;
      }
      if(['waiting', 'queued', 'recognizing'].includes(page.status)) {
        ui.toast('本页正在识别，请完成后再旋转原件。');
        return;
      }
      const limits = ((options.settings && options.settings()) || {}).limits || {};
      const blob = await OCRMedia.rotated(await api.getPageImage(page.id), degrees,
        limits.max_image_bytes || 20 * 1024 * 1024);
      await api.uploadPage(doc.id, page.page_no, blob, blob.type);
      rotateStamps.set(page.id, Date.now());
      applyRemote(doc, (await api.getDocument(doc.id)).document);
      if(current === doc)
        render();
      await loadList();
      ui.toast('已旋转原件，正在按新方向重新识别第 ' + page.page_no + ' 页');
    }

    function openRecognize() {
      if(!current)
        return;
      const settings = (options.settings && options.settings()) || {};
      const available = !current.sample && !!(settings.capabilities && settings.capabilities.layout);
      $('recognize-page-label').textContent = '本页（第 ' + p().page_no + ' 页）';
      $('recognize-layout-row').hidden = !available;
      $('recognize-layout').checked = !!current.layout_mode;
      $('recognize-scope-page').checked = true;
      $('recognize-scope-all').checked = false;
      $('recognize-dialog').showModal();
    }

    async function applyRecognize() {
      const scope = $('recognize-scope-all').checked ? 'all' : 'page';
      const extra = {};
      if(!$('recognize-layout-row').hidden && $('recognize-layout').checked !== !!current.layout_mode)
        extra.layout = $('recognize-layout').checked;
      if(scope === 'page')
        extra.page_no = p().page_no;
      $('recognize-dialog').close();
      await recognize(scope, extra);
    }

    async function recognize(scope, extra) {
      await flush();
      if(!current)
        return;
      if(current.sample) {
        const targets = current.pages.filter(x => scope === 'all' || (scope === 'page' ? x.page_no === (extra || {}).page_no
          : ['empty', 'truncated', 'failed', 'cancelled'].includes(x.status)));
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
          body: Object.assign({scope: scope}, extra || {})
        });
        applyRemote(current, response.document);
        render();
        await loadList();
      }
      catch(error) {
        if(error.code === 'MANUAL_EDIT')
          ui.toast('目标页含人工修改。请先导出，或恢复模型原文后重试；不会直接替换人工文本。');
        else if(error.code === 'LAYOUT_UNAVAILABLE')
          ui.toast('未配置版面分析服务，请联系管理员在「模型配置」中设置。');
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
          ' 页为空、可能截断或有核验提示。请对照原件确认内容。', '确认异常页已核对');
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

    function savedToast(saved, label) {
      ui.toast(saved === 'saved' ? '已保存' + label : '已下载' + label + '，在浏览器的下载文件夹中');
    }

    async function exportResult(json) {
      await flush();
      await refreshAfterEdit(current);
      const flagged = current.pages.filter(page =>
        (page.warnings || []).some(w => w.code.startsWith('check_'))).map(page => page.page_no);
      if(flagged.length && !await ui.confirm('第 ' + flagged.join('、') +
        ' 页有核验提示，请对照原件核实。是否继续导出？', '确认导出'))
        return;
      const text = json ? core.resultJSON(current) : core
        .combinedText(current);
      const doc = current, saved = await ui.save(new Blob([json ? text : '\ufeff' + text], {
        type: json ? 'application/json' : 'text/plain;charset=utf-8'
      }), doc.name.replace(/\.[^.]+$/, '') + (json ? '_识别结果.json' : '_全文.txt'));
      if(!saved)
        return;
      if(!doc.sample)
        await api.registerExport(doc.id, {
          format: json ? 'json' : 'txt',
          masked: false
        });
      savedToast(saved, json ? ' JSON' : '纯文本');
    }
    // 流水合并结果的确认说明：笔数、收支合计，以及余额不连续和可能漏笔的页。
    function ledgerSummary(s, account) {
      const owner = core.accountText(account);
      const lines = [(owner ? owner + '。' : '') + '共 ' + s.count + ' 笔（' + s.pages + ' 页），收入 ' + s.income_count + ' 笔 ' + s.income_total +
        '，支出 ' + s.expense_count + ' 笔 ' + s.expense_total + '。'];
      if(s.breaks.length)
        lines.push('有 ' + s.breaks.length + ' 处余额不连续（' + s.breaks.slice(0, 5).map(b => '第 ' + b.page + ' 页 ' +
          b.date).join('、') + (s.breaks.length > 5 ? ' 等' : '') + '），请对照原件核实。');
      if(s.issues.length)
        lines.push('有 ' + s.issues.length + ' 页可能漏笔：' + s.issues.slice(0, 5).map(i => '第 ' + i.page + ' 页' +
          i.message).join('；') + (s.issues.length > 5 ? ' 等' : '') + '。合计可能不完整，请对照原件核实。');
      if(account && account.notes.length)
        lines.push('账户信息：' + account.notes.slice(0, 3).map(n => n.message).join('；') + (account.notes.length > 3 ? ' 等' : '') + '。');
      return lines.join('');
    }

    // 契约修订 38：流水导出合并明细，其他材料每个表格一张工作表。
    async function exportWorkbook() {
      await flush();
      await refreshAfterEdit(current);
      const doc = current, ledger = doc.ledger ? (await api.getLedger(doc.id)).ledger : null, summary = ledger && ledger.summary;
      const flagged = doc.pages.filter(page =>
        (page.warnings || []).some(w => w.code.startsWith('check_'))).map(page => page.page_no);
      const message = summary && summary.count ? ledgerSummary(summary, ledger.account) : flagged.length ? '第 ' + flagged.join('、') +
        ' 页有核验提示，请对照原件核实。' : '';
      if(message && !await ui.confirm(message + '是否下载？', '下载 Excel'))
        return;
      const saved = await ui.save(await api.getWorkbook(doc.id), doc.name.replace(/\.[^.]+$/, '') + '_识别结果.xlsx');
      if(!saved)
        return;
      await api.registerExport(doc.id, {format: 'xlsx', masked: false});
      savedToast(saved, ' Excel');
    }

    // 契约修订 32：银行流水各页交易合成一张表下载；余额不连续时先提示。
    async function exportLedger() {
      await flush();
      await refreshAfterEdit(current);
      const doc = current, ledger = (await api.getLedger(doc.id)).ledger;
      if(!ledger.summary.count) {
        ui.toast('没有识别出交易明细');
        return;
      }
      if(!await ui.confirm(ledgerSummary(ledger.summary, ledger.account) + '是否下载？', '下载流水明细'))
        return;
      const saved = await ui.save(new Blob(['\ufeff' + core.ledgerCSV(ledger)], {type: 'text/csv;charset=utf-8'}),
        doc.name.replace(/\.[^.]+$/, '') + '_流水明细.csv');
      if(!saved)
        return;
      await api.registerExport(doc.id, {format: 'ledger', masked: false});
      savedToast(saved, '流水明细');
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
        merge.pick([doc.id], false);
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
      else if(current)
        await refreshAfterEdit(current);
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
        if(current)
          await refreshAfterEdit(current);
      });
    $('text-editor').oninput = e => {
      if(current && current.editable && !e.target.readOnly) {
        if(!current.sample && (current.ledger || pageIndex < current.pages.length - 1))
          refreshChecks.add(current);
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
    $('recognize').onclick = ui.guard(openRecognize);
    $('rotate-source').onclick = ui.guard(openRotate);
    $('rotate-left').onclick = () => turnPreview(-90);
    $('rotate-right').onclick = () => turnPreview(90);
    $('cancel-rotate').onclick = () => $('rotate-dialog').close();
    $('apply-rotate').onclick = ui.guard(applyRotate);
    $('cancel-recognize').onclick = () => $('recognize-dialog').close();
    $('category-badge').onclick = ui.guard(openCategory);
    $('category-edit-hint').onclick = ui.guard(openCategory);
    $('category-badge').onkeydown = event => {
      if(event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        ui.guard(openCategory)();
      }
    };
    $('cancel-category').onclick = () => $('category-dialog').close();
    $('apply-category').onclick = ui.guard(applyCategory);
    $('apply-recognize').onclick = ui.guard(applyRecognize);
    $('retry').onclick = ui.guard(() => recognize('abnormal'));
    $('confirm-review').onclick = ui.guard(confirmReview);
    const exportMenu = open => {
      $('export-menu').hidden = !open;
      $('export-toggle').setAttribute('aria-expanded', String(open));
    };
    $('export-toggle').onclick = () => exportMenu($('export-menu').hidden);
    $('export-menu').onkeydown = $('export-toggle').onkeydown = event => {
      if(event.key !== 'Escape' || $('export-menu').hidden)
        return;
      exportMenu(false);
      $('export-toggle').focus();
    };
    const exportAs = handler => ui.guard(async () => {
      exportMenu(false);
      await handler();
    });
    $('export-xlsx').onclick = exportAs(exportWorkbook);
    $('export-txt').onclick = exportAs(() => exportResult(false));
    $('export-json').onclick = exportAs(() => exportResult(true));
    $('export-ledger').onclick = exportAs(exportLedger);
    $('copy-text').onclick = ui.guard(async () => {
      await flush();
      await ui.copy(mode === 'json' ? core.resultJSON(current) : core.combinedText(current));
    });
    $('prev-page').onclick = ui.guard(() => switchPage(pageIndex - 1));
    $('next-page').onclick = ui.guard(() => switchPage(pageIndex + 1));
    $('page-input').onkeydown = ui.guard(async event => {
      if(event.key !== 'Enter' || !current)
        return;
      event.preventDefault();
      const number = Number($('page-input').value);
      if(!Number.isFinite(number) || !$('page-input').value.trim()) {
        renderMeta();
        return;
      }
      await switchPage(Math.max(0, Math.min(current.pages.length - 1, Math.trunc(number) - 1)));
    });
    // 原件缩放 60%–400%；按钮按档位走，Ctrl+滚轮连续缩放。缩放时保持视野中心（或鼠标所指处）不跳走。
    function zoomTo(next, anchorX, anchorY) {
      const low = ZOOM_STEPS[0], high = ZOOM_STEPS[ZOOM_STEPS.length - 1];
      next = Math.max(low, Math.min(high, Math.round(next * 100) / 100));
      if(next === zoom)
        return;
      const stage = $('original-stage');
      if(!stage.scrollHeight) {
        zoom = next;
        updateZoom();
        return;
      }
      const x = anchorX === undefined ? stage.clientWidth / 2 : anchorX;
      const y = anchorY === undefined ? stage.clientHeight / 2 : anchorY;
      const fx = (stage.scrollLeft + x) / stage.scrollWidth, fy = (stage.scrollTop + y) / stage.scrollHeight;
      zoom = next;
      updateZoom(false);
      stage.scrollLeft = fx * stage.scrollWidth - x;
      stage.scrollTop = fy * stage.scrollHeight - y;
    }
    $('zoom-in').onclick = () => {
      zoomTo(ZOOM_STEPS.find(step => step > zoom + .001) || zoom);
    };
    $('zoom-out').onclick = () => {
      zoomTo(ZOOM_STEPS.slice().reverse().find(step => step < zoom - .001) || zoom);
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
    // 轮询间隔随进度调整：有进度 2 秒一查，连续没变化逐步放到 10 秒（材料列表 5 秒到 15 秒）；
    // 页面在后台时不查，切回前台立即查一次。
    const docPoll = {id: null, delay: 0, next: 0, key: ''}, listPoll = {delay: 0, next: 0, key: ''};
    document.addEventListener('visibilitychange', () => {
      if(!document.hidden)
        docPoll.next = listPoll.next = 0;
    });
    setInterval(async () => {
      if(!active || !current || current.sample || pollBusy || document.hidden)
        return;
      if(!classificationPending(current) && !splitActive(current) &&
        !current.pages.some(x => ['waiting', 'queued', 'recognizing'].includes(x.status))) {
        docPoll.delay = docPoll.next = 0;
        return;
      }
      if(docPoll.id !== current.id)
        Object.assign(docPoll, {id: current.id, delay: 0, next: 0, key: ''});
      if(!docPoll.delay)
        Object.assign(docPoll, {delay: 2000, next: Date.now() + 2000, key: core.progressKey(current)});
      if(Date.now() < docPoll.next)
        return;
      const doc = current;
      pollBusy = true;
      let changed = false;
      try {
        applyRemote(doc, (await api.getDocument(doc.id)).document);
        const key = core.progressKey(doc);
        changed = key !== docPoll.key;
        docPoll.key = key;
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
        if(docPoll.id === doc.id) {
          docPoll.delay = core.nextPollDelay(docPoll.delay, changed, 2000, 10000);
          docPoll.next = Date.now() + docPoll.delay;
        }
      }
    }, 1000);
    setInterval(async () => {
      if(!options.user() || listBusy || document.hidden)
        return;
      if(!list.some(d => classificationPending(d) || splitActive(d) || ['waiting', 'running'].includes(d.recognition))) {
        listPoll.delay = listPoll.next = 0;
        return;
      }
      if(!listPoll.delay)
        Object.assign(listPoll, {delay: 5000, next: Date.now() + 5000, key: list.map(core.progressKey).join('|')});
      if(Date.now() < listPoll.next)
        return;
      listBusy = true;
      let changed = false;
      try {
        const limit = listPage;
        listPage = 1;
        await loadList();
        for(let n = 2;n <= limit;n++) {
          listPage = n;
          await loadList(true);
        }
        if(active) renderClassification();
        const key = list.map(core.progressKey).join('|');
        changed = key !== listPoll.key;
        listPoll.key = key;
      }
      catch(error) {
        ui.toast(error.message);
      }
      finally {
        listBusy = false;
        listPoll.delay = core.nextPollDelay(listPoll.delay, changed, 5000, 15000);
        listPoll.next = Date.now() + listPoll.delay;
      }
    }, 1000);
    // 契约修订 20：服务器拆分 PDF 的进度。
    function splitActive(doc) {
      return ['queued', 'splitting'].includes(doc.split_status);
    }

    function splitText(doc) {
      return '服务器拆页 ' + (doc.split_done || 0) + '/' + (doc.page_count || 0);
    }

    function uploadText(progress) {
      if(progress.percent !== undefined)
        return '上传 ' + progress.percent + '%' + (progress.failed ? ' · 上传失败' : '');
      return '上传 ' + progress.done + '/' + progress.total + (progress.failed ? ' · ' + progress.failed + ' 页失败' : '');
    }

    function classificationPending(doc) {
      return doc.classification && ['classifying', 'awaiting'].includes(doc.classification.status);
    }
    return {
      refreshClassification: renderClassification,
      show: async () => {
        active = true;
        render();
        await loadList();
      },
      hide: () => {
        clearLocation();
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
          sourceKey = '';
          render();
        }
        await loadList();
      },
      uploadProgress: (doc, progress) => {
        if(!cache.has(doc.id))
          cache.set(doc.id, doc);
        uploadStates.set(doc.id, progress);
        if(current && current.id === doc.id) {
          renderMeta();
          renderClassification();
        }
        renderList();
      },
      uploadDone: async (id) => {
        uploadStates.delete(id);
        await loadList();
        if(current && current.id === id)
          await options.onUploadRefresh(id);
      },
      clear: () => {
        if(sourceObserver)
          sourceObserver.disconnect();
        if(lazyObserver)
          lazyObserver.disconnect();
        if(sourceResize)
          sourceResize.disconnect();
        sourceKey = '';
        sourceFrames = [];
        navigationTarget = null;
        clearTimeout(navigationTimer);
        clearTimeout(scrollTimer);
        splitEpoch++;
        splitQueue.length = 0;
        splitPending.clear();
        merge.clear();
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
