import test from 'node:test';
import assert from 'node:assert/strict';
import {localIssues,cleanConfig} from '../src/editor-model.js';
const base=()=>({target_type:'supplier',source_entities:[{kind:'table',schema:'dbo',name:'MMV',key:'RecordID'}],target_options:{org_routes:[{org_code:'01'}],nx_writeback:{template_id:113}}});
const issues=c=>localIssues(c).filter(i=>i.field==='target_options/nx_writeback/template_id');
test('NX writeback uses task template ID without per-template request parameters',()=>{
  const c=base();assert.deepEqual(issues(c),[]);
  assert.deepEqual(cleanConfig(c).target_options.nx_writeback,{template_id:113});
});
test('NX writeback invalid input points to basic step and exact field',()=>{
  for(const value of [0,-1,'113',null,1.5]){
    const c=base();c.target_options.nx_writeback.template_id=value;
    assert.equal(issues(c)[0].step,'basic');
  }
});
test('disabled NX writeback preserves old task behavior',()=>{
 const c=base();delete c.target_options.nx_writeback;c.source_entities=[];assert.deepEqual(issues(c),[]);
});
test('NX writeback rejects unsupported source identity and unverified business forms',()=>{
 const c=base();c.source_entities[0].kind='view';assert.ok(localIssues(c).some(i=>i.step==='source'&&i.field==='entity-0'&&i.message.includes('NX 回填')));
 const d=base();d.target_type='other';assert.ok(issues(d).length);
});
