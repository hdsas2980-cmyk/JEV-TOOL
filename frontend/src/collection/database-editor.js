import {scheduleFields,bindSchedule} from './schedule.js';
import {tlsFields,bindTlsFields,localTlsConfirmation} from './tls-fields.js';
import {allows} from './permissions.js';
import {attachDraftWorkflow} from './draft-workflow.js';
import {databasePreviewSource,renderDatabasePreview} from './database-preview-model.js';
import {request} from '../api.js';
import {confirmAction} from '../component-library.js';
import {dialogShell} from './dialog.js';
import {attachSchemaEditor,schemaEditorMarkup,fieldRow} from './schema-editor.js';
import {databaseProgressPath,databaseResultSummary,databaseTime,databaseConnection,databaseDraft,databasePollingNotice,suggestedColumns,usableKeys} from './database-model.js';
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const field=(label,name,extra='')=>'<label>'+label+'<input name="'+name+'" '+extra+'></label>';
const options=items=>items.map(r=>'<option value="'+esc(r.id)+'">'+esc(r.name)+'</option>').join('');
const post=(url,body)=>request(url,{method:'POST',body:JSON.stringify(body)});
export function openDatabaseResource(data,item,onSaved){
 const {dialog,setBusy}=dialogShell((item?'编辑':'新增')+'数据库来源','<form class="collection-form">'+field('名称','name','required maxlength="100"')+field('配置标识','id','required pattern="[A-Za-z0-9][A-Za-z0-9_.-]*" '+(item?'readonly':''))+'<label>数据库类型<select name="engine"><option value="mssql">SQL Server</option><option value="mysql">MySQL</option><option value="sqlite">SQLite</option></select></label>'+field('SQLite文件路径（服务所在主机）','file_path','maxlength="2048"')+field('数据库名称','database','required pattern="[A-Za-z][A-Za-z0-9_]*"')+field('主机IP','host','required')+field('端口（0为默认）','port','type="number" min="0" max="65535" value="0"')+field('只读账号','username','required autocomplete="off"')+tlsFields()+'<label class="wide">密码<span class="collection-secret"><input name="password" type="password" autocomplete="new-password" placeholder="'+(item?.secret_configured?'已保存，留空保持原值':'')+'"><button type="button" class="button secondary" data-eye aria-label="显示密码">显示</button></span></label><p class="wide collection-hint">网络数据库使用专用SELECT账号；SQLite填写服务所在主机已有文件的绝对路径。来源仅只读访问，不自动创建文件。</p><output class="wide" role="status"></output><footer class="wide"><button class="button primary" type="submit">保存配置</button></footer></form>');
 const form=dialog.querySelector('form');if(item)for(const[k,v]of Object.entries(item)){const input=form.elements.namedItem(k);if(input)input.value=v??'';}
 form.querySelector('[data-eye]').onclick=e=>{const input=form.elements.password;input.type=input.type==='password'?'text':'password';e.target.textContent=input.type==='password'?'显示':'隐藏';e.target.setAttribute('aria-label',input.type==='password'?'显示密码':'隐藏密码');};
 bindTlsFields(form);
 const syncEngine=()=>{const sqlite=form.elements.engine.value==='sqlite';for(const name of ['database','host','port','username','password','tls_ca','tls_mode','tls_server_name']){const input=form.elements.namedItem(name);input.disabled=sqlite;input.closest('label').hidden=sqlite||(['tls_mode','tls_server_name'].includes(name)&&form.elements.engine.value!=='mssql');}form.elements.file_path.disabled=!sqlite;form.elements.file_path.required=sqlite;form.elements.file_path.closest('label').hidden=!sqlite;form.querySelector('[data-tls-notice]').hidden=sqlite;};
 form.addEventListener('change',syncEngine);syncEngine();
 form.onsubmit=async e=>{e.preventDefault();const v=Object.fromEntries(new FormData(form));let definition;try{definition=databaseConnection(v);}catch(error){form.querySelector('output').textContent=error.message;return;}setBusy(true);try{if(definition.tls_mode==='local-encrypted'&&!await confirmAction(localTlsConfirmation))return;await request('/v1/collection/databases/item?identifier='+encodeURIComponent(v.id),{method:'PUT',body:JSON.stringify({expected_revision:data.resources.revision,definition})});dialog.dataset.dirty='false';dialog.close();onSaved();}catch(error){form.querySelector('output').textContent=error.message;}finally{setBusy(false);}};
}
export function openDatabaseDraft(data,item,onSaved,checkpoint=null){
 if(item?.draft?.source?.query||checkpoint?.editor?.values?.read_method==='sql')return import('./sql-query-editor.js').then(module=>module.openSqlDatabaseDraft(data,item,onSaved,checkpoint));
 const {dialog,setBusy}=dialogShell(item?.id?'编辑同步草稿':'新建同步草稿','<form class="collection-form">'+field('任务名称','name','required maxlength="100"')+'<label>来源连接<select name="source_ref" required><option value="">选择只读数据库来源</option>'+options(data.resources?.databases||[])+'</select></label><div class="wide collection-toolbar"><button type="button" class="button secondary" data-tables>发现来源表</button><span data-table-note></span></div><label>来源表<select name="discovered_table"><option value="">先发现来源表</option></select></label><div class="collection-toolbar"><button type="button" class="button secondary" data-describe>发现字段与唯一索引</button></div>'+field('来源命名空间','namespace','required')+field('来源表名','source_table','required')+'<section class="wide"><div class="panel-heading"><h3>读取字段</h3><button type="button" class="button secondary" data-map>按所选字段生成目标映射</button></div><div class="collection-db-columns" data-columns>请先发现字段。</div></section><label>来源分页唯一键<select name="key_fields" required><option value="">请先发现唯一索引</option></select></label><label>同步方式<select name="mode"><option value="full">全量轮询（按键更新，不删除目标）</option><option value="incremental">增量轮询（水位 + 唯一键）</option></select></label><label>增量水位字段<select name="watermark"><option value="">请选择非空、单调推进的字段</option></select></label>'+field('每批记录数','batch_size','type="number" min="1" max="1000" required value="500"')+field('无时区时间的UTC偏移（分钟）','naive_utc_offset_minutes','type="number" min="-720" max="840" required value="480"')+scheduleFields+'<label>目标连接<select name="target_ref" required><option value="">选择目标连接</option>'+options(data.resources?.targets||[])+'</select></label>'+field('目标表名','target_table','required pattern="[A-Za-z][A-Za-z0-9_]*" maxlength="64"')+schemaEditorMarkup+'<label class="wide collection-db-ack"><input type="checkbox" name="acknowledge_polling_limits" required><span>'+esc(databasePollingNotice)+'</span></label><output class="wide" role="status"></output><footer class="wide"><button class="button secondary" type="button" data-row-preview>预览来源记录</button><button class="button primary" type="submit">保存草稿</button></footer></form>');
 dialog.classList.add('collection-schema-dialog');const form=dialog.querySelector('form'),output=form.querySelector('output'),draft=item?.draft;
 if(!item?.id){const switcher=document.createElement('button');switcher.type='button';switcher.className='button secondary wide';switcher.textContent='改用 SQL 查询';form.prepend(switcher);switcher.onclick=async()=>{if(dialog.dataset.dirty==='true'&&!await confirmAction({title:'切换SQL读取',message:'当前未保存的表读取配置不会带入SQL编辑器，已有暂存保持不变。',confirmText:'切换读取方式'}))return;dialog.dataset.dirty='false';dialog.close();const module=await import('./sql-query-editor.js');module.openSqlDatabaseDraft(data,null,onSaved);};}

 let metadata=null,sequence=0,tables=[],reading=false;
 const getColumns=attachSchemaEditor(form.querySelector('.collection-schema'),draft?.sink.table_schema?.columns);
 if(!draft)form.querySelector('.collection-schema tbody').innerHTML=fieldRow();
 if(draft){const v={name:draft.name,source_ref:draft.source.connection_ref,namespace:draft.source.namespace,source_table:draft.source.table,mode:draft.source.mode,batch_size:draft.source.batch_size,naive_utc_offset_minutes:draft.source.naive_utc_offset_minutes,invocation:draft.execution.invocation,interval_seconds:draft.execution.interval_seconds||3600,target_ref:draft.sink.connection_ref,target_table:draft.sink.table};for(const[k,value]of Object.entries(v))form.elements.namedItem(k).value=value??'';output.textContent='请重新发现当前字段以核对结构。'+(item.releases?.length?'已发布的来源或目标变更须复制为新任务，不沿用旧水位。':'');}
 const selected=()=>[...form.querySelectorAll('[data-source-column]:checked')].map(n=>n.value);
 const sync=()=>{form.elements.watermark.disabled=!metadata||form.elements.mode.value!=='incremental';form.elements.watermark.required=form.elements.mode.value==='incremental';};form.addEventListener('change',sync);sync();bindSchedule(form,draft?.execution);
 const invalidate=()=>{metadata=null;sequence++;reading=false;form.querySelector('[data-columns]').textContent='来源已变化，请重新发现字段。';form.elements.key_fields.innerHTML='<option value="">请发现唯一索引</option>';form.elements.watermark.innerHTML='<option value="">请重新发现水位字段</option>';output.textContent='来源已变化，请重新发现字段并核对映射。';sync();};
 form.elements.namespace.oninput=invalidate;form.elements.source_table.oninput=invalidate;
 form.elements.source_ref.onchange=()=>{invalidate();tables=[];form.elements.discovered_table.innerHTML='<option value="">先发现来源表</option>';form.elements.namespace.value='';form.elements.source_table.value='';};
 form.elements.discovered_table.onchange=()=>{invalidate();const t=form.elements.discovered_table.value===''?null:tables[Number(form.elements.discovered_table.value)];form.elements.namespace.value=t?.namespace||'';form.elements.source_table.value=t?.table||'';};
 const read=async(operation,apply)=>{const ticket=++sequence;reading=true;output.textContent='正在读取来源元数据…';try{const result=await operation();if(!dialog.isConnected||ticket!==sequence)return;apply(result);}catch(error){if(dialog.isConnected&&ticket===sequence)output.textContent=error.message;}finally{if(ticket===sequence)reading=false;}};
 form.querySelector('[data-tables]').onclick=()=>{const id=form.elements.source_ref.value;if(!id){output.textContent='请先选择来源连接。';return;}read(()=>request('/v1/collection/databases/tables?identifier='+encodeURIComponent(id)),result=>{tables=result.items;form.elements.discovered_table.innerHTML='<option value="">选择来源表</option>'+tables.map((t,i)=>'<option value="'+i+'">'+esc(t.namespace+'.'+t.table)+'</option>').join('');form.querySelector('[data-table-note]').textContent=result.truncated?'仅显示前300张表；也可直接填写来源命名空间和表名后发现字段。':tables.length+' 张表';output.textContent='表列表已读取；视图或无唯一索引的表不能发布可靠分页任务。';});};
 form.querySelector('[data-describe]').onclick=()=>{const id=form.elements.source_ref.value,table=form.elements.source_table.value,namespace=form.elements.namespace.value;if(!id||!table){output.textContent='请先选择来源表。';return;}invalidate();read(()=>post('/v1/collection/databases/describe?identifier='+encodeURIComponent(id),{namespace,table}),result=>{metadata=result;form.elements.namespace.value=result.namespace;form.elements.source_table.value=result.table;const previous=checkpoint?.editor.source_columns.length?checkpoint.editor.source_columns:draft?.source.columns;form.querySelector('[data-columns]').innerHTML=result.columns.map(c=>'<label><input type="checkbox" data-source-column value="'+esc(c.name)+'" '+(!previous||previous.includes(c.name)?'checked':'')+'><span>'+esc(c.name)+' <small>'+esc(c.type)+(c.nullable?' · 可空':'')+'</small></span></label>').join('');const keys=usableKeys(result);form.elements.key_fields.innerHTML='<option value="">选择唯一索引</option>'+keys.map(k=>'<option value="'+esc(JSON.stringify(k))+'">'+esc(k.join(' + '))+'</option>').join('');if(checkpoint)form.elements.key_fields.value=checkpoint.editor.values.key_fields||'';else if(draft)form.elements.key_fields.value=JSON.stringify(draft.source.key_fields);else if(keys.length===1)form.elements.key_fields.value=JSON.stringify(keys[0]);form.elements.watermark.innerHTML='<option value="">选择水位字段</option>'+result.columns.filter(c=>!c.nullable).map(c=>'<option value="'+esc(c.name)+'">'+esc(c.name)+'</option>').join('');if(checkpoint)form.elements.watermark.value=checkpoint.editor.values.watermark||'';else if(draft)form.elements.watermark.value=draft.source.cursor_fields?.[0]||'';sync();output.textContent=keys.length?'已读取字段与唯一索引。请核对选择和目标映射；保存不建表、不发布。':'没有受支持的数值/日期唯一索引；当前不支持文本主键的排序规则身份转换。';});};
 form.querySelector('[data-map]').onclick=()=>{try{if(!metadata)throw new Error('请先发现字段。');const cols=suggestedColumns(metadata,selected());if(!cols.length||cols.length>64)throw new Error('请选择1至64个字段。');form.querySelector('.collection-schema tbody').innerHTML=cols.map(fieldRow).join('');form.querySelector('.collection-schema').dispatchEvent(new Event('change',{bubbles:true}));output.textContent='映射已生成；请核对类型、长度和可空约束。';}catch(error){output.textContent=error.message;}};
 form.querySelector('[data-row-preview]').onclick=()=>{try{if(reading)throw new Error('请等待来源元数据读取完成。');const v=Object.fromEntries(new FormData(form));v.columns=selected();const source=databasePreviewSource(v,metadata);let schema=null;try{if(v.target_table)schema={table:v.target_table,columns:getColumns()};}catch{/* Incomplete target does not block source preview. */}output.textContent='';openDatabasePreview(data.resources.revision,source,schema);}catch(error){output.textContent=error.message;}};
 const saveDraft=attachDraftWorkflow({form,dialog,setBusy,data,item,checkpoint,kind:'database.reader',onSaved,targetNames:['target_ref','target_table'],sourceColumns:()=>metadata?selected():(checkpoint?.editor.source_columns||draft?.source.columns||[]),source:()=>{if(reading)throw new Error('请等待元数据读取完成。');const v=Object.fromEntries(new FormData(form));v.columns=selected();v.acknowledge_polling_limits=form.elements.acknowledge_polling_limits.checked;return databaseDraft(v,metadata,[]).source;}});
 form.onsubmit=async e=>{e.preventDefault();try{if(reading)throw new Error('元数据读取尚未完成，请稍后保存。');const values=Object.fromEntries(new FormData(form));values.columns=selected();values.acknowledge_polling_limits=form.elements.acknowledge_polling_limits.checked;const definition=databaseDraft(values,metadata,getColumns());setBusy(true);await saveDraft(definition);dialog.dataset.dirty='false';dialog.close();onSaved();}catch(error){output.textContent=error.message;}finally{setBusy(false);sync();form.querySelector('.collection-schema').dispatchEvent(new Event('change'));}};
}
export async function openDatabaseProgress(data, item, onSaved) {
  if (!item || !allows(data.permissions, 'read', 'tasks', item.id)) return;
  const {dialog, setBusy} = dialogShell('同步进度与水位', `<div class="collection-form">
    <strong class="wide">${esc(item.draft.name)}</strong>
    <p class="wide" data-summary>正在读取…</p><p class="wide" data-counts></p>
    <p class="wide collection-hint">重置会清除未完成扫描和水位，下次从头读取，不删除目标记录。修改来源或目标请复制为新任务。</p>
    <output class="wide" role="status"></output><footer class="wide"><button class="button secondary" data-reset hidden disabled>重置进度</button></footer></div>`);
  const output = dialog.querySelector('output'), button = dialog.querySelector('[data-reset]');
  const controller = new AbortController();
  dialog.addEventListener('close', () => controller.abort(), {once:true});
  try {
    const result = await request(databaseProgressPath(item.id), {signal:controller.signal});
    if (!dialog.isConnected) return;
    dialog.querySelector('[data-summary]').textContent = [
      `进度 r${result.revision}`, result.has_watermark ? '已有水位' : '尚无水位',
      result.unfinished_scan ? '有未完成扫描，下次执行续读' : '无未完成扫描',
      result.updated_at ? `更新于 ${databaseTime(result.updated_at)}（北京时间）` : '暂无更新',
    ].join(' · ');
    const counts = databaseResultSummary(result.last_result);
    dialog.querySelector('[data-counts]').textContent = counts ? `上次记录的结果：${counts}` : '';
    if (!allows(data.permissions, 'task.execute', 'tasks', item.id)) return;
    button.hidden = false;
    const active = data.runs?.items?.some(r => r.task_id === item.id && ['queued','running','cancelling'].includes(r.status));
    if (item.schedule_enabled || active) {
      output.textContent = '请先停止执行并停用计划，再重新查看进度。';
      return;
    }
    button.disabled = false;
    button.onclick = async () => {
      if (!await confirmAction({title:'重置同步进度',message:`${item.draft.name}：保留目标记录，下次重新扫描来源。确认已停止任务并核对数据边界？`,confirmText:'确认重置',tone:'warning'}) || !dialog.isConnected) return;
      setBusy(true);
      try {
        await post(databaseProgressPath(item.id, true), {expected_revision:data.tasks.revision,progress_revision:result.revision,confirm:true});
        dialog.close();
        onSaved();
      } catch (error) {
        output.textContent = error.message + ' 请关闭并重新查看进度。';
        button.hidden = true;
      } finally { setBusy(false); }
    };
  } catch (error) {
    if (dialog.isConnected) {
      dialog.querySelector('[data-summary]').textContent = '读取进度失败';
      output.textContent = error.message;
    }
  }
}

