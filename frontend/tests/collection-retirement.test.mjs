import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {renderCollection,formatArchiveTime} from '../src/collection/model.js';

const definition={name:'Published collector',source:{kind:'dingtalk.attendance'},sink:{},execution:{invocation:'manual',lifecycle:'finite'}};
test('published collection tasks have retirement and archive-history entry',()=>{
 const html=renderCollection({tasks:{items:[{id:'t1',draft:definition,draft_revision:1,releases:[{version:1,definition}]}]}});
 assert.match(html,/data-action="collection-archive"/);
 assert.match(html,/data-action="collection-archives"/);
 assert.match(html,/执行 v1/);
});
test('archive UI uses explicit confirmation, retains history and readonly return path',()=>{
 const code=readFileSync(new URL('../src/collection/editor.js',import.meta.url),'utf8');
 const archive=code.slice(code.indexOf('export async function archiveCollectionDraft'),code.indexOf('export function openCollectionResource'));
 assert.match(archive,/schedule_enabled/);
 assert.match(archive,/confirm:true/);
 assert.match(archive,/\/tasks\?archived=true/);
 assert.match(archive,/关闭后返回归档列表/);
 assert.match(archive,/\.textContent=JSON.stringify\(item/);
 assert.doesNotMatch(archive,/restore|恢复执行/);
 const main=readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
 assert.match(main,/action === 'collection-archives'.*openCollectionArchives/);
});

test('archive timestamps are short China time and table does not inherit minimum width',()=>{
 assert.equal(formatArchiveTime('2026-12-01T07:19:38.687228+00:00'),'2026/12/01 15:19:38');
 assert.equal(formatArchiveTime(null),'历史归档');
 assert.equal(formatArchiveTime('not-date'),'时间不可用');
 const css=readFileSync(new URL('../src/collection/styles.css',import.meta.url),'utf8');
 assert.match(css,/\.collection-archive-table\{[^}]*min-width:0;[^}]*table-layout:fixed/);
 const editor=readFileSync(new URL('../src/collection/editor.js',import.meta.url),'utf8');
 assert.match(editor,/归档时间（UTC\+8）/);
 assert.match(editor,/esc\(formatArchiveTime\(t.archived_at\)\)/);
});
