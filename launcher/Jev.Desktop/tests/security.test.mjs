import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {desktopHandlers,requireLocalSender,localAsset,DESKTOP_DOCUMENT,SECURITY_PREFERENCES,CONTENT_SECURITY_POLICY} from '../src/security.mjs';
const mainFrame={url:DESKTOP_DOCUMENT};const contents={mainFrame,isDestroyed:()=>false};const event={sender:contents,senderFrame:mainFrame};
test('only the exact main frame and owned webContents may invoke local control',()=>{
 requireLocalSender(event,contents);
 for(const invalid of [{...event,sender:{}},{...event,senderFrame:{url:DESKTOP_DOCUMENT}},{sender:contents,senderFrame:{url:'https://example.com'}},null])assert.throws(()=>requireLocalSender(invalid,contents));
 assert.throws(()=>requireLocalSender(event,{...contents,isDestroyed:()=>true}));
});
test('asset mapping rejects remote URLs, queries, encoded traversal and arbitrary files',()=>{
 assert.equal(localAsset(DESKTOP_DOCUMENT),'index.html');
 for(const url of ['file:///C:/jev.env','jev-desktop://app/../jev.env','jev-desktop://app/%2e%2e/jev.env',DESKTOP_DOCUMENT+'?x=1',DESKTOP_DOCUMENT+'#unsafe','https://app/index.html'])assert.equal(localAsset(url),null);
});
test('renderer security is explicit and denies network, forms, frames and Node',()=>{
 assert.equal(SECURITY_PREFERENCES.contextIsolation,true);assert.equal(SECURITY_PREFERENCES.sandbox,true);
 assert.equal(SECURITY_PREFERENCES.nodeIntegration,false);assert.equal(SECURITY_PREFERENCES.webSecurity,true);
 assert.match(CONTENT_SECURITY_POLICY,/connect-src 'none'/);assert.match(CONTENT_SECURITY_POLICY,/form-action 'none'/);
});
test('capability handlers reject wrong sender before any reads or writes',async()=>{
 const calls=[];const handlers=desktopHandlers({contents:()=>contents,reads:{load:async action=>calls.push(action),invalidate:()=>calls.push('invalidate')},commands:{execute:async(...args)=>calls.push(args)}});
 assert.ok(!Object.hasOwn(handlers,'jev:execute'));assert.ok(!Object.keys(handlers).some(key=>/collection|mqtt/i.test(key)));
 await assert.rejects(handlers['jev:start']({...event,sender:{}}));assert.deepEqual(calls,[]);
 await handlers['jev:settings'](event);assert.deepEqual(calls,['settings']);
 calls.length=0;await handlers['jev:saveSettings'](event,{expected_revision:'revision',values:{}});
 assert.deepEqual(calls,['invalidate',['save-settings',{expected_revision:'revision',values:{}}],'invalidate']);
});
test('preload exposes only named operations and contains no business or filesystem access',()=>{
 const source=readFileSync(new URL('../src/preload.cjs',import.meta.url),'utf8');
 assert.doesNotMatch(source,/require\(['"](?:node:)?(?:fs|child_process|http)/);assert.doesNotMatch(source,/execute:\s*|invoke:\s*|collection|mqtt/);
 assert.match(source,/contextBridge.exposeInMainWorld\('jevDesktop'/);
});

test('legacy core maintenance has five distinct capabilities and no generic execution',async()=>{
 const calls=[];const handlers=desktopHandlers({contents:()=>contents,reads:{invalidate(){}},commands:{execute:async(...args)=>{calls.push(args);return {ok:true};}}});
 for(const [name,action,payload] of [['previewLegacyStorage','data-legacy-preview',undefined],['resumeLegacyStorage','data-legacy-resume',{id:'b'.repeat(32),confirm:true}],['retireLegacyStorage','data-legacy-retire',{fingerprint:'a'.repeat(64),confirm:true}],['previewLegacyRestore','data-legacy-restore-preview',{id:'b'.repeat(32)}],['restoreLegacyStorage','data-legacy-restore',{id:'b'.repeat(32),confirm:true}]]){
  await assert.rejects(handlers['jev:'+name]({...event,sender:{}},payload));
  await handlers['jev:'+name](event,payload);assert.deepEqual(calls.at(-1),[action,payload]);
 }
 assert.equal(calls.length,5);
});


test('migration alignment exposes only named trusted-renderer capabilities',async()=>{
 const calls=[];const handlers=desktopHandlers({contents:()=>contents,reads:{invalidate(){}},commands:{execute:async(...args)=>{calls.push(args);return {ok:true};}}});
 const pairs=[['previewLegacyAlignment','data-legacy-align-preview'],['alignLegacyStorage','data-legacy-align'],['previewLegacyUnalignment','data-legacy-unalign-preview'],['unalignLegacyStorage','data-legacy-unalign']];
 const payload={id:'b'.repeat(32),fingerprint:'a'.repeat(64),confirm:true};
 for(const [name,action] of pairs){await assert.rejects(handlers['jev:'+name]({...event,sender:{}},payload));await handlers['jev:'+name](event,payload);assert.deepEqual(calls.at(-1),[action,payload]);}
 assert.equal(calls.length,4);
});

test('settings renderer helper is an explicit local asset',()=>{assert.equal(localAsset('jev-desktop://app/settings-ui.js'),'settings-ui.js');});
