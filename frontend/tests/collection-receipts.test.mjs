import test from 'node:test';
import assert from 'node:assert/strict';
import {receiptPage,receiptDetail} from '../src/collection/receipt-model.js';
import {createReceiptNavigator} from '../src/collection/receipt-navigation.js';
import {renderCollection} from '../src/collection/model.js';
import {actionAllowed} from '../src/collection/permissions.js';
const item={run:{id:'a'.repeat(32),status:'interrupted',message:'<script>bad</script>',result:{stored:3,token:'secret'}},task_id:'task',version:1,caller:{username:'<admin>'},archive:null,can_archive:true,target_review_required:true};
test('receipt entry is administrator-only, public module access remains separate',()=>{
 assert.match(renderCollection({permissions:{owner:true}},'runs'),/collection-public-receipts/);
 assert.doesNotMatch(renderCollection({permissions:{role:'collection'}},'runs'),/collection-public-receipts/);
 assert.equal(actionAllowed({permissions:{owner:true}},'collection-public-receipts'),true);
 assert.equal(actionAllowed({permissions:{role:'collection'}},'collection-public-receipts'),false);
});
test('receipt list describes permanent retention and exposes exact search, detail and pagination',()=>{
 const html=receiptPage({items:[item],next_after:'b'.repeat(32),retention:'永久保留'},true);
 for(const text of ['运行编号','精确查询','返回上一页','下一页','查看','永久保留','不是提交时间倒序'])assert.ok(html.includes(text));
 assert.doesNotMatch(html,/<admin>/);
});
test('receipt details escape values, explain interrupted outcomes and never offer retry or delete',()=>{
 const html=receiptDetail({...item,retention:'不删除防重键'});
 for(const text of ['中断待核对','核对目标数据','不删除防重键','返回上一页','归档回执','旧备份'])assert.ok(html.includes(text));
 assert.doesNotMatch(html,/<script>|<admin>|secret|data-receipt-action="(?:retry|delete)"/);
 assert.match(receiptDetail({...item,can_archive:false}),/data-receipt-action="archive" disabled/);
 const archived=receiptDetail({...item,archive:{note:'<img>',actor:'admin',at:'now'}});
 assert.match(archived,/归档记录/);assert.doesNotMatch(archived,/<img>|data-receipt-action="archive"/);
});
test('receipt page and detail return stack commits only successful reads',async()=>{
 const rendered=[];let fail=false;
 const nav=createReceiptNavigator(async loc=>{if(fail)throw Error('offline');return {items:[],next_after:loc.after?null:'b'.repeat(32)};},(p,loc,back)=>rendered.push({loc,back}),()=>{});
 await nav.refresh();await nav.next();await nav.detail('a'.repeat(32));
 assert.equal(rendered.at(-1).loc.mode,'detail');await nav.back();assert.equal(rendered.at(-1).loc.after,'b'.repeat(32));
 fail=true;await nav.back();assert.equal(rendered.at(-1).loc.after,'b'.repeat(32));
 fail=false;await nav.back();assert.deepEqual(rendered.at(-1),{loc:{mode:'list'},back:false});
 await nav.search('a'.repeat(32));await nav.detail('a'.repeat(32));await nav.back();assert.equal(rendered.at(-1).loc.run_id,'a'.repeat(32));
});
test('late receipt responses cannot overwrite newer search or closed dialogs',async()=>{
 const waiting=[],rendered=[];let reads=0;
 const nav=createReceiptNavigator(loc=>{reads++;return new Promise(resolve=>waiting.push({loc,resolve}));},(p,loc)=>rendered.push(loc),()=>assert.fail());
 const old=nav.refresh(),next=nav.search('a'.repeat(32));waiting[1].resolve({items:[]});await next;waiting[0].resolve({items:[]});await old;
 assert.deepEqual(rendered,[{mode:'list',run_id:'a'.repeat(32)}]);
 const closing=nav.refresh();nav.close();waiting[2].resolve({items:[]});await closing;await nav.refresh();
 assert.equal(rendered.length,1);assert.equal(reads,3);
});
test('receipt display uses readable local time and metrics without changing archived interrupted outcome',()=>{
 const html=receiptDetail({...item,run:{...item.run,created_at:'2026-12-03T04:00:00Z'},archive:{at:'2026-12-03T04:10:00Z',actor:'admin',note:'checked',target_reviewed:true}});
 assert.match(html,/12:00:00/);assert.match(html,/写入: 3/);assert.match(html,/仍保留原中断状态/);assert.match(html,/中断（已人工核对）/);
 assert.doesNotMatch(html,/collected:|stored:|T04:00/);
 assert.match(receiptPage({items:[item],retention:'keep'}),/title="aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"/);
});
