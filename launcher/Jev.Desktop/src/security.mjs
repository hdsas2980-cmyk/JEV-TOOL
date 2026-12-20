// No application business logic: only the local desktop privilege boundary.
export const DESKTOP_ORIGIN='jev-desktop://app';
export const DESKTOP_DOCUMENT=DESKTOP_ORIGIN+'/index.html';
export const SECURITY_PREFERENCES=Object.freeze({
 contextIsolation:true,sandbox:true,nodeIntegration:false,nodeIntegrationInWorker:false,
 webSecurity:true,allowRunningInsecureContent:false,webviewTag:false,experimentalFeatures:false,
});
export const CONTENT_SECURITY_POLICY="default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'; connect-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";
export function requireLocalSender(event,contents){
 if(!contents||contents.isDestroyed()||event?.sender!==contents||event.senderFrame!==contents.mainFrame||event.senderFrame?.url!==DESKTOP_DOCUMENT)
  throw new Error('拒绝非本机桌面页面的控制请求。');
}
// Exact asset allowlist. No renderer-controlled filesystem joins or remote proxy.
export function localAsset(url){
 const assets=new Map([
  [DESKTOP_DOCUMENT,'index.html'],[DESKTOP_ORIGIN+'/renderer.js','renderer.js'],
  [DESKTOP_ORIGIN+'/settings-save.js','settings-save.js'],
  [DESKTOP_ORIGIN+'/settings-ui.js','settings-ui.js'],
  [DESKTOP_ORIGIN+'/help-tip.js','help-tip.js'],[DESKTOP_ORIGIN+'/help-tip.css','help-tip.css'],
  [DESKTOP_ORIGIN+'/tokens.css','tokens.css'],[DESKTOP_ORIGIN+'/styles.css','styles.css'],[DESKTOP_ORIGIN+'/jev.ico','jev.ico'],
 ]);
 return assets.get(url)??null;
}
// Names mirror capabilities, not a generic invoke(command,args) API.
export function desktopHandlers({reads,commands,contents}){
 const read=action=>async event=>{requireLocalSender(event,contents());return reads.load(action);};
 const write=action=>async (event,payload)=>{
  requireLocalSender(event,contents());reads.invalidate();
  try{return await commands.execute(action,payload);}finally{reads.invalidate();}
 };
 return Object.freeze({
  'jev:moduleSettings':read('module-settings'),'jev:saveModuleSettings':write('save-module-settings'),
  'jev:status':read('status'),'jev:settings':read('settings'),'jev:dataStatus':read('data-status'),
  'jev:start':write('start'),'jev:stop':write('stop'),
  'jev:saveSettings':write('save-settings'),'jev:acceptSettings':write('accept-settings'),
  'jev:resetPassword':write('auth-reset'),
  'jev:testDatabase':write('data-test'),'jev:backup':write('data-backup'),
  'jev:verifyBackup':write('data-verify'),'jev:storagePreflight':write('data-preflight'),
  'jev:migrateLocal':write('data-migrate'),
  'jev:previewLegacyAlignment':write('data-legacy-align-preview'),
  'jev:alignLegacyStorage':write('data-legacy-align'),
  'jev:previewLegacyUnalignment':write('data-legacy-unalign-preview'),
  'jev:unalignLegacyStorage':write('data-legacy-unalign'),
  'jev:resumeLegacyStorage':write('data-legacy-resume'),
  'jev:previewLegacyStorage':write('data-legacy-preview'),'jev:retireLegacyStorage':write('data-legacy-retire'),
  'jev:previewLegacyRestore':write('data-legacy-restore-preview'),'jev:restoreLegacyStorage':write('data-legacy-restore'),
  'jev:migrateStorage':write('data-external-migrate'),'jev:rollbackStorage':write('data-external-rollback'),
  'jev:previewImport':write('data-import-preview'),'jev:importDatabase':write('data-import'),
 });
}
