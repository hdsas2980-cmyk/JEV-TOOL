import {bindDialogEscape} from '../src/dialog-exit.js';
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {modules, normalizeRoute, parseRoute, routeHash, parentRoute, routeLabel, createNavigation, createReadCoalescer} from '../src/navigation.js';

function browser(hash='#home', initial=null){
  const listeners=new Map();let cursor=0;const entries=[{url:hash,state:initial}];
  const win={location:{hash},crypto:{randomUUID:()=> 'session-test'},addEventListener:(name,fn)=>{if(!listeners.has(name))listeners.set(name,new Set());listeners.get(name).add(fn);},removeEventListener:(name,fn)=>listeners.get(name)?.delete(fn)};
  const emit=name=>[...(listeners.get(name)||[])].forEach(fn=>fn());
  win.history={get state(){return entries[cursor].state;},get length(){return entries.length;},scrollRestoration:'auto',
    replaceState(state,_,url){entries[cursor]={state:structuredClone(state),url};win.location.hash=url;},
    pushState(state,_,url){entries.splice(cursor+1);entries.push({state:structuredClone(state),url});cursor++;win.location.hash=url;},
    go(delta){const next=cursor+delta;if(next<0||next>=entries.length)return;cursor=next;win.location.hash=entries[cursor].url;emit('popstate');emit('hashchange');},
    back(){this.go(-1);},forward(){this.go(1);},
  };
  win.manualHash=url=>{entries.splice(cursor+1);entries.push({state:null,url});cursor++;win.location.hash=url;emit('hashchange');};
  return win;
}
for(const [module,definition] of Object.entries(modules))for(const [context,label] of definition.nav){
  test(`route round-trip: ${definition.title}/${label}`,()=>{
    const route={module,context};assert.deepEqual(parseRoute(routeHash(route)),route);assert.equal(routeLabel(route),label);
    if(module!=='home')assert.notEqual(routeHash(parentRoute(route)),routeHash(route));
  });
}
test('legacy aliases, invalid route and prototype keys normalize safely',()=>{
  assert.deepEqual(parseRoute(''),{module:'home',context:'overview'});
  assert.deepEqual(parseRoute('#print'),{module:'system',context:'security'});
  assert.deepEqual(parseRoute('#interfaces'),{module:'system',context:'security'});
  for(const hash of ['#missing/bad','#__proto__','#constructor'])assert.equal(parseRoute(hash).module,'home');
  assert.deepEqual(parseRoute('#execution'),{module:'home',context:'overview'});
});
test('retired workbench has no route alias or task parameters', () => {
  for (const route of ['#execution/tasks','#execution/records?task=t','#execution/evidence?task=t']) {
    assert.equal(routeHash(parseRoute(route)), '#home/overview');
  }
  assert.equal(routeHash(parseRoute('#integration/records?task=t&version=4')), '#integration/records?task=t');
});
test('task identity survives refresh without leaking unrelated params',()=>{
  const route={module:'integration',context:'records',task:'物料/1?x&y'};
  assert.deepEqual(parseRoute(routeHash(route)),route);
  assert.deepEqual(parseRoute('#system/settings?password=secret&task=ignored&version=-1'),{module:'system',context:'security'});
  assert.deepEqual(normalizeRoute({...route,context:'tasks'}),{module:'integration',context:'tasks'});
});
test('gateway editor supports durable route and direct-link return fallback',()=>{
  assert.deepEqual(parseRoute('#gateway/apis?edit=new'),{module:'gateway',context:'apis',editor:'new'});
  assert.deepEqual(parentRoute(parseRoute('#gateway/apis?edit=api-1')),{module:'gateway',context:'apis'});
  const win=browser('#integration/records?task=t');const nav=createNavigation({window:win});nav.back();assert.equal(win.location.hash,'#integration/tasks');
});
test('enter records, back and forward restore exact task, origin and scroll',()=>{
  const win=browser();let view={scroll:[[0,380]]};let renders=0;
  const nav=createNavigation({window:win,capture:()=>view,onChange:()=>renders++});
  nav.navigate({module:'integration',context:'tasks'});
  nav.navigate({module:'integration',context:'records',task:'t-1'});
  assert.equal(routeLabel(nav.parent),'任务列表');
  view={scroll:[[0,0]]};nav.back();assert.equal(nav.route.context,'tasks');assert.equal(nav.view.scroll[0][1],380);
  win.history.forward();assert.equal(nav.route.task,'t-1');assert.equal(renders,4);
});
test('same route does not refetch or append duplicate history',()=>{
  const win=browser('#integration/tasks');let calls=0;const nav=createNavigation({window:win,onChange:()=>calls++});
  assert.equal(nav.navigate({module:'integration',context:'tasks'}),false);assert.equal(calls,0);assert.equal(win.history.length,1);
});
test('dirty cancel preserves address, content and both history directions',()=>{
  const win=browser();let dirty=false;const nav=createNavigation({window:win,canLeave:()=>!dirty});nav.navigate({module:'system',context:'security'});
  dirty=true;assert.equal(nav.navigate({module:'integration'}),false);nav.back();assert.equal(win.location.hash,'#system/security');assert.equal(nav.route.module,'system');
  dirty=false;nav.back();assert.equal(nav.route.module,'home');win.history.forward();assert.equal(nav.route.context,'security');
});
test('browser Back closes top modal before changing the underlying route',()=>{
  const win=browser();let modal=true;const nav=createNavigation({window:win,consumeOverlay:()=>{if(!modal)return false;modal=false;return true;}});
  nav.navigate({module:'integration',context:'records',task:'t'});win.history.back();assert.equal(modal,false);assert.equal(nav.route.context,'records');assert.equal(win.location.hash,'#integration/records?task=t');
  win.history.back();assert.equal(nav.route.module,'home');
});
test('busy modal blocks navigation without losing history entry',()=>{
  const win=browser();let busy=true;const nav=createNavigation({window:win,consumeOverlay:()=>busy});nav.navigate({module:'gateway'});
  win.history.back();win.history.back();assert.equal(win.location.hash,'#gateway/apis');busy=false;win.history.back();assert.equal(win.location.hash,'#home/overview');
});
test('manual hash navigation is normalized, reversible and guarded',()=>{
  const win=browser();let allowed=true;const nav=createNavigation({window:win,canLeave:()=>allowed});
  win.manualHash('#integration/tasks');assert.equal(nav.route.context,'tasks');allowed=false;win.manualHash('#gateway');assert.equal(win.location.hash,'#integration/tasks');
  allowed=true;nav.back();assert.equal(nav.route.module,'home');
});
test('reload retains the existing origin and return destination',()=>{
  const win=browser();const first=createNavigation({window:win});first.navigate({module:'integration',context:'tasks'});first.navigate({module:'integration',context:'records',task:'record'});first.dispose();
  const reloaded=createNavigation({window:win});assert.equal(reloaded.route.task,'record');assert.equal(reloaded.parent.context,'tasks');reloaded.back();assert.equal(reloaded.route.context,'tasks');
});
test('gateway filters, page and selected ids return with list; draft SQL is not serialized',()=>{
  const win=browser('#gateway/apis');const nav=createNavigation({window:win,capture:()=>({gateway:{search:'inventory',page:3,group:'g1',selected:['a']}})});
  nav.navigate({module:'gateway',context:'apis',editor:'a'});assert.equal(nav.view.gateway.search,'inventory');nav.back();assert.equal(nav.view.gateway.page,3);assert.equal(win.location.hash,'#gateway/apis');assert.doesNotMatch(JSON.stringify(win.history.state),/sql|password|token/);
});
test('closing command verification cancels its read-only query',()=>{
  const code=readFileSync(new URL('../src/command-recovery.js',import.meta.url),'utf8');
  assert.match(code,/返回执行记录/);assert.match(code,/queryController\?\.abort\(\)/);assert.match(code,/signal: queryController.signal/);assert.doesNotMatch(code,/triggerTask|releaseCommand|external-executions|\.dispatch\(/);
});
test('full page login cannot be canceled to expose the workspace',()=>{
  const code=readFileSync(new URL('../src/auth-dialog.js',import.meta.url),'utf8');
  assert.match(code,/createElement\('section'\)/);assert.doesNotMatch(code,/data-login-cancel|showModal/);
  assert.match(code,/querySelector\('#app'\).hidden = !authenticated/);
});
test('connection readback is scoped to the open epoch and dirty close is explicit',()=>{
  const code=readFileSync(new URL('../src/connection-editor.js',import.meta.url),'utf8');assert.match(code,/token===epoch&&dialog.open/);assert.match(code,/放弃连接修改/);assert.match(code,/busy&&operation==='save'/);assert.match(code,/if\(!active\(\)\)return/);
});
test('task editing can exit during loading and abandon only unsaved local changes',()=>{
  const code=readFileSync(new URL('../src/task-editor.js',import.meta.url),'utf8');assert.match(code,/取消并返回任务列表/);assert.match(code,/data-action="discard-local"/);assert.match(code,/已保存草稿和已发布任务均不改变/);assert.match(code,/const loaded=id/);
});

function escapeHarness({busy=false,nested=false,consumed=false}={}){let handler,closed=0,canceled=0;const dialog={open:true,inert:false,addEventListener:(name,fn)=>{if(name==='keydown')handler=fn;},dispatchEvent:()=>{canceled++;return !busy;},close:()=>closed++};bindDialogEscape(dialog);const event={key:'Escape',defaultPrevented:consumed,target:{closest:()=>nested?{}:dialog},preventDefault(){this.defaultPrevented=true;},stopPropagation(){}};handler(event);return {closed,canceled,event};}
test('Escape closes a clean modal through its cancel contract',()=>{assert.equal(escapeHarness().closed,1);});
test('Escape respects busy, dirty and nested modal ownership',()=>{assert.equal(escapeHarness({busy:true}).closed,0);assert.equal(escapeHarness({nested:true}).canceled,0);assert.equal(escapeHarness({consumed:true}).canceled,0);});

test('rapid Back then another menu queues the newer intent until history settles',async()=>{
  const win=browser();const immediate=win.history.back.bind(win.history);let release;win.history.back=()=>{release=immediate;};
  const nav=createNavigation({window:win});nav.navigate({module:'collection',context:'tasks'});nav.navigate({module:'collection',context:'runs'});
  nav.back();nav.navigate({module:'integration',context:'tasks'});assert.equal(nav.route.context,'runs');release();await Promise.resolve();assert.equal(nav.route.module,'integration');assert.equal(nav.route.context,'tasks');
});

test('long lists remain scrollable below the persistent return strip',()=>{const css=readFileSync(new URL('../src/styles.css',import.meta.url),'utf8');assert.match(css,/\.content-area \{ flex:1 1 auto; min-height:0; height:auto; overflow:auto;/);});

 test('collection keeps five menus and an accessible admin child route',()=>{
 assert.deepEqual(modules.collection.nav.map(([key])=>key),['sources','targets','tasks','runs','apis']);
 assert.deepEqual(parseRoute('#collection/principals'),{module:'collection',context:'principals'});
 assert.equal(routeLabel({module:'collection',context:'principals'}),'采集账户');
 assert.deepEqual(parentRoute({module:'collection',context:'principals'}),{module:'collection',context:'sources'});
 for(const alias of ['applications','databases'])assert.equal(parseRoute('#collection/'+alias).context,'sources');
 const win=browser('#collection/sources');const nav=createNavigation({window:win});
 nav.navigate({module:'collection',context:'principals'});assert.equal(nav.route.context,'principals');
 nav.back();assert.equal(nav.route.context,'sources');
 });


test('LAN HTTP navigation initializes and restores deep links without randomUUID',()=>{
  const win=browser('#integration/tasks');
  win.crypto={getRandomValues:bytes=>bytes.fill(37)};
  const nav=createNavigation({window:win});
  assert.equal(nav.route.module,'integration');
  assert.match(win.history.state.session,/^[0-9a-f-]{36}$/);
  assert.equal(win.location.hash,'#integration/tasks');
});

 test('gateway SQL and module directory have distinct durable routes',()=>{
 assert.equal(routeLabel({module:'gateway',context:'apis'}),'接口管理');
 assert.equal(routeLabel({module:'gateway',context:'modules'}),'接口总览');
 assert.deepEqual(parseRoute('#gateway'),{module:'gateway',context:'apis'});
 assert.deepEqual(parseRoute('#gateway/sources'),{module:'gateway',context:'sources'});
 assert.equal(routeLabel({module:'gateway',context:'sources'}),'数据源');
 assert.deepEqual(parentRoute({module:'gateway',context:'sources'}),{module:'gateway',context:'apis'});
 assert.deepEqual(parseRoute('#gateway/modules'),{module:'gateway',context:'modules'});
 assert.equal(routeHash({module:'gateway',context:'modules'}),'#gateway/modules');
 assert.deepEqual(normalizeRoute({module:'gateway',context:'modules',editor:'new'}),{module:'gateway',context:'modules'});
 });


test('a third-level leaf has a durable hash and a breadcrumb label', () => {
  const old = modules.gateway.nav;
  try {
    modules.gateway.nav = [...old, ['branch', '分组', [['nested', '三级页面']]]];
    assert.deepEqual(parseRoute('#gateway/nested'), {module:'gateway', context:'nested'});
    assert.equal(routeLabel({module:'gateway', context:'nested'}), '三级页面');
    assert.equal(routeHash({module:'gateway', context:'nested'}), '#gateway/nested');
    assert.deepEqual(parseRoute('#gateway/branch'), {module:'gateway', context:'apis'});
  } finally {
    modules.gateway.nav = old;
  }
});

test('Back and Forward restore each visit to a list, not the most recent visit globally', () => {
  const win=browser('#gateway/apis');
  let view={gateway:{search:'first',page:3},scroll:[[0,90]]};
  const nav=createNavigation({window:win,capture:()=>view});
  nav.navigate({module:'gateway',context:'modules'});
  view={gateway:{moduleSearch:'module'},scroll:[[0,40]]};
  nav.navigate({module:'gateway',context:'apis'});
  view={gateway:{search:'second',page:2},scroll:[[0,150]]};
  nav.back();
  view=nav.view;
  nav.back();
  assert.equal(nav.view.gateway.search,'first');
  assert.equal(nav.view.gateway.page,3);
  assert.deepEqual(nav.view.scroll,[[0,90]]);
  view=nav.view;
  win.history.forward();
  view=nav.view;
  win.history.forward();
  assert.equal(nav.view.gateway.search,'second');
  assert.equal(nav.view.gateway.page,2);
});

test('an interrupted read does not replace the last scroll checkpoint', () => {
  const win=browser('#integration/tasks');
  let view={scroll:[[12,340]]};
  const nav=createNavigation({window:win,capture:()=>view});
  nav.navigate({module:'integration',context:'logs',task:'task-1'});
  view=undefined;
  nav.back();
  assert.deepEqual(nav.view.scroll,[[12,340]]);
  nav.navigate({module:'ocr',context:'templates'});
  nav.back();
  assert.deepEqual(nav.view.scroll,[[12,340]]);
});

test('same-route pending reads coalesce but cleared or settled reads do not', async () => {
  const reads = createReadCoalescer();
  let release;
  const first = reads.run('list', () => new Promise(resolve => {release=resolve;}));
  const duplicate = reads.run('list', () => assert.fail('duplicate pending read'));
  assert.equal(first, duplicate);
  await Promise.resolve();
  reads.clear();
  let finish;
  const next = reads.run('list', () => new Promise(resolve => {finish=resolve;}));
  release('old');
  assert.equal(await first, 'old');
  assert.equal(reads.run('list', () => assert.fail('old completion removed a newer read')), next);
  finish('new');
  assert.equal(await next, 'new');
  assert.equal(await reads.run('list', () => 'fresh'), 'fresh');
  await assert.rejects(reads.run('list', () => {throw Error('read failed');}), /read failed/);
  assert.equal(await reads.run('list', () => 'retry'), 'retry');
});

test('service navigation keeps endpoint documentation last and integration journey ordered',()=>{
  assert.deepEqual(modules.integration.nav.map(([key])=>key),['sources','targets','tasks','logs','overview']);
  assert.deepEqual(modules.integration.nav.map(([,label])=>label),['来源链接','目标链接','任务列表','任务日志','接口说明']);
  assert.deepEqual(modules.collection.nav.map(([key])=>key),['sources','targets','tasks','runs','apis']);
  assert.equal(modules.collection.nav.at(-1)[1],'接口说明');
  assert.equal(modules.ocr.nav.at(-1)[1],'接口说明');
});
