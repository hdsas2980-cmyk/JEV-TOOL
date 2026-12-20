import {showFormFields} from './form-inspection.js';
import {esc} from './editor-model.js';
import {icon, makeDialogWindow, searchField, suspendParent} from './ui.js';

export function visibleObjects(items, module, term) {
  const q=term.trim().toLowerCase();
  return items.filter(i=>(!module||i.module===module)&&[i.label,i.alias,i.form_id,i.module,i.operation].join(' ').toLowerCase().includes(q));
}

export function canSelectObject(item) {
  return !!item?.code && !item.reason && ['granted','shared'].includes(item.license);
}

const state=(s,a,b)=>({granted:a,yes:a,denied:b,no:b})[s]||'待核对';
export function openObjectDirectory(parent, current, snapshot, inspect) {
  return new Promise(resolve=>{
    const dialog=document.createElement('dialog'), resume=suspendParent(parent);
    dialog.className='choice-dialog object-directory';
    makeDialogWindow(dialog,{size:'large'});
    dialog.innerHTML=`<div class="choice-shell"><header class="editor-head"><h2>选择目标业务对象</h2><button class="icon-close" data-close aria-label="关闭">${icon('close')}</button></header>
      <div class="choice-search"><div class="directory-modes" role="group" aria-label="目录范围"><button data-mode="deliver" aria-pressed="true">可投递</button><button data-mode="purchased" aria-pressed="false">已购模块</button></div>${searchField({label:'查找业务对象',placeholder:'搜索模块、业务对象或 FormId'})}<span data-count></span></div>
      <div class="object-grid"><nav aria-label="业务模块"></nav><section aria-label="业务对象"></section><aside aria-label="对象详情"></aside></div>
      <footer class="editor-foot"><span class="muted">${esc(snapshot.warning||(snapshot.license_checked_at?'金蝶许可清单 · '+new Date(snapshot.license_checked_at).toLocaleString():'可在目标连接中读取金蝶许可'))}</span><div class="editor-actions"><button class="button secondary" data-close>取消</button><button class="button primary" data-apply>确认选择</button></div></footer></div>`;
    const $=s=>dialog.querySelector(s);
    const available=snapshot.items.filter(canSelectObject);
    const deliveryModules=[...new Set(available.map(x=>x.module))];
    let items=available, purchased=false;
    let selected=current&&items.find(i=>i.code===current), module='', visible=[], generation=0, done=false;
    const finish=value=>{if(done)return;done=true;generation++;dialog.close();dialog.remove();resume();resolve(value);};
    const details=()=>{
      generation++;
      const x=selected;
      $('[data-apply]').disabled=!canSelectObject(x);
      if(!x){$('aside').textContent=purchased?'已购不代表可投递。仅核对的对象可查看字段，不能创建任务。':'请选择业务对象';return;}
      const allowed=x.license!=='denied'&&x.permission!=='denied'&&x.enabled!=='no';
      $('aside').innerHTML=`<strong>${esc(x.label)}</strong><code>${esc(x.form_id)}</code><dl>${[['操作',x.code?x.operation:'读取字段'],['模块许可',x.license==='shared'?'供应链共用':state(x.license,'已许可','未许可')],['投递支持',x.code&&!x.reason?'已适配':'仅核对']].map(([k,v])=>`<dt>${k}</dt><dd>${esc(v)}</dd>`).join('')}</dl><p>${esc(x.reason)}</p>${x.operation==='GroupSave'?'分组操作使用分组参数，不使用物料保存字段。':allowed?'<button class="button secondary" data-inspect>核对目标字段</button>':''}<p role="status"></p>`;
    };
    const render=()=>{
      visible=visibleObjects(items,module,$('input').value);
      if(!visible.includes(selected))selected=null;
      $('[data-count]').textContent=`${visible.length} / ${items.length} 个对象`;
      const term=$('input').value.trim().toLowerCase();
      const matchingModules=new Set(visibleObjects(items,'',term).map(x=>x.module));
      $('nav').innerHTML=['',...(purchased?Object.keys(snapshot.modules):deliveryModules).filter(x=>!term||x===module||x.toLowerCase().includes(term)||matchingModules.has(x))].map(name=>`<button data-module="${esc(name)}" aria-pressed="${module===name}" class="${snapshot.modules[name]==='denied'?'unavailable':''}">${esc(name||'全部模块')}${snapshot.modules[name]==='denied'?' · 未许可':''}</button>`).join('');
      $('section').innerHTML=visible.map((x,n)=>`<button data-row="${n}" class="${x.reason?'unavailable':''}" aria-pressed="${x===selected}"><span>${esc(x.label)}<small>${esc(x.form_id)}</small></span><small>${esc(x.module)}${x.reason?' · 仅核对':''}</small></button>`).join('')||`<p class="editor-empty">${!items.length?esc(snapshot.warning||(purchased?'暂无可核对的对象索引':'没有可投递对象，请查看已购模块')):module&&!items.some(i=>i.module===module)?'已购买此模块，暂无可核对的对象索引':'没有匹配的业务对象'}</p>`;
      details();
    };
    dialog.addEventListener('input',render);
    dialog.addEventListener('cancel',e=>{e.preventDefault();finish(null);});
    dialog.addEventListener('click',async e=>{
      const b=e.target.closest('button');if(!b)return;
      if(b.hasAttribute('data-close'))return finish(null);
      if(b.hasAttribute('data-apply')&&canSelectObject(selected))return finish(selected.code);
      if(b.dataset.mode){
        purchased=b.dataset.mode==='purchased';
        dialog.querySelectorAll('[data-mode]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));
        items=purchased?snapshot.items:available;
        module='';selected=null;$('input').value='';render();$('section').scrollTop=0;return;
      }
      if(b.dataset.module!==undefined){module=b.dataset.module;render();$('section').scrollTop=0;$('nav [aria-pressed=true]')?.focus();return;}
      if(b.dataset.row!==undefined){
        selected=visible[Number(b.dataset.row)];
        $('section [aria-pressed=true]')?.setAttribute('aria-pressed','false');b.setAttribute('aria-pressed','true');details();return;
      }
      if(b.hasAttribute('data-inspect')){
        const ticket=++generation, msg=$('aside [role=status]');b.disabled=true;
        try{const result=await inspect(selected.form_id);if(ticket===generation){
          msg.textContent=`已读取 ${result.raw_fields} 个原始字段。`;
          showFormFields(dialog,selected,result);
        }}
        catch(error){if(ticket===generation)msg.textContent=error.message;}
        finally{b.disabled=false;}
      }
    });
    document.body.append(dialog);render();dialog.showModal();$('input').focus();
  });
}
