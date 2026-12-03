import test from 'node:test';
import assert from 'node:assert/strict';
import * as gatewaySql from '../src/gateway/sql-support.js';
import * as sharedSql from '../src/shared/sql/sql-support.js';
import {createSqlEditor as gatewayEditor} from '../src/gateway/sql-editor.js';
import {createSqlEditor as sharedEditor} from '../src/shared/sql/sql-editor.js';
import {formatSql} from '../src/shared/sql/sql-format.js';
import {applyActionIcons} from '../src/ui.js';

test('gateway and other modules share one SQL implementation, not copied editor forks',()=>{
  assert.equal(gatewayEditor,sharedEditor);
  for(const name of Object.keys(gatewaySql))assert.equal(gatewaySql[name],sharedSql[name]);
  for(const engine of ['sqlite','mssql','mysql'])assert.match(formatSql('select id from items',engine),/SELECT/);
});
test('shared action icons preserve labels and never replace action listeners',()=>{
  const button={dataset:{action:'collection-resource-edit'},html:'编辑',hasIcon:false,
    querySelector(){return this.hasIcon?{}:null;},
    insertAdjacentHTML(where,html){assert.equal(where,'afterbegin');this.html=html+this.html;this.hasIcon=true;},
    classList:{add(name){assert.equal(name,'with-action-icon');}}};
  const root={querySelectorAll(){return [button];}};
  applyActionIcons(root);const once=button.html;applyActionIcons(root);
  assert.equal(button.html,once);assert.match(once,/<svg/);assert.match(once,/aria-hidden="true"/);assert.ok(once.endsWith('编辑'));
});
test('unknown module action is not assigned a misleading default icon',()=>{
  applyActionIcons({querySelectorAll(){return [{dataset:{action:'unknown'},querySelector(){throw new Error('must not decorate');}}];}});
});

import {createBusyControls} from '../src/shared/busy-controls.js';
test('shared busy state does not enable permission-disabled controls',()=>{
 const nodes=[{disabled:false},{disabled:true}];const root={querySelectorAll:()=>nodes,contains:n=>nodes.includes(n),setAttribute(){}};
 const setBusy=createBusyControls(root);setBusy(true);setBusy(true);assert.deepEqual(nodes.map(n=>n.disabled),[true,true]);
 setBusy(false);assert.deepEqual(nodes.map(n=>n.disabled),[false,true]);setBusy(false);assert.equal(nodes[1].disabled,true);
});
test('busy restoration ignores removed controls and leaves newly added controls untouched',()=>{
 const old={disabled:false},nodes=[old];const root={querySelectorAll:()=>nodes,contains:n=>nodes.includes(n),setAttribute(){}};
 const setBusy=createBusyControls(root);setBusy(true);const current={disabled:true};nodes.splice(0,1,current);setBusy(false);
 assert.equal(current.disabled,true);assert.equal(old.disabled,true);
});
