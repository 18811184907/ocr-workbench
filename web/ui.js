(function(root) {
  'use strict';
  const $ = id => document.getElementById(id);

  function el(tag, text, cls) {
    const e = document.createElement(tag);
    if(text !== undefined)
      e.textContent = text;
    if(cls)
      e.className = cls;
    return e;
  }

  function button(text, handler, cls) {
    const b = el('button', text, cls);
    b.type = 'button';
    b.onclick = handler;
    return b;
  }
  let timer;

  function toast(message) {
    $('toast').textContent = message;
    $('toast').style.display = 'block';
    clearTimeout(timer);
    timer = setTimeout(() => $('toast').style.display = 'none', 5500);
  }

  function guard(fn) {
    return function() {
      try {
        Promise.resolve(fn.apply(null, arguments)).catch(error => toast(error.message));
      }
      catch(error) {
        toast(error.message);
      }
    };
  }

  function showDialog(id) {
    $(id).showModal();
  }

  function confirm(message, title) {
    return new Promise(resolve => {
      const d = el('dialog');
      d.append(el('h2', title || '请确认'), el('p', message));
      const actions = el('div', undefined, 'dialog-actions');

      function done(value) {
        d.close();
        d.remove();
        resolve(value);
      }
      const yes = button('确认继续', () => done(true), 'primary');
      if(title === '确认异常页已核对') {
        d.id = 'review-dialog';
        yes.id = 'apply-review';
      }
      actions.append(button('取消', () => done(false), 'secondary'), yes);
      d.append(actions);
      d.addEventListener('cancel', e => {
        e.preventDefault();
        done(false);
      });
      document.body.append(d);
      d.showModal();
    });
  }

  // 多个选项的弹窗。lines 逐行显示；actions 为 [{text, value, primary}]，按 Esc 返回空串。
  function choose(title, lines, actions) {
    return new Promise(resolve => {
      const d = el('dialog', undefined, 'choose-dialog'), list = el('ul'), row = el('div', undefined, 'dialog-actions');

      function done(value) {
        d.close();
        d.remove();
        resolve(value);
      }
      lines.forEach(line => list.append(el('li', line)));
      actions.forEach(item => row.append(button(item.text, () => done(item.value), item.primary ? 'primary' : 'secondary')));
      d.append(el('h2', title), list, row);
      d.addEventListener('cancel', e => {
        e.preventDefault();
        done('');
      });
      document.body.append(d);
      d.showModal();
    });
  }

  function download(blob, name) {
    const url = URL.createObjectURL(blob), a = el('a');
    a.href = url;
    a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  }

  // 契约修订 40：先弹“另存为”由用户选位置和文件名；浏览器不支持（非 HTTPS 访问等）时按普通下载。
  // 返回 'saved'（存到所选位置）、'downloaded'（浏览器默认位置）或 ''（用户取消）。
  async function save(blob, name) {
    if(!window.isSecureContext || !window.showSaveFilePicker) {
      download(blob, name);
      return 'downloaded';
    }
    const extension = name.slice(name.lastIndexOf('.'));
    const pick = () => window.showSaveFilePicker({
      id: 'ocr-export',
      suggestedName: name,
      types: [{accept: {[blob.type.split(';')[0] || 'application/octet-stream']: [extension]}}]
    });
    let handle;
    try {
      try {
        handle = await pick();
      }
      catch(error) {
        // 生成文件较久时点击已失效，浏览器不允许直接弹窗，再点一次即可。
        if(error.name !== 'SecurityError')
          throw error;
        if(!await confirm('文件已准备好，点“确认继续”选择保存位置。', '保存文件'))
          return '';
        handle = await pick();
      }
    }
    catch(error) {
      if(error.name === 'AbortError')
        return '';
      download(blob, name);
      return 'downloaded';
    }
    try {
      const stream = await handle.createWritable();
      await stream.write(blob);
      await stream.close();
    }
    catch(error) {
      throw new Error('文件没有保存成功。如果同名文件正在 Excel 等程序中打开，请先关闭；也可以换个位置再试。');
    }
    return 'saved';
  }

  async function copy(text) {
    try {
      if(!navigator.clipboard)
        throw new Error();
      await navigator.clipboard.writeText(text);
      toast('已复制整份内容');
    }
    catch(error) {
      const d = el('dialog');
      d.className = 'copy-dialog';
      d.append(el('h2', '请按 Ctrl+C 复制整份内容'));
      const input = el('textarea');
      input.value = text;
      input.readOnly = true;
      input.setAttribute('aria-label', '整份导出内容');
      d.append(input, button('关闭', () => {
        d.close();
        d.remove();
      }, 'primary'));
      d.oncancel = () => d.remove();
      document.body.append(d);
      d.showModal();
      input.focus();
      input.select();
    }
  }

  function time(value) {
    return value ? new Date(value).toLocaleString('zh-CN', {
      hour12: false
    }) : '—';
  }
  root.OCRUI = {
    $: $,
    el: el,
    button: button,
    toast: toast,
    guard: guard,
    showDialog: showDialog,

    confirm: confirm,
    choose: choose,
    download: download,
    save: save,
    copy: copy,
    time: time
  };
})(window);
