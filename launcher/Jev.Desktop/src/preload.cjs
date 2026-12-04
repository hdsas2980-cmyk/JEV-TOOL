const {contextBridge,ipcRenderer}=require('electron');
// Each public method binds one channel; never expose ipcRenderer or arbitrary invoke.
contextBridge.exposeInMainWorld('jevDesktop',Object.freeze({
 hostInfo:()=>ipcRenderer.invoke('jev:hostInfo'),
 setStartup:enabled=>ipcRenderer.invoke('jev:setStartup',enabled),
 openWorkspace:()=>ipcRenderer.invoke('jev:openWorkspace'),
 openLogs:()=>ipcRenderer.invoke('jev:openLogs'),
 requestExit:()=>ipcRenderer.invoke('jev:exit'),
 restart:()=>ipcRenderer.invoke('jev:restart'),
 onHostEvent:callback=>{
  if(typeof callback!=='function')return ()=>{};
  const channels=['jev:exitRequested','jev:hostFailed','jev:startupFailed','jev:refresh'];
  const listeners=channels.map(channel=>{const handler=()=>callback(channel.slice(4));ipcRenderer.on(channel,handler);return [channel,handler];});
  return ()=>listeners.forEach(([channel,handler])=>ipcRenderer.removeListener(channel,handler));
 },
 refresh:()=>ipcRenderer.invoke('jev:refreshSnapshot'),
 status:()=>ipcRenderer.invoke('jev:status'),
 moduleSettings:()=>ipcRenderer.invoke('jev:moduleSettings'),
 saveModuleSettings:payload=>ipcRenderer.invoke('jev:saveModuleSettings',payload),
 settings:()=>ipcRenderer.invoke('jev:settings'),
 dataStatus:()=>ipcRenderer.invoke('jev:dataStatus'),
 start:()=>ipcRenderer.invoke('jev:start'),
 stop:()=>ipcRenderer.invoke('jev:stop'),
 saveSettings:payload=>ipcRenderer.invoke('jev:saveSettings',payload),
 acceptSettings:payload=>ipcRenderer.invoke('jev:acceptSettings',payload),
 resetPassword:payload=>ipcRenderer.invoke('jev:resetPassword',payload),
 revealSecret:payload=>ipcRenderer.invoke('jev:revealSecret',payload),
 testDatabase:payload=>ipcRenderer.invoke('jev:testDatabase',payload),
 previewLegacyAlignment:payload=>ipcRenderer.invoke('jev:previewLegacyAlignment',payload),
 alignLegacyStorage:payload=>ipcRenderer.invoke('jev:alignLegacyStorage',payload),
 previewLegacyUnalignment:payload=>ipcRenderer.invoke('jev:previewLegacyUnalignment',payload),
 unalignLegacyStorage:payload=>ipcRenderer.invoke('jev:unalignLegacyStorage',payload),
 resumeLegacyStorage:payload=>ipcRenderer.invoke('jev:resumeLegacyStorage',payload),
 previewLegacyStorage:()=>ipcRenderer.invoke('jev:previewLegacyStorage'),
 retireLegacyStorage:payload=>ipcRenderer.invoke('jev:retireLegacyStorage',payload),
 previewLegacyRestore:payload=>ipcRenderer.invoke('jev:previewLegacyRestore',payload),
 restoreLegacyStorage:payload=>ipcRenderer.invoke('jev:restoreLegacyStorage',payload),
 backup:()=>ipcRenderer.invoke('jev:backup'),
 verifyBackup:payload=>ipcRenderer.invoke('jev:verifyBackup',payload),
 storagePreflight:()=>ipcRenderer.invoke('jev:storagePreflight'),
 migrateLocal:()=>ipcRenderer.invoke('jev:migrateLocal'),
 migrateStorage:()=>ipcRenderer.invoke('jev:migrateStorage'),
 rollbackStorage:()=>ipcRenderer.invoke('jev:rollbackStorage'),
 selectImportSource:()=>ipcRenderer.invoke('jev:selectImportSource'),
 previewImport:payload=>ipcRenderer.invoke('jev:previewImport',payload),
 importDatabase:payload=>ipcRenderer.invoke('jev:importDatabase',payload),
}));
