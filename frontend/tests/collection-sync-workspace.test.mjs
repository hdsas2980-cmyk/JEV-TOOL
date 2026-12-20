import test from 'node:test';
import assert from 'node:assert/strict';
import {renderSyncWorkspace, mountSyncWorkspace} from '../src/collection/sync-workspace.js';
import {databaseProgressPath, databaseResultSummary, databaseTime} from '../src/collection/database-model.js';

function task(id, published = false) {
  const draft = {
    name:`订单 ${id}`, source:{kind:'database.reader', connection_ref:'in', namespace:'dbo', table:`Orders${id}`,
      columns:['Id','Edited'], key_fields:['Id'], mode:'incremental', cursor_fields:['Edited','Id'], batch_size:500},
    sink:{connection_ref:'out',table:`Report${id}`,table_schema:{columns:[{source_field:'Id',name:'RowId',type:'integer',unique_key:true}]}},
    execution:{invocation:'manual'},
  };
  const releases = published ? [{version:3,definition:{...draft,execution:{invocation:'schedule',daily_at:'09:30'}}}] : [];
  return {id,draft,draft_revision:5,releases,schedule_enabled:published};
}
function fixture(...items) {
  return {domain:'sync',permissions:{owner:true},adapters:{items:[{id:'database.reader',can_create:true,can_publish:true}]},
    tasks:{items,revision:8},runs:{items:[]},resources:{databases:[{id:'in',name:'源库',password:'never-display'}],targets:[{id:'out',name:'报表库'}]}};
}
const grant = (permission, kind, ...ids) => ({permission,kind,ids});
const operator = (...grants) => ({role:'collection',username:'operator',owner:false,grants});

