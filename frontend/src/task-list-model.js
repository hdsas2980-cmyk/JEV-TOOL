/** The task list filters by directory identity, never by the first target of a multi-org task. */
const text=value=>String(value??'').trim();
const ids=task=>task.target_options?.organization_ids||[];
const label=o=>`${o.name} · ${o.code}`;
export function taskFilterOptions(items,{organizations=[]}={}){
  const used=new Set(items.flatMap(ids));
  const options=organizations.filter(o=>used.has(o.id)).map(o=>({value:o.id,label:label(o)}));
  if(items.some(task=>!ids(task).length))options.push({value:'unbound',label:'未选择组织'});
  return {organizations:options};
}
export function filterTasks(items,{organization='',query='',status=''}={},labels={},{organizations=[]}={}){
  const terms=text(query).toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const directory=new Map(organizations.map(o=>[o.id,label(o)]));
  return items.filter(task=>{
    const enabled=task.enabled===true||task.status==='enabled';
    if(status==='draft'&&task.published_version!=null&&!task.has_unpublished_changes)return false;
    if(status==='enabled'&&!enabled)return false;
    if(status==='disabled'&&(enabled||task.published_version==null))return false;
    const selected=ids(task);
    if(organization==='unbound'?selected.length:organization&&!selected.includes(organization))return false;
    if(!terms.length)return true;
    const haystack=[task.id,task.name,task.task_id,task.task_name,task.target_type,labels[task.target_type],
      ...selected.map(id=>directory.get(id)),...(task.source_entities||[]).flatMap(e=>[e.name,e.alias,e.schema])]
      .map(text).join(' ').toLocaleLowerCase();
    return terms.every(term=>haystack.includes(term));
  });
}
