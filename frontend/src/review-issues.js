import {esc} from './editor-model.js';

// Only group the local, row-specific default checks. Keep every original anchor.
export function reviewIssues(items,{issueStep,issueText,metadataFailed}) {
  const groups=new Map();
  for(const item of items){
    const match=issueStep(item)==='mapping' && /^map-\d+$/.test(item.field) && /^第 \d+ 行未确认目标默认值，/.test(item.message);
    const key=match?`defaults:${item.severity||'error'}`:Symbol();
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(item);
  }
  const button=item=>`<button type="button" data-step="${issueStep(item)}" data-review-field="${esc(item.field||'')}" class="${item.severity==='warning'?'warning-text':'error-text'}">${esc(issueText(item))}</button>`;
  const rows=Array.from(groups.values(),group=>{
    if(group.length===1)return `<li>${button(group[0])}</li>`;
    const title=metadataFailed?'目标字段读取失败，请先刷新目标字段':'请核对目标默认值';
    return `<li><details class="review-group"><summary>${title} · ${group.length} 行待确认</summary>${group.map(button).join('')}</details></li>`;
  });
  return rows.length?`<ul class="task-review-issues" aria-label="待处理问题">${rows.join('')}</ul>`:'';
}
