export const tlsFields=()=>'<label>TLS CA文件<input name="tls_ca" maxlength="1024" autocomplete="off"></label><label data-mssql-tls>证书校验<select name="tls_mode"><option value="verify">校验证书与服务器名（默认）</option><option value="local-encrypted">仅本机加密例外（不校验证书）</option></select></label><label data-mssql-tls>证书服务器名<input name="tls_server_name" maxlength="253" placeholder="留空使用主机IP"></label><p class="wide collection-hint" data-tls-notice></p>';
export function tlsDefinition(values) {
 if(values.engine==='sqlite')return {};
 const result={tls_ca:values.tls_ca||''};
 if(values.engine==='mssql'){
  result.tls_mode=values.tls_mode||'verify';result.tls_server_name=values.tls_server_name||'';
  if(!['verify','local-encrypted'].includes(result.tls_mode))throw new Error('证书策略无效。');
  if(result.tls_mode==='local-encrypted'){
   const parts=(values.host||'').split('.'),local=values.host==='::1'||parts.length===4&&parts[0]==='127'&&parts.every(v=>/^(0|[1-9]\d{0,2})$/.test(v)&&Number(v)<=255);
   if(!local||result.tls_ca||result.tls_server_name)throw new Error('本机加密例外仅允许回环IP，须清空CA与证书服务器名；远端连接不能关闭校验。');
  }
 }
 if(result.tls_mode!=='local-encrypted'&&!result.tls_ca)throw new Error('请填写TLS CA文件，不能以加密连接代替证书校验。');
 return result;
}
export function bindTlsFields(form) {
 const sync=()=>{
  const engine=form.elements.engine.value,local=engine==='mssql'&&form.elements.tls_mode.value==='local-encrypted';
  for(const node of form.querySelectorAll('[data-mssql-tls]'))node.hidden=engine!=='mssql';
  form.elements.tls_ca.required=engine!=='sqlite'&&!local;
  form.querySelector('[data-tls-notice]').textContent=local?'仅本机测试：连接仍加密，但不校验服务器身份。仅限回环IP，保存需再次确认。':'默认校验证书。CA须为服务所在主机的文件路径；SQL Server证书名与连接IP不同时，填写证书中的服务器名。';
 };
 form.addEventListener('change',sync);sync();
}
export const localTlsConfirmation={title:'确认仅本机加密例外',message:'该连接不校验SQL Server证书，仅允许明确的回环IP。不得用于远端数据库；此选择会保存到采集配置。',confirmText:'仅本机使用',cancelText:'返回检查',tone:'warning'};
