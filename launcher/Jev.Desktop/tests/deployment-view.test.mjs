import test from 'node:test';
import assert from 'node:assert/strict';
import {deploymentView} from '../ui/settings-ui.js';
test('status uses the saved deployment setting and separately calls out a stale runtime',()=>{
  const profile={saved_deployment_profile:'development',deployment_profile:'production'};
  assert.deepEqual(deploymentView({profile,status:'running'}),{label:'开发模式',note:'当前运行：生产模式，重启后生效'});
  assert.equal(deploymentView({profile,status:'stopped'}).note,'');
  assert.equal(deploymentView({profile:{...profile,deployment_profile:'development'},status:'running'}).note,'');
  assert.equal(deploymentView({profile:{...profile,saved_deployment_profile:null},status:'drifted'}).label,'待核对');
});
