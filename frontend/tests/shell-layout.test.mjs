import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import test from 'node:test';

const root = new URL('../', import.meta.url);
const indexHtml = await readFile(new URL('index.html', root), 'utf8');
const mainJs = await readFile(new URL('src/main.js', root), 'utf8');
const styles = await readFile(new URL('src/styles.css', root), 'utf8');
const componentLibrary = await readFile(new URL('src/component-library.js', root), 'utf8');
const taskEditor = await readFile(new URL('src/task-editor.js', root), 'utf8');
const elementTheme = await readFile(new URL('src/element-theme.css', root), 'utf8');
const tokens = await readFile(new URL('../design/design-tokens.json', root), 'utf8');

test('工作台使用 DBAPI 比例的单顶栏壳体', () => {
  assert.match(indexHtml, /id="sidebar-nav" class="header-nav"/);
  assert.doesNotMatch(indexHtml, /<aside class="sidebar"/);
  assert.doesNotMatch(indexHtml, /<footer class="statusbar"/);
  assert.match(styles, /grid-template-rows:\s*60px minmax\(0, 1fr\)/);
  assert.match(styles, /\.page\s*\{\s*padding:\s*20px;/);
});

test('模块与子页面由横向菜单和悬浮子菜单承载', () => {
  assert.match(mainJs, /class="header-menu /);
  assert.match(mainJs, /class="header-menu-trigger"/);
  assert.match(mainJs, /class="header-submenu-item /);
  assert.match(styles, /\.header-submenu\s*\{/);
  assert.match(styles, /top:\s*60px;/);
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
