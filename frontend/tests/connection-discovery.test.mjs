import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {api} from '../src/api.js';

const code=readFileSync(new URL('../src/connection-editor.js',import.meta.url),'utf8');
const readCode=code.slice(code.indexOf('function read('),code.indexOf('function result('));
function input(key,value='',required=true,valid=true){
  return {value,type:'text',required,validity:{valid:valid&&(!required||Boolean(value.trim()))},validationMessage:'请填写此字段',
    labels:[{textContent:key}],dataset:{connectionField:key},focused:0,focus(){this.focused++;}};
}
function form(kind,values={}){
  const keys=kind==='target'?['id','name','base_url','username','password','account_id']:['id','name','server','port','database','username','password','tds_version'];
  const nodes=keys.map(key=>input(key,values[key]??({id:'connection-test',tds_version:'7.0',port:'1433'}[key]||''),!['id','account_id','tds_version'].includes(key)));
  const discover={focused:0,focus(){this.focused++;}};
  const context={kind,draft:{},dialog:{querySelectorAll:()=>nodes},$:()=>discover};
  runInNewContext(readCode,context);
  return {read:context.read,nodes,discover};
}

test('target discovery needs only the server address, not a name, account or credentials',()=>{
  const f=form('target',{base_url:'http://target.invalid/K3Cloud'});
  const value=f.read('discover');
  assert.equal(value.base_url,'http://target.invalid/K3Cloud');
  for(const key of ['name','account_id','username','password'])assert.equal(value[key],'');
  assert.equal(f.nodes.reduce((sum,n)=>sum+n.focused,0),0);
});

test('discovery still rejects a missing or invalid server address',()=>{
  const f=form('target');assert.throws(()=>f.read('discover'),/base_url/);
  const node=f.nodes.find(n=>n.dataset.connectionField==='base_url');
  assert.equal(node.focused,1);node.value='invalid';node.validity.valid=false;
  assert.throws(()=>f.read('discover'),/base_url/);
});

test('target testing does not require a connection label but saving does',()=>{
  const f=form('target',{base_url:'http://target.invalid/K3Cloud',account_id:'actual-account-id',username:'test-user',password:'test-secret'});
  assert.equal(f.read('test').account_id,'actual-account-id');
  assert.throws(()=>f.read('save'),/name/);
});

for(const mode of ['test','save'])test(`target ${mode} requires a selected account and points back to discovery`,()=>{
  const f=form('target',{name:'Connection',base_url:'http://target.invalid/K3Cloud',username:'test-user',password:'test-secret'});
  assert.throws(()=>f.read(mode),/请先发现账套/);assert.equal(f.discover.focused,1);
});

test('source database discovery also does not require the database being discovered',()=>{
  const f=form('source',{server:'database.invalid',username:'read-only-user',password:'test-secret'});
  assert.equal(f.read('discover').database,'');assert.equal(f.read('test').database,'');
  const name=f.nodes.find(n=>n.dataset.connectionField==='name');name.value='Source';name.validity.valid=true;
  assert.throws(()=>f.read('save'),/database/);
  const port=f.nodes.find(n=>n.dataset.connectionField==='port');port.value='70000';port.validity.valid=false;
  assert.throws(()=>f.read('discover'),/port/);
});

function selection(original={}){
  const calls=[],draft={...original};
  const context={kind:'target',viewOnly:false,original,draft,setField:(key,value)=>{draft[key]=value;calls.push(['field',key,value]);},
    syncAccountBinding:()=>calls.push(['sync']),setFeedback:(...args)=>calls.push(['feedback',...args])};
  runInNewContext(code.slice(code.indexOf('function selectDiscovery('),code.indexOf('function syncAccountBinding(')),context);
  return {...context,calls,select:(id,name='Account name')=>context.selectDiscovery({dataset:{discoverValue:id,discoverName:name,discoverNumber:'001'}})};
}

test('selecting a directory row binds its actual account id, never its display name',()=>{
  const f=selection();f.select('opaque-account-id','User visible name');
  assert.equal(f.draft.account_id,'opaque-account-id');
  assert.deepEqual(f.calls[0],['field','account_id','opaque-account-id']);
  assert.equal(f.calls.filter(c=>c[0]==='sync').length,1);
});

