import assert from 'node:assert/strict';
import test from 'node:test';
import {integrationLogTaskId,renderIntegrationRecords} from '../src/integration-history.js';

test('execution record keeps real command and both target identities, with readable errors', () => {
  const html=renderIntegrationRecords({items:[{command_id:'cmd-1', kingdee_bill_no:'KD-02', kingdee_fid:'202',
    kingdee_audit_status:'failed', error_code:'REJECT', error_message:'<目标错误>', dedupe_retired:true}]});
  for(const text of ['data-command-review="cmd-1"','编号：KD-02','内码：202','审核：failed','REJECT','&lt;目标错误&gt;']) assert.ok(html.includes(text),text);
  assert.doesNotMatch(html,/<目标错误>|限制已解除/);
  assert.doesNotMatch(renderIntegrationRecords({items:[{}]}),/data-command-review/);
});

test('task log links only use task identities, not the document type or unrelated traffic', () => {
  assert.equal(integrationLogTaskId({kind:'outbox',source_system:'nx-task:task-1',config_id:'material'}),'task-1');
  assert.equal(integrationLogTaskId({kind:'outbox',source_system:'manual',task_id:'manual',config_id:'material'}),'');
  assert.equal(integrationLogTaskId({kind:'readonly_run',config_id:'preview-task'}),'preview-task');
  assert.equal(integrationLogTaskId({kind:'other',config_id:'not-a-task'}),'');
});
