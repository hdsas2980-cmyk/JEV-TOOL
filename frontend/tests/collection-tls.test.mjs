import test from 'node:test';
import assert from 'node:assert/strict';
import {tlsDefinition,tlsFields,bindTlsFields} from '../src/collection/tls-fields.js';
test('external databases require CA by default; SQLite omits external TLS options',()=>{
 for(const engine of ['mssql','mysql'])assert.throws(()=>tlsDefinition({engine}),/CA/);
 assert.deepEqual(tlsDefinition({engine:'sqlite',tls_mode:'local-encrypted'}),{});
 assert.deepEqual(tlsDefinition({engine:'mssql',tls_ca:'CA.pem'}),{tls_ca:'CA.pem',tls_mode:'verify',tls_server_name:''});
});
for(const host of ['192.168.0.2','localhost','127.1','127.999.0.1','127.0.0.1.example','::'])test('cannot bypass remote identity '+host,()=>{
 assert.throws(()=>tlsDefinition({engine:'mssql',host,tls_mode:'local-encrypted'}),/回环IP/);
});
test('explicit loopback mode never discards supplied CA or certificate identity',()=>{
 for(const host of ['127.0.0.1','127.0.0.2','::1'])assert.equal(tlsDefinition({engine:'mssql',host,tls_mode:'local-encrypted'}).tls_mode,'local-encrypted');
 for(const extra of [{tls_ca:'CA.pem'},{tls_server_name:'db.test'}])assert.throws(()=>tlsDefinition({engine:'mssql',host:'127.0.0.1',tls_mode:'local-encrypted',...extra}),/清空CA/);
});
test('changing engine does not send hidden SQL Server policy to MySQL',()=>{
 assert.deepEqual(tlsDefinition({engine:'mysql',tls_ca:'CA.pem',tls_mode:'local-encrypted',tls_server_name:'unused'}),{tls_ca:'CA.pem'});
});
test('TLS fields label verified default and local exception honestly',()=>{
 const html=tlsFields();assert.match(html,/校验证书与服务器名（默认）/);assert.match(html,/不校验证书/);assert.match(html,/name="tls_server_name"/);
});
test('required CA follows visible engine and explicit policy',()=>{
 const labels=[{},{}],notice={},handlers={};
 const form={elements:{engine:{value:'mssql'},tls_mode:{value:'verify'},tls_ca:{}},querySelectorAll:()=>labels,querySelector:()=>notice,addEventListener:(name,fn)=>handlers[name]=fn};
 bindTlsFields(form);assert.equal(form.elements.tls_ca.required,true);assert.equal(labels[0].hidden,false);
 form.elements.tls_mode.value='local-encrypted';handlers.change();assert.equal(form.elements.tls_ca.required,false);assert.match(notice.textContent,/不校验服务器身份/);
 form.elements.engine.value='mysql';handlers.change();assert.equal(form.elements.tls_ca.required,true);assert.equal(labels[0].hidden,true);
 form.elements.engine.value='sqlite';handlers.change();assert.equal(form.elements.tls_ca.required,false);
});
