const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function databasePreviewSource(values,metadata){
 if(!metadata||metadata.table!==values.source_table||metadata.namespace!==values.namespace)throw new Error('请先发现并确认当前来源表字段。');
 const keys=JSON.parse(values.key_fields||'[]'),columns=values.columns||[];
 if(!values.source_ref||!keys.length||!columns.length||columns.length>64||keys.some(k=>!columns.includes(k)))throw new Error('请选择来源连接、唯一键和1至64个读取字段。');
 return {kind:'database.reader',connection_ref:values.source_ref,namespace:metadata.namespace,table:metadata.table,columns,key_fields:keys,mode:'full',cursor_fields:[],batch_size:5,schema_fingerprint:metadata.fingerprint,naive_utc_offset_minutes:Number(values.naive_utc_offset_minutes)};
}
export function renderDatabasePreview(result){
 const note='<p>'+esc(result.message)+'</p><p>'+esc('返回 '+result.record_count+' 条；未保存记录。')+'</p>';
 if(!result.samples?.length)return note+'<p>本次没有可展示的记录。</p>';
 return note+result.samples.map((s,i)=>'<section><h3>样例 '+(i+1)+'</h3><div class="collection-preview-columns">'+[['来源行（脱敏）','source'],['类型化记录（脱敏）','parsed'],['目标行（脱敏，未写入）','target']].map(([title,key])=>'<article><h4>'+title+'</h4>'+(s[key]===null?'<p class="collection-hint">未提供目标结构，仅验证来源；未连接目标库。</p>':'<pre>'+esc(JSON.stringify(s[key],null,2))+'</pre>')+'</article>').join('')+'</div></section>').join('');
}
