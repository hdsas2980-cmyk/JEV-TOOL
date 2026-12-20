import {syncReferences} from './organization-sync.js';
import {icon,searchField} from './ui.js';
import {issueButton,mountIssue} from './shared/field-issue.js';
import {helpTip} from './shared/help-tips.js';
import {api} from './api.js';
import {esc} from './editor-model.js';
import {createManagedDialog} from './shared/managed-dialog.js';
import {confirmAction,notify} from './component-library.js';
import './organizations.css';

const lookup=(rows,id)=>rows.find(row=>row.id===id);
const label=(rows,id)=>lookup(rows,id)?.name||(id?'连接已失效':'未绑定');
export function renderOrganizations(data){
  const {items,sources,targets}=data;
  if(!items.length)return '<p class="muted">暂无组织，请先创建组织分类。</p>';
  const rows=items.map(o=>{
    const count=new Set(o.references.map(t=>t.id)).size;
    const id=esc(o.id),name=esc(o.name),code=esc(o.code);
    return `<article class="connection-card org-card">
      <header><span class="connection-symbol">${icon('folder',18)}</span><h2>${name}</h2><span class="org-code">${code}</span></header>
      <dl><dt>来源连接</dt><dd>${esc(label(sources,o.source_id))}</dd>
          <dt>目标连接</dt><dd>${esc(label(targets,o.target_id))}</dd></dl>
      <footer><button type="button" class="org-open" data-action="org-refs" data-id="${id}" aria-label="查看${name}的 ${count} 个引用任务" aria-haspopup="dialog">${count} 个任务 ${icon('arrow',14)}</button>
        <div><button type="button" data-action="org-edit" data-id="${id}">${icon('edit',15)}修改</button>
        <button type="button" data-action="org-delete" data-id="${id}">${icon('delete',15)}删除</button></div></footer>
    </article>`;
  }).join('');
  return `<div class="connection-cards org-directory">${rows}</div>`;
}