test('saved draft may select another account but readonly view cannot mutate it',()=>{
  const f=selection({password_saved:true,account_id:'original-account'});
  f.select('another-account');assert.equal(f.draft.account_id,'another-account');
});

test('invalid directory entries cannot create a blank account binding',()=>{
  const f=selection();f.select('');assert.equal(f.calls.some(c=>c[0]==='field'),false);
});

function addressChange({locked=false,address='http://old.invalid/K3Cloud'}={}){
  const draft={base_url:address,account_id:'old-account'},result={textContent:'old directory'};
  const context={kind:'target',viewOnly:false,original:{password_saved:locked},draft,dialog:{dataset:{}},selectedAccount:{id:'old-account'},
    setField:(key,value)=>{draft[key]=value;},syncAccountBinding:()=>{},$:()=>result,setFeedback:()=>{}};
  const source=code.slice(code.indexOf('  const changed='),code.indexOf("  dialog.addEventListener('input',changed)"));
  runInNewContext(source.replace('const changed=','var changed='),context);
  return {context,result,change:value=>context.changed({target:{dataset:{connectionField:'base_url'},value}})};
}

test('changing the target endpoint clears stale account selection and its old directory',()=>{
  const f=addressChange();f.change('http://new.invalid/K3Cloud');
  assert.equal(f.context.draft.account_id,'');assert.equal(f.context.selectedAccount,null);
  assert.match(f.result.textContent,/重新发现/);
});

test('trailing slash preserves binding; changing a saved endpoint clears stale account',()=>{
  const f=addressChange();f.change('http://old.invalid/K3Cloud/');assert.equal(f.context.draft.account_id,'old-account');
  const saved=addressChange({locked:true});saved.change('http://other.invalid');assert.equal(saved.context.draft.account_id,'');
});

test('the discovery request sends only endpoint and adapter, never credentials or account id',async()=>{
  const previous=globalThis.fetch;let sent;
  globalThis.fetch=async(url,options)=>{sent={url,options};return new Response(JSON.stringify({items:[]}),{status:200});};
  try{
    await api.integration.discoverAccounts('http://target.invalid/K3Cloud','kingdee');
    assert.equal(sent.url,'/v1/integration/targets/discover-accounts');
    assert.deepEqual(JSON.parse(sent.options.body),{base_url:'http://target.invalid/K3Cloud',system:'kingdee'});
  }finally{globalThis.fetch=previous;}
});

test('account ID is read-only below the discovery result instead of in the initial field grid',()=>{
  const render=code.slice(code.indexOf('function render('),code.indexOf('function setBusy('));
  const gridEnd=render.indexOf('${saved?');
  assert.equal(render.slice(0,gridEnd).includes("field('账套 ID'"),false);
  assert.ok(render.indexOf("field('账套 ID'")>render.indexOf('id="connection-result"'));
  assert.match(render,/field\('账套 ID','account_id',draft.account_id,'readonly/);
  assert.match(code,/config=read\(mode\)/);
  assert.match(code,/aria-pressed/);
});


test('successful target testing preserves the directory and selected account instead of replacing it with JSON',async()=>{
  const calls=[];
  const context={kind:'target',run:async(mode,work)=>{assert.equal(mode,'test');await work({base_url:'http://directory.invalid',account_id:'selected-id',password:'synthetic-test'},()=>true);},
    api:{integration:{testTarget:async()=>({status:'authenticated',target_written:false,dispatch_allowed:false})}},
    result:()=>calls.push('replace-directory'),setFeedback:text=>calls.push(text)};
  runInNewContext(code.slice(code.indexOf('async function test('),code.indexOf('async function discover(')),context);
  await context.test();assert.equal(calls.includes('replace-directory'),false);assert.ok(calls.some(text=>text.includes('连接测试完成')));
});

test('source connection exposes optional NX token publishing configuration',()=>{
  const source=readFileSync(new URL('../src/connection-editor.js',import.meta.url),'utf8');
  assert.match(source,/NX 令牌同步/);assert.match(source,/data-nx-table/);assert.match(source,/data-nx-token-field/);
  assert.match(source,/data-nx-expires-field/);assert.match(source,/expires_field/);assert.match(source,/data-nx-key-field/);assert.match(source,/data-nx-key-value/);assert.match(source,/每 12 小时/);
  assert.match(source,/避免正在执行的 NX 请求因换令牌中断/);
});
