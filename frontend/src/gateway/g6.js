import {escapeHtml as e} from './model.js';

export function responseContract(endpoint={}) {
  if(endpoint.mode==='command')return '受控写入返回 columns / rows / row_count / affected_rows / truncated / committed / trace_id / duration_ms；多条DML在同一事务提交，失败回滚。';
  if(endpoint.multiple_queries)return `同源多查询返回 result_sets（按SQL顺序，每项含 index / columns / rows / row_count / truncated），顶层 row_count 为总行数，truncated 表示任一集截断，另有 committed=false / trace_id / duration_ms。所有结果共享 ${endpoint.max_rows??200} 行上限（依SQL顺序分配）、2MB和10秒执行预算；任一失败不返回部分结果。不承诺跨查询快照一致性。SQL Server阻塞调用受固定驱动超时约束，HTTP等待上限12秒。`;
  return '单查询返回 columns / rows / row_count / truncated / committed / trace_id / duration_ms；保持原响应结构。小数和超大整数为字符串，NULL为null。';
}

export function resultSelection(result, selected=0) {
  const sets=Array.isArray(result?.result_sets)?result.result_sets:result&&!result.error?[result]:[];
  const index=Number.isInteger(selected)?Math.min(Math.max(0,selected),Math.max(0,sets.length-1)):0;
  return {sets,index,current:sets[index],multiple:Array.isArray(result?.result_sets)};
}

export function queryResultHtml(result, view='table', selected=0) {
  if(!result)return '<div class="result-placeholder">运行 SQL 后，在这里查看真实结果</div>';
  if(result.error)return `<div class="notice error" role="alert"><p>${e(result.error)}</p></div>`;
  const {sets,index,current,multiple}=resultSelection(result,selected);
  const meta=`<div class="row between result-meta"><span class="badge green">${result.committed?'事务已提交':'执行成功'}</span><span class="hint">${e(result.duration_ms)} ms · ${multiple?sets.length+' 个结果集 · 共 ':''}${e(result.row_count)} 行${result.truncated?' · 已截断':''}</span></div>`;
  if(view==='json')return meta+`<div class="result-scroll"><pre>${e(JSON.stringify(result,null,2))}</pre></div>`;
  if(result.committed)return meta+`<div class="notice amber">已提交 ${e(result.affected_rows)} 行变更。再次运行会再次执行。</div>`;
  const tabs=multiple?`<div class="result-tabs" role="tablist" aria-label="查询结果集">${sets.map((s,i)=>`<button type="button" id="result-tab-${i}" role="tab" aria-selected="${i===index}" aria-controls="result-panel" tabindex="${i===index?0:-1}" class="result-tab ${i===index?'active':''}" data-act="result-set" data-index="${i}">结果 ${i+1}<span> · ${e(s.row_count)} 行${s.truncated?' · 截断':''}</span></button>`).join('')}</div><p class="hint result-budget">所有结果共享行数上限，按 SQL 顺序分配；截断不等于无匹配数据。</p>`:'';
  const table=current?.rows?.length?`<div class="result-scroll"><table><thead><tr>${current.columns.map(c=>`<th>${e(c)}</th>`).join('')}</tr></thead><tbody>${current.rows.map(row=>`<tr>${current.columns.map(c=>`<td>${row[c]===null?'<span class="hint">NULL</span>':e(typeof row[c]==='object'?JSON.stringify(row[c]):row[c])}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`:`<div class="result-placeholder">${current?.truncated?'总行数预算已用完；此结果存在数据但未返回行。':'查询成功，没有匹配数据。'}</div>`;
  return meta+tabs+`<div id="result-panel" ${multiple?`role="tabpanel" aria-labelledby="result-tab-${index}" tabindex="0"`:''}>${table}</div>`;
}
