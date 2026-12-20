import {createApp,h,reactive,Teleport,ElForm,ElFormItem,ElInput,ElButton,ElSelect,ElOption} from './shared/form-components.js';
import {taskFilterOptions} from './task-list-model.js';
import {icon} from './ui.js';
import './task-list-filters.css';

/** Mount once per page; filter updates keep input focus, IME and caret intact. */
export function mountTaskFilters(host,{advancedHost,items,filters,connections,onChange}) {
  const model=reactive({...filters});
  const view=reactive({expanded:false});
  const options=taskFilterOptions(items,connections);
  const changed=(key,value)=>{model[key]=value||'';onChange({...model});};
  const select=(key,label,rows)=>{
    const choices=[{value:'',label:'全部'+label},...rows];
    if(model[key]&&!rows.some(row=>row.value===model[key]))choices.push({value:model[key],label:'原筛选条件（已无任务）'});
    return h(ElFormItem,{label,class:'task-filter-select'},()=>h(ElSelect,{
      modelValue:model[key],clearable:true,filterable:true,'aria-label':label+'筛选',
      placeholder:'全部'+label,'onUpdate:modelValue':value=>changed(key,value),
    },()=>choices.map(row=>h(ElOption,{key:row.value,...row}))));
  };
  const app=createApp({render:()=>{
    const count=Number(Boolean(model.organization))+Number(Boolean(model.status));
    return [
      h('div',{class:'task-filter-heading'},[
        h(ElInput,{class:'task-filter-search',modelValue:model.query,clearable:true,
          placeholder:'搜索任务名称或 ID',maxlength:200,'aria-label':'搜索集成任务',
          'onUpdate:modelValue':value=>changed('query',value),
        },{prefix:()=>h('span',{class:'task-filter-search-icon',innerHTML:icon('search',16)})}),
        h(ElButton,{class:['task-filter-toggle',{'has-filters':count>0}],
          'aria-expanded':view.expanded,'aria-controls':advancedHost.id,
          onClick:()=>{view.expanded=!view.expanded;},
        },()=>count?`高级筛选 (${count})`:'高级筛选'),
      ]),
      h(Teleport,{to:advancedHost},view.expanded?[h(ElForm,{
        class:'task-list-filters',labelPosition:'top',onSubmit:event=>event.preventDefault(),
      },()=>[
        select('organization','组织分类',options.organizations),
        select('status','状态',[{value:'enabled',label:'已启用'},{value:'disabled',label:'已停用'},{value:'draft',label:'有待发布草稿'}]),
        h(ElButton,{class:'task-filter-reset',disabled:!count,onClick:()=>{
          Object.assign(model,{organization:'',status:''});onChange({...model});
        }},()=> '清空条件'),
      ])]:[]),
    ];
  }});
  app.mount(host);
  return ()=>app.unmount();
}
