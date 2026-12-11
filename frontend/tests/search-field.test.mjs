import test from 'node:test';
import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {searchField} from '../src/ui.js';
import {moduleActionsPanel} from '../src/gateway/module-actions.js';

test('组合搜索控件只有一个可编辑项，保留标签、模块定位和转义',()=>{
  const html=searchField({label:'字段<目录',data:'query',id:'q',value:'a"b',className:'fixture'});
  assert.match(html,/^<label class="jev-search fixture"><svg[^>]+aria-hidden="true"/);
  assert.equal((html.match(/<input\b/g)||[]).length,1);
  assert.match(html,/type="search" class="jev-search__input" aria-label="字段&lt;目录"/);
  assert.match(html,/value="a&quot;b" id="q" data-query/);
  assert.doesNotMatch(searchField({label:'安全',data:'test onfocus=bad'}),/onfocus/);
});

test('网关目录保留查询状态和原先提交绑定',()=>{
  const html=moduleActionsPanel([],[],{search:'触发任务'});
  assert.match(html,/class="jev-search gateway-search"/);
  assert.match(html,/value="触发任务" id="search-module"/);
  assert.match(html,/<button type="submit" class="btn">搜索<\/button>/);
});

test('通用表单跳过组合搜索内层，焦点由外层独占',async()=>{
 const css=await readFile(new URL('../src/shared/form-controls.css',import.meta.url),'utf8');
 assert.match(css,/\.jev-controls input:not\(\.jev-search__input\)/);
 assert.match(css,/textarea\):not\(\.jev-search__input\)[^{]+:focus-visible/);
 assert.match(css,/\.jev-search:focus-within\s*\{[^}]+box-shadow:inset/);
 assert.match(css,/\.jev-search > \.jev-search__input\s*\{[^}]+border:0;[^}]+outline:none;[^}]+background:transparent/);
});
