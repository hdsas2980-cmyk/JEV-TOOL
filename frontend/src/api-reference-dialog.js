import {apiExample, authDescription, authFields, canDebug, executeTokenExample, fieldRows} from './api-docs.js';
const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const display = value => typeof value === 'object' ? JSON.stringify(value) : String(value ?? 'null');
function fieldsTable(fields, request = false) {
  if (!fields.length) return '<p class="muted">无'+(request ? '业务请求参数' : 'JSON字段')+'。</p>';
  const rows = fieldRows(fields).map(field => '<tr><td><code>'+escape(field.name)+'</code>'+(request?'<small class="api-field-example">'+escape({header:'Header',query:'Query',path:'Path',body:'JSON',form:'Form'}[field.location]||'')+'</small>':'')+'</td><td>'+escape(field.type)+'</td>'+(request ? '<td>'+escape(field.required === true ? '是' : field.required === false ? '否' : field.required)+'</td>' : '')+'<td>'+escape(field.description)+(request ? '<small class="api-field-example">默认：'+escape(display(field.defaultValue))+' · 示例：'+escape(display(field.example))+'</small>' : '')+'</td></tr>').join('');
  return '<div class="api-fields-wrap"><table class="data-table api-fields-table"><thead><tr><th>字段</th><th>类型</th>'+(request?'<th>必填</th>':'')+'<th>说明'+(request?' / 默认 / 示例':'')+'</th></tr></thead><tbody>'+rows+'</tbody></table></div>';
}
export function renderRequestReference(entry, example) {
  const relevant = entry.id === 'integration-query' ? entry.requestFields.filter(field => field.name in (example.scenario.request.query || {})).map(field => ({...field, required: true})) : entry.requestFields;
  const groups = [['path','路径参数'],['query','查询参数（Query）'],['body','请求体（JSON）'],['form','表单字段']];
  return '<h3>鉴权</h3><p>'+escape(authDescription(entry))+'</p>'+fieldsTable(authFields(entry), true)+'<h3>业务请求</h3><p>Content-Type：<code>'+escape(entry.contentType || '无请求体，无需Content-Type')+'</code></p>'+groups.filter(([key]) => relevant.some(field => field.location === key)).map(([key,label]) => '<h4>'+label+'</h4>'+fieldsTable(relevant.filter(field => field.location === key), true)).join('')+(relevant.length?'':'<p class="muted">无业务请求参数。</p>')+(entry.notes.length ? '<h3>使用边界</h3><ul class="api-reference-notes">'+entry.notes.map(note => '<li>'+escape(note)+'</li>').join('')+'</ul>' : '');
}
export function renderResponseReference(entry) {
  return '<h3>HTTP状态</h3><div class="api-status-list">'+entry.statuses.map(item => '<div><code>'+item.code+'</code><span>'+escape(item.description)+'</span></div>').join('')+'</div><h3>响应字段</h3><p class="muted">字段说明与请求参数分开。对象内的点号表示层级；错误响应见示例，不假定所有接口使用同一种错误外壳。</p>'+fieldsTable(entry.responseFields)+(entry.responseGroups||[]).map(group => '<h3>'+escape(group.title)+'</h3>'+fieldsTable(group.fields)).join('');
}
export function openApiReference(entry, {toast, makeDialogWindow}) {
  let selected = entry.scenarios[0].id, transport = 'query', active = 'request', busy = false, debugToken = '';
  const dlg = document.createElement('dialog'), controller = new AbortController();
  dlg.className = 'json-preview-dialog api-example-dialog'; makeDialogWindow(dlg);
  dlg.innerHTML = '<div class="json-preview-shell"><header class="editor-head"><h2>接口说明</h2><button type="button" class="icon-close" data-example-close aria-label="关闭接口说明">×</button></header><div class="api-reference-toolbar"><strong>'+escape(entry.name)+'</strong><code>'+escape(entry.method+' '+entry.path)+'</code><p>'+escape(entry.summary)+'</p><div class="api-reference-selectors"><label>调用场景<select data-example-scenario aria-label="调用场景">'+entry.scenarios.map(item => '<option value="'+escape(item.id)+'">'+escape(item.label)+'</option>').join('')+'</select></label>'+(entry.auth === 'token' ? '<label>Token传递方式<select data-example-transport aria-label="Token传递方式"><option value="query">Query access_token</option><option value="bearer">Authorization: Bearer</option></select></label>' : '')+'</div></div><div class="api-reference-tabs" role="tablist" aria-label="接口说明分区">'+[['request','请求'],['response','响应'],['examples','示例'],['debug','调试']].map(([id,name]) => '<button type="button" role="tab" id="api-tab-'+id+'" aria-controls="api-reference-panel" data-reference-tab="'+id+'" aria-selected="'+(id === active)+'">'+name+'</button>').join('')+'</div><div class="api-example-body" id="api-reference-panel" role="tabpanel" aria-labelledby="api-tab-request" tabindex="0"></div><footer class="editor-foot"><span class="muted">示例占位符需替换；不会自动执行。</span><button type="button" class="button primary" data-example-close>关闭</button></footer></div>';
  const pane = dlg.querySelector('[role="tabpanel"]');
  const example = () => apiExample(entry, selected, transport, window.location.origin);
  const render = () => {
    const previousToken = dlg.querySelector('[data-example-token]');
    if (previousToken) debugToken = previousToken.value;
    const data = example();
    dlg.querySelectorAll('[data-reference-tab]').forEach(button => {button.setAttribute('aria-selected', String(button.dataset.referenceTab === active));button.tabIndex = button.dataset.referenceTab === active ? 0 : -1;});
    pane.setAttribute('aria-labelledby', 'api-tab-'+active);
    if (active === 'request') pane.innerHTML = renderRequestReference(entry, data);
    if (active === 'response') pane.innerHTML = renderResponseReference(entry);
    if (active === 'examples') pane.innerHTML = '<p class="notice">以下为示例，不是实时结果。复制内容仅含占位符，不包含调试Token。cURL可导入Apifox或用于Bash；PowerShell请导入工具或调整命令语法。</p><h3>请求示例</h3><button class="button secondary" data-example-copy="http">复制HTTP示例</button><pre class="api-example-code">'+escape(data.http)+'</pre><h3>cURL（导入Apifox）</h3><button class="button secondary" data-example-copy="curl">复制cURL</button><pre class="api-example-code">'+escape(data.curl)+'</pre><h3>响应示例</h3>'+data.responses.map(item => '<section class="api-response-example"><h4>HTTP '+item.status+' · '+escape(item.label)+(item.partial?'（仅展示部分字段）':'')+'</h4>'+(item.binary ? '<p>Content-Type: image/jpeg。响应为JPEG二进制，cURL保存至normalized.jpg；不是JSON。</p>' : '<pre class="api-example-code">'+escape(JSON.stringify(item.body,null,2))+'</pre>')+'</section>').join('');
    if (active === 'debug') {
      if (!canDebug(entry)) {pane.innerHTML = '<p class="notice">此窗口不执行本接口。管理操作及业务写入仅提供可复制示例，请通过既有工作台入口或受控外部工具操作。</p>';return;}
      const image = entry.debug === 'image';
      pane.innerHTML = '<p class="notice">'+(image?'仅处理你选择的本次图片，不保存原图、不训练模板；规范图片测试固定返回Base64以便预览。':'只读查询；不会触发任务或写入业务数据。')+' 不携带管理员Cookie。Token仅在当前窗口使用，不持久化。</p><label class="editor-field"><span>请求URL（请替换占位符）</span><input data-example-url aria-label="调试请求URL" value="'+escape(data.request.url)+'" '+(image?'readonly':'')+'></label><label class="editor-field"><span>短期access_token</span><input type="password" autocomplete="off" data-example-token aria-label="短期access_token"></label>'+(image?'<label class="editor-field"><span>额外表单字段（编辑器JSON，发送时转为表单；不是JSON请求体）</span><textarea data-example-body rows="6" aria-label="图片表单字段">'+escape(JSON.stringify(Object.fromEntries(Object.entries(data.request.form||{}).filter(([key]) => !['template_id','image','output_type'].includes(key))), null, 2))+'</textarea></label><div class="api-example-actions"><select data-example-template aria-label="选择识别模板"><option value="">请先读取模板</option></select><input type="file" accept="image/jpeg,image/png,image/webp" data-example-image aria-label="选择待处理图片"><button type="button" class="button secondary" data-example-templates>用Token读取模板</button></div>':'')+'<div class="api-example-actions"><button type="button" class="button primary" data-example-test>'+(image?'执行图片测试':'执行只读调用')+'</button></div><section data-example-result aria-live="polite"><p class="muted">尚未执行；这里仅显示实际调用结果。</p></section>';
    }
    const tokenInput = dlg.querySelector('[data-example-token]');
    if (tokenInput) tokenInput.value = debugToken;
    pane.scrollTop = 0;
  };
  const close = () => {debugToken='';controller.abort();dlg.close();dlg.remove();};
  dlg.addEventListener('change', event => {
    if (event.target.matches('[data-example-scenario], [data-example-transport]')) {
      selected = dlg.querySelector('[data-example-scenario]').value;
      transport = dlg.querySelector('[data-example-transport]')?.value || 'query';render();
    }
  });
  dlg.addEventListener('keydown', event => {
    if (!event.target.matches('[data-reference-tab]') || !['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
    event.preventDefault();const tabs = [...dlg.querySelectorAll('[data-reference-tab]')], index = tabs.indexOf(event.target);
    const next = event.key === 'Home'?0:event.key === 'End'?tabs.length-1:(index+(event.key === 'ArrowRight'?1:-1)+tabs.length)%tabs.length;
    if (!busy) {active=tabs[next].dataset.referenceTab;render();tabs[next].focus();}
  });
  dlg.addEventListener('click', async event => {
    if (event.target.closest('[data-example-close]')) return close();
    const tab = event.target.closest('[data-reference-tab]');
    if (tab && !busy) {active=tab.dataset.referenceTab;render();return;}
    const copy = event.target.closest('[data-example-copy]');
    if (copy) {try {await navigator.clipboard.writeText(example()[copy.dataset.exampleCopy]);toast('示例已复制，请替换占位符后调用。','success');}catch {toast('复制失败，请手动选择示例内容复制。','error');}return;}
    const load = event.target.closest('[data-example-templates]'), run = event.target.closest('[data-example-test]');
    if ((!load && !run) || busy) return;
    busy = true;dlg.querySelectorAll('button:not([data-example-close]),select').forEach(node => node.disabled = true);
    const token = dlg.querySelector('[data-example-token]')?.value;
    try {
      if (load) {
        const data = await executeTokenExample('/v1/ocr/templates', {method:'GET',signal:controller.signal}, token, fetch, window.location.origin, transport);
        if (!dlg.isConnected) return;
        const select = dlg.querySelector('[data-example-template]');select.innerHTML='<option value="">请选择模板</option>';
        for (const item of data.items || []) {if (!['identity','card'].includes(item.kind)) continue;const option=document.createElement('option');option.value=item.id;option.textContent=item.name;select.append(option);}
        toast('模板目录已读取。','success');return;
      }
      let options = {method:'GET',signal:controller.signal}, url = dlg.querySelector('[data-example-url]').value;
      if (entry.debug === 'image') {
        const file = dlg.querySelector('[data-example-image]').files[0], template = dlg.querySelector('[data-example-template]').value;
        if (!file) throw new Error('请选择图片文件。');if (file.size > 12*1024*1024) throw new Error('图片不能超过12MiB。');if (!template) throw new Error('请先读取并选择识别模板。');
        const fields=JSON.parse(dlg.querySelector('[data-example-body]').value || '{}');
        if (!fields || Array.isArray(fields) || typeof fields !== 'object') throw new Error('表单字段必须是JSON对象。');
        const form=new FormData();for (const [key,value] of Object.entries(fields)) {if (['image','template_id','output_type'].includes(key)) continue;form.set(key,typeof value === 'object'?JSON.stringify(value):String(value));}
        form.set('image',file);form.set('template_id',template);if (entry.id === 'ocr-normalize') form.set('output_type','base64');
        options={method:'POST',body:form,signal:controller.signal};url=entry.path;
      } else {
        const parsed = new URL(url, window.location.origin);parsed.searchParams.delete('access_token');
        if (/\{\{|%7B%7B/i.test(parsed.href)) throw new Error('请先替换URL内的业务参数占位符。');
      }
      const out=await executeTokenExample(url, options, token, fetch, window.location.origin, transport);
      if (!dlg.isConnected) return;
      const result=dlg.querySelector('[data-example-result]'), image=out?.image||out?.processing?.normalized_image;
      const shown=JSON.parse(JSON.stringify(out)), shownImage=shown?.image||shown?.processing?.normalized_image;
      if(shownImage?.data_base64) shownImage.data_base64='[图片已在下方预览；实际接口返回完整纯Base64]';
      result.innerHTML='<h3>实际响应</h3><pre class="api-example-code">'+escape(JSON.stringify(shown,null,2))+'</pre>';
      if (image?.data_base64 && image.media_type === 'image/jpeg') {
        const preview=document.createElement('img');preview.src='data:image/jpeg;base64,'+image.data_base64;preview.alt='规范图片';preview.className='api-image-preview';result.append(preview);
        const download=document.createElement('a');download.href=preview.src;download.download='normalized-card.jpg';download.textContent='下载规范图片';result.append(download);
      }
      toast('接口响应已返回，请查看实际结果。','success');
    } catch(error) {
      if (!dlg.isConnected) return;
      const result=dlg.querySelector('[data-example-result]');if(result)result.innerHTML='<h3>调用失败</h3><pre class="api-example-code">'+escape(error.message)+'</pre>';
      toast(error.message,'error');
    } finally {busy=false;if(dlg.isConnected)dlg.querySelectorAll('button,select').forEach(node => node.disabled=false);}
  });
  dlg.addEventListener('cancel', event => {event.preventDefault();close();});
  render();document.body.append(dlg);dlg.showModal();
}
