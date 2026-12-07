import test from 'node:test';
import assert from 'node:assert/strict';
import {setConfigPath,setMappingExpression} from '../src/editor-model.js';
test('business parameter edits materialize visibly in existing draft mappings only',()=>{
  const config={mappings:[{target:'Model.FStockDirect',expression:{kind:'constant',value:'OUT'},use_target_default:true}]};
  setConfigPath(config,'target_options/business_parameters/mapping/stock_direction','IN');
  assert.equal(config.mappings[0].expression.value,'IN');
  assert.equal(config.mappings[0].use_target_default,false);
  setConfigPath(config,'target_options/business_parameters/mapping/business_type','X');
  assert.equal(config.mappings.length,1);
});
test('explicit mapping edit stops suppressing the new expression behind default flag',()=>{
  const row={target:'Model.FNumber',expression:{kind:'constant'},use_target_default:true};
  setMappingExpression({mappings:[row]},row,{kind:'field',value:'s.code'});
  assert.equal(row.use_target_default,false);
});
test('reapplying the same explicit organization disables an old omission flag',()=>{
  const config={mappings:[{target:'Model.FUseOrgId.FNumber',expression:{kind:'constant',value:'100'},use_target_default:true}]};
  setConfigPath(config,'target_options/business_parameters/target/organization_code','100');
  assert.equal(config.mappings[0].use_target_default,false);
});
