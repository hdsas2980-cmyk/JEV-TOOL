const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function fieldRow(column={}) {
 const options=[['text','文本'],['integer','整数'],['decimal','小数(28,8)'],['boolean','布尔'],['timestamp','时间(含时区)']];
 return '<tr><td><input aria-label="目标字段" data-column="name" required maxlength="64" pattern="[A-Za-z][A-Za-z0-9_]*" value="'+esc(column.name)+'"></td><td><input aria-label="来源属性" data-column="source_field" required maxlength="128" pattern="[A-Za-z_][A-Za-z0-9_]*" value="'+esc(column.source_field)+'"></td><td><select aria-label="字段类型" data-column="type">'+options.map(([value,label])=>'<option value="'+value+'" '+(value===(column.type||'text')?'selected':'')+'>'+label+'</option>').join('')+'</select><select aria-label="类型转换" data-column="conversion"><option value="strict" '+(column.conversion!=='coerce'?'selected':'')+'>严格匹配</option><option value="coerce" '+(column.conversion==='coerce'?'selected':'')+'>显式转换</option></select></td><td><input aria-label="文本长度" data-column="max_length" type="number" min="1" max="2048" value="'+esc(column.max_length??255)+'"></td><td><input aria-label="目标唯一键" data-column="unique_key" type="checkbox" '+(column.unique_key?'checked':'')+'></td><td><input aria-label="允许空值" data-column="nullable" type="checkbox" '+(column.nullable?'checked':'')+'></td><td><label class="collection-default-option"><input aria-label="启用空值默认值" data-column="default_enabled" type="checkbox" '+(column.default_enabled?'checked':'')+'>启用</label><input aria-label="空值默认值" data-column="default_value" maxlength="2048" placeholder="缺失或null时使用" value="'+esc(column.default_value??'')+'"></td><td><button type="button" class="button text" data-remove-field>移除</button></td></tr>';
}
export function mappingDefault(row) {
 const value=String(row.default_value??'');
 if(row.type==='text'||row.type==='decimal'||row.type==='timestamp'||row.conversion==='coerce')return value;
 if(row.type==='boolean'){
  if(!['true','false'].includes(value))throw new Error('布尔默认值请填写true或false，其他表示请选择显式转换。');
  return value==='true';
 }
 if(!/^[+-]?[0-9]+$/.test(value)||!Number.isSafeInteger(Number(value)))throw new Error('整数默认值须为安全范围整数；大整数请选择显式转换并填写数字文本。');
 return Number(value);
}
export function columnsFromRows(rows) {
 const keys=rows.filter(row=>row.unique_key);
 if(keys.length>8)throw new Error('目标唯一键最多8个字段。');
 if(keys.some(row=>row.nullable||row.default_enabled))throw new Error('目标唯一键不能允许空值或使用默认值。');
 const bytes=keys.reduce((sum,row)=>sum+(row.type==='text'?Number(row.max_length)*4:row.type==='timestamp'?40:row.type==='decimal'?13:8),0);
 if(!Number.isFinite(bytes)||bytes>900)throw new Error('目标唯一键声明长度超过900字节，请缩短文本长度或改用数值键。');
 return rows.map(row=>({name:row.name.trim(),source_field:row.source_field.trim(),type:row.type,nullable:row.nullable,...(row.unique_key?{unique_key:true}:{}),...(row.type==='text'?{max_length:Number(row.max_length)}:{}),...(row.conversion==='coerce'?{conversion:'coerce'}:{}),...(row.default_enabled?{default_enabled:true,default_value:mappingDefault(row)}:{})}));
}
export function attachSchemaEditor(container, columns=[]) {
 const tbody=container.querySelector('tbody');tbody.innerHTML=(columns.length?columns:[{}]).map(fieldRow).join('');
 const sync=()=>{for(const row of tbody.rows){const text=row.querySelector('[data-column="type"]').value==='text',length=row.querySelector('[data-column="max_length"]');length.disabled=!text;length.required=text;const key=row.querySelector('[data-column="unique_key"]').checked;for(const name of ['nullable','default_enabled']){const input=row.querySelector('[data-column="'+name+'"]');input.disabled=key;if(key)input.checked=false;}row.querySelector('[data-column="default_value"]').disabled=!row.querySelector('[data-column="default_enabled"]').checked;}};
 container.addEventListener('change',sync);
 container.addEventListener('click',event=>{if(event.target.closest('[data-remove-field]')){if(tbody.rows.length===1)return;event.target.closest('tr').remove();container.dispatchEvent(new Event('change',{bubbles:true}));}});
 container.querySelector('[data-add-field]').onclick=()=>{if(tbody.rows.length>=64)return;tbody.insertAdjacentHTML('beforeend',fieldRow());sync();container.dispatchEvent(new Event('change',{bubbles:true}));};sync();
 return ()=>columnsFromRows([...tbody.rows].map(row=>Object.fromEntries([...row.querySelectorAll('[data-column]')].map(input=>[input.dataset.column,input.type==='checkbox'?input.checked:input.value]))));
}
export const schemaEditorMarkup='<section class="wide collection-schema"><div class="panel-heading"><h3>目标字段</h3><button type="button" class="button secondary" data-add-field>增加字段</button></div><p class="muted">不选唯一键：按来源任务和来源键更新。选择唯一键：按转换后的目标字段组合在整张目标表内新增或更新；新表创建唯一约束，已有表必须具备匹配约束。文本键总长度最多225字符（组合键需计入其他字段）。</p><div class="table-wrap"><table><thead><tr><th>目标字段</th><th>来源属性</th><th>类型 / 转换</th><th>长度</th><th>唯一键</th><th>可空</th><th>空值默认值</th><th></th></tr></thead><tbody></tbody></table></div></section>';
