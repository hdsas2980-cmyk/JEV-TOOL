import '../../src/styles.css';
import '../../src/collection/styles.css';
import {dialogShell} from '../../src/collection/dialog.js';
import {attachSchemaEditor,schemaEditorMarkup} from '../../src/collection/schema-editor.js';
document.querySelector('#open').onclick=()=>{
 const {dialog}=dialogShell('目标字段映射','<form class="collection-form">'+schemaEditorMarkup+'<output class="wide" role="status"></output><footer class="wide"><button type="button" class="button secondary" data-close>取消</button><button type="submit" class="button primary">核对映射</button></footer></form>');
 dialog.classList.add('collection-schema-dialog');
 const values=attachSchemaEditor(dialog.querySelector('.collection-schema'),[{name:'Quantity',source_field:'quantity',type:'integer',conversion:'coerce',default_enabled:true,default_value:'0'},{name:'Remark',source_field:'remark',type:'text',nullable:true,max_length:255}]);
 dialog.querySelector('form').onsubmit=e=>{e.preventDefault();try{dialog.querySelector('output').textContent=JSON.stringify(values());}catch(error){dialog.querySelector('output').textContent=error.message;}};
};
