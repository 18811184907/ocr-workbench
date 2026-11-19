(function(root) {
  'use strict';

  function create(options) {
    const api = options.api, notify = options.onState || function() {
    }, records = new Map();

    function key(doc, page) {
      return doc.id + ':' + page.page_no;
    }

    function record(doc, page) {
      const k = key(doc, page);
      if(!records.has(k))
        records.set(k, {
          doc: doc,
          page: page,
          dirty: false,
          status: 'saved',
          timer: null,
          flight: null
        });
      return records.get(k);
    }

    function change(doc, page, text) {
      const r = record(doc, page);
      if(page.text === text)
        return;
      page.text = text;
      doc.review_status = 'pending';
      r.dirty = true;
      r.status = 'pending';
      clearTimeout(r.timer);
      r.timer = setTimeout(() => save(r).catch(function() {
      }), 800);
      notify(doc, page);
    }

    async function save(r, keepalive) {
      clearTimeout(r.timer);
      if(r.flight)
        return r.flight;
      if(!r.dirty)
        return;
      r.flight = (async function() {
        while(r.dirty) {
          const text = r.page.text, version = r.page.version;
          r.status = 'saving';
          notify(r.doc, r.page);
          try {
            const response = r.doc.sample ? {
              page: Object.assign({}, r.page, {
                version: (version || 0) + 1
              })
            } : keepalive ? await api.request('/documents/' + r.doc.id + '/pages/' +
              r.page.page_no + '/text', {
              method: 'PUT',
              body: {
                version: version,
                text: text
              },
              keepalive: true,
              reauth: false
            }) : await api.saveText(r.doc.id, r.page.page_no, {
              version: version,
              text: text
            });
            const fresh = response.page || (response.document && response.document
              .pages.find(p => p.page_no === r.page.page_no));
            if(fresh) {
              const latest = r.page.text;
              Object.assign(r.page, fresh);
              r.page.text = latest;
            }
            r.dirty = r.page.text !== text;
            r.status = r.dirty ? 'pending' : 'saved';
            notify(r.doc, r.page);
            // 保存冲突保留本地修改，只有使用者选择载入最新内容后才覆盖。
          }
          catch(error) {
            r.status = error.code === 'CONFLICT' ? 'conflict' : 'failed';
            r.error = error;
            notify(r.doc, r.page);
            throw error;
          }
        }
      })();
      try {
        await r.flight;
      }
      finally {
        r.flight = null;
      }
    }

    async function flush(doc) {
      for(const r of records.values())
        if(!doc || r.doc.id === doc.id)
          await save(r);
    }

    function dirty(doc) {
      return Array.from(records.values()).some(r => (!doc || r.doc.id === doc.id) && r.dirty);
    }

    function dirtyPages(doc) {
      return new Set(Array.from(records.values()).filter(r => r.doc.id === doc.id && r
        .dirty).map(r => r.page.page_no));
    }

    async function loadLatest(doc, page) {
      const response = await api.getDocument(doc.id), fresh = response.document.pages
        .find(p => p.page_no === page.page_no);
      if(!fresh)
        throw new Error('页面不存在');
      const r = record(doc, page);
      clearTimeout(r.timer);
      Object.assign(page, fresh);
      doc.version = response.document.version;
      doc.review_status = response.document.review_status;
      r.dirty = false;
      r.status = 'saved';
      notify(doc, page);
    }

    function keepalive() {
      for(const r of records.values()) {
        clearTimeout(r.timer);
        if(r.dirty && !r.doc.sample && !r.flight)
          save(r, true).catch(function() {
          });
      }
    }
    return {
      change: change,
      flush: flush,
      dirty: dirty,
      dirtyPages: dirtyPages,
      state: (d, p) => record(d, p).status,
      loadLatest: loadLatest,
      keepalive: keepalive
    };
  }
  const exported = {
    create: create
  };
  if(typeof module !== 'undefined' && module.exports)
    module.exports = exported;
  else
    root.OCREditor = exported;
})(typeof window === 'undefined' ? globalThis : window);
