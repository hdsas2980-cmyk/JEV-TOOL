import {parseRoute} from '../src/navigation.js';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import test from 'node:test';

test('JEV does not expose an embedded printing menu or page', () => {
  const main = fs.readFileSync(new URL('../src/main.js', import.meta.url), 'utf8');
  const api = fs.readFileSync(new URL('../src/api.js', import.meta.url), 'utf8');
  const apiDocs = fs.readFileSync(new URL('../src/api-docs.js', import.meta.url), 'utf8');
  const pkg = JSON.parse(fs.readFileSync(new URL('../package.json', import.meta.url), 'utf8'));

  assert.doesNotMatch(main, /集成和接口说明|renderInterfaces|独立打印程序|\/v1\/print\/\*/);
  assert.deepEqual(parseRoute('#print'),{module:'system',context:'overview'});assert.deepEqual(parseRoute('#interfaces'),{module:'system',context:'overview'});
  assert.doesNotMatch(main, /openPrintTemplateEditor|模板管理|title: '打印服务'|title: '集成和接口说明'/);
  assert.doesNotMatch(api, /\/v1\/print\//);
  assert.doesNotMatch(apiDocs, /\/v1\/print\/|打印服务接口|pdfme/);
  assert.equal(Object.keys(pkg.dependencies).some((name) => name.startsWith('@pdfme/')), false);
});

test('运行参数使用单列手风琴并清理演示文案', () => {
  const main = fs.readFileSync(new URL('../src/main.js', import.meta.url), 'utf8');
  const css = fs.readFileSync(new URL('../src/styles.css', import.meta.url), 'utf8');

  assert.match(main, /settingsOpenGroup: 'system'/);
  assert.match(main, /data-settings-group=/);
  assert.match(main, /document\.addEventListener\('toggle'/);
  assert.match(main, /other\.open = false/);
  assert.match(css, /\.settings-card-grid\s*\{[^}]*grid-template-columns:\s*minmax\(0, 1fr\)/s);
  assert.match(css, /\.settings-group-card\[open\]/);
  assert.doesNotMatch(main, /演示|虚构|不生成示例任务|页面不会生成/);
});
