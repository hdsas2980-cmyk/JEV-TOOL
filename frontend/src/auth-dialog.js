import { bindDialogEscape } from './dialog-exit.js';
const loginDialog = document.createElement('dialog');
loginDialog.id = 'login-dialog';
loginDialog.className = 'auth-dialog';
loginDialog.innerHTML = `<form method="dialog" class="auth-card" id="login-form">
  <h2>工作台登录</h2>
  <p class="muted">管理数据只在本机服务中读取。NX 机器令牌和长期密钥不会进入浏览器。</p>
  <label class="field-label" for="login-password">管理员密码</label>
  <input id="login-password" name="password" type="password" autocomplete="current-password" required />
  <p class="form-error" id="login-error" hidden></p>
  <div class="dialog-actions"><button type="button" class="button secondary" data-login-cancel>取消</button><button class="button primary" id="login-submit" value="default">登录</button></div>
</form>`;
document.body.append(loginDialog);

loginDialog.querySelector("[data-login-cancel]").addEventListener("click",()=>loginDialog.close());
loginDialog.addEventListener("close",()=>{loginDialog.querySelector("#login-password").value="";});

loginDialog.addEventListener("cancel",event=>{if(loginDialog.getAttribute("aria-busy")==="true")event.preventDefault();});

bindDialogEscape(loginDialog);
