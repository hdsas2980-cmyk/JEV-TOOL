import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {localAsset} from '../src/security.mjs';
import {helpTip} from '../ui/help-tip.js';
test('desktop help is local-only, with no duplicate brand subtitle',()=>{
 assert.equal(localAsset('jev-desktop://app/help-tip.js'),'help-tip.js');
 assert.equal(localAsset('jev-desktop://app/help-tip.css'),'help-tip.css');
 const html=readFileSync(new URL('../ui/index.html',import.meta.url),'utf8');
 assert.doesNotMatch(html,/<small>数据连接与自动化/);assert.match(html,/<strong>JEV<\/strong>/);
 assert.match(helpTip('主机','说明'),/\[\?\]/);
});
