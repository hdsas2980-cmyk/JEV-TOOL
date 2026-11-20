import test from 'node:test';
import assert from 'node:assert/strict';

import {responseErrorMessage} from '../src/api.js';


test('API错误优先显示后端可操作消息',()=>{
  assert.equal(responseErrorMessage({message:'来源记录定位失败，请核对 RecordID。'},409),'来源记录定位失败，请核对 RecordID。');
  assert.equal(responseErrorMessage({detail:'字段映射无效。',message:'后备消息'},400),'字段映射无效。');
});

test('API错误可以读取errors和结构化issues',()=>{
  assert.equal(responseErrorMessage({errors:['缺少目标字段 A','来源字段 B 已失效']},400),'缺少目标字段 A；来源字段 B 已失效');
  assert.equal(responseErrorMessage({issues:[{step:'mapping',message:'第 2 行表达式类型不匹配。'}]},400),'第 2 行表达式类型不匹配。');
  assert.equal(responseErrorMessage({},502),'HTTP 502');
});
