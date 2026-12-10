/** Task-list filters are view state, never part of a saved/published task. */
const text=value=>String(value??'').trim();
const sourceId=task=>text(task.source_id);
const targetId=task=>text(task.target_profile_id);
// An empty selection means all; the encoded empty ID means unbound drafts only.
const linkKey=id=>JSON.stringify([id]);
export const taskSourceKey=task=>linkKey(sourceId(task));
export const taskTargetKey=task=>linkKey(targetId(task));
const linkNames=links=>new Map(links.filter(link=>text(link.id)).map(link=>[text(link.id),text(link.name)]));

function linkOptions(items,links,getId,unboundLabel) {
  const names=linkNames(links);
  const ids=new Set(items.map(getId));
  const counts=new Map();
  for(const id of ids) {
    const label=names.get(id)||id||unboundLabel;
    counts.set(label,(counts.get(label)||0)+1);
  }
  return [...ids].map(id=>{
    const label=names.get(id)||id||unboundLabel;
    return {value:linkKey(id),label:id&&counts.get(label)>1?`${label} · ${id}`:label};
  }).sort((a,b)=>a.label.localeCompare(b.label,'zh-CN')||a.value.localeCompare(b.value));
}

export function taskFilterOptions(items,{sources=[],targets=[]}={}) {
  return {
    sources:linkOptions(items,sources,sourceId,'未绑定来源链接'),
    targets:linkOptions(items,targets,targetId,'未绑定目标链接'),
  };
}
export function filterTasks(items,{source='',target='',query=''}={},labels={},connections={}) {
  const terms=text(query).toLocaleLowerCase().split(/\s+/).filter(Boolean);
  const sources=linkNames(connections.sources||[]),targets=linkNames(connections.targets||[]);
  return items.filter(task=>{
    if(source&&source!==taskSourceKey(task))return false;
    if(target&&target!==taskTargetKey(task))return false;
    if(!terms.length)return true;
    // Search explicit descriptors, not credentials, expressions or arbitrary JSON.
    const haystack=[task.id,task.name,task.task_id,task.task_name,task.source_id,task.source_database,
      sources.get(sourceId(task)),task.target_type,labels[task.target_type],task.target_profile_id,
      targets.get(targetId(task)),task.target_account,
      ...(task.source_entities||[]).flatMap(entity=>[entity.name,entity.alias,entity.schema])]
      .map(text).join(' ').toLocaleLowerCase();
    return terms.every(term=>haystack.includes(term));
  }); // Preserve the server's creation-time order; never mutate/sort task data.
}
