import '../../src/styles.css';
import {mountTaskFilters} from '../../src/task-list-filters.js';
import {filterTasks} from '../../src/task-list-model.js';
import {connections,tasks} from './task-list-data.js';
const labels={material_group:'存货组',material:'存货档案'};
function update(filters){const rows=filterTasks(tasks,filters,labels,connections);document.querySelector('#result').textContent=`${rows.length} / ${tasks.length} 项`;document.querySelector('#rows').replaceChildren(...rows.map(row=>{const li=document.createElement('li');li.textContent=row.name;return li;}));}
mountTaskFilters(document.querySelector('#filters'),{advancedHost:document.querySelector('#task-advanced-filters'),items:tasks,filters:{source:'',target:'',query:''},connections,onChange:update});update({});
const style=document.createElement('style');style.textContent='.task-filter-fixture{width:100%;max-width:1200px;margin:auto}.task-filter-fixture #result,.task-filter-fixture #rows{padding:var(--space-3);margin:0}.task-filter-fixture #rows{list-style:none}.task-filter-fixture li{padding:var(--space-2);border-top:1px solid var(--color-border)}';document.head.append(style);
