// Preserve disabled state owned by validation/permissions when a request finishes.
export function createBusyControls(root) {
  let busy=false,states=new Map();
  return value=>{
    value=Boolean(value);
    if(value===busy)return;
    busy=value;root.setAttribute('aria-busy',String(value));
    if(value){
      states=new Map();
      for(const node of root.querySelectorAll('button,input,select,textarea')){states.set(node,node.disabled);node.disabled=true;}
    }else{
      for(const [node,disabled] of states)if(root.contains(node))node.disabled=disabled;
      states.clear();
    }
  };
}
