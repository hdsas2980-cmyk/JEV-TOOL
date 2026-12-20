import {request} from '../api.js';
import {esc} from '../editor-model.js';
import {searchField} from '../ui.js';
import {allows} from './permissions.js';
import {previewRequest,renderDingTalkPreview} from './dingtalk-preview-model.js';

const labels={organization:'组织架构',onjob:'在职名单',dismissed:'离职名单'};
const appsFor=data=>(data.resources?.applications||[]).filter(app=>
  ['source.use','dingtalk.read'].every(permission=>allows(data.permissions,permission,'applications',app.id)));

export function renderDirectory(data) {
  const apps=appsFor(data);
  return `<section class="page collection-page jev-controls ding-directory" data-directory>
    <header class="page-heading"><h1>组织与人员</h1><div class="collection-toolbar">
    <button class="button secondary" data-module="dingtalk" data-context="apis">NX 接口说明</button>
    <button class="button secondary" data-module="dingtalk" data-context="tasks">考勤任务</button></div></header>
    ${apps.length?`<article class="panel"><div class="collection-toolbar">
      <select aria-label="应用连接" data-ding-app>${apps.map(a=>`<option value="${esc(a.id)}">${esc(a.name)}</option>`).join('')}</select>
      <select aria-label="查询范围" data-ding-mode>${Object.entries(labels).map(([key,title])=>`<option value="${key}">${title}</option>`).join('')}</select>
      <button class="button primary" data-ding-load>读取钉钉</button>
      ${searchField({label:'筛选当前页',placeholder:'当前页姓名或人员 ID',data:'ding-search'})}
    </div><output role="status" data-ding-status>选择应用后读取。通讯录中的激活状态不代表在职。</output></article>
    <article class="panel" data-ding-content hidden></article>`:'<article class="panel">请先配置应用连接。业务账户需具备同一应用的查看、使用和通讯录查询权限。</article>'}
  </section>`;
}

export function mountDirectory(root,data,call=request) {
  const host=root.querySelector('[data-directory]');
  const find=key=>host.querySelector('[data-ding-'+key+']');
  const app=find('app'),mode=find('mode'),content=find('content'),status=find('status');
  if(!app)return;
  let page=null, busy=false, cursors=[0];
  const post=(path,body)=>call(path,{method:'POST',body:JSON.stringify(body)});
  const query=(action,values={})=>post('/g/modules/dingtalk/'+action,{application_ref:app.value,...values});
  function reset(){
    page=null;cursors=[0];content.hidden=true;content.replaceChildren();find('search').value='';
    status.textContent=mode.value==='organization'?'仅查询应用授权范围。':'仅查询智能人事返回的人员 ID，不根据通讯录缺失推断离职。';
  }
  async function perform(work) {
    if(busy)return;
    busy=true;host.setAttribute('aria-busy','true');
    const controls=[...host.querySelectorAll('button:not(:disabled),select,input')];
    controls.forEach(el=>el.disabled=true);
    try {await work();}
    catch(error){status.textContent=error.message+(page?' 当前仍显示上一次查询结果。':'');}
    finally {busy=false;controls.forEach(el=>el.disabled=false);host.removeAttribute('aria-busy');}
  }
  function draw(){
    if(!page)return;
    const {items,path,children,has_more}=page;
    const needle=find('search').value.trim().toLowerCase();
    const matches=items.filter(p=>[p.user_id,p.name].join(' ').toLowerCase().includes(needle));
    const org=mode.value==='organization';
    content.hidden=false;
    content.innerHTML=`${org?`<nav class="collection-toolbar" aria-label="部门路径">${path.map((d,i)=>`<button class="button text" data-parent="${i}">${esc(d.name)} · ${esc(d.department_id)}</button>`).join(' / ')}</nav>
      ${children.length?`<div class="collection-toolbar">${children.map((d,i)=>`<button class="button secondary" data-child="${i}">${esc(d.name)} · ${esc(d.department_id)}</button>`).join('')}</div>`:''}`:''}
      <div class="panel-heading"><h2>${org?'直属成员':labels[mode.value]}</h2><div class="collection-toolbar">
      ${org?'<label>考勤日期 <input type="date" data-ding-date></label>':''}
      <button class="button secondary" data-prev ${cursors.length===1?'disabled':''}>上一页</button>第 ${cursors.length} 页<button class="button secondary" data-next ${has_more?'':'disabled'}>下一页</button></div></div>
      <div class="table-wrap"><table class="data-table"><thead><tr><th>人员 ID</th>${org?'<th>姓名</th><th>钉钉激活</th><th>考勤</th>':''}</tr></thead><tbody>
      ${matches.map(p=>`<tr><td>${esc(p.user_id)}</td>${org?`<td>${esc(p.name)}</td><td>${p.activated===undefined?'未返回':p.activated?'已激活':'未激活'}</td><td><button class="button text" data-preview="${esc(p.user_id)}">预览当天</button></td>`:''}</tr>`).join('')||`<tr><td colspan="${org?4:1}">本页没有匹配人员</td></tr>`}
      </tbody></table></div><div data-ding-sample></div>`;
    if(org)find('date').value=page.date||'';
  }
  function read(path=[],stack=[0],children=null){
    return perform(async()=>{
      const cursor=stack.at(-1);
      let result;
      if(mode.value==='organization'){
        if(!path.length)path=[(await query('organization')).root];
        const department_id=path.at(-1).department_id;
        if(!children)children=(await query('departments/list',{department_id})).items;
        result=await query('users/list',{department_id,cursor,size:50});
      } else result=await query('employment/'+mode.value,{cursor,size:50});
      if(!host.isConnected)return;
      page={...result,path,children,date:page?.date};cursors=stack;find('search').value='';
      status.textContent=`本页 ${result.items.length} 人${result.has_more?'，还有下一页':''}。仅查询，未修改钉钉或写入考勤表。`;
      draw();
    });
  }
  app.onchange=mode.onchange=reset;
  find('load').onclick=()=>read();find('search').oninput=draw;
  content.onchange=event=>{if(event.target===find('date')){page.date=event.target.value;find('sample').replaceChildren();}};
  content.onclick=event=>{
    const b=event.target.closest('button');if(!b||busy||!page)return;
    const {parent,child,preview}=b.dataset;
    if(parent!==undefined)return read(page.path.slice(0,Number(parent)+1));
    if(child!==undefined)return read([...page.path,page.children[child]]);
    if(b.hasAttribute('data-prev'))return read(page.path,cursors.slice(0,-1),page.children);
    if(b.hasAttribute('data-next'))return read(page.path,[...cursors,page.next_cursor],page.children);
    if(preview)return perform(async()=>{
      find('sample').replaceChildren();
      const payload=previewRequest({user_id:preview,work_date:page.date},data.resources.revision,app.value);
      const result=await post('/v1/collection/preview/dingtalk',payload);
      if(!host.isConnected)return;
      find('sample').innerHTML=renderDingTalkPreview(result);
      status.textContent=`${preview} · ${page.date} · 仅预览首批考勤样例`;
    });
  };
}
