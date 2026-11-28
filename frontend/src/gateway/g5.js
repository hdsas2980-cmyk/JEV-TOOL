import {escapeHtml} from './model.js';

export {isDateValue} from './arrays.js';
import {wireValues} from './arrays.js';
export function requestEncoding(endpoint) {
  return endpoint.method==='GET'?'Query 参数':endpoint.request_format==='form'?'application/x-www-form-urlencoded':'application/json';
}
export function httpRequest(endpoint,values,headers={}) {
  if(!values||Array.isArray(values)||typeof values!=='object')throw new Error('参数必须为JSON对象。');
  const path='/g/'+endpoint.path;
  if(endpoint.method==='GET')return {path:path+(Object.keys(values).length?'?'+new URLSearchParams(wireValues(endpoint,values)):''),options:{method:'GET',headers}};
  if(endpoint.request_format==='form'){
    const fields=new URLSearchParams(wireValues(endpoint,values));
    return {path,options:{method:'POST',headers:{...headers,'Content-Type':'application/x-www-form-urlencoded; charset=UTF-8'},body:fields.toString()}};
  }
  return {path,options:{method:'POST',headers:{...headers,'Content-Type':'application/json'},body:JSON.stringify(values)}};
}
export function rankingTables(rankings={},callerName=x=>x) {
  const definitions=[['apps','调用应用 Top 5','total','次',callerName],['apis','接口调用 Top 5','total','次',x=>'/g/'+x],['duration','接口平均耗时 Top 5','avg_duration_ms','ms',x=>'/g/'+x],['ips','直连客户端 IP Top 5','total','次',x=>x||'历史未记录']];
  return '<div class="log-rankings">'+definitions.map(([key,title,metric,unit,label])=>{
    const rows=rankings[key]||[];
    return `<section><h4>${title}</h4>${rows.length?`<table><thead><tr><th>对象</th><th>${unit==='ms'?'平均耗时':'调用量'}</th></tr></thead><tbody>${rows.map(x=>`<tr><td title="${escapeHtml(label(x.key))}">${escapeHtml(label(x.key))}</td><td>${escapeHtml(x[metric])} ${unit}</td></tr>`).join('')}</tbody></table>`:'<p class="hint">无匹配记录，不生成排行。</p>'}</section>`;
  }).join('')+'</div>';
}
