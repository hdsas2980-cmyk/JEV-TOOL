import test from 'node:test';
import assert from 'node:assert/strict';
import {backupDefinition,backupPlanForm,backupPlanStatus,backupPairDetails} from '../src/collection/backup-plan-model.js';
import {renderCollection} from '../src/collection/model.js';
import {actionAllowed} from '../src/collection/permissions.js';
const data={scope:'逐库在线快照，不是跨库同一事务',retention:'不自动删除',policy:{enabled:false,definition:{target_ids:['a'],interval_hours:24,daily_at:null}},targets:[{id:'a',name:'<script>bad</script>',engine:'sqlite',database:'JEV_SC'}],runs:[],supported:true};
test('backup policies choose one schedule, bounded targets and integer hour interval',()=>{
 assert.deepEqual(backupDefinition({kind:'interval',interval_hours:'2'},['a']),{target_ids:['a'],interval_hours:2,daily_at:null});
 assert.deepEqual(backupDefinition({kind:'daily',daily_at:'02:30'},['a']),{target_ids:['a'],daily_at:'02:30',interval_hours:null});
 for(const value of ['0','169','1.5','abc'])assert.throws(()=>backupDefinition({interval_hours:value},['a']));
 assert.throws(()=>backupDefinition({kind:'daily',daily_at:'24:00'},['a']));
 assert.throws(()=>backupDefinition({interval_hours:1},Array(21).fill('a')));
});
test('Web owns backup policy, save and enable are distinct and labels are escaped',()=>{
 const form=backupPlanForm(data),status=backupPlanStatus(data);
 assert.match(form,/保存备份计划/);assert.match(form,/计划保持停用/);assert.doesNotMatch(form,/<script>/);
 for(const text of ['启用自动备份','立即配对备份','尚无配对备份记录','北京时间','不自动删除'])assert.ok(status.includes(text));
 assert.match(backupPlanStatus({...data,running:true}),/data-backup-action="run" disabled/);
 assert.match(backupPlanStatus({...data,supported:false}),/安全配置封套/);
 assert.match(backupPlanStatus({...data,binding_error:'目标已变化'}),/data-backup-action="enable" disabled/);
});
test('backup controls are administrator-only and not injected into API sources',()=>{
 const owner={permissions:{owner:true},resources:{targets:[]}};
 assert.match(renderCollection(owner,'targets'),/collection-backup-plan/);
 assert.doesNotMatch(renderCollection({...owner,permissions:{role:'collection'}},'targets'),/collection-backup-plan/);
 assert.doesNotMatch(renderCollection(owner,'applications'),/collection-backup-plan/);
 assert.equal(actionAllowed(owner,'collection-backup-plan'),true);
 assert.equal(actionAllowed({permissions:{role:'collection'}},'collection-backup-plan'),false);
});
test('verified backup detail lists scope and does not claim an automatic restore or global snapshot',()=>{
 const html=backupPairDetails({id:'pair',pair_manifest:'backups/pair/manifest',components:[{role:'core',engine:'sqlite',database:'sqlite.db',id:'core'},{role:'target',target_id:'a',engine:'mssql',database:'<img>',id:'target'}]});
 for(const text of ['核心库','目标 a','不是跨库同一事务快照','不会自动恢复','未选目标','账户身份'])assert.ok(html.includes(text));
 assert.doesNotMatch(html,/<img>/);
});
test('backup dialog drops stale reads, preserves edits and stops refresh after close',async()=>{
 const {readFile}=await import('node:fs/promises');const source=await readFile(new URL('../src/collection/backup-plan-editor.js',import.meta.url),'utf8');
 assert.match(source,/own!==epoch/);assert.match(source,/edits===editEpoch/);
 assert.match(source,/确认期间编辑内容已变化/);assert.match(source,/closed=true;epoch\+\+;clearTimeout\(timer\)/);
 assert.match(source,/确认配对备份/);assert.match(source,/data-close>返回备份计划/);
});
