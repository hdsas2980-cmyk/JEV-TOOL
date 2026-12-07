import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
import {activeDialog,activateDialog,deepActiveElement,createConfirmationLayer} from '../src/feedback-layer.js';
const read=path=>readFileSync(new URL(path,import.meta.url),'utf8');
function fakeDocument(){
 const roots=[];const body={append(node){node.parentNode=this;node.isConnected=true;}};
 const doc={body,activeElement:null,querySelectorAll:selector=>selector==='dialog[open]'?roots.filter(x=>x.open):[],createElement(){const events={};return {ownerDocument:doc,isConnected:false,open:false,setAttribute(){},addEventListener(name,fn){events[name]=fn;},showModal(){this.open=true;},close(){this.open=false;},remove(){this.isConnected=false;},getRootNode(){return doc;},events};}};
 const dialog=()=>{const d=doc.createElement();body.append(d);d.showModal();roots.push(d);return d;};
 return {doc,dialog};
}
test('modal registry follows show order across shadow roots rather than DOM order',()=>{
 const {doc,dialog}=fakeDocument();const a=dialog(),b=dialog();
 a.getRootNode=()=>({host:{}});activateDialog(a);activateDialog(b);assert.equal(activeDialog(doc),b);
 activateDialog(a);assert.equal(activeDialog(doc),a);
 a.open=false;assert.equal(activeDialog(doc),b);
 b.isConnected=false;b.open=false;assert.equal(activeDialog(doc),doc.body);
});
test('unregistered open shadow dialogs are also discoverable',()=>{
 const dialog={};const shadow={querySelectorAll:s=>s==='dialog[open]'?[dialog]:[]};
 const doc={body:{},querySelectorAll:s=>s==='*'?[{shadowRoot:shadow}]:[]};
 assert.equal(activeDialog(doc),dialog);
});
test('inert parents never win over their active child',()=>{
 const {doc,dialog}=fakeDocument();const parent=dialog(),child=dialog();activateDialog(child);parent.inert=true;activateDialog(parent);
 assert.equal(activeDialog(doc),child);
});
test('confirmation is a separate native modal and restores the shadow opener once',()=>{
 const {doc,dialog}=fakeDocument();const owner=dialog();activateDialog(owner);let focused=0,canceled=0;
 const opener={isConnected:true,closest:()=>null,focus(){focused++;}};
 doc.activeElement={shadowRoot:{activeElement:opener}};assert.equal(deepActiveElement(doc),opener);
 const layer=createConfirmationLayer('确认',doc);assert.equal(layer.element.open,true);assert.equal(layer.element.parentNode,doc.body);
 assert.equal(activeDialog(doc),layer.element);layer.onCancel(()=>canceled++);
 let prevented=0;layer.element.events.cancel({preventDefault(){prevented++;},stopPropagation(){}});assert.equal(canceled,1);assert.equal(prevented,1);
 layer.dispose();layer.dispose();assert.equal(focused,1);assert.equal(layer.element.isConnected,false);assert.equal(activeDialog(doc),owner);
});
test('confirmation never restores focus to a removed editor',()=>{
 const {doc,dialog}=fakeDocument();const owner=dialog();activateDialog(owner);let focused=0;
 const opener={isConnected:true,closest:()=>null,focus(){focused++;}};doc.activeElement=opener;
 const layer=createConfirmationLayer('确认',doc);owner.open=false;layer.dispose();assert.equal(focused,0);
});
test('component confirmation always releases its top-layer host on confirm, cancel and errors',async()=>{
 const source=read('../src/component-library.js').slice(read('../src/component-library.js').indexOf('export async function confirmAction')).replace('export async function','async function');
 for(const outcome of ['confirm','cancel','error']){
  let disposed=0,options;const element={querySelector(){}};
  const confirm=vm.runInNewContext(source+';confirmAction',{createConfirmationLayer:()=>({element,onCancel(){},dispose(){disposed++;}}),ElMessageBox:{confirm:(_m,_t,o)=>{options=o;if(outcome==='error')throw Error('mount failed');return outcome==='cancel'?Promise.reject('cancel'):Promise.resolve();}}});
  assert.equal(await confirm({message:'test'}),outcome==='confirm');assert.equal(disposed,1);assert.equal(options.appendTo,element);assert.equal(options.closeOnPressEscape,false);assert.equal(options.closeOnClickModal,false);
 }
});
test('gateway group controls do not inherit full-width text input layout or implicit grants',()=>{
 const css=read('../src/gateway/styles.css'),source=read('../src/gateway/workspace.js');
 assert.doesNotMatch(css,/\.field input,\.field select\{width:100%/);
 assert.match(css,/\.field input:not\(\[type="checkbox"\]\):not\(\[type="radio"\]\)/);
 assert.match(css,/\.grant-option input\[type="checkbox"\][^}]+flex:0 0 var\(--size-icon-sm\)/);
 assert.match(css,/\.grant-name[^}]+flex:1;min-width:0/);
 assert.match(css,/@media\(max-width:640px\)\{\.grant-list/);
 assert.match(source,/<fieldset class="grant-fieldset span-all"><legend>允许访问的 SQL API 分组/);
 assert.match(source,/data-grant-count role="status"/);assert.match(source,/x.groups.includes\(g.id\)/);assert.match(source,/未选择的分组不可访问/);
});
test('gateway notifications share the accessible component host instead of an obscured private toast',()=>{
 const gateway=read('../src/gateway/workspace.js'),ui=read('../src/ui.js'),component=read('../src/component-library.js');
 assert.match(gateway,/notifyFeedback\(message,error\)/);assert.doesNotMatch(gateway,/root.append\(node\)|toastTimer/);
 assert.match(ui,/show\(\);activateDialog\(dialog\)/);assert.match(component,/messageStyles\+'\\n'\+themeStyles/);assert.match(component,/iconStyles/);assert.match(component,/badgeStyles/);
 assert.match(read('../src/main.js'),/el-message-box__wrapper'\)\]\.filter[^;]+\.at\(-1\)/);
});
