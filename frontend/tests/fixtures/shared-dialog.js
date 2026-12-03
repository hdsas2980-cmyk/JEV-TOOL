import '../../src/styles.css';
import '../../src/collection/styles.css';
import {dialogShell} from '../../src/collection/dialog.js';
const output=document.querySelector('#result');
document.querySelector('#open').onclick=()=>{
  const {dialog,setBusy}=dialogShell('来源数据','<form class="collection-form"><label>来源名称<input name="name" value="钉钉应用"></label><label>类型<select><option>钉钉</option></select></label><footer class="wide"><button type="button" class="button secondary" data-cycle>模拟读取</button><button type="button" class="button secondary" disabled data-restricted>受限操作</button><button type="button" class="button secondary" data-close>取消</button><button type="button" class="button primary" data-save>保存草稿</button></footer></form>');
  dialog.addEventListener('close',()=>{output.textContent='已关闭';});output.textContent='已打开';
  dialog.querySelector('[data-save]').onclick=()=>{dialog.dataset.dirty='false';output.textContent='草稿已保存';};
  dialog.querySelector('[data-cycle]').onclick=()=>{setBusy(true);setBusy(false);output.textContent='读取完成';};
};
