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

test('publication and first push stay visible; secondary controls are grouped',()=>{
 const css=readFileSync(new URL('../src/styles.css',import.meta.url),'utf8');
 const main=readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
 assert.match(main,/data-more-actions.*popover="auto".*data-task-action="copy".*data-task-action="delete"/);
 assert.match(main,/data-task-action="initial-push".*data-task-action="publish".*data-more-actions/);
 assert.match(css,/task-table \.task-publish-action \{ min-width: 36px;/);
 assert.match(css,/task-operation-actions \.icon-action \{ width: 26px;/);
});


test('集成任务列表的操作表头和各行按钮在同一列居中',()=>{
 const main=readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
 const css=readFileSync(new URL('../src/styles.css',import.meta.url),'utf8');
 assert.match(main,/<th class="task-operation">操作<\/th>/);
 assert.match(main,/<td class="task-operation" data-label="操作"><div class="task-operation-actions">/);
 assert.match(css,/\.task-table \.task-operation \{ text-align: center;/);
 assert.match(css,/\.task-operation-actions \{[^}]*justify-content: center;/);
});


test('mobile integration task cards label every column and keep all actions visible',()=>{
 const main=readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
 const css=readFileSync(new URL('../src/styles.css',import.meta.url),'utf8');
 for(const label of ['任务','来源','目标','动作','状态','发布版本','操作'])assert.ok(main.includes(`data-label="${label}"`));
 assert.match(css,/@media \(max-width: 640px\) \{[\s\S]*?\.task-table \.task-operation-actions \{ display: flex; flex-wrap: wrap;/);
 assert.match(css,/\.task-table tbody td::before \{ content: attr\(data-label\);/);
});