export function openDatabasePreview(revision,source,schema=null){
 const {dialog}=dialogShell('数据库来源记录预览','<form class="collection-form"><p class="wide" data-source></p><label>目标结构核对<select name="mapping"><option value="no">只预览来源</option>'+(schema?'<option value="yes">同时核对当前目标字段</option>':'')+'</select></label><p class="wide collection-hint">按唯一键读取首批最多5条，全部值脱敏。不使用或推进任务水位，不连接目标，不写入记录；未支持的大字段拒绝读取。关闭仅停止等待，已发出的只读查询按驱动超时收尾。</p><output class="wide" role="status"></output><footer class="wide"><button class="button primary" type="submit">确认读取样例</button></footer><div class="wide" data-preview-result></div></form>');
 dialog.classList.add('collection-preview-dialog');const form=dialog.querySelector('form'),output=form.querySelector('output'),result=form.querySelector('[data-preview-result]');form.querySelector('[data-source]').textContent=source.connection_ref+' · '+(source.query?'SQL查询':source.namespace+'.'+source.table);
 const controller=new AbortController();let pending=false;const status=(text,tone='error')=>{output.textContent=text;output.dataset.tone=tone;};
 dialog.addEventListener('close',()=>controller.abort(),{once:true});form.addEventListener('change',e=>{e.stopPropagation();dialog.dataset.dirty='false';result.replaceChildren();status('','neutral');});
 form.onsubmit=async e=>{e.preventDefault();if(pending)return;pending=true;dialog.dataset.dirty='false';const body={expected_revision:revision,source,confirm:true,table_schema:form.elements.mapping.value==='yes'?schema:null};form.querySelectorAll('select,button').forEach(n=>{n.disabled=true;});result.replaceChildren();status('正在只读查询首批记录…','neutral');
 try{const value=await request('/v1/collection/preview/database',{method:'POST',signal:controller.signal,body:JSON.stringify(body)});if(!dialog.isConnected)return;status('读取完成，未保存记录。','success');result.innerHTML=renderDatabasePreview(value);}catch(error){if(dialog.isConnected)status(error.message);}finally{pending=false;if(dialog.isConnected)form.querySelectorAll('select,button').forEach(n=>{n.disabled=false;});}
 };
}
