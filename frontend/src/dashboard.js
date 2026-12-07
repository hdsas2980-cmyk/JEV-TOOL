import {icon} from './ui.js';

const esc = value => String(value ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const colors = {system:'#8495a8',ocr:'#55a8cf',collection:'#d0a14a',integration:'#6e83cb',gateway:'#069b72',execution:'#9a79bc'};
const icons = {system:'settings',ocr:'scan',collection:'clock',integration:'link',gateway:'database',execution:'play'};
const labels = {ready:'就绪',idle:'待命',disabled:'未启用',error:'读取异常',starting:'启动中'};
const contexts = {system:'settings',ocr:'overview',collection:'tasks',integration:'tasks',gateway:'apis',execution:'tasks'};
export const number = value => Number.isFinite(value) ? new Intl.NumberFormat('zh-CN',{maximumFractionDigits:1}).format(value) : '—';
export function duration(seconds) {
  if (!Number.isFinite(seconds)) return '—';
  const days=Math.floor(seconds/86400),hours=Math.floor(seconds%86400/3600),minutes=Math.floor(seconds%3600/60);
  return days ? `${days}天 ${hours}小时` : hours ? `${hours}小时 ${minutes}分钟` : `${minutes}分钟`;
}
const time = value => { const date=new Date(value); return Number.isNaN(date.getTime())?'—':date.toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false}); };

export function trendChart(trend=[], coverageStart) {
  const width=720,height=218,left=42,right=16,top=18,bottom=34,plotW=width-left-right,plotH=height-top-bottom;
  const max=Math.max(4,...trend.map(b=>Number(b.calls)||0)),ceiling=Math.ceil(max/4)*4;
  const x=i=>left+i*plotW/Math.max(1,trend.length-1),y=v=>top+plotH*(1-v/ceiling);
  const first=trend.findIndex((b,i)=>new Date(trend[i+1]?.at||Date.now())>new Date(coverageStart||0));
  const visible=trend.map((b,i)=>({...b,i})).filter(b=>b.i>=Math.max(first,0));
  const points=visible.map(b=>`${x(b.i)},${y(b.calls)}`).join(' ');
  const hasCalls=visible.some(b=>b.calls>0);
  const grid=[0,1,2,3,4].map(i=>{const v=ceiling*i/4;return `<line x1="${left}" x2="${width-right}" y1="${y(v)}" y2="${y(v)}" stroke="#e9eeec" stroke-dasharray="3 5"/><text x="${left-12}" y="${y(v)+4}" text-anchor="end">${number(v)}</text>`;}).join('');
  const ticks=trend.filter((_,i)=>i===0||i===trend.length-1||i%Math.max(1,Math.floor(trend.length/4))===0).map(b=>{const i=trend.indexOf(b);return `<text x="${x(i)}" y="${height-9}" text-anchor="${i===0?'start':i===trend.length-1?'end':'middle'}">${esc(new Date(b.at).toLocaleTimeString('zh-CN',{hour:'2-digit',minute:'2-digit',hour12:false}))}</text>`;}).join('');
  return `<svg class="home-trend" viewBox="0 0 ${width} ${height}" role="img" aria-label="业务调用趋势，绿色为调用总数，橙色为HTTP错误；单位次"><defs><linearGradient id="home-area" x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stop-color="#06a47a" stop-opacity=".18"/><stop offset="100%" stop-color="#06a47a" stop-opacity="0"/></linearGradient></defs>${grid}${ticks}${hasCalls&&visible.length?`<polygon points="${x(visible[0].i)},${y(0)} ${points} ${x(visible.at(-1).i)},${y(0)}" fill="url(#home-area)"/><polyline points="${points}" stroke="#079c73" stroke-width="2.5" fill="none"/>${visible.map(b=>`<circle cx="${x(b.i)}" cy="${y(b.calls)}" r="3" fill="#079c73"><title>${esc(time(b.at))}：${number(b.calls)}次调用，${number(b.errors)}次错误</title></circle>${b.errors?`<circle cx="${x(b.i)}" cy="${y(b.errors)}" r="3.5" fill="#d38a49"><title>HTTP错误 ${number(b.errors)}次</title></circle>`:''}`).join('')}`:`<text class="home-chart-empty" x="${width/2}" y="${height/2}" text-anchor="middle">当前统计范围内暂无业务调用</text>`}</svg>`;
}

export function distribution(modules=[]) {
  const total=modules.reduce((sum,m)=>sum+(m.traffic?.calls||0),0),radius=51,circ=2*Math.PI*radius;
  let offset=0;
  const arcs=modules.map(m=>{const length=total?(m.traffic?.calls||0)/total*circ:0;const arc=`<circle cx="70" cy="70" r="${radius}" fill="none" stroke="${colors[m.key]||'#8495a8'}" stroke-width="14" stroke-dasharray="${length} ${circ-length}" stroke-dashoffset="${-offset}" transform="rotate(-90 70 70)"><title>${esc(m.name)}：${number(m.traffic?.calls)}次</title></circle>`;offset+=length;return length?arc:'';}).join('');
  return `<div class="home-distribution"><svg viewBox="0 0 140 140" role="img" aria-label="各模块业务调用占比"><circle cx="70" cy="70" r="51" stroke="#eef3f1" stroke-width="14" fill="none"/>${arcs}<text x="70" y="68" text-anchor="middle" class="home-donut-total">${number(total)}</text><text x="70" y="87" text-anchor="middle" class="home-donut-label">${total?'业务调用':'暂无调用'}</text></svg><ul>${modules.map(m=>`<li><span><i style="background:${colors[m.key]||'#8495a8'}"></i>${esc(m.name)}</span><strong>${number(m.traffic?.calls)}</strong></li>`).join('')}</ul></div>`;
}

