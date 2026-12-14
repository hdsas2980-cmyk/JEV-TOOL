import {readFile,realpath,stat,lstat} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {dirname,basename,join,resolve,isAbsolute} from 'node:path';
import {fileURLToPath} from 'node:url';
const normalize=path=>process.platform==='win32'?resolve(path).toLowerCase():resolve(path);
const same=(a,b)=>normalize(a)===normalize(b);
const identity=value=>typeof value==='string'&&/^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$/.test(value)&&!value.includes('..');
const fingerprint=value=>typeof value==='string'&&/^[a-f0-9]{64}$/.test(value);
const json=async path=>JSON.parse((await readFile(path,'utf8')).replace(/^\uFEFF/,''));
const sha=async path=>createHash('sha256').update(await readFile(path)).digest('hex');
// Resolve alone hides junctions. Reject them before canonicalizing any control path.
export async function checkedPath(path,{directory=false}={}){
 if(typeof path!=='string'||!isAbsolute(path))throw Error('安装绑定必须使用绝对路径。');
 path=resolve(path);
 for(let current=path;;current=dirname(current)){
  if((await lstat(current)).isSymbolicLink())throw Error('安装路径包含符号链接或重解析目录。');
  if(dirname(current)===current)break;
 }
 const canonical=await realpath(path);
 if(!same(path,canonical))throw Error('安装路径包含重解析目录。');
 const info=await stat(path);if(directory?!info.isDirectory():!info.isFile())throw Error('安装路径类型无效。');
 return canonical;
}
export function argumentsFor(argv,{packaged}){
 const result={startup:false};const seen=new Set();
 for(let i=0;i<argv.length;i++){
  const key=argv[i];if(seen.has(key))throw Error('启动参数不可重复。');seen.add(key);
  if(key==='--startup'){result.startup=true;continue;}
  if(key==='--start-service'){result.startService=true;continue;}
  if(['--config',...(!packaged?['--dev-root','--smoke-report']:[])].includes(key)){
   if(!argv[i+1]||argv[i+1].startsWith('--'))throw Error('启动参数无效。');
   result[key.slice(2)]=resolve(argv[++i]);continue;
  }
  if(key==='--fixture'&&!packaged){result.fixture=true;continue;}
  throw Error('不支持的启动参数。');
 }
 if(result.fixture&&(result.config||result['dev-root']||result.startup||result.startService))throw Error('隔离界面验证不能操作真实安装。');
 if(result.config&&result['dev-root'])throw Error('只能指定一个安装目录。');
 if(result['smoke-report']&&!result.fixture)throw Error('自动界面验证仅允许隔离fixture。');
 return result;
}
export async function resolveInstallation(options,{packaged,executable}){
 if(options['dev-root']){
  if(packaged)throw Error('发布版本不接受开发根目录。');
  const repo=fileURLToPath(new URL('../../..',import.meta.url));
  const root=await checkedPath(options['dev-root'],{directory:true});await checkedPath(join(root,'jev.env'));
  return {root,executable:join(repo,'backend','.venv','Scripts','python.exe'),prefixArgs:['-X','utf8','-c',`import sys;sys.path.insert(0,${JSON.stringify(join(repo,'backend','src'))});from jev_workspace.cli import main;main()`],startupAllowed:false};
 }
 if(options.config){
  const configPath=await checkedPath(options.config),config=await json(configPath);
  if(config.format!=='jev-service-console-v1')throw Error('安装绑定格式不支持。');
  const instance=config.installed_instance;
  if(!identity(instance?.profile)||!identity(instance?.release_id)||!fingerprint(instance?.content_hash))throw Error('安装身份格式无效。');
  if(!fingerprint(config.controller_sha256)||!fingerprint(config.controller_manifest_sha256))throw Error('组件指纹格式无效。');
  const store=await checkedPath(config.store,{directory:true}),runtime=await checkedPath(config.controller),manifestPath=await checkedPath(config.controller_manifest),root=await checkedPath(instance.data_root,{directory:true});
  await checkedPath(join(root,'jev.env'));
  if(await sha(runtime)!==config.controller_sha256||await sha(manifestPath)!==config.controller_manifest_sha256)throw Error('安装组件指纹不匹配。');
  const manifest=await json(manifestPath);
  if(manifest.release_id!==instance.release_id||manifest.content_hash!==instance.content_hash)throw Error('安装版本绑定不一致。');
  const payload=join(dirname(manifestPath),'payload');
  if(!same(runtime,join(payload,'Runtime','jev-runtime.exe')))throw Error('内部组件不在指定版本目录。');
  const folder=dirname(store),modern=basename(store)==='.installation';
  if(modern){const marker=await checkedPath(join(store,'installation.json'));if((await json(marker)).format!=='jev-installation-v2')throw Error('安装目录标识无效。');}
  if(!same(root,modern?join(folder,'data'):join(store,'profiles',instance.profile,'data')))throw Error('数据目录绑定不一致。');
  if(!same(manifestPath,modern?join(folder,'app',instance.release_id,'manifest.json'):join(store,'releases',instance.release_id,'manifest.json')))throw Error('版本清单目录不一致。');
  if(packaged&&!same(executable,join(payload,'Jev.Launcher.exe')))throw Error('主程序与安装版本不一致。');
  const userLauncher=await checkedPath(config.user_launcher||executable);
  if(!same(userLauncher,join(folder,'Jev.Launcher.exe'))&&!same(userLauncher,join(payload,'Jev.Launcher.exe')))throw Error('用户启动入口不属于当前安装。');
  return {root,executable:runtime,prefixArgs:[],userLauncher,startupArgs:['--startup','--config',configPath],startupAllowed:packaged};
 }
 if(!packaged)throw Error('开发运行须提供--dev-root，界面隔离验证使用--fixture。');
 const programDirectory=dirname(executable);
 if(basename(programDirectory).toLowerCase()==='payload'&&['app','releases'].includes(basename(dirname(dirname(programDirectory))).toLowerCase()))throw Error('请从安装根目录打开 Jev.Launcher.exe。');
 const launcher=await checkedPath(executable),root=await checkedPath(programDirectory,{directory:true});await checkedPath(join(root,'jev.env'));const runtime=await checkedPath(join(root,'Runtime','jev-runtime.exe'));
 return {root,executable:runtime,prefixArgs:[],userLauncher:launcher,startupArgs:['--startup'],startupAllowed:true};
}
