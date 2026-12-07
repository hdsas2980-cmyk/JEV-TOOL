import {createApp,h,reactive,ElForm,ElFormItem,ElInput,ElButton,ElSelect,ElOption} from './shared/form-components.js';
import {taskFilterOptions} from './task-list-model.js';
import './task-list-filters.css';

/** Mount once per page; filter updates keep input focus, IME and caret intact. */
export function mountTaskFilters(host,{items,filters,labels={},onChange}) {
  const model=reactive({...filters});
  const options=taskFilterOptions(items,labels);
  const changed=(key,value)=>{model[key]=value||'';onChange({...model});};
  const select=(key,label,rows)=>{
    const choices=[{value:'',label:'全部'+label},...rows];
    if(model[key]&&!rows.some(row=>row.value===model[key]))choices.push({value:model[key],label:'原筛选条件（已无任务）'});
    return h(ElFormItem,{label,class:'task-filter-select'},()=>h(ElSelect,{
      modelValue:model[key],clearable:true,filterable:true,'aria-label':label+'筛选',
      placeholder:'全部'+label,'onUpdate:modelValue':value=>changed(key,value),
    },()=>choices.map(row=>h(ElOption,{key:row.value,...row}))));
  };
  const app=createApp({render:()=>h(ElForm,{class:'task-list-filters',labelPosition:'top',size:'small',onSubmit:event=>event.preventDefault()},()=>[
    select('source','来源',options.sources),select('target','目标',options.targets),
    h(ElFormItem,{label:'搜索',class:'task-filter-search'},()=>h(ElInput,{
      modelValue:model.query,clearable:true,placeholder:'任务名称、ID、实体或账套',maxlength:200,
      'aria-label':'搜索集成任务','onUpdate:modelValue':value=>changed('query',value),
    })),
    h(ElButton,{class:'task-filter-reset',disabled:!Object.values(model).some(Boolean),onClick:()=>{
      Object.assign(model,{source:'',target:'',query:''});onChange({...model});
    }},()=> '清空筛选'),
  ])});
  app.mount(host);
  return ()=>app.unmount();
}
