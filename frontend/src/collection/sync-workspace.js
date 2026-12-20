import {esc} from '../editor-model.js';
import {applyActionIcons, icon, searchField} from '../ui.js';
import {actionAllowed, applyCollectionPermissions} from './permissions.js';
import {renderCheckpoints} from './checkpoint-model.js';
import {databaseResultSummary, databaseTime} from './database-model.js';
import {scheduleLabel} from './schedule.js';

const PAGE_SIZE = 50;
const statuses = {all:'全部', active:'运行中', failed:'失败', draft:'草稿', published:'已发布'};
const tabs = {overview:'概览', mapping:'字段映射', runs:'最近执行', progress:'水位与批次'};
const runLabels = {queued:'排队中', running:'执行中', cancelling:'停止中', completed:'已完成', cancelled:'已停止', failed:'失败', interrupted:'中断待核对'};
const modes = {full:'全量', incremental:'增量'};
const activeRun = run => ['queued','running','cancelling'].includes(run?.status);
const failedRun = run => ['failed','interrupted'].includes(run?.status);
const time = value => Date.parse(value) || 0;
const byNewest = (a,b) => time(b?.created_at) - time(a?.created_at);
const names = items => new Map((items || []).map(r => [r.id, r.name || r.id]));
const stateByRoot = new WeakMap();
const byName = new Intl.Collator('zh-CN', {numeric:true});

function direction(definition, sources, targets) {
  const {source, sink} = definition;
  const from = sources.get(source.connection_ref) || source.connection_ref || '未选来源';
  const to = targets.get(sink?.connection_ref) || sink?.connection_ref || '未选目标';
  const input = source.query ? 'SQL 查询' : [source.namespace, source.table].filter(Boolean).join('.');
  return {from, to, input, output:sink?.table || '未选表'};
}

// Only index display fields. Do not search or render SQL, parameters, credentials or cursor values.
function workspaceModel(data) {
  const sources = names(data.resources?.databases), targets = names(data.resources?.targets);
  const history = new Map();
  for (const run of data.runs?.items || []) {
    if (run.adapter?.id && run.adapter.id !== 'database.reader') continue;
    if (!history.has(run.task_id)) history.set(run.task_id, []);
    history.get(run.task_id).push(run);
  }
  const rows = (data.tasks?.items || []).filter(t => !t.archived && t.draft?.source?.kind === 'database.reader').map(task => {
    const {draft, id} = task, release = task.releases?.at(-1);
    const runs = (history.get(id) || []).sort(byNewest), last = runs[0];
    const route = direction(draft, sources, targets);
    const mode = modes[draft.source.mode] || '—';
    const error = data.tasks.schedule?.errors?.[id];
    const savedAfterRelease = release?.published_at && time(task.updated_at) > time(release.published_at);
    const flags = {all:true, active:activeRun(last), failed:failedRun(last) || !!error,
      draft:!release || !!savedAfterRelease, published:!!release};
    const keywords = [id, draft.name, ...Object.values(route), mode, draft.source.connection_ref, draft.sink?.connection_ref];
    return {id, task, release, runs, last, error, route, mode, flags, search:keywords.join(' ').toLowerCase()};
  });
  rows.sort((a,b) => time(b.task.updated_at) - time(a.task.updated_at));
  return {data, sources, targets, rows, adapter:data.adapters?.items?.find(a => a.id === 'database.reader')};
}

function initialState() {
  return {query:'', status:'all', source:'', target:'', mode:'', sort:'updated', desc:true,
    advanced:false, selected:null, tab:'overview', page:0, scroll:0, left:0};
}