test('database-only surface preserves draft, SQL, archived and checkpoint entry points without exposing raw data', () => {
  const sql = task('a');
  sql.draft.name = '<a "test">';
  sql.draft.source.query = {sql:'private-query',parameters:['private-value']};
  sql.draft.sink.table_schema.columns[0].default_value = 'sensitive-default';
  const data = fixture(sql,{id:'d',draft:{name:'other-domain',source:{kind:'dingtalk.attendance'}}},{...task('archived-row'),archived:true});
  data.tasks.checkpoints = ['database.reader','dingtalk.attendance'].map(kind => ({id:kind,revision:2,editor:{kind,values:{name:`stash-${kind}`}}}));
  const html = renderSyncWorkspace(data);
  for (const key of ['database-new','archives','checkpoint-edit','checkpoint-copy','checkpoint-delete','edit','publish','archive','database-progress','table-ddl','task-logs']) {
    assert.ok(html.includes(`data-action="collection-${key}"`),key);
  }
  assert.match(html,/SQL 查询 → Reporta/);
  assert.match(html,/&lt;a &quot;test&quot;&gt;/);
  assert.match(html,/stash-database.reader/);
  assert.doesNotMatch(html,/other-domain|dingtalk|archived-row|never-display|private-query|private-value|sensitive-default|collection-(run|schedule|database-copy)"/);
});

test('published actions use the release, not the edited draft, and expose schedule errors separately', () => {
  const item = task('p',true), data = fixture(item);
  item.releases[0].definition.source = {...item.draft.source,table:'Live',cursor_fields:['Timestamp','Id']};
  data.tasks.schedule = {errors:{p:'未授权 <script>'},next_due:{p:'2026-12-15T01:30:00Z'}};
  const html = renderSyncWorkspace(data);
  for (const text of ['发布草稿 r5','执行 v3','停用计划','复制为新任务','计划异常','未授权 &lt;script&gt;','09:30:00','dbo.Live','Timestamp + Id','dbo.Ordersp','RowId']) assert.ok(html.includes(text),text);
  assert.doesNotMatch(html,/启用计划|<script>/);
  data.adapters.items[0] = {id:'database.reader',can_create:false,can_publish:false};
  const restricted = renderSyncWorkspace(data);
  assert.match(restricted,/data-action="collection-database-new" disabled/);
  assert.doesNotMatch(restricted,/data-action="collection-publish"/);
});

test('latest run, previous success, counts and cancellation retain real run ids and versions', () => {
  const data = fixture(task('p',true));
  data.runs.items = [
    {task_id:'p',id:'old',version:2,status:'completed',created_at:'2026-12-14T00:00Z',finished_at:'2026-12-14T01:12Z',result:{collected:7,stored:0,updated:3,duplicates:4,pages:1}},
    {task_id:'other',id:'unrelated',status:'failed',message:'other-task-secret'},
    {task_id:'p',id:'run&new',version:3,status:'running',created_at:'2026-12-15T00:00Z'},
    {task_id:'p',adapter:{id:'dingtalk.attendance'},id:'wrong-domain',created_at:'2026-12-16T00:00Z'},
  ];
  const html = renderSyncWorkspace(data);
  assert.match(html,/data-action="collection-cancel" data-id="run&amp;new"/);
  assert.match(html,/data-action="collection-run" data-collection-id="p" disabled/);
  assert.match(html,/读 7 \/ 增 0 \/ 改 3 \/ 未变 4 \/ 批次 1/);
  assert.match(html,/最近成功<\/dt><dd>[^<]*09:12:00/);
  assert.doesNotMatch(html,/wrong-domain|other-task-secret|\d+%/);
  assert.equal(data.runs.items[0].id,'old');
  data.runs.items[2].status = 'failed';
  data.runs.items[2].message = '<img src=x>';
  const failed = renderSyncWorkspace(data);
  assert.match(failed,/失败<span>1<\/span>/);
  assert.match(failed,/&lt;img src=x&gt;/);
  assert.doesNotMatch(failed,/collection-cancel|<img/);
});

test('read only and stop-schedule-only users do not inherit editor, publisher, run or reset rights', () => {
  const data = fixture(task('r',true));
  data.permissions = operator(grant('read','tasks','r'));
  const html = renderSyncWorkspace(data);
  assert.match(html,/collection-database-progress/);
  assert.match(html,/collection-task-logs/);
  assert.doesNotMatch(html,/data-action="collection-(?:publish|database-copy|database-new|edit|run|schedule|archive|table-ddl)"|data-reset/);
  data.permissions.grants.push(grant('task.execute','tasks','r'));
  const stop = renderSyncWorkspace(data);
  assert.match(stop,/停用计划/);
  assert.doesNotMatch(stop,/data-action="collection-run"/);
});

test('watermark GET and explicit reset POST paths keep the selector in the query and do not invent counts', () => {
  assert.equal(databaseProgressPath('id/a?b&c'),'/v1/collection/tasks/progress?identifier=id%2Fa%3Fb%26c');
  assert.equal(databaseProgressPath('id/a?b&c',true),'/v1/collection/tasks/progress/reset?identifier=id%2Fa%3Fb%26c');
  assert.equal(databaseResultSummary({stored:0,duplicates:-1,pages:'1',raw_cursor:'hidden'}),'增 0');
  assert.equal(databaseResultSummary(null),'');
  assert.equal(databaseTime('invalid'),'—');
});

// Only model the shell nodes used by our event delegation; no browser or network is needed.
function shell() {
  const node = (dataset = {}) => ({dataset, classList:{toggle(){}},querySelectorAll:()=>[],focus(){},setAttribute(){}});
  const nodes = new Map();
  const get = selector => {
    if (!nodes.has(selector)) nodes.set(selector,node());
    return nodes.get(selector);
  };
  const rows = ['first','second'].map(syncRow => ({...node({syncRow}),querySelector:()=>node()}));
  const tabs = ['overview','mapping','runs','progress'].map(syncTab => node({syncTab}));
  const filters = ['source','mode','target'].map(syncFilter => node({syncFilter}));
  const host = {matches:()=>true,querySelectorAll:s => ({'[data-sync-row]':rows,'[data-sync-tab]':tabs,'[data-sync-filter]':filters}[s] || []),
    querySelector:s => s.includes('[aria-selected=') || s === '.sync-more[open]' ? null : get(s)};
  const click = (button, row=null) => host.onclick({target:{closest:s => s === 'button' ? button : row}});
  const search = value => { const field = get('[data-sync-search]'); field.value = value; field.oninput(); };
  return {host,get,rows,tabs,filters,click,search};
}

test('selection, keyboard tabs and remount re-evaluate permissions without leaking the previous task or user', () => {
  const data = fixture(task('first',true),task('second',true));
  data.permissions = operator(grant('read','tasks','*'),grant('source.use','databases','in'),grant('target.use','targets','out'),grant('task.edit','tasks','first'));
  const {host,get,rows,tabs,click,search} = shell();
  const tools = get('[data-sync-tools]');
  mountSyncWorkspace(host,data);
  click(null,rows[1]);
  assert.match(tools.innerHTML,/data-collection-id="second"/);
  assert.doesNotMatch(tools.innerHTML,/collection-edit|data-collection-id="first"/);
  click(null,rows[0]);
  assert.match(tools.innerHTML,/collection-edit" data-collection-id="first"/);
  host.onkeydown({key:'ArrowRight',preventDefault(){},target:{closest:s => s === '[data-sync-tab]' ? tabs[0] : null}});
  assert.equal(get('#sync-panel-mapping').hidden,false);
  assert.equal(get('#sync-panel-overview').hidden,true);
  search('ORDERSFIRST');
  data.permissions.grants.pop();
  mountSyncWorkspace(host,data);
  assert.doesNotMatch(tools.innerHTML,/collection-edit/);
  assert.match(get('[data-sync-detail]').innerHTML,/data-sync-tab="mapping"[^>]*aria-selected="true"/);
  assert.equal(get('[data-sync-search]').value,'ORDERSFIRST');
  data.permissions.username = 'someone-else';
  mountSyncWorkspace(host,data);
  assert.equal(get('[data-sync-search]').value,'');
});

test('1000-task view bounds DOM size, filters the entire domain, clears stale details and changes pages', () => {
  const items = Array.from({length:1000},(_,i) => task(String(i)));
  items[999].updated_at = '2026-12-14T00:00Z';
  items[740].draft.source.mode = 'full';
  const data = fixture(...items), html = renderSyncWorkspace(data);
  assert.equal(html.match(/data-sync-row=/g).length,50);
  assert.match(html,/data-sync-row="999" aria-selected="true"/);
  const {host,get,click,filters,search} = shell();
  mountSyncWorkspace(host,data);
  click({dataset:{syncPage:'1'}});
  assert.match(get('[data-sync-rows]').innerHTML,/data-sync-row="49" aria-selected="true"/);
  filters[1].value = 'full'; host.onchange({target:filters[1]});
  assert.match(get('[data-sync-rows]').innerHTML,/data-sync-row="740"/);
  assert.equal(get('[data-sync-total]').textContent,'1–1 / 1 项');
  click({dataset:{syncStatus:'published'}});
  assert.equal(get('[data-sync-tools]').hidden,true);
  assert.equal(get('[data-sync-detail]').innerHTML,'');
  click({dataset:{syncClear:''}});
  search('  Report855  ');
  assert.match(get('[data-sync-rows]').innerHTML,/data-sync-row="855" aria-selected="true"/);
  search('no-match');
  assert.match(get('[data-sync-rows]').innerHTML,/清除筛选/);
  assert.equal(get('[data-sync-tools]').innerHTML,'');
});

test('a newly saved draft keeps execution on the published version; filters never replace the checkpoint rows', () => {
  const edited = task('first',true);
  edited.updated_at = '2026-12-15T10:00Z';
  edited.releases[0].published_at = '2026-12-15T09:00Z';
  const data = fixture(edited,task('second',true));
  data.tasks.checkpoints = [{id:'c',revision:2,editor:{kind:'database.reader',values:{name:'未完成表'}}}];
  const html = renderSyncWorkspace(data);
  assert.match(html,/v3 · 新草稿/);
  assert.match(html,/执行 v3/);
  assert.match(html,/草稿<span>1<\/span>/);
  assert.match(html,/已发布<span>2<\/span>/);
  const {host,get,click} = shell();
  mountSyncWorkspace(host,data);
  get('tbody').innerHTML = 'checkpoint';
  click({dataset:{syncStatus:'draft'}});
  assert.equal(get('tbody').innerHTML,'checkpoint');
  assert.match(get('[data-sync-rows]').innerHTML,/data-sync-row="first"/);
  assert.doesNotMatch(get('[data-sync-rows]').innerHTML,/data-sync-row="second"/);
});
