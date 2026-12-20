import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {reviewIssues} from '../src/review-issues.js';
import {organizationFields} from '../src/org-routes.js';
const read=path=>readFileSync(new URL(path,import.meta.url),'utf8').replaceAll('\r\n','\n');
const opts={issueStep:item=>item.step,issueText:item=>item.message,metadataFailed:true};
test('repeated defaults collapse by cause, retain every anchor and escape unrelated errors',()=>{
  const rows=Array.from({length:24},(_,i)=>({step:'mapping',field:`map-${i}`,message:`第 ${i+1} 行未确认目标默认值，请刷新。`}));
  const other={step:'mapping',field:'map-25',message:'<错误>'};
  const html=reviewIssues([...rows,other],opts);
  assert.match(html,/先刷新目标字段 · 24 行待确认/);
  assert.equal(html.match(/<details/g).length,1);
  assert.equal(html.match(/data-review-field=/g).length,25);
  assert.match(html,/<\/details>.*&lt;错误&gt;/s);
  assert.doesNotMatch(reviewIssues([rows[0]],opts),/<details/);
  assert.doesNotMatch(reviewIssues(rows,{...opts,metadataFailed:false}),/读取失败/);
});
test('desktop and web consume the same design tokens; desktop stylesheet cannot introduce private colors',()=>{
  const css=read('../src/tokens.css');
  assert.equal(read('../../launcher/Jev.Desktop/ui/tokens.css'),css);
  const source=JSON.parse(read('../../design/design-tokens.json')).tokens;
  for(const [group,values] of Object.entries(source))for(const [key,value] of Object.entries(values))assert.ok(css.includes(`--${group}-${key}: ${value};`));
  const desktop=read('../../launcher/Jev.Desktop/ui/styles.css');
  assert.doesNotMatch(desktop,/#(?:[a-f0-9]{3,8})\b|(?:rgb|hsl)a?\(/i);
  for(const [,key] of desktop.matchAll(/var\((--[\w-]+)/g))assert.ok(css.includes(`${key}:`),key);
  assert.match(read('../../launcher/Jev.Desktop/ui/index.html'),/href="\/tokens.css"/);
});
test('route help belongs to fields, not a permanent paragraph',()=>{
  const html=organizationFields({},{organizations:[]});
  assert.match(html,/组织分类/);assert.doesNotMatch(html,/<p\b/);
});

test('directory, filters and shared help use only defined cross-shell tokens',()=>{
 const tokens=read('../src/tokens.css');
 for(const path of ['../src/organizations.css','../src/integration-references.css','../src/task-list-filters.css','../../launcher/Jev.Desktop/ui/help-tip.css']){
  const style=read(path);
  assert.doesNotMatch(style,/#(?:[a-f0-9]{3,8})\b|(?:rgb|hsl)a?\(/i,path);
  for(const [,key] of style.matchAll(/var\((--[\w-]+)/g))assert.ok(tokens.includes(`${key}:`),`${path}: ${key}`);
 }
});
test('shared master API and task picker do not imply multi-org document delivery',()=>{
 const html=organizationFields({},{organizations:[]});
 assert.match(html,/不自动群发/);assert.match(html,/org_codes/);assert.match(html,/2–5/);
});
