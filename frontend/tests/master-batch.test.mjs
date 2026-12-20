import test from 'node:test';
import assert from 'node:assert/strict';
import {applySelection,mergeResults,operationFor,scanBranch} from '../src/master-batch.js';

const branch=code=>({code,name:`org ${code}`,pages:[],complete:false});
const scope={version:12,date_field:'CreateTime',date_from:'2026-12-14'};
const ignore=()=>{};
function model(count,state='bind'){
  const calls=[],seen=new Set();
  const request=async body=>{
    calls.push(body);
    const offset=body.after===null?0:Number(body.after),end=Math.min(offset+body.limit,count);
    const confirm=`${body.org_code}-${offset}`;
    if(body.mode!=='preview'){
      assert.equal(body.confirm,confirm);
      assert.ok(body.selected.length<=50);
      for(const id of body.selected){
        const key=`${body.org_code}:${id}`;
        assert.ok(!seen.has(key));seen.add(key);
      }
    }
    const rows=Array.from({length:end-offset},(_,i)=>{
      const record_id=String(offset+i+1);
      return {record_id,number:'M'+record_id,state:seen.has(`${body.org_code}:${record_id}`)?'verified':state};
    });
    return {rows,confirm,next:end<count?String(end):null,status:body.mode==='preview'?'ready':'reconcile_required',attempted:body.selected?.length||0};
  };
  return {request,calls,seen};
}
for(const [state,action] of [['bind','bind'],['update','deliver'],['deliver','deliver']]){
  test(`3238 rows x 5 targets: automatic traversal and one selected ${state} run`,async()=>{
    const branches=['01','02','03','04','05'].map(branch),fixture=model(3238,state);
    await Promise.all(branches.map(b=>scanBranch(b,fixture.request,scope,{},ignore)));
    assert.equal(fixture.calls.length,65*5);
    assert.equal(fixture.seen.size,0);
    const rows=mergeResults(branches);assert.equal(rows.length,3238*5);
    let completed=0;
    await applySelection(rows,action,fixture.request,{},n=>completed+=n);
    assert.equal(completed,3238*5);assert.equal(fixture.seen.size,completed);
    assert.ok(fixture.calls.every(c=>c.version===12&&!('origin' in c)&&c.date_from===scope.date_from));
    assert.equal(fixture.calls.length,65*5*2);
    assert.ok(mergeResults(branches).every(item=>item.state==='verified'));
  });
}
test('unknown response halts one account, never retries; others finish',async()=>{
  const branches=['01','02'].map(branch),fixture=model(105,'deliver');
  await Promise.all(branches.map(b=>scanBranch(b,fixture.request,scope,{},ignore)));
  let failed=0,done=0;const attempts=[];
  const request=body=>{if(body.org_code==='01'&&body.after==='50'){failed++;attempts.push(body.mode);throw new Error('timeout');}return fixture.request(body);};
  await applySelection(mergeResults(branches),'deliver',request,{},n=>done+=n);
  assert.equal(failed,2);assert.equal(done,155);assert.equal(branches[0].complete,true);
  assert.deepEqual(branches[0].pages.map(p=>p.confirm),[null,null,'01-100']);assert.equal(branches[1].complete,true);
  assert.deepEqual(attempts,['deliver','preview']);assert.match(branches[0].error,/timeout/);assert.equal(fixture.seen.has('01:101'),false);
});
test('empty filtered windows, signed cursors, cross-page duplicate codes, stopped runs',async()=>{
  const b=branch('01'),ids=['-9007199254740993','-9007199254740992',null];let n=0;
  await scanBranch(b,async body=>{assert.equal(body.after,ids[n-1]??null);const next=ids[n++];return {status:'ready',confirm:'x',next,rows:n===2?[]:[{record_id:String(n),number:n===1?'V001':'v001',state:'bind'}]};},scope,{},ignore);
  assert.deepEqual(mergeResults([b]).map(r=>r.state),['duplicate','duplicate']);
  const stopped=branch('02'),run={},fixture=model(120);
  await scanBranch(stopped,fixture.request,scope,run,()=>{run.stop=true;});
  assert.equal(stopped.complete,false);assert.equal(stopped.pages.length,1);
  await assert.rejects(applySelection(mergeResults([stopped]),'bind',fixture.request,{},ignore));
  assert.equal(fixture.seen.size,0);
});
test('first binding is never implicitly converted to delivery; remaining updates use new digest',async()=>{
  const b=branch('01'),fixture=model(51);
  await scanBranch(b,fixture.request,scope,{},ignore);
  const rows=mergeResults([b]);
  await assert.rejects(applySelection(rows,'deliver',fixture.request,{},ignore));
  assert.equal(operationFor('repair'),'bind');assert.equal(operationFor('resume'),'deliver');
  await applySelection([rows[49],rows[50]],'bind',fixture.request,{},ignore);
  assert.deepEqual([...fixture.seen],['01:50','01:51']);
  assert.ok(b.pages[0].confirm);assert.equal(b.pages[1].confirm,null);
});

