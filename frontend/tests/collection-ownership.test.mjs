import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {renderCollection} from '../src/collection/model.js';

test('legacy import and ownership handover are separate visible operations',()=>{
 const html=renderCollection({});
 assert.match(html,/collection-legacy-import/);
 assert.match(html,/collection-legacy-handover/);
 const editor=readFileSync(new URL('../src/collection/editor.js',import.meta.url),'utf8');
 assert.match(editor,/\/v1\/collection\/legacy\/handover/);
 assert.match(editor,/确认迁入与备份/);
 assert.match(editor,/fingerprint:preview.fingerprint,confirm:true/);
 assert.match(editor,/legacy_stop_confirmed/);
 assert.match(editor,/回退需要停服配对恢复/);
});
test('retired legacy collector has no executable Web entry',()=>{
 const main=readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
 assert.doesNotMatch(main,/renderAttendanceSync|api\.attendance/);
 assert.doesNotMatch(main,/本机控制台“采集”中管理/);
 assert.match(main,/\[data-setting-key\]:not\(\[disabled\]\):not\(\[readonly\]\)/);
});
