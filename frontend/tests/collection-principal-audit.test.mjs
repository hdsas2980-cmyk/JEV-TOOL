import test from 'node:test';
import assert from 'node:assert/strict';
import {createAuditNavigator} from '../src/collection/principal-audit-navigation.js';
import {auditPage,auditArchiveMessage} from '../src/collection/principal-audit-model.js';
import {renderPrincipals} from '../src/collection/principal-model.js';
const page=(id=null,older='batch1')=>({archive_id:id,items:[],total:51,next_offset:50,previous_offset:null,older_archive:older});
function harness(){
 const pending=[],renders=[],errors=[];
 const nav=createAuditNavigator(location=>new Promise((resolve,reject)=>pending.push({location,resolve,reject})),(...v)=>renders.push(v),e=>errors.push(e));
 return {nav,pending,renders,errors};
}
test('failed older read leaves successful return stack and current page intact',async()=>{
 const h=harness();let p=h.nav.go('current');h.pending[0].resolve(page());await p;
 p=h.nav.go('older');h.pending[1].reject(new Error('offline'));await p;
 assert.equal(h.errors.length,1);assert.equal(h.renders.length,1);
 p=h.nav.go('older');h.pending[2].resolve(page('batch1','batch0'));await p;
 p=h.nav.go('return');assert.deepEqual(h.pending[3].location,{archive:null,offset:0});h.pending[3].resolve(page());await p;
 assert.equal(h.renders.at(-1)[1],false);
});
test('failed return preserves navigation history for a retry',async()=>{
 const h=harness();let p=h.nav.go('current');h.pending[0].resolve(page());await p;
 p=h.nav.go('older');h.pending[1].resolve(page('batch1'));await p;
 p=h.nav.go('return');h.pending[2].reject(new Error('offline'));await p;
 p=h.nav.go('return');assert.deepEqual(h.pending[3].location,{archive:null,offset:0});h.pending[3].resolve(page());await p;
 assert.equal(h.renders.at(-1)[1],false);
});
test('fast navigation discards stale success and error without duplicate history',async()=>{
 const h=harness();let p=h.nav.go('current');h.pending[0].resolve(page());await p;
 const a=h.nav.go('older'),b=h.nav.go('current');h.pending[2].resolve(page());await b;
 h.pending[1].resolve(page('stale'));await a;
 assert.equal(h.renders.at(-1)[0].archive_id,null);assert.equal(h.renders.at(-1)[1],false);
 const c=h.nav.go('older'),d=h.nav.go('current');h.pending[4].resolve(page());await d;
 h.pending[3].reject(new Error('stale'));await c;assert.equal(h.errors.length,0);
});
test('closed dialog never renders or reports pending result',async()=>{
 const h=harness();const p=h.nav.go('current');h.nav.close();h.pending[0].resolve(page());await p;
 await h.nav.go('older');assert.equal(h.renders.length,0);assert.equal(h.pending.length,1);
});
test('paging preserves current batch and returns to originating offset',async()=>{
 const h=harness();let p=h.nav.go('current');h.pending[0].resolve(page());await p;
 p=h.nav.go('next');assert.equal(h.pending[1].location.offset,50);h.pending[1].resolve({...page(),next_offset:null,previous_offset:0});await p;
 p=h.nav.go('older');h.pending[2].resolve(page('batch1'));await p;
 p=h.nav.go('return');assert.equal(h.pending[3].location.offset,50);h.pending[3].resolve(page());await p;
});
test('audit content escapes fields and exposes every return/paging control',()=>{
 const html=auditPage({...page('<script>'),items:[{actor:'<img>',principal_id:'<svg>',action:'<script>',at:'bad',revision:'<iframe>'}]},true);
 assert.doesNotMatch(html,/<script>|<img>|<svg>|<iframe>/);
 for(const action of ['current','return','previous','next','older'])assert.ok(html.includes('data-audit-nav="'+action+'"'));
 assert.match(auditArchiveMessage({count:10000,first_revision:1,last_revision:10000}),/历史不删除，账户和权限不变/);
});
test('capacity fallback uses audit count rather than account count',()=>{
 const html=renderPrincipals({principals:{items:[],audit:[{at:'bad'}]}});
 assert.match(html,/当前 1 \/ 10000/);assert.match(html,/collection-principal-audit-archive/);
});