export function renderDashboard(data, {hours=24,stale=false}={}) {
  if(!data)return '<section class="home-dashboard"><p>正在读取运行概览…</p></section>';
  const modules=data.modules||[],s=data.summary||{},available=modules.filter(m=>['ready','idle'].includes(m.state)).length;
  const metric=(label,value,unit,detail,mark,tone='')=>`<article class="home-kpi ${tone}"><div class="home-kpi-top"><span>${label}</span>${icon(mark,19)}</div><div class="home-kpi-value">${value}<small>${unit}</small></div><p>${detail}</p></article>`;
  return `<section class="home-dashboard"><header class="home-heading"><div><h1>运行概览 <span class="home-runtime ${data.ready?'is-ready':'is-warning'}"><i></i>${data.ready?'服务就绪':'启动中'}</span></h1><p class="home-description">查看模块状态、接口调用和资源使用。</p></div><div class="home-controls"><span class="home-updated">${esc(time(data.as_of))} 更新 · 每30秒刷新</span><div class="home-control-row"><div class="home-range" role="group" aria-label="统计时间范围">${[1,24].map(h=>`<button type="button" data-action="dashboard-window" data-hours="${h}" aria-pressed="${hours===h}">近${h}小时</button>`).join('')}</div><button type="button" class="button secondary home-refresh" data-action="refresh">${icon('refresh',16)}刷新</button></div></div></header>
  ${stale?'<div class="home-warning" role="alert">更新失败，以下保留上次数据；请刷新重试。</div>':''}
  <div class="home-kpis">${metric('业务调用',number(s.calls),'次',`近${hours}小时 · 已完成HTTP请求`,'link')}${metric('HTTP错误率',s.error_rate==null?'—':number(s.error_rate),'%',`${number(s.errors)} 次HTTP错误 · 状态码 ≥ 400`,'info',s.errors?'is-alert':'')}${metric('平均响应耗时',number(s.avg_ms),'ms','已完成业务请求 · 不含状态轮询','clock')}${metric('可用模块',`${available}<em>/ ${modules.length}</em>`,'','含待命模块 · 外部连接未探测','database')}</div>
  <div class="home-charts"><article class="home-panel"><header class="home-panel-head"><div><h2>调用趋势</h2><p>每${data.bucket_minutes||60}分钟汇总 · 次</p></div><div class="home-legend"><span><i></i>全部调用</span><span><i class="is-error"></i>HTTP错误</span></div></header>${trendChart(data.trend,data.coverage_start)}<p class="home-chart-note">统计始于 ${esc(time(data.coverage_start))}，启动前的数据未采集。</p></article><article class="home-panel"><header class="home-panel-head"><div><h2>调用分布</h2><p>按业务入口归属统计</p></div><span class="home-mini-tag">${hours}h</span></header>${distribution(modules)}</article></div>
  <div class="home-section-heading"><h2>模块运行状态</h2><span>内部运行与存储状态，不等同于外部业务健康检查</span></div>
  <div class="home-modules">${modules.map(m=>`<article class="home-module"><header><span class="home-module-icon" style="color:${colors[m.key]||'#8495a8'}">${icon(icons[m.key]||'list',23)}</span><h3>${esc(m.key==='system'?'主机服务':m.name)}</h3><span class="home-module-state state-${esc(['ready','idle','disabled','error','starting'].includes(m.state)?m.state:'error')}"><i></i>${labels[m.state]||'未知'}</span></header><p class="home-module-detail">${esc(m.detail)}</p><dl>${(m.resources||[]).map(r=>`<div><dt>${esc(r.label)}</dt><dd>${typeof r.value==='number'?number(r.value):esc(r.value)}</dd></div>`).join('')||'<div><dt>资源统计</dt><dd>—</dd></div>'}</dl><footer><span>调用 <strong>${number(m.traffic?.calls)}</strong><span class="home-footer-sep">/</span>错误 <strong>${number(m.traffic?.errors)}</strong></span>${m.key==='system'?'<span class="home-host-hint">参数在桌面端管理</span>':`<button type="button" data-module="${esc(m.key)}" data-context="${contexts[m.key]||'overview'}" aria-label="进入${esc(m.name)}">进入模块 ${icon('arrow',15)}</button>`}</footer></article>`).join('')}</div>
  <footer class="home-footnote"><span>${icon('clock',14)}已运行 ${duration(data.uptime_seconds)}<span>版本 ${esc(data.version)}</span></span><span>调用统计为进程内滚动窗口，重启后清零；不包含页面刷新与管理轮询。</span></footer></section>`;
}
