// Commit navigation and its return stack only after a successful, current read.
export function createAuditNavigator(read,render,failed) {
 let page=null,location={archive:null,offset:0},history=[],epoch=0,closed=false;
 return {
  close(){closed=true;epoch++;},
  async go(action){
   if(closed)return;
   let next={...location},stack=[...history];
   if(action==='current'){next={archive:null,offset:0};stack=[];}
   else if(!page)return;
   else if(action==='return'&&stack.length)next=stack.pop();
   else if(action==='older'&&page.older_archive){stack.push(location);next={archive:page.older_archive,offset:0};}
   else if(action==='next'&&page.next_offset!==null)next.offset=page.next_offset;
   else if(action==='previous'&&page.previous_offset!==null)next.offset=page.previous_offset;
   else return;
   const own=++epoch;
   try {
    const result=await read(next);
    if(closed||own!==epoch)return;
    page=result;location=next;history=stack;render(page,history.length>0);
   }catch(error){if(!closed&&own===epoch)failed(error);}
  }
 };
}
