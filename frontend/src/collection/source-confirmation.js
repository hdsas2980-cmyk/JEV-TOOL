// In-memory per-editor evidence; never stored in checkpoints or browser storage.
const canonical=value=>JSON.stringify(value,(_key,item)=>item&&typeof item==='object'&&!Array.isArray(item)?Object.fromEntries(Object.keys(item).sort().map(key=>[key,item[key]])):item);
export const sourceConfirmationText={
 'dingtalk.attendance':{label:'确认固定接口结构',notice:'采用钉钉v1固定记录结构；本步不验证应用授权或真实记录，可另行预览。'},
 'database.reader':{label:'核对实际来源结构',notice:'只读重新发现来源字段、唯一键与结构指纹；不读取业务记录，不写入目标或推进水位。'},
};
export function sourceEvidence(clock=()=>Date.now()) {
 let epoch=0,receipt=null;
 return {
  clear(){epoch++;receipt=null;},
  begin(source){this.clear();return {epoch,source:canonical(source)};},
  accept(ticket,current,result){
   if(ticket.epoch!==epoch||ticket.source!==canonical(current))throw new Error('来源已改变，请重新确认。');
   if(!result.validated||!result.source_confirmation||!Number.isFinite(result.expires_in)||result.expires_in<=0)throw new Error('来源未取得有效的结构确认。');
   receipt={source:ticket.source,token:result.source_confirmation,expires:clock()+result.expires_in*1000};
  },
  require(source){
   if(!receipt||receipt.source!==canonical(source)||receipt.expires<=clock())throw new Error('来源确认已失效，请返回来源重新核对。');
   return receipt.token;
  },
 };
}
