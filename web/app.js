(function() {
  'use strict';
  const ui = OCRUI, $ = ui.$, api = OCRApi;
  let session, work, uploads, management, authenticated = false, routeName = 'home', routeSerial = 0;

  async function route(name) {
    if(!authenticated)
      return;
    if(name === 'settings' && session.user().role !== 'admin')
      return;
    // 以最后一次导航为准：登录后自动进首页要先等保存完成，期间用户点了别的页面，迟到的这次不得把页面切回去。
    const token = ++routeSerial;
    await work.flush();
    if(token !== routeSerial)
      return;
    if(management && management.canLeave && !management.canLeave())
      return;
    routeName = name;
    for(const view of document.querySelectorAll('.view'))
      view.hidden = view.id !== name;
    // 管理员可能刚改过类别：进入能上传的页面时重新拉取类别清单。
    if(name === 'home' || name === 'workspace')
      await uploads.refreshCategories();
    if(token !== routeSerial)
      return;
    for(const b of document.querySelectorAll('.nav-link'))
      b.classList.toggle('active', b.dataset.route === name);
    work.hide();
    if(management)
      management.hide();
    if(name === 'workspace') {
      await work.show();
      uploads.renderRetry();
    }
    if(name === 'history')
      await management.showHistory();
    if(name === 'settings')
      await management.showSettings();
    window.scrollTo(0, 0);
  }

  function refreshSettings(settings) {
    $('upload-model-label').textContent = settings.model_label || '未配置模型';
    $('upload-limits').textContent = '单文件 ≤ ' + (settings.limits.max_file_bytes / 1048576) +
      ' MB，PDF ≤ ' + settings.limits.max_pages + ' 页';
    $('retention-hint').textContent = '文件上传至行内服务器识别，原件保留 ' + settings.image_retention_days +
      ' 天';
  }

  function onAuthenticated(user, settings) {
    const wasAuthenticated = authenticated;
    authenticated = true;
    document.body.classList.add('authenticated');
    $('user-menu-btn').textContent = user.display_name + ' · ' + (user.role === 'admin' ?
      '管理员' : '经办人');
    document.querySelector('[data-route="settings"]').hidden = user.role !== 'admin';
    refreshSettings(settings);
    if(management) {
      if(management.destroy)
        management.destroy();
      else
        management.hide();
    }
    management = OCRManagement.create({
      api: api,
      core: OCRCore,
      el: ui.el,
      button: ui.button,
      toast: ui.toast,
      confirm: ui.confirm,
      save: ui.save,
      limits: () => (session.settings() || {}).limits || {},
      user: user,

      onOpen: ui.guard(id => work.open(id)),
      onSettings: settings => {
        refreshSettings(settings);
        session.refresh().catch(error => ui.toast(error.message));
      }
    });
    if(!wasAuthenticated)
      ui.guard(() => route('home'))();
    else if(routeName === 'history')
      ui.guard(() => management.showHistory())();
    else if(routeName === 'settings') {
      if(user.role === 'admin')
        management.showSettings();
      else
        ui.guard(() => route('home'))();
    }
  }
  work = OCRWorkspace.create({
    api: api,
    user: () => session && session.user(),
    settings: () => session.settings(),
    categories: () => uploads.categories(),
    batchIds: id => uploads.batchIds(id),
    retryUpload: () => uploads.retry(),
    reuploadPdf: doc => uploads.reuploadPdf(doc),
    route: route,
    onUploadRefresh: async () => work.refresh()
  });
  session = OCRSession.create({
    api: api,
    onAuthenticated: onAuthenticated,
    beforeLogout: async () => {
      await work.flush();
      if(uploads.busy())
        throw new Error('正在上传材料，请等待完成后退出');
    },
    onLogout: () => {
      authenticated = false;
      work.hide();
      work.clear();
      uploads.clear();
      if(management)
        management.hide();
      document.body.classList.remove('authenticated');
    }
  });
  uploads = OCRUpload.create({
    api: api,
    work: work,
    user: () => session.user(),
    settings: () => session.settings()
  });
  for(const b of document.querySelectorAll('[data-route]'))
    b.onclick = ui.guard(() => route(b.dataset.route));
  // 2026-12-17 使用者要求：工作台「上传材料」回到首页上传区，便于选择类别、复杂版面和补充说明。
  $('upload-work').onclick = ui.guard(async () => {
    await route('home');
    if(routeName !== 'home')
      return;
    $('drop-zone').scrollIntoView({block: 'center'});
    $('upload-home').focus();
  });
  $('user-menu-btn').onclick = () => {
    const menu = $('user-menu');
    menu.hidden = !menu.hidden;
    $('user-menu-btn').setAttribute('aria-expanded', String(!menu.hidden));
  };
  const password = ui.button('修改密码', () => {
    $('user-menu').hidden = true;
    session.changePassword();
  });
  password.id = 'change-password';
  const logout = ui.button('退出', ui.guard(async () => {
    $('user-menu').hidden = true;
    await session.logout();
  }));
  logout.id = 'logout';
  $('user-menu').append(password, logout);
  document.addEventListener('click', e => {
    if(!$('user-menu').contains(e.target) && e.target !== $('user-menu-btn'))
      $('user-menu').hidden = true;
    if(!$('list-filter').contains(e.target) && e.target !== $('filter-doc'))
      $('list-filter').hidden = true;
    // 按钮内是图标元素，点中图标时 target 不是按钮本身，须用 contains 判断。
    if(!$('display-options').contains(e.target) && !$('display-toggle').contains(e.target))
      $('display-options').hidden = true;
    if(!$('export-menu').contains(e.target) && !$('export-toggle').contains(e.target)) {
      $('export-menu').hidden = true;
      $('export-toggle').setAttribute('aria-expanded', 'false');
    }
  });
  window.addEventListener('beforeunload', event => {
    if(work.dirty() || uploads.busy()) {
      work.keepalive();
      event.preventDefault();
      event.returnValue = '';
    }
  });
  window.addEventListener('pagehide', () => work.keepalive());
  document.addEventListener('visibilitychange', () => {
    if(document.visibilityState === 'hidden')
      ui.guard(() => work.flush())();
  });
  session.start();
})();
