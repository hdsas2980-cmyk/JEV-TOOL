import {isArrayType, arrayDefault, arrayContract, wireValues} from './arrays.js';
import {responseContract} from './g6.js';
import {isDateValue, requestEncoding} from './g5.js';
import {escapeHtml, sampleValues} from './model.js';

export function parameterDefault(p) {
  const enabled=p._defaultEnabled ?? (p.default!==null&&p.default!==undefined);
  if(!enabled){if(isArrayType(p.type)&&p.required===false)throw new Error('可选数组须配置默认值，否则请设为必填。');return null;}
  if(isArrayType(p.type))return arrayDefault(p);
  const raw=p._defaultText ?? String(p.default ?? '');
  if(p.type==='string'){if(raw.length>4000)throw new Error('文本默认值不能超过4000字符。');return raw;}
  if(p.type==='date'){if(!isDateValue(raw))throw new Error('日期默认值须为真实的 YYYY-MM-DD（0001～9999年）。');return raw;}
  if(p.type==='boolean'){if(!['true','false'].includes(raw))throw new Error('布尔默认值仅接受 true 或 false。');return raw==='true';}
  if(!raw.trim())throw new Error('数值默认值不能为空。');
  if(p.type==='integer'){
    if(!/^-?\d+$/.test(raw)||!Number.isSafeInteger(Number(raw)))throw new Error('整数默认值必须是安全整数；超大整数请作为文本参数。');
    return Number(raw);
  }
  const value=Number(raw);
  if(!/^-?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/.test(raw)||!Number.isFinite(value)||(value!==0&&(Math.abs(value)<1e-38||Math.abs(value)>=1e39)))throw new Error('小数默认值必须是有效有限数值，指数范围为 -38～38。');
  return value;
}
export function serializedParameter(p) {
  return {name:p.name,type:p.type,required:p.required,description:p.description||'',default:parameterDefault(p)};
}
export function mappingReferences(payload) {
  if(payload?.format!=='jev-gateway-v1'||!Array.isArray(payload.endpoints)||!payload.endpoints.length||payload.endpoints.length>100)throw new Error('请选择包含1～100个接口的 jev-gateway-v1 配置。');
  if(payload.endpoints.some(x=>!x||typeof x.source_id!=='string'||typeof x.group_id!=='string'||typeof x.path!=='string'))throw new Error('配置缺少数据源、分组或路径。');
  return {sources:[...new Set(payload.endpoints.map(x=>x.source_id))],groups:[...new Set(payload.endpoints.map(x=>x.group_id))]};
}
export function logSearchParams(filters={},page=1) {
  const params=new URLSearchParams({page:String(page),size:'20'});
  for(const key of ['query','status','caller','scope','client_ip'])if(filters[key])params.set(key,filters[key]);
  for(const [key,target] of [['from','start'],['to','end']])if(filters[key]){
    const date=new Date(filters[key]);if(Number.isNaN(date.getTime()))throw new Error('日志时间无效。');params.set(target,date.toISOString());
  }
  if(filters.from&&filters.to&&new Date(filters.from)>new Date(filters.to))throw new Error('开始时间不能晚于结束时间。');
  return params.toString();
}
const shellQuote=value=>"'"+String(value).replaceAll("'","'\"'\"'")+"'";
export function documentationExamples(endpoint,origin) {
  const url=origin+'/g/'+endpoint.path,values=sampleValues(endpoint.parameters),form=endpoint.method==='POST'&&endpoint.request_format==='form';
  const header=endpoint.private?' -H "Authorization: Bearer $JEV_GATEWAY_CREDENTIAL"':'';
  const body=form?new URLSearchParams(wireValues(endpoint,values)).toString():JSON.stringify(values);
  const curl=(endpoint.private?'# 先在本机设置 JEV_GATEWAY_CREDENTIAL；不要把真实凭证写入文档\n':'')+
    (endpoint.method==='GET'?`curl ${shellQuote(url+(Object.keys(values).length?'?'+new URLSearchParams(wireValues(endpoint,values)):''))}${header}`:
    `curl -X POST ${shellQuote(url)} -H ${shellQuote('Content-Type: '+requestEncoding(endpoint))}${header} --data-raw ${shellQuote(body)}`);
  const python=`import json\n${endpoint.private?'import os\n':''}import requests\n\nvalues = json.loads(${JSON.stringify(JSON.stringify(values))})\nheaders = ${endpoint.private?'{"Authorization": "Bearer " + os.environ["JEV_GATEWAY_CREDENTIAL"]}':'{}'}\n${(form||endpoint.method==='GET')?'values = {key: json.dumps(value, ensure_ascii=False, separators=(\",\", \":\")) if isinstance(value, list) else str(value).lower() if isinstance(value, bool) else value for key, value in values.items()}\n':''}response = requests.${endpoint.method.toLowerCase()}(${JSON.stringify(url)}, ${endpoint.method==='GET'?'params':form?'data':'json'}=values, headers=headers, timeout=15)\nresponse.raise_for_status()\nprint(response.json())`;
  return {curl,python};
}
const md=value=>String(value??'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/[\\`*_{}\[\]()#+.!|~\-]/g,'\\$&').replace(/\r?\n/g,'<br>');
const fence=(code,lang)=>{const runs=code.match(/`+/g)||[];const mark='`'.repeat(Math.max(3,...runs.map(x=>x.length+1)));return `${mark}${lang}\n${code}\n${mark}`;};
export function gatewayDocs(endpoints,origin,format='markdown') {
  if(!endpoints.length)throw new Error('请先勾选至少一个接口。');
  const contract='单查询响应包含 columns、rows、row_count、truncated、trace_id、duration_ms；同源多查询见各接口的result_sets合同，未启用的接口不改变响应结构；字段由实际SELECT决定，本文档不执行SQL、不猜测字段。小数和超大整数为字符串，NULL为null。写入响应包含affected_rows（仅受控POST）。';
  const errors='401 凭证无效；403 分组未授权或写入未启用；404 不存在或未上线；405 方法不匹配；413 返回结果超出总字节预算；415 Content-Type与配置不匹配；422 请求参数错误；409 配置冲突；429 网关执行名额已满；503 网关禁用或不可用；504 执行等待超时。以实际响应的detail/code/trace_id为准。';
  if(format==='html')return '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>JEV 网关接口文档</title><style>body{font:15px/1.7 system-ui;max-width:960px;margin:40px auto;padding:0 24px;color:#18352c}section{border-top:1px solid #dce8e1;margin-top:32px}pre{background:#f3f7f5;padding:16px;overflow:auto}table{border-collapse:collapse;width:100%}td,th{padding:8px;border:1px solid #dce8e1;text-align:left}code{overflow-wrap:anywhere}</style><body><h1>JEV 网关接口文档</h1><p>共 '+endpoints.length+' 个接口。cURL 示例适用于 POSIX shell；Python 示例需要 requests。凭证通过环境变量提供。</p>'+endpoints.map(x=>{const ex=documentationExamples(x,origin);return `<section><h2>${escapeHtml(x.name)}</h2><p>${escapeHtml(x.description)}</p><p><code>${escapeHtml(x.method+' '+origin+'/g/'+x.path)}</code></p><p>${x.enabled?'已上线':'未上线'} · ${x.private?'私有：应用凭证 + 分组授权':'开放接口'}${x.mode==='command'?' · 警告：每次调用会真实写入数据库':''}</p><table><thead><tr><th>参数</th><th>类型</th><th>必填</th><th>缺省值</th><th>说明</th></tr></thead><tbody>${(x.parameters||[]).map(p=>`<tr><td>${escapeHtml(p.name)}</td><td>${escapeHtml(p.type)}</td><td>${p.required?'是':'否'}</td><td>${escapeHtml(p.default==null?'无':JSON.stringify(p.default))}</td><td>${escapeHtml(p.description)}</td></tr>`).join('')}</tbody></table><p>默认值仅在参数未传入时使用；显式 null 不触发默认值。示例参数不是默认值配置。date采用YYYY-MM-DD，不接收时间戳/本地化日期；表单不表达null，缺省值须省略键。${arrayContract}</p><h3>返回结构</h3><p>${escapeHtml(responseContract(x))}</p><h3>cURL</h3><pre>${escapeHtml(ex.curl)}</pre><h3>Python</h3><pre>${escapeHtml(ex.python)}</pre></section>`;}).join('')+`<h2>返回结构与错误</h2><p>${escapeHtml(contract)}</p><p>${escapeHtml(errors)}</p></body></html>`;
  return '# JEV 网关接口文档\n\n共 '+endpoints.length+' 个接口。cURL 适用于 POSIX shell；Python 需要 requests。凭证通过环境变量提供。\n\n'+endpoints.map(x=>{const ex=documentationExamples(x,origin);return `## ${md(x.name)}\n\n${md(x.description)}\n\n${fence(x.method+' '+origin+'/g/'+x.path,'text')}\n\n${x.enabled?'已上线':'未上线'} · ${x.private?'私有：应用凭证 + 分组授权':'开放接口'}${x.mode==='command'?' · 警告：调用会真实写入数据库':''}\n\n| 参数 | 类型 | 必填 | 缺省值 | 说明 |\n| --- | --- | --- | --- | --- |\n${(x.parameters||[]).map(p=>`| ${md(p.name)} | ${p.type} | ${p.required?'是':'否'} | ${md(p.default==null?'无':JSON.stringify(p.default))} | ${md(p.description)} |`).join('\n')}\n\n默认值仅在参数未传入时使用；显式 null 不触发默认值。示例参数不是默认值配置。date采用YYYY-MM-DD，不接收时间戳/本地化日期；表单不表达null，缺省值须省略键。${arrayContract}\n\n### 返回结构\n\n${responseContract(x)}\n\n### cURL\n\n${fence(ex.curl,'bash')}\n\n### Python\n\n${fence(ex.python,'python')}`;}).join('\n\n')+'\n\n## 返回结构与错误\n\n'+contract+'\n\n'+errors+'\n';
}
export function logTrend(buckets) {
  if(!buckets.length)return '<p class="hint">无匹配记录，不生成趋势。</p>';
  const max=Math.max(1,...buckets.map(x=>x.total));
  const first=Date.parse(buckets[0].hour),last=Date.parse(buckets.at(-1).hour),span=Math.max(3600000,last-first);
  const points=buckets.map(x=>`${40+640*(Date.parse(x.hour)-first)/span},${116-90*x.total/max}`).join(' ');
  return `<svg class="log-trend" viewBox="0 0 720 150" role="img" aria-label="匹配记录按UTC小时聚合，共${buckets.length}个有记录小时"><path d="M40 20 V116 H680" stroke="#bdcec5" fill="none"/><text x="8" y="30">${max}</text><text x="20" y="120">0</text><polyline points="${points}" fill="none" stroke="#208360" stroke-width="2"/>${buckets.map(x=>`<circle cx="${40+640*(Date.parse(x.hour)-first)/span}" cy="${116-90*x.total/max}" r="3" fill="#208360"><title>${escapeHtml(x.hour)}：${x.total}次 / 成功${x.success} / 异常${x.errors}</title></circle>`).join('')}<text x="40" y="142">${escapeHtml(buckets[0].hour.slice(0,16))} UTC</text><text x="680" y="142" text-anchor="end">${buckets.length>1?escapeHtml(buckets.at(-1).hour.slice(0,16))+' UTC':''}</text></svg>`;
}
