import test from 'node:test';
import assert from 'node:assert/strict';
import {requestPolicyFields,requestPolicyMarkup,requestPolicyFromValues,fillRequestPolicy} from '../src/collection/dingtalk-policy.js';
const defaults=()=>Object.fromEntries(requestPolicyFields.map(([name,,value])=>['policy_'+name,String(value)]));
test('provider request policy round trips and uses bounded numeric inputs',()=>{
 const values=defaults();values.policy_qps_interval_seconds='1';
 assert.equal(requestPolicyFromValues(values).qps_interval_seconds,1);
 assert.equal((requestPolicyMarkup().match(/type="number"/g)||[]).length,7);
 const elements=new Map(requestPolicyFields.map(([name])=>['policy_'+name,{}]));
 fillRequestPolicy({elements:{namedItem:name=>elements.get(name)}},{page_size:25});
 assert.equal(elements.get('policy_page_size').value,25);
 assert.equal(elements.get('policy_max_retry').value,5);
});
test('blank, nonfinite, fractional count and inconsistent backoff are rejected',()=>{
 for(const [key,value] of [['page_size',''],['page_size','1.5'],['timeout_seconds','Infinity'],['max_retry','11'],['backoff_base_seconds','100']]){
  assert.throws(()=>requestPolicyFromValues({...defaults(),['policy_'+key]:value}));
 }
});

test('long collection forms retain visible close and save controls',async()=>{
 const {readFile}=await import('node:fs/promises');
 const css=await readFile(new URL('../src/collection/styles.css',import.meta.url),'utf8');
 assert.match(css,/collection-dialog>\.editor-head\{position:sticky;top:0/);
 assert.match(css,/collection-dialog>\.collection-form>footer\{position:sticky;bottom:/);
});

test('target backup is visible to administrators only and not offered for sources',async()=>{
 const {renderCollection}=await import('../src/collection/model.js');
 const {actionAllowed}=await import('../src/collection/permissions.js');
 const data={resources:{targets:[{id:'a',name:'target',engine:'sqlite',database:'Facts'}],applications:[{id:'b',name:'app',app_key:'test'}]}};
 assert.match(renderCollection(data,'targets'),/collection-target-backup/);
 assert.doesNotMatch(renderCollection(data,'applications'),/collection-target-backup/);
 assert.equal(actionAllowed({permissions:{owner:true}},'collection-target-backup'),true);
 assert.equal(actionAllowed({permissions:{role:'collection',grants:[{permission:'target.use',kind:'targets',ids:['*']}]}},'collection-target-backup',{id:'a'}),false);
});