function viewFor(model, state) {
  const query = state.query.trim().toLowerCase();
  const filtered = model.rows.filter(({search,task:{draft}}) => search.includes(query)
    && (!state.source || draft.source.connection_ref === state.source)
    && (!state.target || draft.sink?.connection_ref === state.target)
    && (!state.mode || draft.source.mode === state.mode));
  const counts = Object.fromEntries(Object.keys(statuses).map(key => [key,filtered.filter(r => r.flags[key]).length]));
  const matches = filtered.filter(r => r.flags[state.status]);
  if (state.sort === 'name') {
    matches.sort((a,b) => (state.desc ? -1 : 1) * byName.compare(a.task.draft.name,b.task.draft.name));
  } else if (state.sort === 'run') {
    matches.sort((a,b) => (state.desc ? 1 : -1) * byNewest(a.last, b.last));
  } else if (!state.desc) matches.reverse();
  const index = matches.findIndex(r => r.id === state.selected);
  const pages = Math.max(1, Math.ceil(matches.length / PAGE_SIZE));
  state.page = index < 0 ? Math.min(state.page, pages - 1) : Math.floor(index / PAGE_SIZE);
  const start = state.page * PAGE_SIZE;
  const rows = matches.slice(start, start + PAGE_SIZE);
  const selected = matches[index] || rows[0];
  state.selected = selected?.id ?? null;
  return {rows, selected, counts, pages, total:matches.length};
}

function action(data, key, text, taskId, {runId, style='text', disabled=false} = {}) {
  const name = `collection-${key}`;
  if (!actionAllowed(data, name, {collectionId:taskId, id:runId})) return '';
  return `<button type="button" class="button ${style}" data-action="${name}"${taskId ? ` data-collection-id="${esc(taskId)}"` : ''}${runId ? ` data-id="${esc(runId)}"` : ''}${disabled ? ' disabled' : ''}>${esc(text)}</button>`;
}

function selectedTools({data, adapter}, row) {
  if (!row) return '';
  const {id, task, release, last} = row;
  const command = (key, text) => action(data, key, text, id);
  const scheduled = release?.definition?.execution?.invocation === 'schedule';
  const secondary = [release && command('database-copy','复制为新任务'),
    task.draft.sink?.table_schema && command('table-ddl','目标结构'), command('archive','归档')].filter(Boolean).join('');
  return `<strong title="${esc(task.draft.name)}">${esc(task.draft.name)}</strong>
    ${command('edit','编辑')}${adapter?.can_publish ? command('publish',`发布草稿 r${task.draft_revision}`) : ''}
    ${scheduled ? command('schedule', task.schedule_enabled ? '停用计划' : '启用计划') : ''}
    ${release ? action(data,'run',`执行 v${release.version}`,id,{disabled:activeRun(last)}) : ''}
    ${['queued','running'].includes(last?.status) ? action(data,'cancel','停止',null,{runId:last.id}) : ''}
    ${command('task-logs','查看记录')}
    ${secondary ? `<details class="sync-more"><summary>更多</summary><div>${secondary}</div></details>` : ''}`;
}

function badge(run) {
  if (!run) return '<span class="sync-result">暂无记录</span>';
  const tone = activeRun(run) ? 'active' : failedRun(run) ? 'failed' : run.status === 'completed' ? 'done' : 'idle';
  return `<span class="sync-result" data-tone="${tone}">${esc(runLabels[run.status] || run.status)}</span>`;
}

function lines(first, second) {
  return `<span class="sync-line" title="${esc(first)}">${esc(first)}</span><small class="sync-line" title="${esc(second)}">${esc(second)}</small>`;
}
function taskRows(model, view) {
  if (!view.rows.length) return `<tr><td colspan="5" class="sync-empty">${model.rows.length
    ? '没有匹配的同步任务。<button type="button" class="button text" data-sync-clear>清除筛选</button>'
    : '暂无同步任务。新建任务前请先确认来源和目标连接。'}</td></tr>`;
  return view.rows.map(row => {
    const {id, task, route, release, last, error, mode} = row;
    const selected = row === view.selected;
    const result = error || last?.message || databaseResultSummary(last?.result);
    const when = last ? databaseTime(last.created_at) : '';
    const version = release ? `v${release.version}${row.flags.draft ? ' · 新草稿' : ''}` : '未发布';
    const execution = release?.definition?.execution;
    const plan = execution?.invocation === 'schedule' ? (task.schedule_enabled ? '计划已启用' : '计划未启用') : '手动 / 接口';
    return `<tr data-sync-row="${esc(id)}" aria-selected="${selected}">
      <td><button type="button" class="sync-name" tabindex="${selected ? 0 : -1}" title="${esc(task.draft.name)}">${esc(task.draft.name)}</button>
        <small class="sync-line">${esc(databaseTime(task.updated_at))}</small></td>
      <td>${lines(`${route.from} → ${route.to}`, `${route.input} → ${route.output}`)}</td>
      <td>${lines(mode,task.draft.source.query ? 'SQL 查询' : '表读取')}</td>
      <td>${lines(version, release ? plan : `草稿 r${task.draft_revision}`)}</td>
      <td>${badge(last)}${error ? '<span class="sync-error">计划异常</span>' : ''}
        <small class="sync-line" title="${esc([when,result].filter(Boolean).join(' · '))}">${esc(result || when || '—')}</small></td>
    </tr>`;
  }).join('');
}

