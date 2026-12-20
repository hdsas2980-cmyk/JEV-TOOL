import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import test from 'node:test';
import {runInNewContext} from 'node:vm';
import {routeHash} from '../src/navigation.js';
import {publicationLabel,publicationPayload} from '../src/task-publication.js';

// Run the actual renderers and delegated handlers without starting the app or making requests.
const main=readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
const section=(start,end)=>{
  const a=main.indexOf(start), b=main.indexOf(end,a);
  assert.ok(a>=0 && b>a,start);
  return main.slice(a,b);
};
const code=[section('const escapeHtml =',"$('#login-form')"),section('function taskSource(', 'async function connectionAction('),
  section('function renderSourceList(', 'function integrationHistoryLink('),section('function integrationHistoryLink(', 'function renderIntegration('),
  section('async function handleTaskOperation(',"document.addEventListener('submit'")].join('\n');
const task={id:'B',name:'库存<草稿>',version:3,revision:17,published_version:3,has_unpublished_changes:true,enabled:true,
  source_id:'B',target_profile_id:'B',target_type:'material',source_entities:[{name:'库存表'}],target_actions:['Save','Submit']};
function page(){
 const ctx={state:{},routeHash,publicationLabel,publicationPayload,icon:name=>`[${name}]`};
 runInNewContext(code,ctx);return {ctx};
}
for(const kind of ['source','target'])test(`${kind} 只显示组织归属，不再挂任务或触发同步`,()=>{
 const {ctx}=page();
 const html=ctx.renderSourceList({items:[{id:'A',name:'连接',database:'db',account_id:'01'}],organizations:{items:[{name:'优品',source_id:'A',target_id:'A'}]}},kind);
 assert.match(html,/connection-card/);assert.doesNotMatch(html,/<table|<code>A<\/code>/);
 for(const mode of ['view','edit','delete'])assert.ok(html.includes(`data-connection-action="${mode}"`));
 assert.match(html,/优品/);assert.doesNotMatch(html,/同步引用|connection-references/);
 assert.doesNotMatch(main,/mountConnectionReferences/);
});
test('组织管理列出草稿和发布版引用，连接编辑器不再发送同步参数',()=>{
 const org=readFileSync(new URL('../src/organizations.js',import.meta.url),'utf8');
 const conn=readFileSync(new URL('../src/connection-editor.js',import.meta.url),'utf8');
 assert.match(org,/of row.references/);assert.match(org,/data-open-ref/);assert.match(org,/data-sync-ref/);
 assert.match(org,/versions.set\(scope,name\)/);assert.doesNotMatch(org,/id="organization-references"/);
 assert.doesNotMatch(conn,/sync_revision|connectionUsage\(|同步引用/);assert.match(conn,/independent:true/);
});
test('批量核对仅在主列表的已配置主数据路由上提供，不暴露给采购单据',()=>{
  const p=page();
  const routed={...task,initial_push_available:true,target_options:{org_routes:[{org_code:'01'}]}};
  assert.match(p.ctx.renderTaskTable([routed]),/data-task-action="initial-push"[^>]*>批量核对</);
  assert.doesNotMatch(p.ctx.renderTaskTable([{...routed,initial_push_available:false,target_type:'purchase_order'}]),/initial-push/);
  assert.doesNotMatch(p.ctx.renderTaskTable([task]),/initial-push/);
});
