// Read navigation never locks close/back; only the latest successful read commits.
export function createReceiptNavigator(read,render,failed){
 let current={mode:'list'},page=null,history=[],epoch=0,closed=false;
 const load=async(next,stack)=>{if(closed)return;const own=++epoch;try{const value=await read(next);if(closed||own!==epoch)return;current=next;history=stack;page=value;render(value,next,history.length>0);}catch(error){if(!closed&&own===epoch)failed(error);}};
 return {
  refresh:()=>load(current,history),
  all:()=>load({mode:'list'},[]),
  search:run_id=>load({mode:'list',...(run_id?{run_id}:{})},[]),
  detail:id=>load({mode:'detail',id},[...history,current]),
  next:()=>page?.next_after?load({mode:'list',after:page.next_after},[...history,current]):Promise.resolve(),
  back:()=>history.length?load(history.at(-1),history.slice(0,-1)):Promise.resolve(),
  close:()=>{closed=true;epoch++;},
 };
}