function facts(items) {
  return `<dl class="sync-facts">${items.map(([label, value]) => `<div><dt>${label}</dt><dd>${esc(value ?? '—')}</dd></div>`).join('')}</dl>`;
}
function overview(model, row) {
  const {task, release, last, runs, error} = row, draft = task.draft;
  const live = release?.definition?.source ? release.definition : null;
  const route = direction(live || draft, model.sources, model.targets);
  const success = runs.find(r => r.status === 'completed');
  const execution = live?.execution;
  const plan = execution?.invocation === 'schedule' ? (task.schedule_enabled ? '已启用' : '未启用') : '手动 / 接口';
  const warning = [error, failedRun(last) && last.message].filter(Boolean).map(text => `<p class="sync-error">${esc(text)}</p>`).join('');
  return warning + facts([
    ['任务标识',task.id], ['草稿',`r${task.draft_revision} · ${scheduleLabel(draft.execution)}`],
    ['已发布',release ? `v${release.version} · ${databaseTime(release.published_at)}` : '未发布'],
    [live ? '执行来源' : '草稿来源',`${route.from} / ${route.input}`], [live ? '写入目标' : '草稿目标',`${route.to} / ${route.output}`],
    ['启动方式',!live ? '发布后可执行' : execution?.invocation === 'schedule' ? `${scheduleLabel(execution)} · ${plan}` : plan],
    ['最近执行',last ? `v${last.version} · ${databaseTime(last.created_at)}` : '暂无记录'],
    ['最近成功',databaseTime(success?.finished_at)], ['下次计划',task.schedule_enabled ? databaseTime(model.data.tasks.schedule?.next_due?.[row.id]) : '—'],
  ]);
}
function mapping({task}) {
  const columns = task.draft.sink?.table_schema?.columns || [];
  if (!columns.length) return '<p>草稿尚未配置目标字段。</p>';
  return `<table class="sync-grid"><thead><tr><th>草稿来源字段</th><th>目标字段</th><th>目标类型</th><th>约束与转换</th></tr></thead><tbody>${columns.map(c => {
    const rules = [c.unique_key && '唯一键', c.nullable ? '可空' : '非空', c.default_enabled && '已设默认值', c.conversion === 'coerce' ? '显式转换' : '严格匹配'];
    return `<tr><td>${esc(c.source_field)}</td><td>${esc(c.name)}</td><td>${esc(c.type)}${c.max_length ? `(${esc(c.max_length)})` : ''}</td><td>${rules.filter(Boolean).join(' / ')}</td></tr>`;
  }).join('')}</tbody></table>`;
}
function recent({runs}) {
  if (!runs.length) return '<p>暂无执行记录。保存草稿和发布都不会自动执行。</p>';
  return `<table class="sync-grid"><thead><tr><th>提交时间（北京时间）</th><th>版本 / 运行标识</th><th>状态</th><th>结果或原因</th></tr></thead>
    <tbody>${runs.slice(0,10).map(run => `<tr><td>${databaseTime(run.created_at)}</td><td>v${esc(run.version)} / ${esc(run.id)}</td><td>${badge(run)}</td><td>${esc(databaseResultSummary(run.result) || run.message || '—')}</td></tr>`).join('')}</tbody></table>`;
}
function progress({data}, {id, task, release}) {
  const source = release?.definition?.source || task.draft.source;
  const incremental = source.mode === 'incremental';
  return facts([['配置',release ? `执行版本 v${release.version}` : `草稿 r${task.draft_revision}`],
    ['每批记录',source.batch_size], ['分页唯一键',source.key_fields?.join(' + ')],
    ['增量游标',incremental ? source.cursor_fields?.join(' + ') : '全量按键合并，不删除目标记录'],
    ['UTC 偏移',source.naive_utc_offset_minutes != null ? `${source.naive_utc_offset_minutes} 分钟` : '—']]) +
    action(data,'database-progress','查看进度与水位',id,{style:'secondary'});
}

