import {parseRoute} from '../src/navigation.js';
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {renderDashboard, distribution, trendChart, duration} from '../src/dashboard.js';
const fixture={ready:true,version:'test',as_of:'2026-11-28T04:00:00Z',coverage_start:'2026-11-28T03:00:00Z',uptime_seconds:3600,bucket_minutes:60,summary:{calls:0,errors:0,error_rate:null,avg_ms:null},trend:[],modules:[{key:'gateway',name:'网关服务',state:'disabled',detail:'未启用',resources:[],traffic:{calls:0,errors:0}}]};
test('empty dashboard never fabricates calls or success rate',()=>{const html=renderDashboard(fixture);assert.match(html,/暂无业务调用/);assert.match(html,/暂无调用/);assert.match(html,/重启后清零/);assert.match(html,/未启用/);assert.doesNotMatch(html,/NaN|Infinity/);});
test('metadata is escaped and state classes allowlisted',()=>{const html=renderDashboard({...fixture,version:'<script>',modules:[{...fixture.modules[0],name:'<img onerror=x>',detail:'<script>',state:'" onclick=x'}]});assert.doesNotMatch(html,/<script>|<img/);assert.match(html,/&lt;script&gt;/);assert.match(html,/state-error/);});
test('charts have accessible units and literal data values',()=>{assert.match(trendChart([{at:'2026-11-28T04:00:00Z',calls:3,errors:1}],'2026-11-28T03:00:00Z'),/3次调用，1次错误/);assert.match(distribution([{key:'gateway',name:'网关',traffic:{calls:8}}]),/网关：8次/);assert.equal(duration(90061),'1天 1小时');});
test('stale data and time window controls remain explicit',()=>{const html=renderDashboard(fixture,{hours:1,stale:true});assert.match(html,/保留上次数据/);assert.match(html,/data-hours="1" aria-pressed="true"/);assert.match(html,/data-module="gateway" data-context="apis"/);});
test('home is default and the existing deep links remain',()=>{const main=readFileSync(new URL('../src/main.js',import.meta.url),'utf8');const index=readFileSync(new URL('../index.html',import.meta.url),'utf8');assert.deepEqual(parseRoute(''),{module:'home',context:'overview'});assert.deepEqual(parseRoute('#gateway'),{module:'gateway',context:'apis'});assert.match(index,/href="#home" data-module="home"/);assert.match(main,/document.visibilityState === 'visible'/);assert.match(main,/module === 'gateway'/);assert.match(main,/state.session.authenticated \? renderDashboard/);});


test('mobile dashboard prioritizes readable actions and uses two-column KPI cards',()=>{
 const css=readFileSync(new URL('../src/dashboard.css',import.meta.url),'utf8');
 const mobile=css.slice(css.lastIndexOf('@media(max-width:600px)'));
 for(const rule of ['.home-heading{align-items:flex-start;flex-direction:column','.home-kpis{grid-template-columns:repeat(2,minmax(0,1fr))','.home-charts{grid-template-columns:minmax(0,1fr);','.home-modules{grid-template-columns:minmax(0,1fr);'])assert.ok(mobile.includes(rule),rule);
});

test('integration card shows dispatch counts without a separate execution workspace',()=>{
 const html=renderDashboard({...fixture,modules:[{...fixture.modules[0],key:'integration',name:'集成服务',resources:[{label:'投递总数',value:3}]}]});
 assert.match(html,/投递总数/);assert.match(html,/data-module="integration" data-context="tasks"/);assert.doesNotMatch(html,/集成执行|data-module="execution"/);
});
