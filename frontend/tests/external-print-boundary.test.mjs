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
  assert.deepEqual(parseRoute('#print'),{module:'system',context:'security'});assert.deepEqual(parseRoute('#interfaces'),{module:'system',context:'security'});
  assert.doesNotMatch(main, /openPrintTemplateEditor|模板管理|title: '打印服务'|title: '集成和接口说明'/);
  assert.doesNotMatch(api, /\/v1\/print\//);
  assert.doesNotMatch(apiDocs, /\/v1\/print\/|打印服务接口|pdfme/);
  assert.equal(Object.keys(pkg.dependencies).some((name) => name.startsWith('@pdfme/')), false);
});

test('运行参数只在GUI维护，账户菜单承接管理安全', () => {
 const main=fs.readFileSync(new URL('../src/main.js',import.meta.url),'utf8');
 const desktop=fs.readFileSync(new URL('../../launcher/Jev.Desktop/ui/renderer.js',import.meta.url),'utf8');
 assert.doesNotMatch(main,/function renderSettings|id="system-settings-form"/);
 assert.match(main,/account-menu/);assert.match(main,/allowedModules/);
 assert.match(desktop,/运行参数/);assert.match(desktop,/api.saveModuleSettings/);
 assert.doesNotMatch(main,/演示|虚构|不生成示例任务|页面不会生成/);
});
