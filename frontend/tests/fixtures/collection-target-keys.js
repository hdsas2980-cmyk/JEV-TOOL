import '../../src/styles.css';
import '../../src/collection/styles.css';
import {dialogShell} from '../../src/collection/dialog.js';
import {attachSchemaEditor,schemaEditorMarkup} from '../../src/collection/schema-editor.js';
let columns=[{name:'Code',source_field:'code',type:'text',max_length:80,nullable:true,default_enabled:true,default_value:'fallback'}, {name:'Value',source_field:'value',type:'integer',nullable:false}];
let requests=0;
window.fetch=async()=>{document.querySelector('#network-count').textContent='已拦截请求 '+(++requests);throw Error('隔离页面不发出网络请求');};
document.querySelector('#open').onclick=()=>{
 const {dialog}=dialogShell('目标字段与唯一键','<form class="collection-form">'+schemaEditorMarkup+'<output class="wide" role="status"></output><footer class="wide"><button class="button primary" type="submit">检查并保存到测试页面</button></footer></form>');
 dialog.classList.add('collection-schema-dialog');
 const read=attachSchemaEditor(dialog.querySelector('.collection-schema'),columns);
 dialog.querySelector('form').onsubmit=e=>{e.preventDefault();try{columns=read();document.querySelector('#saved').textContent=JSON.stringify(columns,null,2);dialog.dataset.dirty='false';dialog.close();}catch(error){dialog.querySelector('output').textContent=error.message;}};
};