function details(model, row, tab) {
  if (!row) return '';
  const panels = {overview:overview(model,row), mapping:mapping(row), runs:recent(row), progress:progress(model,row)};
  return `<div class="sync-tabs" role="tablist" aria-label="同步任务详情">${Object.entries(tabs).map(([key,label]) =>
    `<button type="button" role="tab" id="sync-tab-${key}" data-sync-tab="${key}" aria-controls="sync-panel-${key}" aria-selected="${tab === key}" tabindex="${tab === key ? 0 : -1}">${label}</button>`).join('')}</div>
    ${Object.entries(panels).map(([key,html]) => `<div class="sync-body" role="tabpanel" id="sync-panel-${key}" aria-labelledby="sync-tab-${key}" tabindex="0"${tab === key ? '' : ' hidden'}>${html}</div>`).join('')}`;
}
function filterSelect(key, label, options) {
  return `<select data-sync-filter="${key}" aria-label="${label}"><option value="">全部${label}</option>${[...options].map(([id,name]) => `<option value="${esc(id)}">${esc(name)}</option>`).join('')}</select>`;
}
function pageText(view, state) {
  if (!view.total) return '0 项';
  const start = state.page * PAGE_SIZE;
  return `${start + 1}–${start + view.rows.length} / ${view.total} 项`;
}

export function renderSyncWorkspace(data = {}) {
  const model = workspaceModel(data), state = initialState(), view = viewFor(model,state);
  const checkpoints = (data.tasks?.checkpoints || []).filter(c => c.editor?.kind === 'database.reader');
  const serviceError = data.tasks?.schedule?.errors?._service;
  return `<section class="page collection-page jev-controls sync-workspace" data-sync-workspace>
    <header class="sync-heading"><h1>同步任务</h1>
      ${searchField({label:'搜索同步任务',placeholder:'搜索任务、连接或表名',data:'sync-search'})}
      ${action(data,'archives','已归档',null,{style:'secondary'})}
      <button type="button" class="button secondary" data-action="refresh">刷新</button>
      ${action(data,'database-new','新建任务',null,{style:'primary',disabled:!model.adapter?.can_create})}
    </header>
    ${serviceError ? `<div class="sync-error" role="alert">计划服务：${esc(serviceError)}</div>` : ''}
    ${checkpoints.length ? `<details class="sync-checkpoints"${model.rows.length ? '' : ' open'}><summary>未完成配置（${checkpoints.length}）</summary>${renderCheckpoints(checkpoints)}</details>` : ''}
    <div class="sync-controls"><div class="sync-status" role="group" aria-label="任务状态">${Object.entries(statuses).map(([key,label]) =>
      `<button type="button" data-sync-status="${key}" aria-pressed="${key === 'all'}">${label}<span>${view.counts[key]}</span></button>`).join('')}</div>
      <button type="button" class="button text" data-sync-advanced aria-expanded="false" aria-controls="sync-filters">${icon('settings',15)}高级筛选</button>
    </div>
    <div id="sync-filters" class="sync-filters" hidden>${filterSelect('source','来源连接',model.sources)}${filterSelect('target','目标连接',model.targets)}${filterSelect('mode','同步模式',Object.entries(modes))}
      <button type="button" class="button text" data-sync-clear>清除筛选</button></div>
    <div class="sync-console">
      <div class="sync-tools" role="group" aria-label="选中任务操作" data-sync-tools${view.selected ? '' : ' hidden'}>${selectedTools(model,view.selected)}</div>
      <div class="sync-list" data-sync-list><table class="sync-grid" aria-label="同步任务列表">
        <thead><tr><th aria-sort="descending"><button type="button" data-sync-sort="name">任务名称</button><button type="button" data-sync-sort="updated" aria-label="按修改时间排序">修改时间</button></th>
          <th>来源 → 目标</th><th>模式</th><th>发布 / 计划</th><th aria-sort="none"><button type="button" data-sync-sort="run">最近执行</button></th></tr></thead>
        <tbody data-sync-rows>${taskRows(model,view)}</tbody></table></div>
      <div class="sync-paging"><span>时间均为北京时间</span><span data-sync-total role="status">${pageText(view,state)}</span>
        <button type="button" data-sync-page="-1" aria-label="上一页" disabled>${icon('back',16)}</button>
        <button type="button" data-sync-page="1" aria-label="下一页"${view.pages === 1 ? ' disabled' : ''}>${icon('arrow',16)}</button>
      </div>
      <section class="sync-detail" data-sync-detail aria-label="选中任务详情"${view.selected ? '' : ' hidden'}>${details(model,view.selected,state.tab)}</section>
    </div>
  </section>`;
}

