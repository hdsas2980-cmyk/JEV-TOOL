import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {icon} from '../src/ui.js';
import {login,getSession,request,clearAuthentication} from '../src/api.js';
const authenticated={authenticated:true,role:'admin',access_token:'synthetic-jwt',csrf_token:'synthetic-csrf'};
const response=payload=>new Response(JSON.stringify(payload),{status:200});
test('login verifies cookie independently of Bearer and reload restores from cookie',async()=>{
 const old=globalThis.fetch;const calls=[];
 try {
  globalThis.fetch=async(path,options)=>{calls.push(path);assert.equal(options.credentials,'same-origin');assert.equal(options.headers.has('Authorization'),false);assert.equal('cookieOnly' in options,false);return response(authenticated);};
  await login('admin','synthetic');assert.deepEqual(calls,['/v1/auth/login','/v1/workspace/session']);
  await getSession(); // Even with a valid in-memory token, do not mask a lost cookie.
  clearAuthentication();assert.equal((await getSession()).authenticated,true);
  globalThis.fetch=async(_path,options)=>{assert.equal(options.headers.get('Authorization'),'Bearer synthetic-jwt');return response({});};await request('/private');
 } finally {clearAuthentication();globalThis.fetch=old;}
});
test('blocked cookie cannot produce a false successful login or retain credentials',async()=>{
 const old=globalThis.fetch;
 try {
  globalThis.fetch=async()=>response(authenticated);await login('admin','synthetic');
  globalThis.fetch=async(path,options)=>{if(path==='/v1/workspace/session'){assert.equal(options.headers.has('Authorization'),false);return response({authenticated:false});}return response(authenticated);};
  await assert.rejects(login('admin','synthetic'),{code:'session_cookie_unavailable'});
  globalThis.fetch=async(_path,options)=>{assert.equal(options.headers.has('Authorization'),false);assert.equal(options.headers.has('X-JEV-CSRF'),false);return response({});};await request('/private');
 } finally {clearAuthentication();globalThis.fetch=old;}
});
test('cookie from another concurrent login does not authenticate the submitted account',async()=>{
 const old=globalThis.fetch;
 try {
  globalThis.fetch=async path=>response(path==='/v1/auth/login'?authenticated:{...authenticated,access_token:'other-jwt'});
  await assert.rejects(login('admin','synthetic'),{code:'session_cookie_unavailable'});
 } finally {clearAuthentication();globalThis.fetch=old;}
});
test('login eye uses shared Lucide icons with accessible toggling and hidden reset',()=>{
 assert.match(icon('eye'),/<svg/);assert.notEqual(icon('eye'),icon('eyeOff'));assert.notEqual(icon('eye'),icon('list'));
 const source=readFileSync(new URL('../src/auth-dialog.js',import.meta.url),'utf8');
 assert.match(source,/import \{icon\} from '.\/ui.js'/);assert.match(source,/icon\(fields.revealed \? 'eyeOff' : 'eye'/);
 assert.match(source,/'aria-label': fields.revealed \? '隐藏密码' : '显示密码'/);assert.match(source,/aria-pressed/);assert.match(source,/fields.revealed = false/);
 assert.doesNotMatch(source,/>显示<\/button>/);
});
