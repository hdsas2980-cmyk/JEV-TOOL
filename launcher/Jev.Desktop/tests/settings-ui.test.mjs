import test from 'node:test';
import assert from 'node:assert/strict';
import {deploymentHost,storageFieldVisible,DEFAULT_PASSWORD} from '../ui/settings-ui.js';
test('backup and rollback confirmations disclose scope and difference handling',async()=>{
 const {backupConfirmation,rollbackConfirmation}=await import('../ui/settings-ui.js');
 assert.match(backupConfirmation('sqlite',false),/不包含缓存/);
 assert.match(backupConfirmation('mssql'),/SQL Server.*\.bak.*备份目录/);
 assert.match(backupConfirmation('mysql'),/mysqldump.*\.sql.*TLS/);
 for(const engine of ['mysql','mssql'])assert.match(rollbackConfirmation(engine),/一致时直接切换.*有差异.*重建 SQLite.*不合并/);
});
test('deployment selection has a single access default',()=>{assert.equal(deploymentHost('production'),'0.0.0.0');assert.equal(deploymentHost('development'),'127.0.0.1');});
test('storage fields only expose engine applicable configuration',()=>{
 for(const engine of ['sqlite','mssql','mysql'])assert.equal(storageFieldVisible('JEV_STORAGE_TARGET',engine),true);
 for(const key of ['HOST','PORT','DATABASE','USERNAME','PASSWORD']){assert.equal(storageFieldVisible('JEV_STORAGE_'+key,'sqlite'),false);assert.equal(storageFieldVisible('JEV_STORAGE_'+key,'mssql'),true);}
 for(const key of ['TLS_CA','BACKUP_TOOL']){assert.equal(storageFieldVisible('JEV_STORAGE_'+key,'mssql'),false);assert.equal(storageFieldVisible('JEV_STORAGE_'+key,'mysql'),true);}
 for(const engine of ['sqlite','mssql','mysql'])assert.equal(storageFieldVisible('JEV_STORAGE_MSSQL_PROFILE',engine),engine==='mssql');
 assert.equal(storageFieldVisible('JEV_BACKUP_ENABLED','sqlite'),true);
});
test('user chosen recovery password satisfies existing policy',()=>{assert.equal(DEFAULT_PASSWORD.length,9);for(const rule of [/[a-z]/,/[A-Z]/,/[0-9]/,/[\W_]/])assert.match(DEFAULT_PASSWORD,rule);});

test('migration confirmation identifies saved endpoint and only promises SQL Server creation',async()=>{
 const {migrationConfirmation}=await import('../ui/settings-ui.js');
 for(const engine of ['mssql','mysql']){
  const items=Object.entries({TARGET:engine,HOST:'localhost',DATABASE:'JEV_专用',PORT:'0',PASSWORD:'private'})
   .map(([k,value])=>({key:'JEV_STORAGE_'+k,value}));
  const confirm=migrationConfirmation({items,revision:'snapshot'});
  assert.ok(confirm.text.includes(`localhost:${engine==='mssql'?1433:3306} / JEV_专用`));
  assert.equal(confirm.text.includes('自动创建'),engine==='mssql');assert.match(confirm.text,/不迁移采集库/);
  assert.equal(JSON.stringify(confirm).includes('private'),false);
  assert.deepEqual(confirm.payload,{confirm:true,expected_revision:'snapshot'});
 }
});

test('existing core confirmation explicitly retains remote rows and binds database identity',async()=>{
 const {migrationConfirmation}=await import('../ui/settings-ui.js');
 const items=Object.entries({TARGET:'mssql',HOST:'localhost',DATABASE:'JEV',PORT:'1433'}).map(([k,value])=>({key:'JEV_STORAGE_'+k,value}));
 const identity=['SERVER','JEV',12,'2026-12-19','Chinese_PRC_BIN2'];
 const confirm=migrationConfirmation({items,revision:'r'},{preparation:{state:'existing',identity}});
 assert.equal(confirm.title,'使用已有 JEV 数据库？');
 assert.match(confirm.text,/不迁入本地 SQLite/);
 assert.deepEqual(confirm.payload,{confirm:true,expected_revision:'r',existing_identity:identity});
});