for(const mode of ['deliver','bind'])test(`${mode} failure: only recheck affected slice, keep other rows selectable`,async()=>{
  const b=branch('G001'),fixture=model(585,mode);
  await scanBranch(b,fixture.request,scope,{},ignore);
  const calls=[],items=mergeResults([b]);
  const request=async body=>{
    calls.push(body.mode);
    const page=await fixture.request({...body,mode:'preview'});
    page.rows[0].state=body.mode==='preview'?'repair':'writeback_failed';
    page.rows[0].writeback_error='SQL Server 15517';
    return {...page,status:body.mode==='preview'?'ready':'writeback_failed',confirm:'new',attempted:1};
  };
  await applySelection([items[550]],mode,request,{},ignore);
  assert.deepEqual(calls,[mode,'preview']);assert.match(b.error,/15517/);
  const fresh=mergeResults([b]);assert.equal(fresh[550].state,'repair');assert.equal(fresh[550].page.confirm,'new');
  assert.equal(fresh.filter(i=>i.branch.complete&&i.page.confirm&&operationFor(i.state)).length,585);
  assert.equal(fresh[0].page.confirm,'G001-0');assert.ok(fresh.every(i=>!i.selected));
});
test('shifted source cannot replace a failed page or invalidate the others',async()=>{
  const b=branch('01'),fixture=model(55,'deliver');
  await scanBranch(b,fixture.request,scope,{},ignore);
  const calls=[];
  await applySelection(mergeResults([b]),'deliver',async body=>{
    calls.push(body.mode);
    const result=await fixture.request({...body,mode:'preview'});
    result.rows[0].number='changed';return {...result,status:body.mode==='preview'?'ready':'confirmation_required'};
  },{},ignore);
  assert.deepEqual(calls,['deliver','preview']);assert.equal(b.pages[0].rows[0].number,'M1');
  assert.equal(b.pages[0].confirm,null);assert.ok(b.pages[1].confirm);assert.match(b.error,/重新检查/);
});

import {resultRows,workbook} from '../src/master-export.js';
import {unzipSync,strFromU8} from 'fflate';
test('export preserves identifiers, masks protected details and stores formulas only as text',()=>{
  const row={number:'=2+3',record_id:'-9007199254740993',differences:[{label:'名称',expected:'甲&乙<新>',actual:'旧'},{label:'税号',actual:'secret',expected:'secret',note:'不展示'}]};
  const branch={name:'测试',code:'001',route:{account_id:'01'}};
  const rows=[...resultRows([{row,branch}],{name:'客户'},()=>({label:'异常',tip:'核对'}))];
  assert.equal(rows.length,3);
  const sheet=strFromU8(unzipSync(workbook(rows))['xl/worksheets/sheet1.xml']);
  for(const v of ['>001<','>01<','>-9007199254740993<','>=2+3<','甲&amp;乙&lt;新&gt;','不展示'])assert.ok(sheet.includes(v));
  assert.doesNotMatch(sheet,/secret|<f>/);
});
