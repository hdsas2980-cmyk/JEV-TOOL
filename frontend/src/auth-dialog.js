import {createApp, h, reactive, ElForm, ElFormItem, ElInput, ElButton} from './shared/form-components.js';
import {icon} from './ui.js';
import {product} from './product-copy.js';
import './login.css';

// Full-page gate; navigation and authentication remain owned by the existing shell.
const loginPage = document.createElement('section');
loginPage.id = 'login-page';
loginPage.className = 'login-page';
loginPage.hidden = true;
loginPage.setAttribute('aria-label', '工作台登录');
loginPage.innerHTML = `<header class="login-brand"><span class="brand-mark" aria-hidden="true">J</span><strong>JEV 工作台</strong></header>
<main class="login-main"><section class="auth-card" aria-labelledby="login-heading"><h1 id="login-heading">登录工作台</h1><p class="login-description">使用您的账户登录。</p><div id="login-form-host"></div><p class="login-help">忘记密码？请在本机控制台重置，或联系管理员。</p></section></main>`;
document.body.append(loginPage);
const fields = reactive({username: 'admin', password: '', revealed: false});
createApp({
  setup() {
    const input = (name, props = {}, slots) => h(ElInput, {
      id: `login-${name}`, name, modelValue: fields[name],
      'onUpdate:modelValue': value => { fields[name] = value; },
      size: 'large', required: true, ...props,
    }, slots);
    return () => h(ElForm, {id: 'login-form', class: 'login-form', model: fields, labelPosition: 'top'}, {
      default: () => [
        h(ElFormItem, {label: '用户名', for: 'login-username'}, {default: () => input('username', {autocomplete: 'username', maxlength: 80})}),
        h(ElFormItem, {label: '密码', for: 'login-password'}, {default: () => input('password', {
          type: fields.revealed ? 'text' : 'password', autocomplete: 'current-password', maxlength: 256,
        }, {suffix: () => h(ElButton, {
          nativeType: 'button', text: true, class: 'login-password-reveal',
          'data-login-reveal': '', 'aria-label': fields.revealed ? '隐藏密码' : '显示密码',
          title: fields.revealed ? '隐藏密码' : '显示密码', 'aria-pressed': String(fields.revealed),
          onClick: () => { fields.revealed = !fields.revealed; },
          innerHTML: icon(fields.revealed ? 'eyeOff' : 'eye', 18),
        })})}),
        h('p', {class: 'form-error', id: 'login-error', role: 'alert', hidden: true}),
        h(ElButton, {id: 'login-submit', class: 'login-submit', nativeType: 'submit', type: 'primary', size: 'large'}, {default: () => '登录'}),
      ],
    });
  },
}).mount(loginPage.querySelector('#login-form-host'));

export function showAuthenticationGate(authenticated, message = '') {
  document.querySelector('#auth-loading').hidden = true;
  document.querySelector('#app').hidden = !authenticated;
  document.querySelector('#component-layer').hidden = !authenticated;
  loginPage.hidden = authenticated;
  fields.password = ''; fields.revealed = false;
  // Clear synchronously as well: no credential may remain visible before Vue's next render.
  const password = loginPage.querySelector('#login-password');
  password.value = ''; password.type = 'password';
  const error = loginPage.querySelector('#login-error');
  error.textContent = message; error.hidden = !message;
  document.title = `${authenticated ? '工作台' : '登录'} · ${product.name}`;
  if (!authenticated) {
    document.querySelectorAll('dialog[open]').forEach(dialog => dialog.close());
    document.querySelector('#content-area').replaceChildren();
    loginPage.querySelector('#login-username').focus();
  }
}
