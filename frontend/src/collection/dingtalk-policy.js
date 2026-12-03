// Advanced provider policy is application metadata, never a desktop setting.
export const requestPolicyFields = [
 ['page_size','人员分页大小',50,1,100,1],
 ['max_pages','最大分页数',1000,1,5000,1],
 ['max_retry','重试次数',5,0,10,1],
 ['timeout_seconds','请求超时（秒）',15,1,30,0.1],
 ['qps_interval_seconds','请求间隔（秒）',0.2,0.05,60,0.01],
 ['backoff_base_seconds','重试初始等待（秒）',2,0.1,120,0.1],
 ['backoff_max_seconds','重试最大等待（秒）',60,1,600,0.1],
];
export function requestPolicyMarkup(){
 return '<details class="wide"><summary>请求策略</summary><div class="collection-form">'+requestPolicyFields.map(([name,label,value,min,max,step])=>
 '<label>'+label+'<input name="policy_'+name+'" type="number" required value="'+value+'" min="'+min+'" max="'+max+'" step="'+step+'"></label>').join('')+'</div></details>';
}
export function requestPolicyFromValues(values){
 const result={};
 for(const [name,label,,min,max,step] of requestPolicyFields){
  const raw=values['policy_'+name], value=Number(raw);
  if(raw==null||String(raw).trim()===''||!Number.isFinite(value)||value<min||value>max||(step===1&&!Number.isInteger(value)))throw new Error(label+'超出允许范围。');
  result[name]=value;
 }
 if(result.backoff_max_seconds<result.backoff_base_seconds)throw new Error('重试最大等待不能小于初始等待。');
 return result;
}
export function fillRequestPolicy(form,policy={}){
 for(const [name,,fallback] of requestPolicyFields)form.elements.namedItem('policy_'+name).value=policy[name]??fallback;
}
