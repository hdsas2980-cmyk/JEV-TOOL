import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync,existsSync} from 'node:fs';
import {runInNewContext} from 'node:vm';
import {connectionIdentityChanged,connectionUsageText} from '../src/connection-model.js';
import {apiDocs,apiAudience,executeTokenExample} from '../src/api-docs.js';
import {modules} from '../src/navigation.js';
const main=readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
const editor=readFileSync(new URL('../src/connection-editor.js',import.meta.url),'utf8');

test('identity changes include source host port database and target account; rename does not',()=>{
 const source={connection_revision:'v',server:'old',port:1433,database:'DB'};
 for(const patch of [{server:'new'},{port:1544},{database:'New'}])assert.equal(connectionIdentityChanged('source',source,{...source,...patch}),true);
 assert.equal(connectionIdentityChanged('source',source,{...source,name:'renamed',port:'1433'}),false);
 const target={connection_revision:'v',system:'kingdee',base_url:'http://host/K3Cloud',account_id:'a'};
 assert.equal(connectionIdentityChanged('target',target,{...target,base_url:target.base_url+'/'}),false);
 assert.equal(connectionIdentityChanged('target',target,{...target,account_id:'b'}),true);
});
test('usage feedback identifies both task references and unresolved command',()=>{
 assert.match(connectionUsageText({references:[{id:'t',name:'采购',enabled:true}],unresolved_commands:[{command_id:'cmd-1'}]}),/采购.*启用[\s\S]*cmd-1/);
});
function lifecycle({confirmed=true,canDelete=true,action='delete',error=null}={}){
 const calls=[],button={disabled:false,dataset:{connectionKind:'source',connectionId:'src',connectionAction:action}};
 const context={reloadCurrentPage:()=>async()=>calls.push('reload'),
  api:{integration:{connection:async()=>({id:'src',name:'Source',connection_revision:'r1'}),connectionUsage:async()=>({can_delete:canDelete}),deleteConnection:async(...args)=>{calls.push(['delete',...args]);if(error)throw Error(error);}}},
  confirmAction:async()=>confirmed,connectionUsageText:()=>'',openConnectionEditor:(...args)=>calls.push(['open',...args]),toast:(...args)=>calls.push(['toast',...args])};
 runInNewContext(main.slice(main.indexOf('async function connectionAction('),main.indexOf('function renderSourceList(')),context);
 return {calls,button,run:()=>context.connectionAction(button)};
}
test('cancel or referenced connection never sends DELETE; acceptance sends read revision',async()=>{
 for(const options of [{confirmed:false},{canDelete:false}]){const x=lifecycle(options);await x.run();assert.ok(!x.calls.some(c=>c[0]==='delete'));assert.equal(x.button.disabled,false);}
 const x=lifecycle();await x.run();assert.deepEqual(x.calls[0],['delete','source','src','r1']);assert.ok(x.calls.includes('reload'));
});
test('delete conflict does not fake success or refresh; view is distinct from edit',async()=>{
 const x=lifecycle({error:'已变化'});await x.run();assert.ok(!x.calls.includes('reload'));assert.ok(x.calls.some(c=>c[0]==='toast'&&c[1]==='已变化'));
 for(const action of ['view','edit']){const y=lifecycle({action});await y.run();assert.equal(y.calls[0][4].readOnly,action==='view');}
 assert.match(editor,/if\(viewOnly\)return/);
 assert.match(editor,/confirm_rebind:rebind/);
 assert.match(editor,/expected_revision:original.connection_revision/);
});
test('retired attendance has no menu, API documentation or executable form',()=>{
 assert.equal(modules.attendance,undefined);
 assert.equal(apiDocs.attendance,undefined);
 assert.doesNotMatch(main,/renderAttendanceSync|renderAttendanceStatus|api\.attendance/);
});

test('retired attendance renderer helpers are absent from shipped sources',()=>{
 assert.equal(existsSync(new URL('../src/attendance-model.js',import.meta.url)),false);
 assert.doesNotMatch(main,/attendance-model|轮询真实 job|实时轮询：/);
});

test('retired attendance routes cannot be invoked by the token debugger',async()=>{
 await assert.rejects(executeTokenExample('/v1/nx/attendance/sync-jobs/old',{method:'GET'},'synthetic',()=>{throw Error('must not fetch');},'http://localhost'),/只允许本站/);
});
