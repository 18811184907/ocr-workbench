(function(root) {
  'use strict';

  function create(options) {
    const ui = OCRUI, el = ui.el, $ = ui.$, api = options.api;
    let user = null, settings = null, resolveAuth = null, forced = false;
    const overlay = el('div');
    overlay.id = 'auth-overlay';
    overlay.className = 'auth-overlay';
    const card = el('section', undefined, 'auth-card');
    card.append(el('span', '▤', 'logo'), el('h1', '银行文档识别'), el('p', '行内文档识别与人工核对', 'muted'));
    overlay.append(card);
    document.body.append(overlay);

    function field(form, id, label, type) {
      const l = el('label', label), input = el('input');
      input.id = id;
      input.type = type || 'text';
      input.autocomplete = type === 'password' ? 'current-password' : 'username';
      l.append(input);
      form.append(l);
      return input;
    }
    const login = el('form');
    login.id = 'login-form';
    login.noValidate = true;
    field(login, 'login-username', '用户名');
    field(login, 'login-password', '密码', 'password');
    const loginError = el('p', undefined, 'form-error');
    loginError.setAttribute('role', 'alert');
    const loginSubmit = el('button', '登录', 'primary');
    loginSubmit.id = 'login-submit';
    loginSubmit.type = 'submit';
    login.append(loginError, loginSubmit);
    card.append(login);
    const password = el('form');
    password.id = 'password-form';
    password.noValidate = true;
    password.hidden = true;
    password.append(el('h2', '修改密码'));
    field(password, 'old-password', '当前密码', 'password');
    field(password, 'new-password', '新密码', 'password').autocomplete = 'new-password';
    field(password, 'confirm-password', '确认新密码', 'password').autocomplete = 'new-password';
    const policy = el('p', undefined, 'muted'), passwordError = el('p', undefined,
      'form-error');
    passwordError.setAttribute('role', 'alert');
    const passwordSubmit = el('button', '确认修改', 'primary');
    passwordSubmit.id = 'password-submit';
    passwordSubmit.type = 'submit';
    const cancel = ui.button('取消', () => {
      overlay.hidden = true;
      password.reset();
    });
    password.append(policy, passwordError, passwordSubmit, cancel);
    card.append(password);

    function showLogin() {
      overlay.hidden = false;
      login.hidden = false;
      password.hidden = true;
      loginError.textContent = '';
      $('login-password').value = '';
      $('login-username').focus();
    }

    function showPassword(force) {
      forced = force;
      overlay.hidden = false;
      login.hidden = true;
      password.hidden = false;
      cancel.hidden = force;
      passwordError.textContent = '';
      password.reset();
      const limits = settings.limits;
      policy.textContent = '至少 ' + limits.password_min_length + ' 位' + (limits
        .password_require_mix ? '，同时包含字母和数字' : '') + '，不能与用户名或旧密码相同。';
      $('old-password').focus();
    }

    async function refresh() {
      const me = await api.me({
        reauth: false
      });
      user = me.user;
      settings = me.settings;
      return me;
    }

    async function finish() {
      overlay.hidden = true;
      password.reset();
      login.reset();
      options.onAuthenticated(user, settings);
      if(resolveAuth) {
        const resolve = resolveAuth;
        resolveAuth = null;
        resolve();
      }
    }
    login.onsubmit = async (event) => {
      event.preventDefault();
      loginSubmit.disabled = true;
      loginError.textContent = '';
      try {
        await api.login({
          username: $('login-username').value.trim(),
          password: $('login-password').value
        });
        await refresh();
        $('login-password').value = '';
        if(user.must_change_password)
          showPassword(true);
        else
          await finish();
      }
      catch(error) {
        loginError.textContent = error.message;
      }
      finally {
        loginSubmit.disabled = false;
      }
    };
    password.onsubmit = async (event) => {
      event.preventDefault();
      passwordError.textContent = '';
      const old = $('old-password').value, next = $('new-password').value, error =
        OCRCore.validatePassword(user.username, old, next, $('confirm-password').value,
          settings.limits);
      if(error) {
        passwordError.textContent = error;
        return;
      }
      passwordSubmit.disabled = true;
      try {
        await api.changePassword({
          old_password: old,
          new_password: next
        });
        await refresh();
        await finish();
        ui.toast('密码已修改');
      }
      catch(error) {
        passwordError.textContent = error.message;
      }
      finally {
        passwordSubmit.disabled = false;
      }
    };
    api.setReauthenticate(() => new Promise(resolve => {
      resolveAuth = resolve;
      showLogin();
    }));

    async function start() {
      try {
        await refresh();
        if(user.must_change_password)
          showPassword(true);
        else
          await finish();
      }
      catch(error) {
        if(error.status === 401)
          showLogin();
        else {
          showLogin();
          loginError.textContent = error.message;
        }
      }
    }

    async function logout() {
      await options.beforeLogout();
      await api.logout();
      user = null;
      settings = null;
      options.onLogout();
      showLogin();
    }
    return {
      start: start,
      logout: logout,
      changePassword: () => showPassword(false),
      user: () => user,
      settings: () => settings,
      refresh: refresh
    };
  }
  root.OCRSession = {
    create: create
  };
})(window);
