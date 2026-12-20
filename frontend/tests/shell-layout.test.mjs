import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';
import {shellMenu, activeShellPage, renderShellItems} from '../src/app-shell.js';
import {allowedModules} from '../src/collection/permissions.js';
import {modules, parseRoute} from '../src/navigation.js';

const root = new URL('../', import.meta.url);
const indexHtml = await readFile(new URL('index.html', root), 'utf8');
const mainJs = await readFile(new URL('src/main.js', root), 'utf8');
const shellCss = await readFile(new URL('src/app-shell.css', root), 'utf8');
const shellJs = await readFile(new URL('src/app-shell.js', root), 'utf8');
const componentLibrary = await readFile(new URL('src/component-library.js', root), 'utf8');
const taskEditor = await readFile(new URL('src/task-editor.js', root), 'utf8');
const elementTheme = await readFile(new URL('src/element-theme.css', root), 'utf8');
const tokens = await readFile(new URL('../design/design-tokens.json', root), 'utf8');

test('fixed compact chrome has one sidebar and a separate scrolling workspace', () => {
  assert.match(indexHtml, /<\/header>\s*<nav id="sidebar-nav" class="shell-navigation"[^>]+><\/nav>\s*<main/);
  assert.doesNotMatch(indexHtml, /header-context|class="statusbar"/);
  assert.match(shellCss, /--shell-header: 48px/);
  assert.match(shellCss, /#app\.app-shell\s*\{[^}]*min-width: 0/);
  assert.match(shellCss, /#app \.app-workspace \{ grid-area: 2 \/ 2; \}/);
  assert.match(shellCss, /@media \(max-width: 760px\)/);
  assert.match(shellCss, /:focus-visible/);
  assert.match(shellJs, /drawer\.append\(nav\)/);
  assert.match(shellJs, /drawer\.showModal\(\)/);
  assert.doesNotMatch(shellJs, /role="menu(item)?"/);
});

test('role-filtered sidebar uses workspace landings without rewriting old explicit hashes', () => {
  const admin = shellMenu(allowedModules({role:'admin'}, modules));
  const collection = shellMenu(allowedModules({role:'collection',domains:['sync']}, modules));
  assert.deepEqual(admin.map(({key,landing}) => [key,landing.context]), [
    ['home','overview'], ['integration','tasks'],
    ['sync','tasks'], ['dingtalk','tasks'], ['gateway','apis'], ['ocr','templates'],
  ]);
  assert.deepEqual(collection.map(({key}) => key), ['sync']);
  assert.deepEqual(collection[0].children.map(([key])=>key), ['sources','targets','tasks','runs','apis']);
  assert.deepEqual(admin.find(({key})=>key==='integration').children.map(([,label])=>label), ['组织管理','来源链接','目标链接','任务列表','任务日志','接口说明']);
  assert.deepEqual(admin.find(({key})=>key==='gateway').children.map(([,label])=>label), ['接口管理','应用授权','访问策略','调用日志','接口总览']);
  assert.deepEqual(parseRoute('#integration/overview'), {module:'integration', context:'overview'});
  assert.deepEqual(parseRoute('#collection/apis'), {module:'sync', context:'apis'});
  assert.deepEqual(parseRoute('#ocr/overview'), {module:'ocr', context:'overview'});
});

test('breadcrumbs can distinguish a current list from the list containing a drill-in', () => {
  assert.deepEqual(activeShellPage(parseRoute('#gateway/apis')), {context:'apis', current:'page'});
  assert.deepEqual(activeShellPage(parseRoute('#gateway/sources')), {context:'apis', current:'location'});
  assert.deepEqual(activeShellPage(parseRoute('#gateway/apis?edit=new')), {context:'apis', current:'location'});
  assert.deepEqual(activeShellPage(parseRoute('#collection/principals')), {context:'sources', current:'location'});
  assert.deepEqual(activeShellPage(parseRoute('#integration/records?task=t')), {context:'tasks', current:'location'});
});

test('Element Plus 通过增量组件层提供消息和确认能力', () => {
  assert.match(mainJs, /from '\.\/component-library\.js'/);
  assert.match(componentLibrary, /element-plus\/es\/components\/message\/style\/css\.mjs/);
  assert.match(componentLibrary, /element-plus\/es\/components\/message-box\/style\/css\.mjs/);
  assert.match(componentLibrary, /element-plus\/es\/locale\/lang\/zh-cn\.mjs/);
  assert.doesNotMatch(componentLibrary, /element-plus\/dist\/index\.css/);
  assert.match(componentLibrary, /ElMessageBox\.confirm/);
  assert.match(componentLibrary, /ElMessage\(/);
  assert.match(elementTheme, /--el-color-primary:\s*var\(--color-primary\)/);
});

test('设计令牌采用 DBAPI 绿色品牌和 Element 灰阶', () => {
  assert.match(tokens, /"primary": "#00875f"/);
  assert.match(indexHtml, /<meta name="theme-color" content="#06b176" \/>/);
  assert.match(indexHtml, /fill='%2306b176'/);
  assert.match(tokens, /"primary-hover": "#007a55"/);
  assert.match(tokens, /"on-primary": "#ffffff"/);
  assert.match(tokens, /"text-primary": "#303133"/);
  assert.match(tokens, /"danger-border": "#e6a2a2"/);
  assert.match(tokens, /"text": "#303133"/);
  assert.match(tokens, /"text-secondary": "#606266"/);
  assert.match(tokens, /"border-strong": "#dcdfe6"/);
});

test('字段映射目录展示当前账套存货类别引用编码', () => {
  assert.match(taskEditor, /metadata\.reference_parameters/);
  assert.match(taskEditor, /目标引用目录/);
  assert.match(taskEditor, /写入 FNumber，不写名称或内码/);
});

test('a subgroup renders as a disclosure and only its leaf navigates', () => {
  const html = renderShellItems('gateway', [['branch','管理 & 配置',[['apis','接口管理']]]]);
  assert.match(html, /<details[^>]*><summary>管理 &amp; 配置.*<ul class="shell-nav-level">/);
  assert.match(html, /href="#gateway\/apis" data-module="gateway" data-context="apis">接口管理/);
  assert.doesNotMatch(html, /data-context="branch"/);
});
