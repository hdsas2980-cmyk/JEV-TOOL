// Presentation guards mirror server permissions; the API remains authoritative.
export const sourceReference = source => source?.kind==='dingtalk.attendance'?['applications',source.application_ref]:source?.kind==='database.reader'?['databases',source.connection_ref]:[null,null];
export function allows(access,permission,kind,id) {
 if(access?.owner===true)return true;
 if(access?.role!=='collection'||!id)return false;
 return (access.grants||[]).some(g=>g.permission===permission&&g.kind===kind&&(g.ids.includes('*')||g.ids.includes(id)));
}
export function canCreate(access,permission='task.edit',kind='tasks') {
 return access?.owner===true||access?.role==='collection'&&(access.grants||[]).some(g=>g.permission===permission&&g.kind===kind&&g.ids.length===1&&g.ids[0]==='*');
}
export function canUseDefinition(access,definition) {
 const [kind,id]=sourceReference(definition?.source);
 return allows(access,'source.use',kind,id)&&allows(access,'target.use','targets',definition?.sink?.connection_ref);
}
export function allowedRoute(session,route) {
 if(session?.role==='collection'&&(route.module!=='collection'||route.context==='principals'))return {module:'collection',context:'tasks'};
 return route;
}
export function allowedModules(session,modules) {
 return Object.entries(modules).filter(([key,value])=>!value.hidden&&(session?.role!=='collection'||key==='collection'));
}
export function editorData(data) {
 const access=data?.permissions;if(access?.owner)return data;
 return {...data,resources:{...data?.resources,...Object.fromEntries(['applications','databases','targets'].map(kind=>[kind,(data?.resources?.[kind]||[]).filter(r=>allows(access,kind==='targets'?'target.use':'source.use',kind,r.id))]))}};
}
export function actionAllowed(data,action,attrs={}) {
 const access=data?.permissions;
 if(access?.owner===true)return true;
 if(access?.role!=='collection')return false;
 const id=attrs.collectionId,kind=attrs.kind,resource=attrs.id;
 const task=data?.tasks?.items?.find(t=>t.id===id);
 if(['collection-backup-plan','collection-public-receipts','collection-target-backup','collection-principal-new','collection-principal-edit','collection-principal-archive','collection-principal-audit','collection-principal-audit-archive','collection-legacy-import','collection-legacy-handover','collection-credential-audit'].includes(action))return false;
 if(['collection-new','collection-database-new','collection-database-copy','collection-checkpoint-copy'].includes(action))return canCreate(access);
 if(action==='collection-archives')return true;
 if(action==='collection-resource-new')return canCreate(access,kind==='targets'?'target.manage':'source.manage',kind)||(access.grants||[]).some(g=>g.permission===(kind==='targets'?'target.manage':'source.manage')&&g.kind===kind&&g.ids.length);
 if(['collection-resource-edit','collection-resource-delete','collection-credential-rotate','collection-credential-history'].includes(action))return allows(access,kind==='targets'?'target.manage':'source.manage',kind,resource);
 const tests={'collection-application-test':'applications','collection-database-test':'databases','collection-target-test':'targets','collection-target-ddl':'targets'};
 if(tests[action])return allows(access,tests[action]==='targets'?'target.use':'source.use',tests[action],resource);
 if(action==='collection-cancel')return allows(access,'task.execute','tasks',data?.runs?.items?.find(r=>r.id===resource)?.task_id);
 if(action.startsWith('collection-checkpoint-')) {
  const checkpoint=data?.tasks?.checkpoints?.find(c=>c.id===id);
  return !!checkpoint&&checkpoint.owner===access.username&&(checkpoint.editor.task_id?allows(access,'task.edit','tasks',checkpoint.editor.task_id):canCreate(access));
 }
 if(!task)return false;
 if(action==='collection-task-logs')return allows(access,'read','tasks',id);
 if(action==='collection-edit')return allows(access,'task.edit','tasks',id)&&canUseDefinition(access,task.draft);
 if(action==='collection-archive')return allows(access,'task.edit','tasks',id);
 if(action==='collection-database-progress')return allows(access,'read','tasks',id);
 if(action==='collection-table-ddl')return allows(access,'target.use','targets',task.draft.sink.connection_ref);
 if(action==='collection-publish')return allows(access,'task.publish','tasks',id)&&canUseDefinition(access,task.draft);
 if(['collection-run','collection-schedule'].includes(action))return allows(access,'task.execute','tasks',id)&&(action==='collection-schedule'&&task.schedule_enabled||canUseDefinition(access,task.releases?.at(-1)?.definition));
 return false;
}
export function applyCollectionPermissions(root,data) {
 for(const element of root.querySelectorAll('[data-collection-owner-only]')) {
  element.hidden=data?.permissions?.owner!==true;
 }
 for(const button of root.querySelectorAll('[data-action^="collection-"]')) {
  const allowed=actionAllowed(data,button.dataset.action,button.dataset);
  button.hidden=!allowed;
  if(!allowed)button.disabled=true;
 }
}
