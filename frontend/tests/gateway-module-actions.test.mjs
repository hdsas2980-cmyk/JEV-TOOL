import test from 'node:test';
import assert from 'node:assert/strict';
import {moduleActionDocs,moduleActionsPanel,moduleActionReference,filterModuleActions,moduleConflictNotice} from '../src/gateway/module-actions.js';
const execute={id:'integration.execute',module:'integration',method:'POST',title:'执行集成',path:'/g/modules/integration/executions',authorization:'管理员 JWT',formats:['application/json'],body:{task_id:'发布任务',record_id:'来源键'},example:{json:{task_id:'task',record_id:'record'}},retry:'未知状态先查询原命令，禁止重投'};
test('business catalog shows actual authority and document entry without SQL editing',()=>{
 const html=moduleActionsPanel([execute]);assert.match(html,/module-label">集成/);assert.match(html,/cell-title">执行集成/);assert.match(html,/管理员 JWT/);assert.match(html,/data-act="module-doc"/);assert.doesNotMatch(html,/data-act="edit-api"/);
});
test('catalog fields and conflicts are escaped',()=>{
 const html=moduleActionsPanel([{...execute,title:'<script>',authorization:'<img>'}],[{path:'modules/<script>'}]);
 assert.doesNotMatch(html,/<script>|<img>/);assert.match(html,/&lt;script&gt;/);assert.match(html,/冲突请求不会执行/);
});
test('integration docs use catalog example and preserve unknown-state recovery warning',()=>{
 const md=moduleActionDocs(execute,'http://127.0.0.1:8766/');
 assert.match(md,/POST \/v1\/auth\/login/);assert.match(md,/Bearer \$JEV_ACCESS_TOKEN/);assert.match(md,/"record_id":"record"/);assert.match(md,/未知状态先查询原命令/);assert.match(md,/X-JEV-Trace/);
 assert.doesNotMatch(md,/8766\/\/g/);
});
test('OCR docs keep file upload syntax rather than JSON and GET uses query',()=>{
 const md=moduleActionDocs({...execute,module:'ocr',method:'POST',example:{files:{image:'card.png'},form:{id_card_side:'back'}}},'http://localhost');
 assert.match(md,/-F 'image=@card.png'/);assert.match(md,/-F 'id_card_side=back'/);assert.doesNotMatch(md,/--data/);
 const get=moduleActionDocs({...execute,method:'GET',example:{query:{command_id:'a b'}}},'http://localhost');
 assert.match(get,/command_id=a\+b/);assert.doesNotMatch(get,/--data/);
});

test('on-screen reference uses structured headings and escaped fields, not raw Markdown',()=>{
 const html=moduleActionReference({...execute,body:{task_id:'<img onerror=x>'}},'http://localhost');
 assert.match(html,/<h3>登录与权限<\/h3>/);assert.match(html,/<table>/);assert.match(html,/&lt;img/);assert.doesNotMatch(html,/<img|```|## 登录/);
});

test('empty SQL list is not presented as an empty business gateway',async()=>{
 const {readFile}=await import('node:fs/promises');
 const source=await readFile(new URL('../src/gateway/workspace.js',import.meta.url),'utf8');
 assert.match(source,/尚无SQL接口/);assert.match(source,/创建 SQL API/);assert.doesNotMatch(source,/从第一个 API 开始/);
});

test('legacy aliases explain shared admission and dynamic run identifiers have visible documentation',()=>{
 const action={...execute,method:'GET',path:'/g/modules/integration/runs/{run_id}',legacy_path:'/v1/integrations/runs/{run_id}',body:undefined,path_parameters:{run_id:'原运行记录标识'}};
 for(const text of [moduleActionDocs(action,'http://localhost'),moduleActionReference(action,'http://localhost')]){
  assert.match(text,/原运行记录标识/);assert.match(text,/旧地址兼容/);assert.match(text,/旧地址也返回503/);assert.match(text,/IP策略、限流与审计/);
 }
});

test('Web OCR management does not depend on the external gateway switch',async()=>{
 const {readFile}=await import('node:fs/promises');
 const api=await readFile(new URL('../src/api.js',import.meta.url),'utf8');
 assert.match(api,/\/v1\/workspace\/ocr\/recognitions/);
 assert.doesNotMatch(api,/['"`]\/v1\/ocr\//);
});

 test('module catalog filters by module and trimmed case-insensitive name, method or path',()=>{
 const ocr={...execute,id:'ocr.recognize',module:'ocr',title:'身份证识别',path:'/g/modules/ocr/recognitions'};
 assert.deepEqual(filterModuleActions([execute,ocr],{module:'ocr'}),[ocr]);
 assert.deepEqual(filterModuleActions([execute,ocr],{search:'  INTEGRATION  '}),[execute]);
 assert.equal(filterModuleActions([execute,ocr],{search:'post'}).length,2);
 assert.equal(filterModuleActions([execute,ocr],{module:'ocr',search:'集成'}).length,0);
 const empty=moduleActionsPanel([execute],[],{search:'<none>'});
 assert.match(empty,/没有匹配的模块接口/);assert.match(empty,/清除筛选/);assert.match(empty,/&lt;none&gt;/);
 assert.match(moduleActionsPanel(),/暂无模块接口/);
 });
 test('SQL page is independent of the business directory and still warns about reserved conflicts',async()=>{
 const {readFile}=await import('node:fs/promises');
 const source=await readFile(new URL('../src/gateway/workspace.js',import.meta.url),'utf8');
 const sql=source.slice(source.indexOf('function renderList()'),source.indexOf('function renderSources()'));
 assert.doesNotMatch(sql,/moduleActionsPanel|renderModuleActions|统一查看模块|上方模块接口/);
 assert.match(sql,/moduleConflictNotice/);assert.match(sql,/创建 SQL API/);assert.match(sql,/group-filter/);
 assert.match(source,/context==='modules'\)renderModuleActions/);
 assert.match(source,/id==='search-module'&&event.key==='Enter'/);
 assert.match(source,/moduleSearch:\$\('#search-module'\)/);
 assert.match(moduleConflictNotice([{path:'modules/collection/run'}]),/冲突请求不会执行/);
 assert.equal(moduleConflictNotice(), '');
 });
 test('directory is read-only and filter form exposes no business dispatch or SQL editing',()=>{
 const html=moduleActionsPanel([execute]);
 assert.match(html,/id="module-filter-form"/);assert.match(html,/aria-label="搜索模块接口"/);
 assert.match(html,/type="submit"/);assert.doesNotMatch(html,/data-act="(?:new-api|edit-api|execute|toggle-api|delete)/);
 });
