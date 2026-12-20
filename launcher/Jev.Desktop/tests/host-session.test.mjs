import test from 'node:test';
import assert from 'node:assert/strict';
import {EventEmitter} from 'node:events';
import {resolve} from 'node:path';
import {DesktopHostSession} from '../src/host-session.mjs';
function fixture(options={}){
 const child=new EventEmitter();child.stdout=new EventEmitter();child.stderr=new EventEmitter();child.stdin=new EventEmitter();const calls=[];
 child.stdin.write=text=>calls.push(JSON.parse(text));child.stdin.end=()=>{child.ended=true;};
 const root=resolve('isolated');const host=new DesktopHostSession({executable:resolve('runtime.exe'),root,spawnProcess:()=>child,...options});
 const send=value=>child.stdout.emit('data',Buffer.from(JSON.stringify(value)+'\n'));
 send({id:0,ok:true,result:{root,host_protocol:1}});
 return {host,child,calls,send};
}
test('private handshake, single operation and close have matching request identity',async()=>{
 const f=fixture();await f.host.ready;
 const work=f.host.execute('start');assert.throws(()=>f.host.assertCanExit());await assert.rejects(f.host.execute('stop'));
 f.send({id:1,ok:true,result:{status:'running'}});assert.equal((await work).status,'running');
 const close=f.host.finish();f.send({id:2,ok:true,result:{closed:true}});await close;assert.equal(f.child.ended,true);
 f.child.emit('close',0);
});
test('timeout does not release write slot, kill helper, or send retry',async()=>{
 const f=fixture({timeoutMs:10});await f.host.ready;const work=f.host.execute('start');
 await assert.rejects(work,/超时/);assert.equal(f.host.busy,true);await assert.rejects(f.host.execute('start'));
 assert.equal(f.calls.length,1);f.send({id:1,ok:true,result:{status:'running'}});assert.equal(f.host.busy,false);f.child.emit('close',0);
});
test('arbitrary commands, payload paths and output error details are not exposed',async()=>{
 const f=fixture();await f.host.ready;await assert.rejects(f.host.execute('python',{}));await assert.rejects(f.host.execute('start',{root:'other'}));
 const work=f.host.execute('save-settings',{values:{},expected_revision:'x'});f.send({id:1,ok:false,error:'SyntheticPrivateSecret'});
 await assert.rejects(work,error=>!error.message.includes('SyntheticPrivateSecret'));f.child.emit('close',0);
});

test('corrupt host response cannot be revived by a subsequent hello or release exit early',async()=>{
 const f=fixture();await f.host.ready;const pending=f.host.execute('start');
 f.child.stdout.emit('data',Buffer.from('bad-json\n'));await assert.rejects(pending);
 assert.equal(f.child.ended,true);assert.throws(()=>f.host.assertCanExit());
 f.send({id:0,ok:true,result:{root:resolve('isolated'),host_protocol:1}});
 await assert.rejects(f.host.execute('start'));assert.equal(f.calls.length,1);
 f.child.emit('close',1);await f.host.finish();assert.equal(f.calls.length,1);
});
test('Windows root comparison is case insensitive but rejects relative hello roots',async()=>{
 const child=new EventEmitter();child.stdout=new EventEmitter();child.stderr=new EventEmitter();child.stdin=new EventEmitter();child.stdin.end=()=>{};
 const host=new DesktopHostSession({executable:resolve('runtime.exe'),root:resolve('isolated'),spawnProcess:()=>child});
 const rejection=assert.rejects(host.ready);
 child.stdout.emit('data',Buffer.from(JSON.stringify({id:0,ok:true,result:{root:'isolated',host_protocol:1}})+'\n'));
 await rejection;assert.throws(()=>host.assertCanExit());child.emit('close',1);
});

test('allowlisted stop-required error is actionable without exposing raw details',async()=>{
 const f=fixture();await f.host.ready;const work=f.host.execute('save-settings',{values:{JEV_HOST:'0.0.0.0'}});
 f.send({id:1,ok:false,error_code:'service_must_stop',error:'SyntheticSecret'});
 await assert.rejects(work,error=>error.message.includes('必须先停止服务')&&!error.message.includes('SyntheticSecret'));
 f.child.emit("close",0);
});

test('migration requires a payload and binds the saved revision without secrets',async()=>{
 const f=fixture();await f.host.ready;
 await assert.rejects(f.host.execute('data-external-migrate'));
 assert.equal(f.calls.length,0);
 const payload={confirm:true,expected_revision:'a'.repeat(64)};
 const work=f.host.execute('data-external-migrate',payload);
 assert.deepEqual(f.calls[0],{id:1,action:'data-external-migrate',payload});
 f.send({id:1,ok:true,result:{switched:true}});assert.equal((await work).switched,true);f.child.emit('close',0);
});
