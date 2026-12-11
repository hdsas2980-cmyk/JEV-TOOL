import {request} from '../api.js';
import {esc} from '../editor-model.js';
import {searchField} from '../ui.js';
import {dialogShell} from './dialog.js';

export function selectDingTalkPeople({revision,applicationRef,multiple=false,onSelect}) {
 const {dialog}=dialogShell('选择钉钉人员',`<form class="collection-form"><p class="wide collection-hint">读取当前应用授权范围内的部门和人员，仅展示姓名与ID用于选择，不保存通讯录。每页最多50人；无人员时请检查应用通讯录权限和部门范围。</p><div class="wide"><button type="button" class="button primary" data-load>确认读取人员</button> <button type="button" class="button secondary" data-root hidden>返回应用根部门</button></div><div class="wide" data-departments></div><div class="wide">${searchField({label:'筛选本次已加载人员',placeholder:'按姓名或人员 ID 筛选已加载人员',data:'search'})}</div><div class="wide people-list" data-people></div><output class="wide" role="status"></output><footer class="wide"><button type="button" class="button secondary" data-next hidden>加载下一页</button><button type="button" class="button primary" data-accept disabled>使用所选人员</button></footer></form>`);
 const form=dialog.querySelector('form'),output=form.querySelector('output'),list=form.querySelector('[data-people]'),selected=new Map();
 const controller=new AbortController();let people=[],department=null,next=null,pending=false,seen=new Set();
 dialog.addEventListener('close',()=>{controller.abort();selected.clear();people=[];},{once:true});
 form.addEventListener('input',e=>{e.stopPropagation();dialog.dataset.dirty='false';});form.addEventListener('change',e=>{e.stopPropagation();dialog.dataset.dirty='false';});
 form.onsubmit=e=>e.preventDefault();
 const render=()=>{const term=form.querySelector('[data-search]').value.trim().toLowerCase();list.innerHTML=people.filter(p=>`${p.name} ${p.id}`.toLowerCase().includes(term)).map(p=>`<label class="person-option"><input type="${multiple?'checkbox':'radio'}" name="person" value="${esc(p.id)}" ${selected.has(p.id)?'checked':''}><span>${esc(p.name)} <small>${esc(p.id)}</small></span></label>`).join('')||'<p>当前页没有匹配人员。可切换部门或加载下一页。</p>';form.querySelector('[data-accept]').disabled=!selected.size||pending;};
 form.querySelector('[data-search]').oninput=render;
 list.onchange=e=>{const p=people.find(p=>p.id===e.target.value);if(!p)return;if(!multiple)selected.clear();if(e.target.checked)selected.set(p.id,p);else selected.delete(p.id);render();};
 async function load(dept=null,cursor=0){if(pending)return;pending=true;form.querySelectorAll('button').forEach(b=>b.disabled=true);output.textContent='正在读取授权部门和人员…';try{const result=await request('/v1/collection/people/dingtalk',{method:'POST',signal:controller.signal,body:JSON.stringify({expected_revision:revision,application_ref:applicationRef,department_id:dept,cursor,confirm:true})});if(!dialog.isConnected)return;
  if(cursor===0){people=[];seen=new Set();}seen.add(cursor);department=result.department_id;next=result.next_cursor;
  if(next!==null&&seen.has(next)){next=null;form.querySelector('[data-next]').hidden=true;throw Error('人员分页游标重复，请重新读取。');}
  const unique=new Map([...people,...result.items].map(p=>[p.id,p]));if(unique.size>5000){next=null;form.querySelector('[data-next]').hidden=true;throw Error('本次已加载5000人，请切换具体部门缩小范围。');}people=[...unique.values()];
  if(cursor===0)form.querySelector('[data-departments]').innerHTML=result.departments.map(d=>`<button type="button" class="button secondary" data-department="${esc(d.id)}">${esc(d.name)}</button>`).join('');
  form.querySelector('[data-next]').hidden=next===null;form.querySelector('[data-root]').hidden=false;form.querySelector('[data-load]').textContent='重新读取本部门';output.textContent=result.message+' 已加载 '+people.length+' 人。';render();
 }catch(error){if(dialog.isConnected)output.textContent=error.message;}finally{pending=false;if(dialog.isConnected){form.querySelectorAll('button').forEach(b=>b.disabled=false);form.querySelector('[data-accept]').disabled=!selected.size;}}}
 form.querySelector('[data-load]').onclick=()=>load(department);form.querySelector('[data-root]').onclick=()=>load();form.querySelector('[data-next]').onclick=()=>{if(next!==null)load(department,next);};
 form.querySelector('[data-departments]').onclick=e=>{const id=e.target.closest('[data-department]')?.dataset.department;if(id)load(id);};
 form.querySelector('[data-accept]').onclick=()=>{if(pending||!selected.size)return;onSelect([...selected.values()]);dialog.dataset.dirty='false';dialog.close();};
 return dialog;
}
