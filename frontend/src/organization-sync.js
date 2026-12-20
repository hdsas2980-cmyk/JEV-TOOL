import {applyOrganizationBinding,deriveOrganizations,organizationIssue} from './org-routes.js';

// Read fresh snapshots. The existing task PUT verifies both revision and route on the server.
export async function syncReferences(client,orgId,taskId,protectedId){
  const [directory,sources,targets,loaded]=await Promise.all([
    client.organizations(),client.sources(),client.targets(),taskId?client.task(taskId):client.tasks()
  ]);
  const row=directory.items.find(o=>o.id===orgId);
  if(!row)throw new Error('组织已删除，请刷新组织管理。');
  const connections={organizations:directory.items,sources:sources.items,targets:targets.items};
  const ids=new Set(row.references.map(r=>r.id));
  if(taskId&&!ids.has(taskId))throw new Error('该任务已不引用本组织，请刷新组织管理。');
  const drafts=new Map((taskId?[loaded.config||loaded]:loaded.items).map(d=>[d.id,d]));
  const results=new Map();
  for(const id of taskId?[taskId]:ids){
    try{
      const current=drafts.get(id);
      if(!current)throw new Error('任务不存在，请刷新组织管理。');
      const selected=current.target_options?.organization_ids||[];
      if(!selected.includes(orgId)){
        results.set(id,{state:'skipped',message:'仅发布版引用，当前草稿已不引用该组织。'});
        continue;
      }
      const binding=deriveOrganizations(selected,connections);
      const source=binding.options.source_binding;
      if(!source.server?.trim()||!source.database?.trim()||!(source.port>0&&source.port<=65535))throw new Error('来源连接的服务器、端口或数据库未配置完整。');
      for(const {org_code,binding:target} of binding.options.org_routes){
        if(!org_code?.trim()||!target.system||!target.base_url?.trim()||!target.account_id?.trim())throw new Error('组织编码、目标服务地址或数据中心未配置完整。');
      }
      if(!organizationIssue(current,connections,binding)){
        results.set(id,{state:'unchanged'});continue;
      }
      if(id===protectedId?.())throw new Error('该任务有未保存的编辑，请先保存或放弃修改。');
      const draft=structuredClone(current);
      delete draft.initial_push_available;
      applyOrganizationBinding(draft,selected,connections,binding);
      await client.save(id,draft);
      results.set(id,{state:'updated',name:current.name});
    }catch(error){results.set(id,{state:'failed',message:error.message});}
  }
  return results;
}
