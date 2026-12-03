import {executionFromValues} from './schedule.js';
export const sqlResultTypes={integer:'整数',decimal:'精确小数',number:'浮点数',boolean:'布尔',text:'文本',date:'日期',timestamp:'日期时间'};
export const sqlConfirmation={label:'核对SQL结果与唯一键',notice:'只读检查SQL结果结构及完整结果的分页键非空/唯一性；可能扫描来源数据，但不返回明细、不写入目标、不推进水位。'};
export function parseQueryParameters(text){
 let rows;try{rows=JSON.parse(text||'[]');}catch{throw Error('固定参数格式损坏，请重新填写。');}
 if(!Array.isArray(rows)||rows.length>50)throw Error('固定参数最多50项。');
 const names=new Set();return rows.map(row=>{const name=row.name||'';if(!/^[A-Za-z_][A-Za-z0-9_]{0,63}$/.test(name)||name.startsWith('__jev_')||names.has(name.toLowerCase()))throw Error('参数名必须唯一，且不能使用__jev_前缀。');names.add(name.toLowerCase());
 if(!['string','integer','number','boolean','date'].includes(row.type))throw Error('请选择固定参数类型。');
 let value=row.value;if(value!==null){if(row.type==='boolean'){if(![true,false,'true','false'].includes(value))throw Error('布尔参数只能填写true或false。');value=value===true||value==='true';}else if(typeof value!=='string')value=String(value);}
 return {name,type:row.type,value};});
}
export function queryDefinition(values){
 if(!values.sql?.trim()||values.sql.length>32000)throw Error('请填写不超过32000字符的只读SQL。');
 let columns;try{columns=JSON.parse(values.sql_result_columns||'[]');}catch{throw Error('结果字段配置损坏，请重新发现。');}
 if(!Array.isArray(columns)||!columns.length||columns.some(c=>!sqlResultTypes[c.type]))throw Error('请发现结果字段，并逐项确认来源类型。');
 return {sql:values.sql.trim(),parameters:parseQueryParameters(values.sql_parameters),result_columns:columns};
}
export const querySignature=(connection,query)=>JSON.stringify({connection,query});
export function sqlSource(values,metadata){
 const query=queryDefinition(values);
 if(!metadata?.fingerprint||metadata.confirmedQuery!==querySignature(values.source_ref,query))throw Error('SQL、参数或输出类型尚未确认，或已变化；请重新确认结果类型。');
 let keys;try{keys=JSON.parse(values.key_fields||'[]');}catch{throw Error('请选择分页唯一键。');}
 if(!keys.length||keys.length>8)throw Error('请选择1至8个分页唯一键字段；JOIN结果不自动继承来源表主键。');
 const columns=query.result_columns.map(c=>c.name),cursor=values.mode==='incremental'?[...new Set([values.watermark,...keys])]:[];
 if([...keys,...cursor].some(n=>!columns.includes(n)))throw Error('唯一键及水位必须来自已确认的结果字段。');
 if(!values.acknowledge_polling_limits)throw Error('请确认分页轮询与增量边界。');
 return {kind:'database.reader',connection_ref:values.source_ref,query,columns,key_fields:keys,mode:values.mode,cursor_fields:cursor,
 batch_size:Number(values.batch_size),schema_fingerprint:metadata.fingerprint,naive_utc_offset_minutes:Number(values.naive_utc_offset_minutes),acknowledge_polling_limits:true};
}
export function sqlDraft(values,metadata,columns){return {name:values.name,source:sqlSource(values,metadata),execution:executionFromValues(values),sink:{connection_ref:values.target_ref,table:values.target_table,write_mode:'upsert',table_schema:{table:values.target_table,columns}}};}
