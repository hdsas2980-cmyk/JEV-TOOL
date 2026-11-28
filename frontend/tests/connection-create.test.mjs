import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';

test('integration connection pages expose create actions and generated immutable ids', async()=>{
  const main=await readFile(new URL('../src/main.js',import.meta.url),'utf8');
  const editor=await readFile(new URL('../src/connection-editor.js',import.meta.url),'utf8');
  assert.match(main,/data-action="new-source-connection"/);
  assert.match(main,/data-action="new-target-connection"/);
  assert.match(main,/openConnectionEditor\('source', null, reloadCurrentPage\(\)\)/);
  assert.match(main,/openConnectionEditor\('target', null, reloadCurrentPage\(\)\)/);
  assert.match(editor,/crypto\.randomUUID\(\)/);
  assert.match(editor,/field\('连接 ID','id',draft\.id,'readonly'\)/);
  assert.match(editor,/saved\?'':'required'/);
});
