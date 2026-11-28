import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {publicationLabel,publicationSummary,publicationPayload} from '../src/task-publication.js';
test('publication version and draft revision are distinct',()=>{
 const task={version:15,published_version:15,revision:55,has_unpublished_changes:true};
 assert.equal(publicationLabel(task),'v15');
 assert.equal(publicationSummary(task),'v15 · 有草稿待发布');
 assert.deepEqual(publicationPayload(task),{expected_version:15,expected_revision:55});
 assert.equal(publicationLabel({version:1,published_version:null}),'未发布');
});
test('editor and list expose separate save publish and safe runtime state',()=>{
 const editor=readFileSync(new URL('../src/task-editor.js',import.meta.url),'utf8');
 const list=readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
 assert.match(editor,/data-action="save">保存草稿/);
 assert.match(editor,/data-action="publish">发布/);
 assert.match(editor,/data-action="discard-draft"/);
 assert.doesNotMatch(editor,/每次保存实际变更自动/);
 assert.doesNotMatch(editor,/select\('任务状态'/);
 assert.match(list,/data-task-action="publish"/);
 assert.match(list,/data-task-revision/);
 assert.doesNotMatch(list,/保存后版本自动递增/);
});

test('publication action retains room for all five existing task controls',()=>{
 const css=readFileSync(new URL('../src/styles.css',import.meta.url),'utf8');
 assert.match(css,/task-col-operation \{ width: 19%;/);
 assert.match(css,/task-table \.task-publish-action \{ min-width: 36px;/);
 assert.match(css,/task-operation-actions \.icon-action \{ width: 26px;/);
});
