import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {parseRoute, routeHash} from '../src/navigation.js';
const code = path => readFileSync(new URL(path, import.meta.url), 'utf8');
test('initial HTML hides shell before any JavaScript executes', () => {
  assert.match(code('../index.html'), /id="app"[^>]+hidden/);
  assert.match(code('../src/styles.css'), /\[hidden\]\s*\{\s*display: none !important/);
});
test('safe canonical return routes preserve task, version and editor, strip external redirects', () => {
  for (const hash of ['#integration/tasks','#execution/records?task=abc&version=3','#gateway/apis?edit=new']) assert.equal(routeHash(parseRoute(hash)), hash);
  for (const hash of ['https://evil.test','//evil.test','#javascript:alert(1)','#login?returnTo=https://evil.test']) assert.equal(routeHash(parseRoute(hash)), '#home/overview');
  assert.equal(routeHash(parseRoute('#integration/tasks?access_token=secret&redirect=//evil.test')), '#integration/tasks');
});
test('authentication gate disposes private views and preserves existing navigation', () => {
  const main=code('../src/main.js');
  assert.match(main,/gatewayMountSequence\+\+/); assert.match(main,/showAuthenticationGate\(false, message\)/);
  assert.match(main,/if \(!state.session.authenticated\) \{ openLogin\(\); return; \}/);
  assert.match(main,/await logout\(\); openLogin\(\)/);
  assert.match(main,/if \(!state.session.authenticated\) return;/);
  assert.doesNotMatch(code('../src/auth-dialog.js'), /localStorage|sessionStorage|location.href/);
});
test('401 resets credentials once; 403 and invalid login do not cause expiry loops; stale 401 cannot clear fresh login', async () => {
  const {request,login,getSession,clearAuthentication}=await import('../src/api.js');
  const oldFetch=globalThis.fetch, oldWindow=globalThis.window; let events=0;
  globalThis.window={dispatchEvent:event=>{assert.equal(event.type,'jev:authentication-required');events++;}};
  const response=(status,payload)=>new Response(JSON.stringify(payload),{status});
  const authenticated={authenticated:true,role:'admin',access_token:'test',csrf_token:'test-csrf'};
  try {
    globalThis.fetch=async()=>response(200,authenticated); await login('admin','synthetic');
    globalThis.fetch=async()=>response(403,{message:'forbidden'}); await assert.rejects(request('/private'),{status:403});assert.equal(events,0);
    globalThis.fetch=async()=>response(401,{message:'bad password'});await assert.rejects(login('admin','wrong'));assert.equal(events,0);
    let release; globalThis.fetch=()=>new Promise(resolve=>{release=resolve;});const stale=request('/private');
    globalThis.fetch=async()=>response(200,{...authenticated,access_token:'new'});await login('admin','synthetic');
    release(response(401,{}));await assert.rejects(stale);assert.equal(events,0);
    globalThis.fetch=async()=>response(401,{});await assert.rejects(request('/private'));assert.equal(events,1);
    await assert.rejects(request('/private'));assert.equal(events,1);
    globalThis.fetch=async()=>response(200,authenticated);await login('admin','synthetic');
    globalThis.fetch=async()=>response(200,{authenticated:false});await getSession();assert.equal(events,2);
    globalThis.fetch=async(_url,opts)=>{assert.equal(opts.headers.has('Authorization'),false);assert.equal(opts.headers.has('X-JEV-CSRF'),false);return response(200,{});};await request('/public');
  } finally {clearAuthentication();globalThis.fetch=oldFetch;globalThis.window=oldWindow;}
});

test('a late session refresh cannot resurrect logged-out credentials', async () => {
  const {getSession,clearAuthentication,request}=await import('../src/api.js');
  const oldFetch=globalThis.fetch;
  try {
    let release; globalThis.fetch=()=>new Promise(resolve=>{release=resolve;});
    const pending=getSession();clearAuthentication();
    release(new Response(JSON.stringify({authenticated:true,access_token:'stale'}),{status:200}));
    assert.equal((await pending).authenticated,false);
    globalThis.fetch=async(_url,opts)=>{assert.equal(opts.headers.has('Authorization'),false);return new Response('{}',{status:200});};await request('/public');
  } finally {clearAuthentication();globalThis.fetch=oldFetch;}
});

test('GUI storage guidance matches durable collection and configuration ownership',()=>{
 const xaml=code('../../launcher/Jev.Launcher/MainWindow.xaml');
 assert.doesNotMatch(xaml,/cache.db（采集缓存）|连接配置与Web端共用/);
 assert.match(xaml,/JEV_SC.db 或指定采集数据库/);
 assert.match(xaml,/数据库连接由本机控制台管理/);
});
