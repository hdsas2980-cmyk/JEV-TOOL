// One run is scoped to this dialog. Each account advances independently; no background replay.
export const operationFor=state=>['bind','repair'].includes(state)?'bind':['deliver','update','resume'].includes(state)?'deliver':null;
export function category(state){
  if(operationFor(state)==='bind')return 'bind';
  if(state==='resume')return 'update';
  return operationFor(state)||state==='verified'?state:'issue';
}
export function mergeResults(branches){
  const results=[];
  for(const branch of branches){
    const numbers=new Map(),keys=new Set();
    for(const page of branch.pages){
      for(const row of page.rows){
        const key=String(row.record_id),code=String(row.number).toLowerCase();
        if(keys.has(key))throw new Error(`${branch.name}：来源 RecordID 重复，请重新检查。`);
        keys.add(key);
        const item={branch,page,row,state:row.state,selected:false};
        const other=numbers.get(code);
        if(other)other.state=item.state='duplicate';
        else numbers.set(code,item);
        results.push(item);
      }
    }
  }
  return results;
}

export async function scanBranch(branch,request,scope,run,progress){
  const cursors=new Set();
  let after=null;
  do{
    if(run.stop)return;
    const body={...scope,mode:'preview',org_code:branch.code,limit:50,after};
    const page=await request(body);
    if(!Array.isArray(page.rows)||!['empty','verified','blocked','ready'].includes(page.status))throw new Error('检查未完成，请核对任务与组织配置。');
    branch.pages.push({...page,body});
    progress(page.rows.length);
    after=page.next;
    if(after!=null){
      if(typeof after!=='string'||!/^[-]?[1-9]\d{0,18}$/.test(after)||cursors.has(after))throw new Error('来源游标异常，请核对 RecordID。');
      cursors.add(after);
    }
  }while(after!=null);
  branch.complete=true;
}

// A write consumes this page's digest, not the whole organization's check.
// Re-read exactly the checked slice. Never accept a shifted cursor or changed identities.
async function refreshPage(page,request){
  const fresh=await request(page.body);
  if(!['ready','verified','blocked'].includes(fresh.status)||!Array.isArray(fresh.rows)||
    fresh.next!==page.next||fresh.rows.length!==page.rows.length||
    fresh.rows.some((r,i)=>r.record_id!==page.rows[i].record_id||r.number!==page.rows[i].number)||
    (fresh.status==='ready'&&!fresh.confirm))throw new Error('来源清单变化或未核实');
  page.rows=fresh.rows;
  page.confirm=fresh.status==='ready'?fresh.confirm:null;
}

function failureMessage(result){
  if(result.status==='drift')return '检查后资料或任务发生变化，请复查后再操作。';
  if(result.status==='confirmation_required')return '清单已变化，未执行写入。';
  const failed=result.rows?.find(row=>['writeback_failed','binding_writeback_failed'].includes(row.state));
  if(failed)return `${failed.number}：${failed.writeback_error||'NX 回填失败，请检查回填过程和权限。'}`;
  return '操作未全部完成，请核对检查结果。';
}

export async function applySelection(items,mode,request,run,progress){
  const batches=new Map();
  for(const {page,branch,row,state} of items){
    if(!branch.complete||!page.confirm||!operationFor(state)||operationFor(state)!==mode)throw new Error('选择已失效，请重新检查。');
    if(!batches.has(branch))batches.set(branch,new Map());
    const pages=batches.get(branch);
    if(!pages.has(page))pages.set(page,[]);
    pages.get(page).push(row.record_id);
  }
  await Promise.all([...batches].map(async ([branch,pages])=>{
    branch.error='';
    for(const [page,selected] of pages){
      if(run.stop)return;
      const confirm=page.confirm;
      page.confirm=null;
      try{
        const result=await request({...page.body,mode,confirm,selected});
        const previous=new Map(page.rows.map(row=>[row.record_id,row.state]));
        const sameRows=result.rows?.length===page.rows.length&&result.rows.every((row,i)=>
          row.record_id===page.rows[i].record_id&&row.number===page.rows[i].number);
        if(sameRows)page.rows=result.rows;
        const completed=sameRows?result.rows.filter(row=>selected.includes(row.record_id)&&
          (row.state==='verified'||(mode==='bind'&&['resume','update'].includes(row.state)&&operationFor(previous.get(row.record_id))==='bind'))).length:0;
        if(result.status!=='reconcile_required'||result.attempted!==selected.length||completed!==selected.length){
          progress(result.status==='confirmation_required'?0:Math.min(completed,result.attempted||0));
          branch.error=failureMessage(result);
        }else progress(completed);
      }catch(error){branch.error=`${error.message} 请核对本次结果。`;}
      if(run.stop)return;
      if(branch.error||page.rows.some(row=>operationFor(row.state))){
        try{await refreshPage(page,request);}
        catch(error){branch.error+=` 本批复查失败：${error.message}，请重新检查。`;}
      }
      if(branch.error)return;
    }
  }));
}