// One task can reference this organization both in its draft and in its release.
function openReferences(row,reload,editTask,protectedId){
  const tasks=new Map();
  for(const {id,name,scope} of row.references){
    if(!tasks.has(id))tasks.set(id,{id,versions:new Map()});
    tasks.get(id).versions.set(scope,name);
  }
  const {dialog,setBusy}=createManagedDialog({title:`任务引用 · ${row.name} · ${row.code}`,className:'managed-dialog org-references',kind:'drawer',content:`
    <div class="refs-filters">${searchField({label:'搜索任务名称',data:'ref-search'})}
      <button type="button" class="button primary" data-sync-all title="同步本组织全部引用任务，不受搜索和分页限制">同步全部</button></div>
    <div class="refs-scroll"><table><thead><tr><th>任务名称</th><th>操作</th></tr></thead><tbody></tbody></table></div>
    <div class="refs-pagination"><span role="status"></span><button class="button secondary" data-page-delta="-1">上一页</button><button class="button secondary" data-page-delta="1">下一页</button></div>`});
  const find=selector=>dialog.querySelector(selector);
  const search=find('[data-ref-search]'),size=10,issues=new Map();
  let page=0;
  if(!tasks.size)find('.refs-filters').hidden=true;
  function render(){
    const query=search.value.trim().toLocaleLowerCase();
    const matches=[...tasks.values()].filter(task=>[...task.versions.values()].some(name=>name.toLocaleLowerCase().includes(query)));
    const total=matches.length,pages=Math.max(1,Math.ceil(total/size));
    page=Math.max(0,Math.min(pages-1,page));
    const rows=matches.slice(page*size,page*size+size).map(task=>{
      const versions=[...task.versions];
      const names=new Set(task.versions.values());
      const title=names.size===1?esc(versions[0][1]):versions.map(([v,n])=>`<div>${esc(v)}：${esc(n)}</div>`).join('');
      return `<tr><td>${title}${names.size===1?`<span>${versions.map(([v])=>esc(v)).join(' / ')}</span>`:''}</td>
        <td><button type="button" class="ref-count" data-open-ref="${esc(task.id)}" aria-label="详情 ${esc(versions[0][1])}">详情</button>
        <button type="button" class="ref-count" data-sync-ref="${esc(task.id)}" aria-label="同步 ${esc(versions[0][1])}" title="检查并保存任务组织关联，不自动发布">同步</button></td></tr>`;
    });
    find('tbody').innerHTML=rows.join('')||`<tr><td colspan="2" class="muted">${tasks.size?'没有匹配的任务':'暂无引用任务'}</td></tr>`;
    for(const button of dialog.querySelectorAll('[data-sync-ref]')){
      const issue=issues.get(button.dataset.syncRef);
      if(issue)button.closest('tr').cells[0].prepend(issueButton(issue.message,{warning:issue.state==='skipped'}));
    }
    find('[role=status]').textContent=total?`共 ${total} 个任务 · ${page+1} / ${pages} 页`:'共 0 个任务';
    find('[data-page-delta="-1"]').disabled=page===0;
    find('[data-page-delta="1"]').disabled=page>=pages-1;
    find('.refs-scroll').scrollTop=0;
  }
  // Searching a read-only projection is not an edit, including IME change events.
  const filters=find('.refs-filters');
  for(const type of ['input','change'])filters.addEventListener(type,event=>{
    event.stopPropagation();
    if(type==='input'&&event.target===search){page=0;render();}
  });
  async function synchronize(id){
    if(dialog.getAttribute('aria-busy')==='true')return;
    setBusy(true);
    try{
      const results=await syncReferences(api.integration,row.id,id,protectedId);
      const counts={updated:0,unchanged:0,failed:0,skipped:0};
      for(const [key,result] of results){
        counts[result.state]++;
        if(result.state==='updated')tasks.get(key)?.versions.set('草稿',result.name||key);
        if(result.message)issues.set(key,result);else issues.delete(key);
      }
      const first=results.get(id);
      const message=id?(first.message||(first.state==='updated'?'已同步并保存任务组织关联，发布后生效。':'组织关联已一致，无需同步。')):
        `已同步 ${counts.updated}，已一致 ${counts.unchanged}，跳过 ${counts.skipped}，失败 ${counts.failed}${counts.updated?'。发布后生效。':''}`;
      notify(message,counts.failed?'error':counts.skipped?'warning':'success');
      if(counts.updated)reload();
    }catch(error){notify(error.message,'error');}
    finally{
      setBusy(false);
      const top=find('.refs-scroll').scrollTop;render();find('.refs-scroll').scrollTop=top;
    }
  }
  dialog.addEventListener('click',event=>{
    const paging=event.target.closest('[data-page-delta]');
    if(paging){page+=Number(paging.dataset.pageDelta);render();return;}
    const action=event.target.closest('[data-open-ref],[data-sync-ref],[data-sync-all]');
    if(!action)return;
    const {openRef,syncRef}=action.dataset;
    if(!openRef)return synchronize(syncRef);
    dialog.addEventListener('close',()=>editTask(openRef,reload).catch(error=>notify(error.message,'error')),{once:true});
    dialog.close();
  });
  render();
}

