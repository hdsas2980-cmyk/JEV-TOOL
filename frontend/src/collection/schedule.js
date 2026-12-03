// Both source editors share schedule controls; Python remains the executor.
export function executionFromValues(values){
 if(values.invocation!=='schedule')return {lifecycle:'finite',invocation:'manual'};
 const plan={lifecycle:'finite',invocation:'schedule'};
 if(values.schedule_kind==='daily'){
  if(!/^(?:[01][0-9]|2[0-3]):[0-5][0-9]$/.test(values.daily_at||''))throw Error('请选择每日执行时间（北京时间）。');
  return {...plan,daily_at:values.daily_at};
 }
 return {...plan,interval_seconds:Number(values.interval_seconds)};
}
export const scheduleFields='<label>启动方式<select name="invocation"><option value="manual">手动 / 接口</option><option value="schedule">计划（仍可手动 / 接口触发）</option></select></label><label>计划类型<select name="schedule_kind"><option value="interval">间隔轮询</option><option value="daily">每日定时</option></select></label><label>计划间隔（秒）<input name="interval_seconds" type="number" min="60" max="604800" value="3600"></label><label>每日执行时间（北京时间 UTC+8）<input name="daily_at" type="time" step="60" value="02:00"></label><p class="caption" data-schedule-note>启用后从下一时刻执行；服务关闭期间错过的计划不自动补跑。</p>';
export function bindSchedule(form,execution){
 const input=name=>form.elements.namedItem(name);
 if(execution){input('invocation').value=execution.invocation;input('schedule_kind').value=execution.daily_at?'daily':'interval';input('daily_at').value=execution.daily_at||'02:00';input('interval_seconds').value=execution.interval_seconds||3600;}
 const sync=()=>{const enabled=input('invocation').value==='schedule',daily=input('schedule_kind').value==='daily';for(const [name,active] of [['schedule_kind',enabled],['daily_at',enabled&&daily],['interval_seconds',enabled&&!daily]]){input(name).disabled=!active;input(name).required=active;input(name).closest('label').hidden=!active;}form.querySelector('[data-schedule-note]').hidden=!enabled;};
 form.addEventListener('change',sync);sync();return sync;
}
export function scheduleLabel(execution){return execution?.invocation==='schedule'?(execution.daily_at?'每日 '+execution.daily_at+'（北京时间）':'每 '+execution.interval_seconds+' 秒'):'手动 / 接口';}

export function scheduleEnableMessage(execution){
 const timing=execution?.daily_at?'按已发布版本每天 '+execution.daily_at+'（北京时间）执行，首次等待下一个计划时刻。':'按已发布版本每 '+execution?.interval_seconds+' 秒执行，首次等待一个完整间隔。';
 return timing+'重启不追补错过的周期。';
}
