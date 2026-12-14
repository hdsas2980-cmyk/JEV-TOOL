import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import {escapeHtml,filterEndpoints,parameterSchema,endpointPayload,sampleValues,callExample} from '../src/gateway/model.js';

test('gateway escapes database values and user text before HTML rendering',()=>{
  assert.equal(escapeHtml('<img onerror="x">&\''),'&lt;img onerror=&quot;x&quot;&gt;&amp;&#39;');
  assert.equal(escapeHtml(null),'');
});
test('gateway search combines path/name/description with group filtering',()=>{
  const items=[{name:'仓库',path:'nx/warehouse',group_id:'a'},{name:'单位',path:'nx/unit',description:'precision',group_id:'b'}];
  assert.deepEqual(filterEndpoints(items,'WARE','a'),[items[0]]);
  assert.deepEqual(filterEndpoints(items,'precision','a'),[]);
  assert.equal(filterEndpoints(items).length,2);
});
test('parameter inference preserves declared types and removes deleted parameters',()=>{
  const previous=[{name:'code',type:'string',required:false,description:'保留'},{name:'old',type:'integer'}];
  const schema=parameterSchema(['code','count','amount','enabled'],previous,{code:1,count:1,amount:1.5,enabled:true});
  assert.deepEqual(schema.map(x=>x.type),['string','integer','number','boolean']);
  assert.equal(schema[0],previous[0]);assert.equal(schema.length,4);
});
test('endpoint payload never posts UI state, published state, or source credentials',()=>{
  assert.deepEqual(endpointPayload({name:'x',version:2,sql:'select 1',enabled:true,values:'{}',credential:'secret',id:'x'}),{name:'x',version:2,sql:'select 1'});
});
test('sample values preserve zero false and empty defaults',()=>{
  assert.deepEqual(sampleValues([{name:'a',default:0},{name:'b',default:false},{name:'c',default:''},{name:'d',type:'number'}]),{a:0,b:false,c:'',d:1});
});
test('call example contains encoded parameters but only a placeholder credential',()=>{
  const text=callExample({path:'qa/items',method:'GET',private:true,parameters:[{name:'q',default:'a&b'}]},'http://127.0.0.1:8879');
  assert.match(text,/q=a%26b/);assert.match(text,/Bearer \$JEV_JWT/);
  assert.match(callExample({path:'qa',method:'POST',private:false,parameters:[]},'http://localhost'),/Authorization/);
});
test('gateway is a lazy Shadow DOM boundary with immediate disposal and persistent errors',()=>{
  const main=fs.readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
  const view=fs.readFileSync(new URL('../src/gateway/workspace.js',import.meta.url),'utf8');
  assert.match(main,/import\('\.\/gateway\/workspace\.js'\)/);assert.match(main,/gatewayView\.dispose\(\)/);
  assert.match(view,/attachShadow\(\{mode:'open'\}\)/);assert.match(view,/controller\.ready=/);
  assert.match(view,/abort\.abort\(\)/);assert.match(view,/notifyFeedback\(message,error\)/);assert.match(main,/beforeunload/);
});

test('editor locates invalid required and bounded fields before requests',async()=>{
  const {editorProblem}=await import('../src/gateway/model.js');
  const good={name:'验收',path:'qa/query',source_id:'s',group_id:'g',sql:'SELECT 1',max_rows:200};
  assert.equal(editorProblem(good,'execute'),null);
  for(const [changes,id] of [[{name:''},'ep-name'],[{path:'../x'},'ep-path'],[{source_id:''},'ep-source'],[{max_rows:0},'ep-limit'],[{sql:''},'ep-sql']])assert.equal(editorProblem({...good,...changes},'save-api').id,id);
  assert.equal(editorProblem({sql:'select 1'},'parse'),null);
});

test('gateway owns a scroll surface and visible result toggle without global overlays',()=>{
  const css=fs.readFileSync(new URL('../src/gateway/styles.css',import.meta.url),'utf8');
  const main=fs.readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
  assert.match(css,/:host\s*\{[^}]*height:100%;[^}]*overflow:auto;/);
  assert.match(css,/\.btn\.quiet\.primary\{color:var\(--green\);background:var\(--color-primary-soft\)/);
  assert.match(main,/if \(module === 'gateway'\) \{ setStatus\('网关异常'/);
});


test('mobile SQL API list has labeled cards with visible CRUD actions',()=>{
 const workspace=fs.readFileSync(new URL('../src/gateway/workspace.js',import.meta.url),'utf8');
 const css=fs.readFileSync(new URL('../src/gateway/styles.css',import.meta.url),'utf8');
 for(const label of ['接口名称','访问路径','数据源 / 分组','状态','权限','操作'])assert.ok(workspace.includes(`data-label="${label}"`));
 assert.match(workspace,/<td class="api-row-actions" data-label="操作">/);
 for(const action of ['edit-api','toggle-api','test-api','detail-api'])assert.ok(workspace.includes(`'${action}'`));
 assert.match(css,/@media\(max-width:640px\)[\s\S]*?\.api-list-table tbody td\.api-row-actions\{display:block/);
});
