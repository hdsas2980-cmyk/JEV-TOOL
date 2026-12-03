import test from 'node:test';
import assert from 'node:assert/strict';
import {mkdtemp,mkdir,writeFile,rm,symlink} from 'node:fs/promises';
import {join} from 'node:path';
import {tmpdir} from 'node:os';
import {createHash} from 'node:crypto';
import {argumentsFor,resolveInstallation,checkedPath} from '../src/installation.mjs';
const hash=value=>createHash('sha256').update(value).digest('hex');
async function installation(t,modern=true){
 const root=await mkdtemp(join(tmpdir(),'jev-desktop-安装-'));t.after(()=>rm(root,{recursive:true,force:true}));
 const release='release-20261203-test',store=join(root,modern?'.installation':'store'),payload=join(modern?join(root,'app'):join(store,'releases'),release,'payload');
 const data=modern?join(root,'data'):join(store,'profiles','installed','data');
 for(const path of [store,data,join(payload,'Runtime')])await mkdir(path,{recursive:true});
 await writeFile(join(data,'jev.env'),'JEV_PORT=8766\n');if(modern)await writeFile(join(store,'installation.json'),JSON.stringify({format:'jev-installation-v2'}));
 const executable=join(payload,'Jev.Launcher.exe'),entry=join(root,'Jev.Launcher.exe'),controller=join(payload,'Runtime','jev-runtime.exe'),manifest=join(payload,'..','manifest.json');
 for(const path of [executable,entry,controller])await writeFile(path,'synthetic-executable');
 const text=JSON.stringify({release_id:release,content_hash:'c'.repeat(64)});await writeFile(manifest,text);
 const config={format:'jev-service-console-v1',store,controller,controller_sha256:hash('synthetic-executable'),controller_manifest:manifest,controller_manifest_sha256:hash(text),user_launcher:entry,installed_instance:{profile:'installed',release_id:release,content_hash:'c'.repeat(64),data_root:data}};
 const path=join(root,'launcher.settings.json');const save=()=>writeFile(path,JSON.stringify(config));await save();
 return {root,data,path,config,save,executable,entry};
}
test('packaged argv never accepts fixture, arbitrary arguments or multiple roots',()=>{
 for(const argv of [['--fixture'],['--dev-root','x'],['--smoke-report','x'],['--startup','--startup'],['--config'],['--unknown']])assert.throws(()=>argumentsFor(argv,{packaged:true}));
 for(const argv of [['--fixture','--startup'],['--dev-root','x','--config','y'],['--smoke-report','x']])assert.throws(()=>argumentsFor(argv,{packaged:false}));
 assert.equal(argumentsFor(['--startup','--config','配置.json'],{packaged:true}).startup,true);
});
for(const modern of [true,false])test(`pinned ${modern?'modern':'legacy'} installation accepts non-ASCII paths without version selection`,async t=>{
 const f=await installation(t,modern);const result=await resolveInstallation({config:f.path},{packaged:true,executable:f.executable});
 assert.equal(result.root,f.data);assert.equal(result.userLauncher,f.entry);assert.equal(result.startupAllowed,true);
 assert.deepEqual(result.startupArgs,['--startup','--config',f.path]);
});
test('tampered runtime, binding identity and unrelated launcher fail closed',async t=>{
 const f=await installation(t);const call=()=>resolveInstallation({config:f.path},{packaged:true,executable:f.executable});
 f.config.installed_instance.profile='../other';await f.save();await assert.rejects(call,/身份/);
 f.config.installed_instance.profile='installed';f.config.controller_sha256='0'.repeat(64);await f.save();await assert.rejects(call,/指纹/);
 f.config.controller_sha256=hash('synthetic-executable');const unrelated=join(f.root,'unrelated.exe');await writeFile(unrelated,'other');f.config.user_launcher=unrelated;await f.save();await assert.rejects(call,/启动入口/);
 f.config.user_launcher=f.entry;await f.save();await assert.rejects(resolveInstallation({config:f.path},{packaged:true,executable:unrelated}),/主程序/);
});
test('missing or wrong modern installation marker is not a legacy fallback',async t=>{
 const f=await installation(t);await writeFile(join(f.config.store,'installation.json'),'{}');await assert.rejects(resolveInstallation({config:f.path},{packaged:true,executable:f.executable}),/标识/);
});
test('junctions are rejected before canonicalizing control paths',async t=>{
 const f=await installation(t);const alias=join(f.root,'alias');await symlink(f.data,alias,process.platform==='win32'?'junction':'dir');
 await assert.rejects(checkedPath(join(alias,'jev.env')),/路径|目录/);
});
test('portable installation remains local and does not require network or release store',async t=>{
 const root=await mkdtemp(join(tmpdir(),'jev-portable-'));t.after(()=>rm(root,{recursive:true,force:true}));await mkdir(join(root,'Runtime'));
 for(const path of ['jev.env','Jev.Launcher.exe','Runtime/jev-runtime.exe'])await writeFile(join(root,path),'fixture');
 const result=await resolveInstallation({},{packaged:true,executable:join(root,'Jev.Launcher.exe')});assert.equal(result.root,root);assert.deepEqual(result.startupArgs,['--startup']);
});

test('installer start-service flag remains separate from login startup and unavailable to fixtures',()=>{
 const value=argumentsFor(['--start-service'],{packaged:true});assert.equal(value.startService,true);assert.equal(value.startup,false);
 assert.throws(()=>argumentsFor(['--fixture','--start-service'],{packaged:false}));
 assert.throws(()=>argumentsFor(['--start-service','--start-service'],{packaged:true}));
});