function connectionSelect(kind,rows,title,selected){
  const names=new Map();
  for(const row of rows)names.set(row.name,(names.get(row.name)||0)+1);
  const options=rows.map(row=>{
    // Only disambiguate duplicate names. Never substitute a JEV primary key for a label.
    const detail=kind==='source'?`${row.server}:${row.port} / ${row.database}`:`${row.base_url} / 数据中心 ID：${row.account_id}`;
    const name=names.get(row.name)>1?`${row.name}（${detail}）`:row.name;
    return `<option value="${esc(row.id)}" ${selected===row.id?'selected':''}>${esc(name)}</option>`;
  });
  if(selected&&!lookup(rows,selected))options.unshift(`<option selected disabled value="${esc(selected)}">连接已失效，请重新选择</option>`);
  return `<label class="editor-field" for="org-${kind}"><span>${title}</span><select id="org-${kind}" name="${kind}_id"><option value="">未绑定</option>${options.join('')}</select></label>`;
}
export async function manageOrganization(action,id,data,reload,editTask,protectedId){
  const row=lookup(data.items,id);
  if(action==='org-refs')return openReferences(row,reload,editTask,protectedId);
  if(action==='org-delete'){
    if(await confirmAction({title:'删除组织分类',message:`删除“${row.name} · ${row.code}”？不会删除连接或业务数据。`,confirmText:'删除',tone:'warning'})){
      await api.integration.deleteOrganization(id,data.revision);await reload();
    }return;
  }
  const {dialog,setBusy}=createManagedDialog({title:row?'修改组织':'新增组织',className:'managed-dialog org-editor',content:`<form class="editor-grid two" novalidate>
    <label class="editor-field" for="org-name"><span>组织名称</span><input id="org-name" name="name" required maxlength="80" value="${esc(row?.name||'')}"></label>
    <label class="editor-field" for="org-code"><span>组织编码${helpTip('组织编码','对应 NX 的 ORGT.orgID，接口使用 org_code。保留前导零，例如 01；不是金蝶组织编码或数据中心号。')}</span><input id="org-code" name="code" required maxlength="32" pattern="[A-Za-z0-9][A-Za-z0-9_\\-]{0,31}" value="${esc(row?.code||'')}"></label>
    ${connectionSelect('source',data.sources,'来源连接',row?.source_id)}${connectionSelect('target',data.targets,'目标连接',row?.target_id)}
    </form><footer><span role="alert" class="error-text"></span><button class="button primary" data-save-org>保存</button></footer>`});
  const form=dialog.querySelector('form');
  const alert=dialog.querySelector('[role=alert]');
  const clear=input=>{
    input.closest('.editor-field')?.querySelector('[data-issue-tip]')?.remove();
    input.removeAttribute('aria-invalid');input.removeAttribute('aria-describedby');
  };
  const mark=(input,text)=>{
    const reason=issueButton(text);reason.id='org-issue-'+input.name;
    mountIssue(input.closest('.editor-field'),reason);
    input.setAttribute('aria-invalid','true');input.setAttribute('aria-describedby',reason.id);input.focus();
  };
  form.addEventListener('input',event=>{clear(event.target);alert.replaceChildren();});
  dialog.querySelector('[data-save-org]').onclick=()=>form.requestSubmit();
  form.onsubmit=async e=>{
    e.preventDefault();const payload={...Object.fromEntries(new FormData(form)),revision:data.revision};
    alert.replaceChildren();for(const el of form.querySelectorAll('input,select'))clear(el);
    for(const key of ['name','code']){
      const input=form.elements[key];
      if(!input.checkValidity()||!input.value.trim()){
        mark(input,key==='name'?'请填写组织名称。':'组织编码须以字母或数字开头，仅限字母、数字、下划线和短横线。');return;
      }
    }
    for(const key of ['source_id','target_id']){
      if(form.elements[key].selectedOptions[0]?.disabled)return mark(form.elements[key],'原连接已失效，请重新选择连接或明确选择未绑定。');
    }
    const code=payload.code.toUpperCase();
    if(code==='ALL')return mark(form.elements.code,'ALL 为保留值，请更换组织编码。');
    const duplicate=data.items.find(item=>item.id!==id&&item.code.toUpperCase()===code);
    if(duplicate)return mark(form.elements.code,`组织编码 ${payload.code} 已由“${duplicate.name}”使用，请更换编码。`);
    if(row?.references.length&&['code','source_id','target_id'].some(k=>row[k]!==payload[k])&&!await confirmAction({title:'切换组织绑定',message:'已发布任务不会自动改投。变更后可在任务引用中同步关联，再发布任务。',confirmText:'确认切换',tone:'warning'}))return;
    setBusy(true);
    try{await api.integration.saveOrganization(id,payload);dialog.dataset.dirty='false';dialog.close();await reload();}
    catch(err){
      setBusy(false);
      const key=/组织名称/.test(err.message)?'name':/目标连接/.test(err.message)?'target_id':/来源连接/.test(err.message)?'source_id':/组织编码/.test(err.message)?'code':null;
      if(key)mark(form.elements[key],err.message);
      else{const reason=issueButton(err.message);alert.replaceChildren(reason);reason.focus();}
    }
    finally{setBusy(false);}
  };
}

export {organizationFields,deriveOrganizations,organizationIssue,applyOrganizationBinding} from './org-routes.js';
