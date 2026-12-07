import './integration-mapping.js';
import {notify} from '../../src/component-library.js';
import {setNotificationPreferences} from '../../src/notification-preferences.js';
// Synthetic controls are mounted inside the editor to exercise native top-layer notifications.
const observer=new MutationObserver(()=>{
 const header=document.querySelector('.task-editor-dialog .editor-foot');
 if(!header||header.querySelector('[data-notice-test]'))return;
 const controls=document.createElement('div');controls.dataset.noticeTest='true';
 controls.innerHTML='<label>通知位置<select aria-label="测试通知位置">'+['top-left','top-center','top-right','bottom-left','bottom-center','bottom-right'].map(p=>`<option>${p}</option>`).join('')+'</select></label><button type="button" data-notice="progress">过程提示</button><button type="button" data-notice="error">错误提示</button>';
 controls.querySelector('select').value='top-right';
 controls.querySelector('select').onchange=e=>setNotificationPreferences({notification_position:e.target.value});
 controls.querySelector('[data-notice="progress"]').onclick=()=>notify('正在读取来源表与字段目录…');
 controls.querySelector('[data-notice="error"]').onclick=()=>notify('连接失败，请检查数据库配置。','error');
 header.prepend(controls);
});observer.observe(document.body,{subtree:true,childList:true});
