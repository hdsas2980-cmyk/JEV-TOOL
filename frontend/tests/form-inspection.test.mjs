import {test} from 'node:test';
import assert from 'node:assert/strict';
import {selectFormFields} from '../src/form-inspection.js';

test('目标字段：只按账套元数据筛选，不把未知状态或转换提示当成必填',()=>{
  const rows=[{label:'供应商',reference_form:'BD_Supplier',path:'Model.FSupplierId.FNumber',metadata_required:true,mapping_supported:true},
    {key:'FQty',scope:'detail',mapping_supported:true,mapping_limitation:'需要指定转换'},
    {label:'子体',entity:'Entry2',mapping_supported:false,metadata_required:null}];
  for(const [term,kind,ids] of [['','required',[0]],['bd_supplier','references',[0]],[' fNUmber ','all',[0]],
    ['','limited',[1,2]],['fqty','detail',[1]],['ENTRY2','limited',[2]],['供应商','detail',[]]]){
    assert.deepEqual(selectFormFields(rows,term,kind),ids.map(i=>rows[i]));
  }
});