// Keep only UI preferences in memory for a shell refresh. Never retain the previous task projection.
export function mountSyncWorkspace(root, data = {}) {
  const host = root.matches?.('[data-sync-workspace]') ? root : root.querySelector('[data-sync-workspace]');
  if (!host) return;
  const find = selector => host.querySelector(selector), all = selector => host.querySelectorAll(selector);
  const model = workspaceModel(data);
  const principal = JSON.stringify([data.domain, data.permissions?.username, data.permissions?.role, data.permissions?.owner]);
  const previous = stateByRoot.get(root);
  const state = previous?.principal === principal ? previous.state : initialState();
  stateByRoot.set(root,{principal,state});
  const list = find('[data-sync-list]'), search = find('[data-sync-search]');
  const tools = find('[data-sync-tools]'), detail = find('[data-sync-detail]');
  let view;

  function redrawSelection() {
    tools.hidden = detail.hidden = !view.selected;
    tools.innerHTML = selectedTools(model,view.selected);
    detail.innerHTML = details(model,view.selected,state.tab);
    for (const area of [tools,detail]) {
      applyCollectionPermissions(area,data);
      applyActionIcons(area);
    }
  }
  function updateControls() {
    for (const button of all('[data-sync-status]')) {
      const key = button.dataset.syncStatus;
      button.setAttribute('aria-pressed',key === state.status);
      button.querySelector('span').textContent = view.counts[key];
    }
    for (const header of all('[data-sync-list] [aria-sort]')) header.setAttribute('aria-sort','none');
    for (const button of all('[data-sync-sort]')) {
      const current = state.sort === button.dataset.syncSort;
      button.dataset.direction = current ? (state.desc ? 'descending' : 'ascending') : 'none';
      if (current) button.closest('th').setAttribute('aria-sort',button.dataset.direction);
    }
    find('[data-sync-total]').textContent = pageText(view,state);
    find('[data-sync-page="-1"]').disabled = state.page === 0;
    find('[data-sync-page="1"]').disabled = state.page + 1 === view.pages;
    find('[data-sync-advanced]').setAttribute('aria-expanded',state.advanced);
    find('[data-sync-advanced]').classList.toggle('has-filter',!!(state.source || state.target || state.mode));
    find('#sync-filters').hidden = !state.advanced;
  }
  function redraw({restore=false} = {}) {
    const before = view?.selected;
    const previousId = state.selected;
    view = viewFor(model,state);
    find('[data-sync-rows]').innerHTML = taskRows(model,view);
    if (restore || before !== view.selected) redrawSelection();
    updateControls();
    list.scrollTop = restore ? state.scroll : 0;
    list.scrollLeft = state.left;
    if (state.selected && (!restore || state.selected !== previousId)) revealSelected();
  }
  function revealSelected(focus=false) {
    const name = find('[data-sync-row][aria-selected="true"] .sync-name');
    if (!name) return;
    if (focus) name.focus({preventScroll:true});
    name.closest('tr').scrollIntoView?.({block:'nearest',inline:'nearest'});
  }
  function select(row, focus=false) {
    const next = view.rows.find(item => item.id === row.dataset.syncRow);
    if (!next) return;
    if (next !== view.selected) {
      view.selected = next;
      state.selected = next.id;
      for (const item of all('[data-sync-row]')) {
        item.setAttribute('aria-selected',item === row);
        item.querySelector('.sync-name').tabIndex = item === row ? 0 : -1;
      }
      redrawSelection();
    }
    if (focus) revealSelected(true);
  }
  function selectTab(button) {
    state.tab = button.dataset.syncTab;
    for (const tab of all('[data-sync-tab]')) {
      tab.setAttribute('aria-selected',tab === button);
      tab.tabIndex = tab === button ? 0 : -1;
      find(`#sync-panel-${tab.dataset.syncTab}`).hidden = tab !== button;
    }
    button.focus({preventScroll:true});
  }
  function restoreInputs() {
    search.value = state.query;
    for (const select of all('[data-sync-filter]')) {
      const key = select.dataset.syncFilter;
      select.value = state[key];
      if (!select.value) state[key] = select.value = '';
    }
  }
  restoreInputs();
  if (state === previous?.state) redraw({restore:true});
  else { view = viewFor(model,state); updateControls(); }
  if (state.returnFocus) {
    state.returnFocus = false;
    find('[data-action="refresh"]').focus({preventScroll:true});
  }
  list.onscroll = () => { state.scroll = list.scrollTop; state.left = list.scrollLeft; };
  search.oninput = () => { state.query = search.value; state.page = 0; redraw(); };
  host.onchange = event => {
    const key = event.target.dataset.syncFilter;
    if (key) { state[key] = event.target.value; state.page = 0; redraw(); }
  };
  host.onclick = event => {
    const target = event.target, button = target.closest('button'), keys = button?.dataset || {};
    const more = find('.sync-more[open]');
    if (more && (!more.contains(target) || button)) more.open = false;
    if (keys.action === 'refresh') state.returnFocus = true;
    if (keys.action) return; // Shell owns collection actions, navigation and confirmation.
    const row = target.closest('[data-sync-row]');
    if (row) return select(row,true);
    if (keys.syncTab) return selectTab(button);
    if ('syncAdvanced' in keys) { state.advanced = !state.advanced; return updateControls(); }
    if ('syncClear' in keys) {
      Object.assign(state,{query:'', status:'all', source:'', target:'', mode:'', page:0});
      restoreInputs(); search.focus();
    } else if (keys.syncStatus) {
      state.status = keys.syncStatus; state.page = 0;
    } else if (keys.syncSort) {
      state.desc = state.sort === keys.syncSort ? !state.desc : keys.syncSort !== 'name';
      state.sort = keys.syncSort;
    } else if (keys.syncPage) {
      state.page += Number(keys.syncPage); state.selected = null;
    } else return;
    redraw();
  };
  host.onkeydown = event => {
    const row = event.target.closest('[data-sync-row]'), tab = event.target.closest('[data-sync-tab]');
    if (event.key === 'Escape' && find('.sync-more[open]')) {
      const more = find('.sync-more[open]'); more.open = false; more.querySelector('summary').focus(); return;
    }
    if (!row && !tab) return;
    const items = [...all(row ? '[data-sync-row]' : '[data-sync-tab]')];
    const index = items.indexOf(row || tab);
    const destinations = {Home:0, End:items.length-1, [row ? 'ArrowUp' : 'ArrowLeft']:index-1, [row ? 'ArrowDown' : 'ArrowRight']:index+1};
    if (!Object.hasOwn(destinations,event.key)) return;
    event.preventDefault();
    const next = items[destinations[event.key]];
    if (!next) return;
    if (row) select(next,true);
    else selectTab(next);
  };
}
