import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {product} from '../src/product-copy.js';
test('product positioning describes current capabilities and labels AI as direction',()=>{
 assert.equal(product.category,'企业数据连接与自动化工作台');assert.equal(product.capabilities.length,4);
 const login=readFileSync(new URL('../src/auth-dialog.js',import.meta.url),'utf8');assert.doesNotMatch(login,/product.vision|product.tagline|login-introduction|login-capabilities/);assert.match(login,/ElForm/);
 assert.doesNotMatch(login,/全自动决策|开箱即用的智能体|零配置/);
 const dashboard=readFileSync(new URL('../src/dashboard.js',import.meta.url),'utf8');assert.doesNotMatch(dashboard,/product.category|home-eyebrow/);
});
test('desktop ordinary prompts do not expose implementation language',()=>{
 const ui=readFileSync(new URL('../../launcher/Jev.Desktop/ui/renderer.js',import.meta.url),'utf8');
 assert.doesNotMatch(ui,/Python/);assert.match(ui,/启动后即可打开工作台/);assert.match(ui,/修改后请保存设置/);
});
