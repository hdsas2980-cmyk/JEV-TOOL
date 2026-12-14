import assert from 'node:assert/strict';
import test from 'node:test';
import { renderCommandReview } from '../src/command-recovery-model.js';

test('verification displays the original command and target without a release action', () => {
  const markup = renderCommandReview({command_id:'command-42', kingdee_document_exists:false,
    query_label:'原目标已不存在', target:{account_id:'acct'}});
  assert.match(markup, /原目标已不存在/);
  assert.match(markup, /command-42/);
  assert.match(markup, /acct/);
  assert.doesNotMatch(markup, /解除|重投|<input|<textarea|<button/);
});

test('recorded command details are escaped and unknown is not absence', () => {
  const markup = renderCommandReview({command_id:'<img src=x>', kingdee_document_exists:null,
    query_label:'本次命令未取得目标内码'});
  assert.match(markup, /recovery-unknown/);
  assert.match(markup, /&lt;img src=x&gt;/);
  assert.doesNotMatch(markup, /<img|目标已不存在/);
});
