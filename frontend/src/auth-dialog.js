// Full-page authentication gate. The canonical local hash is retained for return navigation.
const loginPage = document.createElement('section');
loginPage.id = 'login-page';
loginPage.className = 'login-page';
loginPage.hidden = true;
loginPage.setAttribute('aria-label', '工作台登录');
loginPage.innerHTML = `<div class="login-brand"><span class="brand-mark" aria-hidden="true">J</span><strong>JEV 工作台</strong><span>工具与服务管理</span></div>
<form class="auth-card" id="login-form">
  <span class="login-eyebrow">账户登录</span><h1>登录工作台</h1>
  <p class="muted">使用您的账户继续访问。</p>
  <label class="field-label" for="login-username">用户名</label>
  <input id="login-username" name="username" type="text" autocomplete="username" value="admin" required maxlength="80" />
  <label class="field-label" for="login-password">密码</label>
  <div class="auth-password-field"><input id="login-password" name="password" type="password" autocomplete="current-password" required maxlength="256" /><button type="button" class="button secondary" data-login-reveal aria-label="显示密码" aria-pressed="false">显示</button></div>
  <p class="form-error" id="login-error" role="alert" hidden></p>
  <button class="button primary login-submit" id="login-submit" type="submit">登录</button>
  <p class="login-help">忘记密码？管理员在本机控制台重置；采集账户请联系管理员。</p>
</form><footer class="login-footer">JEV · 本机集成与服务管理</footer>`;
document.body.append(loginPage);
loginPage.querySelector('[data-login-reveal]').addEventListener('click', event => {
  const input = loginPage.querySelector('#login-password');
  const show = input.type === 'password';
  input.type = show ? 'text' : 'password';
  event.currentTarget.textContent = show ? '隐藏' : '显示';
  event.currentTarget.setAttribute('aria-label', show ? '隐藏密码' : '显示密码');
  event.currentTarget.setAttribute('aria-pressed', String(show));
});
export function showAuthenticationGate(authenticated, message = '') {
  document.querySelector('#auth-loading').hidden = true;
  document.querySelector('#app').hidden = !authenticated;
  document.querySelector('#component-layer').hidden = !authenticated;
  loginPage.hidden = authenticated;
  const password = loginPage.querySelector('#login-password');
  password.value = '';
  password.type = 'password';
  const reveal = loginPage.querySelector('[data-login-reveal]');
  reveal.textContent = '显示'; reveal.setAttribute('aria-label', '显示密码'); reveal.setAttribute('aria-pressed', 'false');
  const error = loginPage.querySelector('#login-error');
  error.textContent = message; error.hidden = !message;
  document.title = authenticated ? 'JEV工作台' : '登录 · JEV工作台';
  if (!authenticated) {
    document.querySelectorAll('dialog[open]').forEach(dialog => dialog.close());
    document.querySelector('#content-area').replaceChildren();
    loginPage.querySelector('#login-username').focus();
  }
}
