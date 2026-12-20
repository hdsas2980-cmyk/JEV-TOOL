import test from 'node:test';
import assert from 'node:assert/strict';
import {actionAllowed,allowedRoute,allowedModules,allows,canCreate,canUseDefinition,editorData,applyCollectionPermissions} from '../src/collection/permissions.js';
import {definitionFromForm,permissionRows,renderPrincipals,scopeValues} from '../src/collection/principal-model.js';
import {modules} from '../src/navigation.js';
const grant=(permission,kind,ids)=>({permission,kind,ids});
const access=(...grants)=>({role:'collection',owner:false,username:'collection:operator',grants});
const definition={source:{kind:'dingtalk.attendance',application_ref:'a'},sink:{connection_ref:'t'}};
const base={tasks:{items:[{id:'job',draft:definition,releases:[{version:1,definition}]}]},resources:{applications:[{id:'a',name:'A'},{id:'b',name:'B'}],targets:[{id:'t',name:'T'}]},runs:{items:[{id:'run',task_id:'job'}]}};
test('delegated routes never restore admin modules or account management',()=>{
 for(const current of ['sync','dingtalk']) {
  const session={role:'collection',domains:[current]};
  for(const module of Object.keys(modules))if(module!==current)assert.deepEqual(allowedRoute(session,{module,context:'overview'}),{module:current,context:'tasks'});
  assert.equal(allowedRoute(session,{module:current,context:'runs'}).context,'runs');
  assert.equal(allowedRoute(session,{module:current,context:'principals'}).context,'tasks');
  assert.deepEqual(allowedModules(session,modules).map(([key])=>key),[current]);
 }
 assert.equal(allowedRoute({role:'admin'},{module:'integration',context:'tasks'}).module,'integration');
 assert.deepEqual(allowedModules({role:'collection',domains:[]},modules),[]);
});
test('missing permission metadata does not expose controls',()=>{
 assert.equal(allows(null,'task.execute','tasks','job'),false);
 assert.equal(actionAllowed(base,'collection-new'),false);
 assert.equal(actionAllowed({...base,permissions:access()},'collection-unknown'),false);
});
test('operation object and kind are independent',()=>{
 const p=access(grant('task.execute','tasks',['job']));
 assert.equal(allows(p,'task.execute','tasks','job'),true);
 for(const [permission,kind,id] of [['task.publish','tasks','job'],['task.execute','tasks','other'],['source.use','applications','job']])assert.equal(allows(p,permission,kind,id),false);
 assert.equal(canCreate(p),false);
 assert.equal(canCreate(access(grant('task.edit','tasks',['*']))),true);
});
test('execute requires both credential references',()=>{
 const rights=[grant('task.execute','tasks',['job']),grant('source.use','applications',['a'])];
 assert.equal(actionAllowed({...base,permissions:access(...rights)},'collection-run',{collectionId:'job'}),false);
 rights.push(grant('target.use','targets',['t']));
 assert.equal(actionAllowed({...base,permissions:access(...rights)},'collection-run',{collectionId:'job'}),true);
 assert.equal(actionAllowed({...base,permissions:access(...rights)},'collection-publish',{collectionId:'job'}),false);
 assert.equal(canUseDefinition(access(...rights),{...definition,sink:{connection_ref:'other'}}),false);
});
test('stop schedule and cancellation do not need source-use permission',()=>{
 const data={...base,permissions:access(grant('task.execute','tasks',['job'])),tasks:{items:[{...base.tasks.items[0],schedule_enabled:true}]}};
 assert.equal(actionAllowed(data,'collection-schedule',{collectionId:'job'}),true);
 assert.equal(actionAllowed(data,'collection-cancel',{id:'run'}),true);
});
test('owner-only features not exposed even with broad grants',()=>{
 const data={...base,permissions:access(grant('task.edit','tasks',['*']))};
 for(const action of ['collection-principal-new','collection-principal-edit','collection-principal-archive','collection-legacy-import','collection-legacy-handover','collection-credential-audit'])assert.equal(actionAllowed(data,action),false);
});
test('source lists in editor use granted credential scope and do not mutate data',()=>{
 const data={...base,permissions:access(grant('source.use','applications',['a']))};
 const filtered=editorData(data);assert.deepEqual(filtered.resources.applications.map(v=>v.id),['a']);assert.deepEqual(filtered.resources.targets,[]);assert.equal(base.resources.applications.length,2);
});
test('checkpoint controls require actual owner and edit capability',()=>{
 const data={...base,permissions:access(grant('task.edit','tasks',['*'])),tasks:{items:[],checkpoints:[{id:'draft',owner:'collection:other',editor:{}}]}};
 assert.equal(actionAllowed(data,'collection-checkpoint-edit',{collectionId:'draft'}),false);
 data.tasks.checkpoints[0].owner='collection:operator';assert.equal(actionAllowed(data,'collection-checkpoint-edit',{collectionId:'draft'}),true);
});
test('DOM action application hides and disables forbidden buttons',()=>{
 const nodes=[{dataset:{action:'collection-new'}},{dataset:{action:'collection-archives'}}];
 applyCollectionPermissions({querySelectorAll:()=>nodes},{permissions:access()});
 assert.equal(nodes[0].hidden,true);assert.equal(nodes[0].disabled,true);assert.equal(nodes[1].hidden,false);
});
test('principal rendering escapes labels, no password or hash',()=>{
 const html=renderPrincipals({principals:{items:[{id:'a',username:'collection:a',name:'<script>x</script>',grants:[],version:1,enabled:false,password_hash:'secret-hash'}],audit:[]}});
 assert.ok(html.includes('&lt;script&gt;'));assert.ok(!html.includes('<script>'));assert.ok(!html.includes('secret-hash'));assert.ok(html.includes('停用'));
});
test('scope options preserve previously granted archived/missing ids',()=>{
 assert.ok(scopeValues(base,'tasks',['archived-id']).some(v=>v.id==='archived-id'));
 assert.ok(!scopeValues(base,'tasks',['*']).some(v=>v.id==='*'));
});
function form(patch={}) {
 const fields={name:{value:'Operator'},enabled:{checked:false},password:{value:''},password_confirmation:{value:''}};
 for(let i=0;i<permissionRows.length;i++){fields['mode-'+i]={value:'none'};fields['scope-'+i]={selectedOptions:[]};}
 Object.assign(fields,patch);fields.namedItem=name=>fields[name];return {elements:fields};
}
test('new account form defaults to disabled no grants and edit omits empty password',()=>{
 assert.deepEqual(definitionFromForm(form()),{name:'Operator',enabled:false,grants:[]});
});
test('selected empty scope fails rather than silently grants all',()=>{
 assert.throws(()=>definitionFromForm(form({'mode-0':{value:'selected'}})),/选择对象/);
 assert.deepEqual(definitionFromForm(form({'mode-0':{value:'all'}})).grants,[grant('read','tasks',['*'])]);
});
for(const password of ['short','onlylowercase1!','UPPERCASE1!','NoNumbers!','NoSymbols123'])test('weak principal password rejected '+password,()=>{
 assert.throws(()=>definitionFromForm(form({password:{value:password},password_confirmation:{value:password}})),/密码须/);
});
test('strong password confirmation required',()=>{
 assert.throws(()=>definitionFromForm(form({password:{value:'SyntheticAa1!'},password_confirmation:{value:'other'}})),/不一致/);
 assert.equal(definitionFromForm(form({password:{value:'SyntheticAa1!'},password_confirmation:{value:'SyntheticAa1!'}})).password,'SyntheticAa1!');
});

test('session recovery checks real service health before delegated route redirect',async()=>{
 const {readFile}=await import('node:fs/promises');
 const source=await readFile(new URL('../src/main.js',import.meta.url),'utf8');
 const bootstrap=source.slice(source.indexOf('(async function bootstrap()'));
 const redirect=bootstrap.indexOf('navigation.navigate(permitted');
 assert.ok(bootstrap.indexOf('await api.status()')>0);
 assert.ok(bootstrap.indexOf('await api.status()')<redirect);
 assert.ok(bootstrap.indexOf('updateConnectionIndicator()')<redirect);
});

test('owner-only account and gateway navigation is hidden for delegated accounts',()=>{
 const links=[{},{}]; const root={querySelectorAll:selector=>selector==='[data-collection-owner-only]'?links:[]};
 applyCollectionPermissions(root,{permissions:access()});assert.ok(links.every(link=>link.hidden));
 applyCollectionPermissions(root,{permissions:{owner:true}});assert.ok(links.every(link=>!link.hidden));
});
