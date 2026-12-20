import {render as mount,h} from 'vue';
import {ElConfigProvider} from 'element-plus/es/components/config-provider/index.mjs';
import zhCn from 'element-plus/es/locale/lang/zh-cn.mjs';
import {ElPagination} from 'element-plus/es/components/pagination/index.mjs';
import {ElSelect,ElOption} from 'element-plus/es/components/select/index.mjs';
import 'element-plus/es/components/pagination/style/css.mjs';
import {api} from './api.js';
import {esc} from './editor-model.js';
import {createManagedDialog} from './shared/managed-dialog.js';
import {confirmAction} from './component-library.js';
import {operationFor,category,mergeResults,scanBranch,applySelection} from './master-batch.js';

const states={
  bind:['目标同码，未绑定','请先执行首次绑定'],repair:['已绑定，回填未完成','勾选后补回填 NX，不写金蝶'],
  verified:['映射字段一致','无需处理'],deliver:['金蝶无此资料','在金蝶新增'],update:['与金蝶不一致','按任务映射更新金蝶'],resume:['未完成提交或审核','继续执行金蝶剩余动作'],
  unbound_number:['同码，名称不符或缺失','核对双方名称和任务名称映射'],identity_conflict:['身份字段冲突','核对双方税号和财务信息'],
  target_duplicate:['目标编码重复','核对该账套的同码资料'],duplicate:['来源编码重复','请先核对来源同码资料'],
  reverse_owner:['内码已被占用','核对原绑定的来源资料'],target_changed:['金蝶资料有变动','核对双方差异，避免覆盖'],
  group_parent_or_field:['上级或分组字段不符','先绑定上级组，核对分组字段再检查'],fields_unverified:['字段无法核实','核对任务映射与目标可读字段'],
  target_mismatch:['目标内码、编码或状态不符','核对原绑定和禁用状态'],status_unverified:['目标状态未确认','检查目标状态和查看权限'],
  not_proven_empty:['无法确认目标是否存在','检查目标连接和查询权限'],inspection_failed:['检查失败','请检查来源预览、目标连接和查看权限'],
  assembly:['组装失败','请在任务中预览并核对映射'],mapped_primary_key:['映射了目标内码','移除主档自身的内码映射'],
  mapping_changed:['映射字段变化','请核对已发布的任务映射'],binding_writeback_failed:['已绑定，NX 回填失败','检查过程和权限后重新检查'],
  writeback_failed:['NX 回填失败','核查回填过程及原命令，勿重复新增'],partial_or_unknown:['动作未完成','请先核查原命令'],
  unresolved_or_retired:['原绑定待核查','核对原命令及删除状态'],intent_without_binding:['原请求待确认','请先核查原命令'],
  binding_mismatch:['原绑定不符','核对原账套、编码和内码'],check_original:['结果未确认','请先核查原命令'],
  drift:['清单变化','请重新检查'],selector:['来源定位不符','核对 NX 的 RecordID'],scope_changed:['组织绑定已变化','核对组织和已发布任务'],
};
const operation={Save:'保存',Submit:'提交',Audit:'审核'};
const filters={bind:'待绑定 / 补回填',deliver:'待新增',update:'待更新 / 继续',verified:'一致',issue:'需处理'};
const eligible=item=>item.branch.complete&&item.page.confirm&&operationFor(item.state);
function fieldNames(row){
  return (row.fields||[]).map(k=>row.differences?.find(d=>d.path===k)?.label||k.replace(/^Model\./,'')).join('、');
}
function showDifferences({row,branch}){
  const content=row.differences.map(d=>`<tr>
    <td data-label="差异字段">${esc(d.label)}<small>${esc(d.path)}</small></td>
    <td data-label="金蝶当前值">${esc(d.note||d.actual)}</td>
    <td data-label="任务拟写入值">${esc(d.note?'—':d.expected)}</td>
    <td data-label="值来源">${esc(d.source)}</td></tr>`).join('');
  createManagedDialog({title:`差异明细 · ${branch.name}（${branch.code}） · ${row.number}`,className:'managed-dialog push-diff',size:'medium',content:`
    <div class="table-wrap"><table class="data-table"><thead><tr><th>差异字段</th><th>金蝶当前值</th><th>任务拟写入值</th><th>值来源</th></tr></thead><tbody>${content}</tbody></table></div><footer></footer>`});
}
function describe({row,state}){
  const [label,hint]=states[state]||['待核查','请核对来源、任务配置或原命令'];
  const parameterOnly=state==='update'&&row.differences?.length&&row.differences.every(d=>['目标枚举参数','目标参数','固定值'].includes(d.source));
  const tip=parameterOnly?'参数无对应系统字段，仅可更新金蝶':hint;
  return {label:parameterOnly?'映射参数与金蝶不一致':label,tip:row.writeback_error||tip};
}
function tableRow(item,i,preview=false){
  const {row,state,branch}=item,{label,tip}=describe(item);
  const fields=fieldNames(row),detail=[tip,fields&&`差异：${fields}`,state==='bind'&&`内码 ${row.target_fid}`].filter(Boolean).join(' · ');
  return `<tr data-category="${category(state)}">
    <td data-label="选择">${!preview&&eligible(item)?`<input type="checkbox" data-row="${i}" aria-label="选择 ${esc(branch.name)} ${esc(row.number)}" ${item.selected?'checked':''}>`:'—'}</td>
    <td data-label="组织"><span class="push-org" data-tone="${branch.tone}" title="${esc(`${branch.code} · 数据中心 ${branch.route.account_id}`)}">${esc(branch.name)}</span></td>
    <td data-label="RecordID">${esc(row.record_id)}</td><td data-label="业务编码">${esc(row.number)}</td>
    <td data-label="检查结果"><span>${esc(label)}</span></td>
    <td data-label="提示" title="${esc([detail,row.command_id].filter(Boolean).join(' · '))}">${!preview&&row.differences?.length?`<div class="push-hint"><span>${esc(tip)}</span><button type="button" class="table-action" data-diff="${i}" aria-label="查看 ${esc(row.number)} 差异明细">${esc(fields)}</button></div>`:`<span>${esc(detail)}</span>`}</td></tr>`;
}
export async function openInitialPush(id){
  const info=await api.integration.initialPush(id);
  const chain=info.actions.map(a=>operation[a]||a).join(' → ');
  const options=info.routes.map(r=>`<label class="push-choice" title="${esc(`数据中心 ${r.account_id}`)}"><input type="checkbox" data-center value="${esc(r.org_code)}"><strong>${esc(r.organization||r.org_code)}</strong><span>${esc([r.organization&&r.org_code,r.name].filter(Boolean).join(' · '))}</span></label>`).join('');
  const {dialog,setBusy}=createManagedDialog({title:`批量核对 · ${info.name}`,className:'initial-push',size:'large',content:`
    <section class="push-body">
      <div class="push-context"><span>${esc(info.source)}</span><span>已发布 v${esc(info.version)}</span><strong>${esc(chain)}</strong></div>
      <div class="push-targets" role="group" aria-label="组织与目标"><strong>组织与目标</strong>${options}</div>
      <div class="push-range">
        <label>日期依据<select data-date-field><option value="CreateTime">创建日期</option><option value="LastEditTime">最后修改日期</option></select></label>
        <label>开始日期<input type="date" data-start min="1753-01-01" max="9999-12-30"></label>
        <label>结束日期（含）<input type="date" data-end min="1753-01-01" max="9999-12-30"></label>
      </div>
      <div class="push-bar"><label class="push-all"><input type="checkbox" data-all disabled>全选筛选结果</label>
        <select aria-label="检查结果筛选" data-filter disabled><option value="">全部结果</option>${Object.entries(filters).map(([key,text])=>`<option value="${key}">${text}</option>`).join('')}</select>
        <div class="push-export"><label class="push-all" title="仅显示非一致项，包括待绑定、待新增和失败项"><input type="checkbox" data-abnormal disabled>显示异常</label>
          <button class="button secondary" type="button" data-export disabled title="导出筛选结果的全部页，不限于勾选行">导出结果</button>
        </div>
      </div>
      <div class="table-wrap"><table class="data-table"><thead><tr><th class="push-select">选择</th><th>组织</th><th>RecordID</th><th>业务编码</th><th>检查结果</th><th>提示</th></tr></thead><tbody></tbody></table></div>
      <div class="push-bottom"><span data-selection></span><div role="status" aria-live="polite"></div><div class="push-pager"></div></div>
    </section><footer><button class="button secondary" data-mode="stop" hidden>停止后续批次</button>
      <button class="button secondary" data-mode="preview" disabled>检查差异</button>
      <button class="button secondary" data-mode="bind" disabled>首次绑定</button>
      <button class="button primary" data-mode="deliver" disabled>更新金蝶</button></footer>`});
  const get=s=>dialog.querySelector(s),pager=get('.push-pager'),status=get('[role=status]');
  const mode=name=>get(`[data-mode="${name}"]`),filter=get('[data-filter]'),all=get('[data-all]');
  const dateField=get('[data-date-field]'),start=get('[data-start]'),end=get('[data-end]');
  const centers=()=>[...dialog.querySelectorAll('[data-center]:checked')];
  const request=body=>api.integration.initialPush(id,body);
  let branches=[],items=[],visible=[],pageIndex=0,pageSize=1000,run=null;
  const abnormal=get('[data-abnormal]'),download=get('[data-export]');
  const chosen=action=>visible.filter(item=>item.selected&&eligible(item)===action);
  download.addEventListener('click',async()=>{
    if(run||!visible.length)return;
    const selected=visible;
    try{
      const {exportResults}=await import('./master-export.js');
      if(dialog.isConnected&&!run&&visible===selected)exportResults(selected,info,describe);
    }catch(error){status.textContent=`导出失败：${error.message}`;}
  });
  function bindLabel(rows){
    if(!rows.some(item=>item.state==='repair'))return '首次绑定';
    return rows.some(item=>item.state==='bind')?'绑定及补回填':'补回填 NX';
  }
  function update(){
    mode('preview').disabled=!centers().length;
    const available=visible.filter(eligible),count=available.filter(item=>item.selected).length;
    all.disabled=!available.length;all.checked=!!count&&count===available.length;all.indeterminate=count>0&&!all.checked;
    const bindings=chosen('bind');
    mode('bind').disabled=!bindings.length;mode('bind').textContent=bindLabel(bindings);
    mode('deliver').disabled=!chosen('deliver').length;
    get('[data-selection]').textContent=count?`已选 ${count} 条`:'';
    abnormal.disabled=!items.length;
    const incomplete=branches.some(b=>!b.complete||b.error);
    download.disabled=!visible.length||incomplete;
    download.title=incomplete?'请先完成检查或重新检查失败批次':'导出筛选结果的全部页，不限于勾选行';
    filter.disabled=!items.length;dialog.dataset.dirty='false';
  }
  // Keep pagination local to the checked rows; it never changes a server cursor.
  function paginate(){
    const total=visible.length;
    if(!total){mount(null,pager);return;}
    const sizes=()=>h(ElSelect,{
      modelValue:pageSize,disabled:!!run,appendTo:dialog,size:'small',ariaLabel:'每页条数',
      'onUpdate:modelValue':size=>{if(!run){pageSize=size;pageIndex=0;render();}},
    },()=>[100,500,1000,0].map(value=>h(ElOption,{key:value,value,label:value?`${value} 条/页`:'全部显示'})));
    const pagination=()=>h(ElPagination,{
      total,currentPage:pageIndex+1,pageSize:pageSize||total,background:true,disabled:!!run,
      layout:'total, slot, prev, pager, next, jumper',pagerCount:5,size:'small',
      'onUpdate:currentPage':page=>{if(!run&&page!==pageIndex+1){pageIndex=page-1;render();}},
    },sizes);
    mount(h(ElConfigProvider,{locale:zhCn},pagination),pager);
  }
  dialog.addEventListener('close',()=>mount(null,pager),{once:true});
  for(const event of ['input','change'])pager.addEventListener(event,e=>e.stopPropagation());
  function render(note=''){
    visible=items.filter(item=>(!abnormal.checked||item.state!=='verified')&&(!filter.value||category(item.state)===filter.value));
    const size=pageSize||visible.length||1,total=Math.ceil(visible.length/size);
    pageIndex=Math.min(pageIndex,Math.max(0,total-1));
    const from=pageIndex*size;
    paginate();
    get('tbody').innerHTML=visible.slice(from,from+size).map((item,i)=>tableRow(item,from+i)).join('')||`<tr><td colspan="6" class="push-empty">${branches.length?'没有符合条件的记录':'勾选组织后点击检查差异'}</td></tr>`;
    get('.table-wrap').scrollTop=0;
    const counts={};for(const item of items){const key=category(item.state);counts[key]=(counts[key]||0)+1;}
    const errors=branches.filter(b=>b.error).map(b=>`${b.name}：${b.error}`);
    const summary=Object.entries(filters).filter(([k])=>counts[k]).map(([k,label])=>`${label} ${counts[k]}`).join(' · ');
    status.textContent=[note,summary,...errors].filter(Boolean).join('；');
    status.classList.toggle('error-text',!!errors.length);update();
  }
  function resetScope(){
    branches=[];items=[];pageIndex=0;filter.value='';abnormal.checked=false;
    end.setCustomValidity(start.value&&end.value&&start.value>end.value?'开始日期不能晚于结束日期。':'');
    render(end.validationMessage||start.validationMessage);
  }
  dialog.addEventListener('input',e=>{if(e.target===start||e.target===end)resetScope();});
  dialog.addEventListener('change',e=>{
    if(e.target.matches('[data-center]')&&centers().length>5){
      e.target.checked=false;status.textContent='一次最多选择 5 个组织。';update();return;
    }
    if(e.target.matches('[data-center]')||e.target.closest('.push-range')){resetScope();return;}
    if(e.target===filter||e.target===abnormal){
      if(filter.value==='verified'){if(e.target===filter)abnormal.checked=false;else filter.value='';}
      for(const item of items)item.selected=false;
      pageIndex=0;render();return;
    }
    if(e.target===all){for(const item of visible)item.selected=!!eligible(item)&&all.checked;for(const box of dialog.querySelectorAll('[data-row]'))box.checked=all.checked;}
    if(e.target.matches('[data-row]'))visible[Number(e.target.dataset.row)].selected=e.target.checked;
    update();
  });
  async function scan(){
    const scope={version:info.version,date_field:dateField.value,date_from:start.value||null,date_to:end.value||null};
    branches=centers().map(box=>({read:0,tone:info.routes.findIndex(r=>r.org_code===box.value)%5,code:box.value,route:info.routes.find(r=>r.org_code===box.value),name:box.parentElement.querySelector('strong').textContent,pages:[],complete:false}));
    const tones=new Set();
    for(const b of branches){while(tones.has(b.tone))b.tone=(b.tone+1)%5;tones.add(b.tone);}
    items=[];visible=[];filter.value='';pageIndex=0;paginate();get('tbody').replaceChildren();
    get('[data-selection]').textContent='';
    abnormal.checked=false;
    const started=performance.now(),body=get('tbody');
    status.classList.remove('error-text');
    const tick=()=>{
      if(run.stop)return;
      const elapsed=Math.floor((performance.now()-started)/1000);
      status.textContent=`正在检查 · ${elapsed} 秒 · `+branches.map(b=>`${b.name} ${b.read} 条 / ${b.pages.length} 批${b.error?'（失败）':b.complete?'（完成）':''}`).join('；');
    };
    body.innerHTML='<tr><td class="push-empty" colspan="6">正在读取来源并核对金蝶，首批结果将先显示…</td></tr>';
    tick();const timer=setInterval(tick,1000);
    try{
      await Promise.all(branches.map(async branch=>{
        try{await scanBranch(branch,request,scope,run,n=>{
          branch.read+=n;tick();
          // Until all pages are checked, identities and cross-page duplicates are provisional.
          if(n&&branch.read===n){
            body.querySelector('.push-empty')?.parentElement.remove();
            body.insertAdjacentHTML('beforeend',branch.pages.at(-1).rows.map(row=>tableRow({row,state:row.state,branch},0,true)).join(''));
          }
        });}catch(error){branch.error=error.message;}
      }));
    }finally{clearInterval(timer);}
    if(run.stop)for(const b of branches)if(!b.complete)b.error='检查未完成，请重新检查。';
  }
  async function write(action,rows){
    const binding=action==='bind',label=binding?bindLabel(rows):'更新金蝶';
    const counts=state=>rows.filter(item=>item.state===state).length;
    const summary=branches.map(branch=>[branch,rows.filter(r=>r.branch===branch).length]).filter(([,n])=>n).map(([b,n])=>`${b.name}${b.name===b.code?'':`（${b.code}）`} · ${b.route.name||b.route.account_id} · ${n} 条`).join('、');
    const codes=rows.length<=5&&rows.every(r=>String(r.row.number).length<=32)?`业务编码：${rows.map(r=>r.row.number).join('、')}。`:'';
    const differences=[...new Set(rows.filter(r=>r.state==='update').map(r=>fieldNames(r.row)).filter(Boolean))];
    const change=counts('update')?`${differences.length&&differences.length<=3&&differences.join('；').length<=72?`差异：${differences.join('；')}。`:''}按完整任务映射更新金蝶，不限于差异字段。${info.actions.length>1?'更新可能撤回或反审核。':''}`:'';
    const description=binding?`首次绑定 ${counts('bind')} 条，补回填 ${counts('repair')} 条。${info.writeback?'按任务设置回填 NX。':''}不新增或修改金蝶资料。`:
      `金蝶新增 ${counts('deliver')} 条，更新 ${counts('update')} 条，继续 ${counts('resume')} 条。${change}任务动作：${chain}。`;
    const ok=await confirmAction({title:`确认${label}`,message:`${summary}。${codes}${description}仅处理本次确认的记录。`,confirmText:binding?(counts('repair')?`确认${label}`:'确认绑定'):'确认更新金蝶'});
    if(!ok||!dialog.isConnected)return false;
    let done=0;
    const progress=n=>{done+=n;status.textContent=`${label==='首次绑定'?'绑定':label}已核实 ${done} / ${rows.length} 条`;};progress(0);
    await applySelection(rows,action,request,run,progress);
    return `${label==='首次绑定'?'绑定':label}已核实 ${done} / ${rows.length} 条`;
  }
  dialog.addEventListener('click',async e=>{
    const diff=e.target.closest('[data-diff]');
    if(diff&&!run){showDifferences(visible[Number(diff.dataset.diff)]);return;}
    const button=e.target.closest('[data-mode]');if(!button||button.disabled)return;
    const action=button.dataset.mode;
    if(action==='stop'&&run){run.stop=true;button.disabled=true;status.textContent='等待当前请求完成，不再发起下一批。';return;}
    if(run||!start.reportValidity()||!end.reportValidity())return;
    const rows=chosen(action);
    if(action!=='preview'&&!rows.length)return;
    run={stop:false};setBusy(true);paginate();mode('stop').hidden=false;mode('stop').disabled=false;
    let note='',refresh=true;
    try{
      if(action==='preview')await scan();
      else{note=await write(action,rows);refresh=note!==false;}
      if(refresh){items=mergeResults(branches);if(action!=='preview'&&!branches.some(b=>b.error)){filter.value='';abnormal.checked=false;}if(run.stop)note=`已停止后续批次。${note}`;}
    }catch(error){items=[];note=error.message;}
    finally{run=null;mode('stop').hidden=true;setBusy(false);if(refresh)render(note);else{paginate();update();}}
  });
  render();return dialog;
}
