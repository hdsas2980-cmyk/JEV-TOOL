import {test} from 'node:test';
import assert from 'node:assert/strict';
import {canSelectObject,visibleObjects} from '../src/object-directory.js';

test('已购目录可搜索未适配对象，但不能确认投递；共享资料仍可选',()=>{
  const gl={module:'总账',label:'凭证',form_id:'GL_VOUCHER',license:'granted',reason:'仅核对'};
  const material={module:'共享基础资料',label:'物料',form_id:'BD_MATERIAL',code:'material',license:'shared'};
  assert.deepEqual(visibleObjects([gl,material],'','voucher'),[gl]);
  assert.deepEqual(visibleObjects([gl,material],'总账','物料'),[]);
  for(const item of [null,gl,{...gl,reason:''},{...material,license:'denied'},{...material,license:'unknown'},{...material,reason:'仅核对'}])assert.equal(canSelectObject(item),false);
  assert.equal(canSelectObject(material),true);
  assert.equal(canSelectObject({...material,license:'granted'}),true);
});
