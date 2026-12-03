import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {renderCollection} from '../src/collection/model.js';
const data={gatewayActions:{enabled:true,rate_limit_per_minute:60,rate_limit_burst:10,items:[{title:'执行任务',method:'POST',path:'/g/modules/collection/tasks/{task_id}/runs'}]},tasks:{items:[{id:'abc',draft:{name:'<b>draft</b>'},releases:[{version:2}]}]}};
test('collection API view uses gateway catalog and published version without raw execution controls',()=>{
 const html=renderCollection(data,'apis');
 assert.match(html,/modules\/collection\/tasks\/abc\/runs/);assert.match(html,/v2/);
 assert.match(html,/&lt;b&gt;draft&lt;\/b&gt;/);assert.match(html,/request_id/);
 assert.doesNotMatch(html,/网关动作接入中|data-action="collection-run"|api-key/i);
});
test('disabled gateway is not displayed as ready and old routes are not documented',()=>{
 const html=renderCollection({...data,gatewayActions:{...data.gatewayActions,enabled:false}},'apis');
 assert.match(html,/网关未启用/);assert.doesNotMatch(html,/采集接口已接入网关|v1\/attendance/);
});
test('gateway catalog is loaded only for the collection API view',()=>{
 const main=readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
 assert.match(main,/context==='apis'\?request\('\/v1\/gateway\/actions'\):Promise.resolve\(null\)/);
});

test('collection API view filters other business modules from the shared catalog',()=>{
 const html=renderCollection({...data,gatewayActions:{...data.gatewayActions,items:[...data.gatewayActions.items,{module:'ocr',title:'OCR-only',method:'POST',path:'/g/modules/ocr/id-cards/recognitions'}]}},'apis');
 assert.match(html,/执行任务/);assert.doesNotMatch(html,/OCR-only|modules\/ocr/);
});
