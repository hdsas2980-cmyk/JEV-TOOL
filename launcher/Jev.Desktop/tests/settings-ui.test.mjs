import test from 'node:test';
import assert from 'node:assert/strict';
import {deploymentHost,storageFieldVisible,DEFAULT_PASSWORD} from '../ui/settings-ui.js';
test('deployment selection has a single access default',()=>{assert.equal(deploymentHost('production'),'0.0.0.0');assert.equal(deploymentHost('development'),'127.0.0.1');});
test('storage fields only expose engine applicable configuration',()=>{
 for(const engine of ['sqlite','mssql','mysql'])assert.equal(storageFieldVisible('JEV_STORAGE_TARGET',engine),true);
 for(const key of ['HOST','PORT','DATABASE','USERNAME','PASSWORD']){assert.equal(storageFieldVisible('JEV_STORAGE_'+key,'sqlite'),false);assert.equal(storageFieldVisible('JEV_STORAGE_'+key,'mssql'),true);}
 for(const key of ['TLS_CA','BACKUP_TOOL']){assert.equal(storageFieldVisible('JEV_STORAGE_'+key,'mssql'),false);assert.equal(storageFieldVisible('JEV_STORAGE_'+key,'mysql'),true);}
 assert.equal(storageFieldVisible('JEV_BACKUP_ENABLED','sqlite'),true);
});
test('user chosen recovery password satisfies existing policy',()=>{assert.equal(DEFAULT_PASSWORD.length,9);for(const rule of [/[a-z]/,/[A-Z]/,/[0-9]/,/[\W_]/])assert.match(DEFAULT_PASSWORD,rule);});
