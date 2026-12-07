/** Task-list filters are view state, never part of a saved/published task. */
const text=value=>String(value??'').trim();
export const taskSourceKey=task=>JSON.stringify([text(task.source_id),text(task.source_database)]);
export const taskTargetKey=task=>JSON.stringify([text(task.target_type||task.target?.type)]);
export function taskFilterOptions(items,labels={}) {
  const sources=new Map(),targets=new Map();
  for(const task of items) {
    sources.set(taskSourceKey(task),[text(task.source_id),text(task.source_database)].filter(Boolean).join(' · ')||'未配置来源');
    const type=text(task.target_type||task.target?.type);
    targets.set(taskTargetKey(task),labels[type]||type||'未配置目标');
  }
  const options=map=>[...map].map(([value,label])=>({value,label})).sort((a,b)=>a.label.localeCompare(b.label,'zh-CN')||a.value.localeCompare(b.value));
  return {sources:options(sources),targets:options(targets)};
}
export function filterTasks(items,{source='',target='',query=''}={},labels={}) {
  const terms=text(query).toLocaleLowerCase().split(/\s+/).filter(Boolean);
  return items.filter(task=>{
    if(source&&source!==taskSourceKey(task))return false;
    if(target&&target!==taskTargetKey(task))return false;
    // Deliberately search only visible task descriptors, not credentials,
    // target_options, expressions, payloads or arbitrary serialized JSON.
    const haystack=[task.id,task.name,task.task_id,task.task_name,task.source_id,task.source_database,
      task.target_type,labels[task.target_type],task.target_profile_id,task.target_account,
      ...(task.source_entities||[]).flatMap(entity=>[entity.name,entity.alias,entity.schema])]
      .map(text).join(' ').toLocaleLowerCase();
    return terms.every(term=>haystack.includes(term));
  }); // Preserve the server's creation-time order; never mutate/sort task data.
}
