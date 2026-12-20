import test from 'node:test';
import assert from 'node:assert/strict';
import {deriveOrganizations,organizationFields,organizationIssue} from '../src/org-routes.js';
import {cleanConfig} from '../src/editor-model.js';
function directory(){return {
 sources:[{id:'s',server:'nx.invalid',port:1433,database:'NX',username:'private'}],
 targets:['01','02'].map(code=>({id:'t'+code,account_id:'ledger-'+code,system:'kingdee',base_url:'https://example.invalid',password_saved:true})),
 organizations:['01','02'].map(code=>({id:'o'+code,code,name:'<组织>',source_id:'s',target_id:'t'+code}))};}
const ids=['o01','o02'];
function task(c){const {options,...fields}=deriveOrganizations(ids,c);return {...fields,mappings:[],joins:[],source_entities:[],filters:[],target_options:options};}
test('directory selection persists immutable proofs, no password or user',()=>{
 const c=directory(),saved=cleanConfig(task(c));assert.equal(organizationIssue(saved,c),'');
 assert.deepEqual(saved.target_options.org_routes.map(r=>r.org_code),['01','02']);
 assert.deepEqual(saved.target_options.organization_ids,ids);assert.doesNotMatch(JSON.stringify(saved),/password|private/);
});
test('organization is the only editable binding and names are escaped',()=>{
 const html=organizationFields(task(directory()),directory());assert.match(html,/&lt;组织&gt;/);assert.equal(html.match(/checked/g).length,2);assert.doesNotMatch(html,/data-path=|org_epoch/);
});
test('missing, repeated and deleted selections block before delivery',()=>{
 for(const v of [[],['o01','o01'],['missing']])assert.throws(()=>deriveOrganizations(v,directory()),/组织分类/);
});
for(const [name,mutate] of [['source server',c=>c.sources[0].server='other.invalid'],['secondary ledger',c=>c.targets[1].account_id='other'],['org code',c=>c.organizations[0].code='001']])test(name+' change requires review',()=>{
 const c=directory(),t=task(c);mutate(c);assert.match(organizationIssue(t,c),/变化/);
});
test('name and credential flags are not binding identity',()=>{
 const c=directory(),t=task(c);c.organizations[0].name='新名称';c.targets[0].password_saved=false;assert.equal(organizationIssue(t,c),'');
});
test('incomplete connections are blocked before task save',()=>{
 const c=directory();c.organizations[0].target_id='';assert.throws(()=>deriveOrganizations(ids,c),/补齐/);
});
test('independent sources cannot share a task',()=>{
 const c=directory();c.organizations[1].source_id='other';assert.throws(()=>deriveOrganizations(ids,c),/共用/);
});
test('no cross-environment or duplicate data center',()=>{
 for(const patch of [{base_url:'https://other.invalid'},{account_id:'ledger-01'}]){const c=directory();Object.assign(c.targets[1],patch);assert.throws(()=>deriveOrganizations(ids,c),/同一/);}
});

import {syncReferences} from '../src/organization-sync.js';
function fixture(){
 const c=directory(),saved=[];
 const drafts=['a','b','c','d'].map(id=>({...task(c),id,revision:22,version:3,remark:'保留',editor_state:{step:'mapping'},initial_push_available:true}));
 c.organizations[0].references=[...drafts.map(({id})=>({id})),{id:'a'}];
 const client={organizations:async()=>({items:c.organizations}),sources:async()=>({items:c.sources}),targets:async()=>({items:c.targets}),
   tasks:async()=>({items:drafts}),task:async id=>drafts.find(d=>d.id===id),save:async(id,draft)=>saved.push(draft)};
 return {client,c,drafts,saved};
}
test('single sync saves latest routing, retains all selections and does not publish',async()=>{
 const {client,c,drafts,saved}=fixture(); c.targets[1].account_id='new';
 const r=await syncReferences(client,'o01','a');assert.equal(r.get('a').state,'updated');assert.equal(saved.length,1);
 assert.equal(saved[0].target_options.org_routes[1].binding.account_id,'new');assert.deepEqual(saved[0].target_options.organization_ids,ids);
 assert.equal(saved[0].revision,22);assert.equal(saved[0].remark,'保留');assert.equal(saved[0].editor_state.step,'mapping');
 assert.ok(!('initial_push_available' in saved[0]));assert.equal(drafts[0].target_options.org_routes[1].binding.account_id,'ledger-02');
});
test('batch deduplicates versions, skips removed draft and protects unsaved editor, continues after conflict',async()=>{
 const {client,c,drafts,saved}=fixture();c.sources[0].database='new';drafts[1].target_options.organization_ids=['o02'];
 client.save=async(id,value)=>{if(id==='a')throw Error('任务修订已改变');saved.push(value);};
 const r=await syncReferences(client,'o01',undefined,()=> 'c');
 assert.deepEqual([...r.values()].map(x=>x.state),['failed','skipped','failed','updated']);assert.match(r.get('a').message,/修订/);
 assert.deepEqual(saved.map(t=>t.id),['d']);assert.equal(saved[0].source_database,'new');
});
test('matching, missing target and invalid source never write',async()=>{
 const {client,c,saved}=fixture();assert.equal((await syncReferences(client,'o01','a')).get('a').state,'unchanged');
 c.sources[0].server='';assert.match((await syncReferences(client,'o01','a')).get('a').message,/来源/);
 c.sources[0].server='db';c.targets.pop();assert.match((await syncReferences(client,'o01','a')).get('a').message,/目标/);assert.equal(saved.length,0);
});
