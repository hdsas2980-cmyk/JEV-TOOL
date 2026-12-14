import assert from 'node:assert/strict';
import test from 'node:test';
import {renderTaskLogRows} from '../src/task-log-format.js';

test('task log rows are scoped to the selected task and output is escaped',()=>{
 const html=renderTaskLogRows([
  {id:'run-1',task_id:'t1',status:'failed',message:'<script>alert(1)</script>',timestamp:'2026-12-12'},
  {id:'run-2',task_id:'t2',status:'success',message:'other task'}
 ],'t1');
 assert.match(html,/2026-12-12/);
 assert.match(html,/&lt;script&gt;/);
 assert.doesNotMatch(html,/<script>/);
 assert.doesNotMatch(html,/other task/);
});
