import test from 'node:test';
import assert from 'node:assert/strict';
import {operationError} from '../src/operation-errors.mjs';

test('local identity recovery distinguishes account changes from damaged files',()=>{
 const key=operationError({error_code:'identity_key_unavailable',error:'secret'}).message;
 const file=operationError({error_code:'identity_file_invalid',error:'secret'}).message;
 assert.match(key,/系统设置.*密码重置/);assert.match(file,/备份恢复/);
 assert.doesNotMatch(key+file,/secret/);
});
