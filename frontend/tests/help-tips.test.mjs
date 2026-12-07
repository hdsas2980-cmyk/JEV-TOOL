import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {helpTip} from '../src/shared/help-tips.js';
import {helpTip as desktopHelp} from '../../launcher/Jev.Desktop/ui/help-tip.js';
test('Web and desktop share exact help markup and safe escaped text',()=>{
 const html=helpTip('主机','<img src=x onerror=alert(1)>" &');
 assert.equal(html,desktopHelp('主机','<img src=x onerror=alert(1)>" &'));
 assert.match(html,/type="button"/);assert.match(html,/aria-label="主机说明"/);assert.match(html,/aria-expanded="false"/);
 assert.doesNotMatch(html,/<img/);assert.match(html,/&lt;img/);assert.match(html,/&quot;/);
 assert.equal(helpTip('空','  '),'');
});
test('help enhancement is opt-in, protects live feedback and supports keyboard',()=>{
 const source=readFileSync(new URL('../../launcher/Jev.Desktop/ui/help-tip.js',import.meta.url),'utf8');
 assert.match(source,/querySelectorAll\('\[data-help-description\]'\)/);
 for(const term of ['role="alert"','role="status"','.notice','.error-text','focusin','Escape','pointerover','popover','aria-describedby','composedPath'])assert.ok(source.includes(term),term);
 assert.doesNotMatch(source,/innerHTML\s*=\s*button\.dataset/);
});
test('core editor copy uses heading help, leaving required markers and mapping errors visible',()=>{
 const source=readFileSync(new URL('../src/task-editor.js',import.meta.url),'utf8');
 assert.match(source,/helpTip\(title,detail\)/);assert.match(source,/helpTip\(label,hint\)/);assert.match(source,/required-mark/);
 const mapping=readFileSync(new URL('../src/mapping-view.js',import.meta.url),'utf8');
 assert.match(mapping,/notice error-text/);assert.doesNotMatch(mapping,/data-help-description/);
});

test('help buttons do not steal the input label association',()=>{
 const task=readFileSync(new URL('../src/task-editor.js',import.meta.url),'utf8');
 const connection=readFileSync(new URL('../src/connection-editor.js',import.meta.url),'utf8');
 for(const source of [task,connection]){assert.match(source,/for="(?:task|connection)-field-/);assert.match(source,/input id="(?:task|connection)-field-/);}
 const styles=readFileSync(new URL('../src/styles.css',import.meta.url),'utf8');
 assert.match(styles,/\.editor-field > span \{ display:flex; align-items:center; min-height:24px;/);
});
