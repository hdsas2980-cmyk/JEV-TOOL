import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {sourceEvidence,sourceConfirmationText} from '../src/collection/source-confirmation.js';
import {runCredentialSummary} from '../src/collection/credential-model.js';
const result={validated:true,source_confirmation:'ephemeral',expires_in:600};
test('only matching, non-expired source proof allows target save',()=>{
 let time=0;const evidence=sourceEvidence(()=>time),source={kind:'test',nested:{a:1,b:2}};
 const ticket=evidence.begin(source);evidence.accept(ticket,{nested:{b:2,a:1},kind:'test'},result);
 assert.equal(evidence.require(source),'ephemeral');
 assert.throws(()=>evidence.require({...source,kind:'changed'}),/失效/);
 time=600000;assert.throws(()=>evidence.require(source),/失效/);
});
test('return, new editor, failure and late responses cannot inherit success',()=>{
 const evidence=sourceEvidence(),source={kind:'test'},ticket=evidence.begin(source);
 evidence.accept(ticket,source,result);evidence.clear();
 assert.throws(()=>evidence.require(source),/失效/);assert.throws(()=>evidence.accept(ticket,source,result),/改变/);
 assert.throws(()=>sourceEvidence().require(source),/失效/);
 const again=evidence.begin(source);assert.throws(()=>evidence.accept(again,source,{validated:false}),/未取得/);
 assert.throws(()=>evidence.require(source),/失效/);
});
test('changed source rejects in-flight result',()=>{
 const evidence=sourceEvidence(),ticket=evidence.begin({id:1});
 assert.throws(()=>evidence.accept(ticket,{id:2},result),/改变/);
});
test('source descriptions separate fixed protocol, live metadata and decoded message',()=>{
 assert.match(sourceConfirmationText['dingtalk.attendance'].notice,/不验证应用授权/);
 assert.equal(sourceConfirmationText['mqtt.subscription'],undefined);
 assert.match(sourceConfirmationText['database.reader'].notice,/不读取业务记录/);
});
test('workflow sends explicit consent and ephemeral receipt without checkpoint persistence',async()=>{
 const src=await readFile(new URL('../src/collection/draft-workflow.js',import.meta.url),'utf8');
 assert.match(src,/setBusy\(false\);evidence.accept\(ticket,source\(\),result\)/);
 assert.match(src,/source:spec,confirm:true/);assert.match(src,/source_confirmation:sourceConfirmation/);
 assert.match(src,/evidence.require\(definition.source\)/);assert.match(src,/back.onclick=\(\)=>\{evidence.clear/);
 assert.doesNotMatch(src,/localStorage|sessionStorage/);
});
test('runs show explicit adapter identity and never invent history',()=>{
 assert.match(runCredentialSummary({adapter:{id:'<mqtt>',version:1}}),/适配器 &lt;mqtt&gt; · v1/);
 assert.match(runCredentialSummary({}),/历史记录未固定适配器版本/);
});
