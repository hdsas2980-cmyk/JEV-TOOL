import '../../src/styles.css';
import {mountTaskFilters} from '../../src/task-list-filters.js';
import {filterTasks} from '../../src/task-list-model.js';
const tasks=[{id:'material-group',name:'存货组同步',source_id:'NX来源',source_database:'业务库',target_type:'material_group',source_entities:[{name:'WMMG'}]},
{id:'material',name:'物料同步',source_id:'NX来源',source_database:'资料库',target_type:'material',source_entities:[{name:'WMM'}]},
{id:'draft',name:'待配置任务',source_id:'',target_type:'',source_entities:[]}];
const labels={material_group:'存货组',material:'存货档案'};
function update(filters){const rows=filterTasks(tasks,filters,labels);document.querySelector('#result').textContent=`${rows.length} / ${tasks.length} 项`;document.querySelector('#rows').replaceChildren(...rows.map(row=>{const li=document.createElement('li');li.textContent=row.name;return li;}));}
mountTaskFilters(document.querySelector('#filters'),{items:tasks,filters:{source:'',target:'',query:''},labels,onChange:update});update({});
const style=document.createElement('style');style.textContent='.task-filter-fixture{padding:var(--space-4);width:100%;max-width:1200px;margin:auto}.task-filter-fixture h1{font-size:var(--font-size-title)}.task-filter-fixture #result,.task-filter-fixture #rows{padding:var(--space-3);margin:0}.task-filter-fixture #rows{list-style:none}.task-filter-fixture li{padding:var(--space-2);border-top:1px solid var(--color-border)}';document.head.append(style);
