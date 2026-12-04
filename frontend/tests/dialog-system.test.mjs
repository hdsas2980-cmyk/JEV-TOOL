import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import vm from 'node:vm';
const source=readFileSync(new URL('../src/shared/dialog-close.js',import.meta.url),'utf8').replace(/^import .*;\r?\n/m,'').replace('export function','function');
function setup({dirty=false,busy=false,confirm=async()=>true}={}){const events=[];const dialog={dataset:{dirty:String(dirty)},isConnected:true,getAttribute:()=>String(busy),close:()=>events.push('close')};const factory=vm.runInNewContext(source+';createDialogClose',{confirmAction:confirm,notify:()=>events.push('busy')});return {dialog,events,close:factory(dialog)};}
test('clean ordinary and wizard windows close without discard prompts',async()=>{const state=setup({confirm:()=>{throw Error('unexpected');}});assert.equal(await state.close(),true);assert.deepEqual(state.events,['close']);});
test('dirty cancellation retains the window',async()=>{const state=setup({dirty:true,confirm:async()=>false});assert.equal(await state.close(),false);assert.deepEqual(state.events,[]);});
test('dirty discard closes only after confirmation',async()=>{const state=setup({dirty:true});assert.equal(await state.close(),true);assert.deepEqual(state.events,['close']);});
test('active writes reject a fake close',async()=>{const state=setup({busy:true});assert.equal(await state.close(),false);assert.deepEqual(state.events,['busy']);});
test('repeated close does not stack discard confirmations',async()=>{let release,count=0;const state=setup({dirty:true,confirm:()=>{count++;return new Promise(resolve=>release=resolve);}});const first=state.close();assert.equal(await state.close(),false);release(true);await first;assert.equal(count,1);assert.deepEqual(state.events,['close']);});
test('removed windows are not reopened or closed again by late confirmation',async()=>{let release;const state=setup({dirty:true,confirm:()=>new Promise(resolve=>release=resolve)});const first=state.close();state.dialog.isConnected=false;release(true);assert.equal(await first,false);assert.deepEqual(state.events,[]);});
test('collection personnel picker is transient and uses explicit fixed-route reads',()=>{const picker=readFileSync(new URL('../src/collection/people-picker.js',import.meta.url),'utf8');assert.match(picker,/确认读取人员/);assert.match(picker,/department_id:dept,cursor,confirm:true/);assert.match(picker,/controller.abort/);assert.doesNotMatch(picker,/localStorage|sessionStorage/);assert.match(picker,/people\/dingtalk/);});
