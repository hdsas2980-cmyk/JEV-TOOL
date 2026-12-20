// Platform-neutral help component. Shared by the desktop renderer and Web views.
const escape = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function helpTip(label, text) {
 if(!String(text??'').trim())return '';
 return `<button type="button" class="jev-help-trigger" data-help-tip="${escape(text)}" aria-label="${escape(label)}说明" aria-expanded="false">[?]</button>`;
}
const installed = new WeakMap();
export function installHelpTips(root = document) {
 const doc=root.ownerDocument||root;
 if(!installed.has(doc))installed.set(doc,createController(doc));
 const control=installed.get(doc);control.observe(root);return control;
}
function createController(doc) {
 let anchor=null,tip=null,timer=null,pinned=false,sequence=0;
 const roots=new WeakSet();
 const close=()=>{clearTimeout(timer);if(anchor){anchor.setAttribute('aria-expanded','false');const id=tip?.id;const ids=(anchor.getAttribute('aria-describedby')||'').split(' ').filter(v=>v&&v!==id);if(ids.length)anchor.setAttribute('aria-describedby',ids.join(' '));else anchor.removeAttribute('aria-describedby');}tip?.remove();tip=null;anchor=null;pinned=false;};
 const position=()=>{if(!anchor?.isConnected||anchor.closest('[hidden]'))return close();const r=anchor.getBoundingClientRect(),t=tip.getBoundingClientRect(),view=doc.defaultView;const x=Math.max(8,Math.min(r.left,view.innerWidth-t.width-8));let y=r.bottom+7;if(y+t.height>view.innerHeight-8)y=Math.max(8,r.top-t.height-7);tip.style.left=x+'px';tip.style.top=y+'px';};
 const open=button=>{clearTimeout(timer);if(anchor===button&&tip)return;close();anchor=button;tip=doc.createElement('div');tip.className='jev-help-popover';tip.id='jev-help-'+(++sequence);tip.setAttribute('role','tooltip');tip.setAttribute('popover','manual');tip.textContent=button.dataset.issueTip||button.dataset.helpTip;button.parentNode.append(tip);button.setAttribute('aria-expanded','true');button.setAttribute('aria-describedby',[(button.getAttribute('aria-describedby')||''),tip.id].filter(Boolean).join(' '));tip.addEventListener('pointerenter',()=>clearTimeout(timer));tip.addEventListener('pointerleave',scheduleClose);tip.showPopover?.();position();};
 function scheduleClose(){clearTimeout(timer);if(!pinned)timer=setTimeout(()=>{if(doc.activeElement!==anchor&&anchor?.getRootNode()?.activeElement!==anchor)close();},180);}
 const trigger=event=>event.composedPath().find(node=>node?.matches?.('[data-help-tip],[data-issue-tip]'));
 doc.addEventListener('pointerover',event=>{const b=trigger(event);if(b)open(b);},true);
 doc.addEventListener('pointerout',event=>{if(trigger(event))scheduleClose();},true);
 doc.addEventListener('focusin',event=>{const b=trigger(event);if(b)open(b);else if(!pinned)close();},true);
 doc.addEventListener('focusout',event=>{if(trigger(event))scheduleClose();},true);
 doc.addEventListener('click',event=>{const b=trigger(event);if(b){event.preventDefault();event.stopPropagation();if(anchor===b&&pinned)close();else{open(b);pinned=true;}}else if(tip&&!event.composedPath().includes(tip))close();},true);
 doc.addEventListener('keydown',event=>{if(event.key==='Escape'&&tip){event.preventDefault();event.stopImmediatePropagation();close();}},true);
 doc.addEventListener('scroll',()=>{if(tip)position();},true);doc.defaultView.addEventListener('resize',()=>{if(tip)position();});
 const enhance=scope=>{for(const note of scope.querySelectorAll('[data-help-description]')){
   // Only explicit, noninteractive explanatory text is eligible. Never collapse live feedback.
   if(note.matches('[role="alert"],[role="status"],.notice,.error-text')||note.querySelector('a,button,input,select,textarea'))continue;
   const text=note.textContent.trim();if(!text){note.removeAttribute('data-help-description');continue;}
   const container=note.closest('label,.field,.editor-section-head,.page-heading,.panel,.editor-section,article,section')||note.parentElement;
   const heading=[...container.querySelectorAll('h1,h2,h3,h4,legend')].filter(h=>Boolean(h.compareDocumentPosition(note)&4)).at(-1);
   const slot=doc.createElement('span');slot.className='jev-help-inline';slot.innerHTML=helpTip(note.dataset.helpDescription||heading?.textContent||'填写',text);
   if(heading){heading.append(slot);note.remove();}else note.replaceWith(slot);
  }};
 const observe=root=>{if(roots.has(root))return;roots.add(root);enhance(root);const observer=new doc.defaultView.MutationObserver(()=>{if(anchor&&!anchor.isConnected)close();enhance(root);});observer.observe(root===doc?doc.body:root,{childList:true,subtree:true});};
 return {observe,close};
}
