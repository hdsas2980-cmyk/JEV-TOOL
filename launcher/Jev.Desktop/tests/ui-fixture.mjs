// Synthetic UI only: no filesystem configuration, Runtime, database or OS changes.
import {join} from 'node:path';
import {tmpdir} from 'node:os';
export function fixture(){
 let alignmentStatus=null;
 const root=join(tmpdir(),'JEV-Electron-Synthetic');
 const item=(key,label,value,kind='text',group='system',options={})=>({key,label,value,kind,group,secret:kind==='secret',configured:kind==='secret',...options});
 let revision=1,running=false,closed=false,legacyStatus=null;const control={failNextSettingsRead:false};
 const settings={revision:'1'.repeat(64),account:{username:'admin',revision:1},items:[
  item('JEV_HOST','监听地址','127.0.0.1'),item('JEV_PORT','服务端口','8766','integer','system',{minimum:1,maximum:65535}),
  item('JEV_DEPLOYMENT_PROFILE','部署模式','production','choice','security',{options:{production:'生产（默认允许局域网）',development:'开发（仅本机）'},help:'切换模式会设置默认监听地址；保存并重启生效，不自动修改防火墙。'}),
  item('JEV_COOKIE_SECURE','仅HTTPS传输管理会话','false','boolean','system'),item('JEV_JWT_TTL_SECONDS','登录会话有效期（秒）','28800','integer','security',{minimum:300,maximum:86400}),
  item('JEV_STORAGE_TARGET','运行数据库目标（迁移后切换）','sqlite','choice','data',{options:{sqlite:'SQLite',mssql:'SQL Server',mysql:'MySQL'}}),
  item('JEV_STORAGE_HOST','数据库主机','localhost','text','data'),item('JEV_STORAGE_PORT','数据库端口','0','integer','data'),item('JEV_STORAGE_DATABASE','数据库名称','JEV','text','data'),item('JEV_STORAGE_USERNAME','数据库账号','jev','text','data'),item('JEV_STORAGE_PASSWORD','数据库密码','','secret','data'),
  item('JEV_STORAGE_TLS_CA','MySQL TLS CA证书','','text','data'),item('JEV_STORAGE_BACKUP_TOOL','MySQL备份工具','','text','data'),
  item('JEV_BACKUP_ENABLED','自动备份（服务运行时）','false','boolean','data'),item('JEV_BACKUP_INTERVAL_HOURS','备份间隔（小时）','24','integer','data'),item('JEV_BACKUP_INCLUDE_CACHE','备份包含缓存','true','boolean','data'),
 ]};
 const moduleSettings={revision:'2'.repeat(64),groups:[{key:'interface',label:'界面通知'},{key:'ocr',label:'OCR 参数'},{key:'gateway',label:'网关参数'}],items:[item('JEV_UI_NOTIFICATION_POSITION','工作台通知位置','top-right','choice','interface',{options:{'top-right':'右上','bottom-left':'左下'}}),item('JEV_OCR_WARMUP','启动时预热识别模型','false','boolean','ocr'),item('JEV_GATEWAY_ENABLED','启用网关服务','true','boolean','gateway')]};
 const status=()=>({root,ready:running,status:running?'running':'stopped',pid:running?12345:null,url:'http://127.0.0.1:8766',profile:{release_id:'隔离界面验证',deployment_profile:settings.items.find(x=>x.key==='JEV_DEPLOYMENT_PROFILE').value,test_only:false}});
 const data=()=>({engine:'sqlite',layout:'unified',external_switch_available:false,external_rollback_available:false,core_import_available:true,
  backup_directory:join(root,'backups'),backup_consistency:'在线备份逐库一致；跨库时间点一致备份请先停服。',backups:[{id:'synthetic-backup',created_at:'2026-12-03T08:00:00Z'}],files:[{role:'core',path:join(root,'sqlite.db'),bytes:536576},{role:'cache',path:join(root,'cache.db'),bytes:204800}]});
 const read=async action=>{if(action==='data-status'&&control.holdNextDataRead){control.holdNextDataRead=false;await new Promise(resolve=>control.releaseDataRead=resolve);}const fail=action==='settings'&&control.failNextSettingsRead;if(fail)control.failNextSettingsRead=false;await new Promise(r=>setTimeout(r,action==='data-status'?240:action==='settings'?160:25));if(fail)throw Error('隔离后台读取失败');if(action==='status')return status();if(action==='settings')return structuredClone(settings);if(action==='module-settings')return structuredClone(moduleSettings);if(action==='data-status')return data();throw Error('不支持的隔离读取');};
 const host={busy:false,ready:Promise.resolve(),assertCanExit(){if(this.busy)throw Error('测试写操作未完成');},
  async execute(action,payload){this.assertCanExit();this.busy=true;try{
   await new Promise(r=>setTimeout(r,40));if(closed)throw Error('测试会话已结束');
   if(action==='start'){running=true;return status();}if(action==='stop'){running=false;return status();}
   if(action==='close'){if(running)throw Error('测试服务未停止');closed=true;return {closed:true};}
   if(['status','settings','data-status'].includes(action))return read(action);
   if(action==='save-module-settings'){if(payload.expected_revision!==moduleSettings.revision)throw Error('配置已变化');for(const [key,value] of Object.entries(payload.values)){const item=moduleSettings.items.find(x=>x.key===key);if(!item)throw Error('未知运行参数');item.value=value;}moduleSettings.revision=String(++revision).padStart(64,'0');return structuredClone(moduleSettings);}
   if(action==='save-settings'){if(running&&(Object.hasOwn(payload.values,'JEV_DEPLOYMENT_PROFILE')||Object.hasOwn(payload.values,'JEV_HOST')||Object.hasOwn(payload.values,'JEV_PORT')))throw Error('必须先停止服务');if(payload.expected_revision!==settings.revision)throw Error('配置已变化');for(const [key,value] of Object.entries(payload.values)){const target=settings.items.find(x=>x.key===key);if(!target)throw Error('未知参数');target.value=value;}settings.revision=String(++revision).padStart(64,'0');return structuredClone(settings);}
   if(action==='reveal-secret')return {value:'SyntheticOnly!123',available:true};
   if(action==='data-test')return {connected:true};if(action==='data-verify')return {verified:true};
   if(action==='data-preflight')return {ready_for_external_migration:false,blockers:[{code:'target-engine',message:'请选择MSSQL或MySQL迁移目标'}],message:'隔离数据：迁移条件未满足'};
   if(action==='data-import-preview')return {path:payload.path,expected_revision:settings.revision,source_fingerprint:'a'.repeat(64),current_fingerprint:'b'.repeat(64),incoming:{sources:2,targets:1,tasks:3,available:true},current:{sources:0,targets:0,tasks:0,available:true}};
   if(action==='data-import')return {imported:true,cache_retained:true,source_retained:true};
   const legacyFiles={'sqlite.db':{tables:{attendance_sync_jobs:{rows:2}}},'cache.db':{tables:{attendance_people:{rows:4},attendance_records:{rows:16}}}};
   if(action==='data-legacy-preview')return {engine:'mysql',pending:['aligning','unaligning'].includes(alignmentStatus)?{id:'d'.repeat(32),phase:alignmentStatus}:['retiring','restoring'].includes(legacyStatus)?{id:'d'.repeat(32),phase:legacyStatus}:null,fingerprint:'c'.repeat(64),files:legacyStatus==='retired'?{}:legacyFiles,has_legacy_tables:legacyStatus!=='retired',history:legacyStatus?[{id:'d'.repeat(32),status:legacyStatus,alignment:alignmentStatus,created_at:'2026-12-03T12:00:00Z'}]:[]};
   if(action==='data-legacy-retire'){if(payload.confirm!==true||payload.fingerprint!=='c'.repeat(64))throw Error('Explicit confirmation required');if(legacyStatus==='retiring')return {blocked:true,message:'上次维护尚未完成，请核对记录。'};if(control.interruptNextLegacyRetire){control.interruptNextLegacyRetire=false;legacyStatus='retiring';return {blocked:true,message:'清理被中断，请核对恢复记录；服务启动已阻断。'};}legacyStatus='retired';return {id:'d'.repeat(32),tables_retired:3};}
   if(action==='data-legacy-align-preview')return {id:payload.id,fingerprint:'e'.repeat(64),files:legacyFiles,before_tables:14,after_tables:11,message:'只处理本机副本与迁移清单，活动外库业务不变。'};
   if(action==='data-legacy-unalign-preview')return {id:payload.id,files:legacyFiles,before_tables:11,after_tables:14,message:'只还原本机旧表与原清单；活动外库不变。'};
   if(['data-legacy-align','data-legacy-unalign'].includes(action)){if(payload.confirm!==true||payload.id!=='d'.repeat(32))throw Error('Explicit confirmation required');if(action==='data-legacy-align'&&payload.fingerprint!=='e'.repeat(64))throw Error('Fingerprint required');if(control.interruptNextLegacyAlignment){control.interruptNextLegacyAlignment=false;alignmentStatus='aligning';return {blocked:true,message:'副本对齐中断，请核对后继续完成。'};}alignmentStatus=action==='data-legacy-align'?'aligned':'undone';return {completed:true};}
   if(action==='data-legacy-resume'&&['aligning','unaligning'].includes(alignmentStatus)){if(payload.confirm!==true||payload.id!=='d'.repeat(32))throw Error('Explicit confirmation required');alignmentStatus=alignmentStatus==='aligning'?'aligned':'undone';return {completed:true};}
   if(action==='data-legacy-resume'){if(payload.confirm!==true||payload.id!=='d'.repeat(32)||!['retiring','restoring'].includes(legacyStatus))throw Error('Explicit pending confirmation required');legacyStatus=legacyStatus==='retiring'?'retired':'restored';return {completed:true};}
   if(action==='data-legacy-restore-preview')return {id:'d'.repeat(32),files:legacyFiles,current_business_overwritten:false};
   if(action==='data-legacy-restore'){if(payload.confirm!==true||payload.id!=='d'.repeat(32))throw Error('Explicit confirmation required');legacyStatus='restored';return {restored:true};}
   if(action==='data-backup')return {id:'synthetic-backup'};
   if(action==='auth-reset'){control.resetCount=(control.resetCount||0)+1;control.resetMatchesDefault=payload.password==='lI@223344'&&payload.confirmation===payload.password;return {username:payload.username,revision:++settings.account.revision};}
   throw Error('未实现的隔离操作');
  }finally{this.busy=false;}},async finish(){return this.execute('close');}};
 return {control,installation:{root,startupAllowed:false},host,reader:{read,close(){}}};
}
