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
      if(title === '确认异常页已补全') {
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

  function download(blob, name) {
    const url = URL.createObjectURL(blob), a = el('a');
    a.href = url;
    a.download = name;
    document.body.append(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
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
    download: download,
    copy: copy,
    time: time
  };
})(window);
