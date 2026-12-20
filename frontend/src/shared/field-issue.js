// Reuse the shared top-layer tooltip controller. Keep reasons out of layout.
export function issueButton(text,{warning=false}={}){
  const button=document.createElement('button');
  button.type='button';button.className='jev-help-trigger jev-issue-trigger';
  button.dataset.issueTip=text;
  if(warning)button.dataset.warning='';
  button.setAttribute('aria-label',warning?'查看警告':'查看阻断原因');
  button.setAttribute('aria-expanded','false');
  const reason=document.createElement('span');reason.className='issue-sr';reason.textContent=text;
  button.append('!',reason);
  return button;
}
export function mountIssue(host,button){
  const label=host.querySelector(':scope > span:first-child,:scope > label:first-child');
  if(host.matches('.editor-field')&&label)label.append(button);
  else host.prepend(button);
}
