import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';

const main=fs.readFileSync(new URL('../src/navigation.js',import.meta.url),'utf8');
const workspace=fs.readFileSync(new URL('../src/gateway/workspace.js',import.meta.url),'utf8');
const css=fs.readFileSync(new URL('../src/gateway/styles.css',import.meta.url),'utf8');

test('G6-3 exposes isolated access policy and application rate controls',()=>{
  assert.match(main,/\['settings', '访问策略'\]/);
  assert.match(workspace,/state\.context==='settings'/);
  assert.match(workspace,/\/access-policy/);
  assert.match(workspace,/只使用TCP直连对端/);
  assert.match(workspace,/不信任 Forwarded 或 X-Forwarded-For/);
  assert.match(workspace,/拒绝列表优先于允许列表/);
  assert.match(workspace,/rate_limit_per_minute/);
  assert.match(workspace,/rate_limit_burst/);
  assert.match(workspace,/单实例原子计数 · 重启重置/);
  assert.match(css,/\.policy-grid/);
  assert.match(css,/\.cidr-textarea/);
});

test('policy save is explicit and warns before enabling public call restrictions',()=>{
  assert.match(workspace,/save-policy/);
  assert.match(workspace,/启用网关访问策略/);
  assert.match(workspace,/将立即影响 \/g\/ 公共调用/);
  assert.match(workspace,/ip_denied/);
});
