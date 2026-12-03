import {app,BrowserWindow,Menu,Tray,dialog,ipcMain,protocol,session,shell,Notification} from 'electron';
import {readFile} from 'node:fs/promises';
import {dirname,join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {DesktopHostSession} from './host-session.mjs';
import {DesktopReadSession} from './read-session.mjs';
import {NavigationCache} from './navigation-cache.mjs';
import {ExitLifecycle} from './exit-lifecycle.mjs';
import {RendererRecovery} from './renderer-recovery.mjs';
import {desktopHandlers,requireLocalSender,localAsset,DESKTOP_DOCUMENT,SECURITY_PREFERENCES,CONTENT_SECURITY_POLICY} from './security.mjs';
import {argumentsFor,resolveInstallation,checkedPath} from './installation.mjs';

const here=dirname(fileURLToPath(import.meta.url)),assets=join(here,'../ui');
app.setName('JEV');app.setAppUserModelId('JEV.Tools.Desktop');
app.setPath('userData',join(app.getPath('appData'),'JEV','Desktop'));
protocol.registerSchemesAsPrivileged([{scheme:'jev-desktop',privileges:{standard:true,secure:true,supportFetchAPI:true}}]);
let window,tray,host,reader,reads,installation,exitApproved=false,shownTrayTip=false,rendererHealthy=true,exitController,exitPending=null,recovery;
let options={},argumentError;try{options=argumentsFor(process.argv.slice(app.isPackaged?1:2),{packaged:app.isPackaged});}catch(error){argumentError=error;}
// Fixture uses a separate Electron lock and never requests the machine Runtime lease.
if(options.fixture){app.setPath('userData',join(app.getPath('temp'),'JEV-Electron-UI-Fixture'));app.disableHardwareAcceleration();}
if(!app.requestSingleInstanceLock()){app.quit();}else{
 app.on('second-instance',()=>{restore();void dialog.showMessageBox({type:'info',title:'JEV 已在运行',message:'未启动第二个 JEV 主程序。',detail:'如果要打开其他安装，请先在当前 JEV 中停止服务并退出。当前服务未被停止。'});});
 app.on('before-quit',event=>{if(!exitApproved){event.preventDefault();requestExit();}});
 app.on('window-all-closed',()=>{});
 app.whenReady().then(start).catch(async error=>{
  if(options['smoke-report']){console.error(error);process.exitCode=1;}else await dialog.showMessageBox({type:'error',title:'JEV 启动未完成',message:error.message});
  exitApproved=true;reader?.close();app.quit();
 });
}
function restore(){if(window&&!window.isDestroyed()){window.show();if(window.isMinimized())window.restore();window.focus();}}
function requestExit(){
 restore();
 if(window&&!window.isDestroyed()&&!window.webContents.isDestroyed()&&rendererHealthy)window.webContents.send('jev:exitRequested');
 else void finishExit().catch(error=>dialog.showMessageBox({type:'error',title:'JEV 尚未退出',message:error.message}));
}
function finishExit(){
 if(exitPending)return exitPending;
 exitPending=(async()=>{if(!exitController)throw Error('主机控制仍在初始化，请等待。');if(!await exitController.prepare())return {exited:false};await host.finish();reader.close();exitApproved=true;tray?.destroy();app.quit();return {exited:true};})().finally(()=>{exitPending=null;});
 return exitPending;
}
async function start(){
 if(argumentError)throw argumentError;
 let fixture;
 if(options.fixture){fixture=(await import('../tests/ui-fixture.mjs')).fixture();installation=fixture.installation;host=fixture.host;reader=fixture.reader;}
 else{installation=await resolveInstallation(options,{packaged:app.isPackaged,executable:process.execPath});
  host=new DesktopHostSession({...installation,onSettled:()=>reads?.invalidate(),onExit:({expected})=>{if(!expected&&window&&!window.isDestroyed()&&!window.webContents.isDestroyed()){restore();window.webContents.send('jev:hostFailed');}}});
  await host.ready;reader=new DesktopReadSession(installation);
 }
 reads=new NavigationCache(action=>reader.read(action));
 session.defaultSession.setPermissionRequestHandler((_contents,_permission,callback)=>callback(false));
 session.defaultSession.setPermissionCheckHandler(()=>false);
 protocol.handle('jev-desktop',async request=>{
  const asset=localAsset(request.url);if(!asset)return new Response('Not found',{status:404});
  const type=asset.endsWith('.html')?'text/html; charset=utf-8':asset.endsWith('.js')?'text/javascript; charset=utf-8':asset.endsWith('.css')?'text/css; charset=utf-8':'image/x-icon';
  return new Response(await readFile(join(assets,asset)),{headers:{'Content-Type':type,'Content-Security-Policy':CONTENT_SECURITY_POLICY,'X-Content-Type-Options':'nosniff'}});
 });
 window=new BrowserWindow({width:1060,height:800,minWidth:860,minHeight:620,show:false,title:'JEV',backgroundColor:'#f4f6fa',icon:join(assets,'jev.ico'),autoHideMenuBar:true,
  webPreferences:{...SECURITY_PREFERENCES,preload:join(here,'preload.cjs')}});
 Menu.setApplicationMenu(null);
 window.webContents.setWindowOpenHandler(()=>({action:'deny'}));
 window.webContents.on('will-navigate',event=>event.preventDefault());
 window.webContents.on('will-attach-webview',event=>event.preventDefault());
 for(const [channel,handler] of Object.entries(desktopHandlers({reads,commands:host,contents:()=>window.webContents})))ipcMain.handle(channel,handler);
 const trusted=event=>requireLocalSender(event,window.webContents);
 ipcMain.handle('jev:refreshSnapshot',event=>{trusted(event);reads.invalidate();return {};});
 ipcMain.handle('jev:selectImportSource',async event=>{trusted(event);if(options.fixture)return {path:join(installation.root,'backup','sqlite.db')};const result=await dialog.showOpenDialog(window,{title:'选择 JEV 核心数据库',properties:['openFile'],filters:[{name:'SQLite 核心数据库',extensions:['db']}]});return result.canceled?{}:{path:result.filePaths[0]};});
 ipcMain.handle('jev:hostInfo',event=>{trusted(event);return {root:installation.root,startupAllowed:installation.startupAllowed,
  startupEnabled:installation.startupAllowed?app.getLoginItemSettings({path:installation.userLauncher,args:installation.startupArgs}).openAtLogin:false};});
 ipcMain.handle('jev:setStartup',(event,enabled)=>{trusted(event);if(!installation.startupAllowed||typeof enabled!=='boolean')throw Error('当前运行方式不支持开机启动。');
  app.setLoginItemSettings({openAtLogin:enabled,path:installation.userLauncher,args:installation.startupArgs});return {enabled:app.getLoginItemSettings({path:installation.userLauncher,args:installation.startupArgs}).openAtLogin};});
 ipcMain.handle('jev:openWorkspace',async event=>{trusted(event);const current=await reader.read('status');if(current.status!=='running')throw Error('请先启动服务。');
  const url=new URL(current.url);if(!['http:','https:'].includes(url.protocol)||url.username||url.password)throw Error('服务地址无效。');
  await shell.openExternal(url.origin+'/#home');return {};});
 ipcMain.handle('jev:openLogs',async event=>{trusted(event);const path=await checkedPath(join(installation.root,'.logs'),{directory:true});
  const error=await shell.openPath(path);if(error)throw Error('无法打开日志目录。');return {};});
 exitController=new ExitLifecycle({root:installation.root,readFresh:()=>reader.read('status'),commands:host,
  confirm:async state=>{const options={type:'question',title:'退出 JEV',message:state.pid?'退出前将停止当前JEV服务。':'确认退出 JEV？',detail:'未确认服务停止时，主程序不会退出。',buttons:['取消','停止并退出'],defaultId:0,cancelId:0};return (await (window&&!window.isDestroyed()?dialog.showMessageBox(window,options):dialog.showMessageBox(options))).response===1;}});
 ipcMain.handle('jev:exit',event=>{trusted(event);return finishExit();});
 ipcMain.handle('jev:restart',async event=>{trusted(event);host.assertCanExit();reads.invalidate();await host.execute('stop');const state=await reader.read('status');if(state.status!=='stopped'||state.pid!=null)throw Error('尚未确认停止，未重启。');await host.execute('start');reads.invalidate();return reader.read('status');});
 tray=new Tray(join(assets,'jev.ico'));tray.setToolTip('JEV');tray.on('double-click',restore);
 tray.setContextMenu(Menu.buildFromTemplate([{label:'打开 JEV',click:restore},{type:'separator'},{label:'退出 JEV（停止服务）',click:requestExit}]));
 window.on('close',event=>{if(!exitApproved){event.preventDefault();window.hide();if(!shownTrayTip){shownTrayTip=true;new Notification({title:'JEV 已收起至托盘',body:'服务仍由主程序管理。需要关闭时请选择“退出 JEV（停止服务）”。'}).show();}}});
 const nativeDialog=options=>window&&!window.isDestroyed()?dialog.showMessageBox(window,options):dialog.showMessageBox(options);
 recovery=new RendererRecovery({
  assertIdle:()=>host.assertCanExit(),
  reload:async()=>{if(!window||window.isDestroyed()||window.webContents.isDestroyed())throw Error('窗口已关闭，请从托盘退出后重新打开。');await window.loadURL(DESKTOP_DOCUMENT);},
  exit:()=>finishExit(),
  onError:error=>nativeDialog({type:'error',title:'JEV 尚未退出',message:error.message,detail:'主程序已保留；请先核对正在进行的操作和服务状态。'}),
  prompt:async reason=>{restore();const answer=await nativeDialog({type:'warning',title:'JEV 界面需要恢复',
   message:reason==='unresponsive'?'界面暂时没有响应。':'界面进程已结束。',
   detail:'可重新加载界面，或确认停止服务后退出。未保存的界面输入可能丢失；不会自动重复执行后台操作。',
   buttons:[reason==='unresponsive'?'继续等待':'暂不处理','重新加载界面','退出 JEV'],defaultId:0,cancelId:0});return ['wait','reload','exit'][answer.response]||'wait';}
 });
 const rendererFailed=reason=>{if(exitApproved)return;rendererHealthy=false;void recovery.failed(reason);};
 window.webContents.on('unresponsive',()=>rendererFailed('unresponsive'));
 window.webContents.on('responsive',()=>{rendererHealthy=true;recovery.recovered();});
 window.webContents.on('render-process-gone',()=>rendererFailed('crashed'));
 window.webContents.on('did-finish-load',()=>{rendererHealthy=true;recovery.recovered();});
 await window.loadURL(DESKTOP_DOCUMENT);
 if(!options.startup)window.show();
 if(options.startup||options.startService){try{await host.execute('start');reads.invalidate();window.webContents.send('jev:refresh');}catch{restore();window.webContents.send('jev:startupFailed');}}
 if(options['smoke-report']){
  if(!options.fixture)throw Error('自动界面验证仅允许隔离fixture。');
  await (await import('../tests/electron-smoke.mjs')).run(window,options['smoke-report'],fixture.control);
  await host.finish();reader.close();exitApproved=true;tray.destroy();app.quit();
 }
}
