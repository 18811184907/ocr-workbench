(function(root) {
  'use strict';

  function create(options) {
    const api = options.api, ui = OCRUI, work = options.work;
    let busy = false;
    const pending = new Map();
    const pickers = ['upload-category', 'upload-category-work'];

    // 首页与工作台各有一个类别下拉框，选择互相同步；没有启用类别时隐藏。
    async function refreshCategories() {
      let items = [];
      try {
        items = (await api.listCategories()).items || [];
      }
      catch(error) {
        items = [];
      }
      const keep = ui.$('upload-category').value;
      for(const id of pickers) {
        const select = ui.$(id);
        select.textContent = '';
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
        select.value = items.some(item => item.name === keep) ? keep : '';
      }
      ui.$('upload-category-row').hidden = !items.length;
      ui.$('upload-category-work').hidden = !items.length;
    }
    for(const id of pickers)
      ui.$(id).addEventListener('change', event => {
        for(const other of pickers)
          ui.$(other).value = event.target.value;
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

    async function importFiles(files) {
      if(busy) {
        ui.toast('正在上传材料，请等待本次上传完成');
        return;
      }
      busy = true;
      const selected = Array.from(files), errors = [];
      let count = 0;
      ui.$('file-input').value = '';
      try {
        await work.flush();
        for(const file of selected) {
          try {
            const limits = options.settings().limits, check = OCRCore.validateFile(
              file, limits);
            if(!check.ok)
              throw new Error(check.reason);
            ui.toast('正在处理 ' + file.name);
            const chosen = ui.$('upload-category').value;
            const consume = async (total, produce) => {
              const doc = (await api.createDocument({
                name: file.name,
                category: chosen || (check.type === 'pdf' ? 'PDF 文档' : '图片'),
                page_count: total
              })).document;
              await work.open(doc.id);
              return uploadPages(doc, total, produce);
            };
            let failures;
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
    for(const id of ['upload-home', 'upload-work'])
      ui.$(id).onclick = () => ui.$('file-input').click();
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
      refreshCategories: refreshCategories,
      busy: () => busy,
      clear: () => pending.clear()
    };
  }
  root.OCRUpload = {
    create: create
  };
})(window);
