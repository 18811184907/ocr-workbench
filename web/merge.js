// 契约修订 41：勾选多份材料合并导出一个 Excel。历史记录页与工作台材料列表共用。
(function(root, factory) {
  "use strict";
  if(typeof module === "object" && module.exports)
    module.exports = factory();
  else
    root.OCRMerge = factory();
})(typeof globalThis !== "undefined" ? globalThis : this, function() {
  "use strict";

  // options：api、core、confirm、save、toast、limits()、onChange()，before() 可选，导出前执行。
  function create(options) {
    const chosen = new Set();
    let exporting = false;

    function limit() {
      return (options.limits && options.limits().export_merge_limit) || 20;
    }

    function clear() {
      chosen.clear();
      options.onChange();
    }

    // 逐份勾选或取消；到上限后其余不再勾选并提示。
    function pick(ids, on) {
      let full = false;
      ids.forEach(id => {
        if(!on)
          chosen.delete(id);
        else if(chosen.has(id) || chosen.size < limit())
          chosen.add(id);
        else
          full = true;
      });
      if(full)
        options.toast('一次最多合并 ' + limit() + ' 份材料');
      options.onChange();
    }

    async function run() {
      if(exporting || chosen.size < 2)
        return;
      const ids = Array.from(chosen), now = new Date();
      exporting = true;
      options.onChange();
      try {
        if(options.before)
          await options.before();
        const merge = (await options.api.checkMerge(ids)).merge;
        const message = options.core.mergeNotice(merge.documents, merge.accounts);
        if(message && !await options.confirm(message + '是否继续导出？', '合并导出'))
          return;
        const stamp = now.getFullYear() + String(now.getMonth() + 1).padStart(2, '0') + String(now.getDate()).padStart(2, '0');
        const saved = await options.save(await options.api.getMergedWorkbook(ids), '合并导出_' + ids.length + '份_' + stamp + '.xlsx');
        if(!saved)
          return;
        await options.api.registerMergedExport(ids);
        chosen.clear();
        options.toast(saved === 'saved' ? '已保存合并的 Excel' : '已下载合并的 Excel，在浏览器的下载文件夹中');
      }
      catch(error) {
        options.toast(error.message || '合并导出失败，请重试');
      }
      finally {
        exporting = false;
        options.onChange();
      }
    }
    return {
      ready: item => ['done', 'needs'].includes(item.recognition),
      hint: item => ['done', 'needs'].includes(item.recognition) ? '勾选后可合并导出' : '识别完成后才能合并导出',
      has: id => chosen.has(id),
      size: () => chosen.size,
      busy: () => exporting,
      text: () => exporting ? '正在生成…' : '已选 ' + chosen.size + ' 份',
      pick: pick,
      clear: clear,
      run: run
    };
  }
  return {
    create: create
  };
});
