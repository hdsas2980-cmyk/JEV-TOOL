import {test} from 'node:test';
import assert from 'node:assert/strict';
import {renderCollection} from '../src/collection/model.js';
import {renderDirectory} from '../src/collection/ding-directory.js';
import {permissionRows} from '../src/collection/principal-model.js';
import {modules,parseRoute} from '../src/navigation.js';
const data={resources:{applications:[{id:'a',name:'<app>'}],databases:[{id:'b',name:'DB-B',engine:'sqlite'}],targets:[{id:'c',name:'Target-C',engine:'sqlite'}]},permissions:{owner:true}};
test('two workspaces share targets but not source creation, directory actions, or special DDL',()=>{
 assert.ok(!modules.collection);
 assert.deepEqual(modules.dingtalk.nav.map(([key])=>key),['sources','people','targets','tasks','runs','apis']);
 assert.deepEqual(parseRoute('#collection/applications'),{module:'dingtalk',context:'sources'});
 const sync={...data,domain:'sync'},ding={...data,domain:'dingtalk'};
 assert.match(renderCollection(sync,'sources'),/DB-B/);assert.doesNotMatch(renderCollection(sync,'sources'),/钉钉|&lt;app/);
 assert.match(renderCollection(ding,'sources'),/&lt;app&gt;/);assert.doesNotMatch(renderCollection(ding,'sources'),/DB-B|新增数据库来源/);
 assert.match(renderCollection(sync,'targets'),/Target-C/);assert.doesNotMatch(renderCollection(sync,'targets'),/钉钉表初始化/);
 assert.match(renderCollection(ding,'targets'),/钉钉表初始化/);
 const gatewayActions={enabled:true,items:[{module:'dingtalk',title:'部门修改',path:'/g/modules/dingtalk/batch/preview'}]};
 assert.match(renderCollection({...ding,gatewayActions},'apis'),/部门修改/);
 assert.doesNotMatch(renderCollection({...sync,gatewayActions},'apis'),/部门修改/);
});
test('DingTalk directory requires application use and specific read grant; write does not imply read',()=>{
 const app=permission=>({kind:'applications',permission,ids:['a']});
 const view=(...keys)=>renderDirectory({...data,permissions:{role:'collection',grants:keys.map(app)}});
 assert.doesNotMatch(view('source.use','dingtalk.write'),/data-ding-load/);
 assert.match(view('source.use','dingtalk.read'),/&lt;app&gt;/);
 assert.equal(permissionRows.filter(r=>r.permission.startsWith('dingtalk.')).length,2);
});

test('confirmed object switch resets previous form evidence, not source selection or trigger',async()=>{
 const {resetTargetForSwitch}=await import('../src/editor-model.js');
 const config={source_id:'s',target_actions:['Save','Submit','Audit'],mappings:[{target:'Model.FName'}],target_options:{trigger_selector:'record_id',route_review:{form_id:'old'},business_parameters:{source:{id:'s'},mapping:{business_type:'old'},target:{bill_type:'old'}},collection_sources:{old:1},target_metadata_review:{old:1},reference_binding:{profile_id:'old'},reference_resolution:{old:1},target_default_evidence:{old:1},confirmation_records:[{confirmed:true}],confirmation_review_binding:{old:1},pending_confirmations:['old'],action_options:{ignore_negative_stock:true}}};
 resetTargetForSwitch(config);
 assert.deepEqual(config,{source_id:'s',target_actions:['Save'],mappings:[],target_options:{trigger_selector:'record_id',business_parameters:{source:{id:'s'}},action_options:{verify_base_data:true}}});
});
