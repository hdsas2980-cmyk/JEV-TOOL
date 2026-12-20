import test from 'node:test';
import assert from 'node:assert/strict';
import {appendOrganizationFilter,rootOrganizationField,filterText,draftSavePayload,savedFilterText,renameSourceAlias} from '../src/editor-model.js';

test('organization helper requires the main entity and preserves the catalog spelling',()=>{
  const fields=[{value:'MMPOD.org'},{value:'P.Org'}];
  assert.equal(rootOrganizationField({name:'MMPO',alias:'P'},fields),'P.Org');
  assert.equal(rootOrganizationField({name:'MMPO'},fields),'');
  assert.equal(rootOrganizationField(null,fields),'');
});
const node={kind:'function',value:'组织包含',args:[{kind:'field',value:'P.org'},{kind:'constant',value:'合丰优品'}]};
test('append preserves OR scope, spelling, and quotes; existing org filters stay manual',()=>{
  const left='P.Code = 1 或者 P.Code = 2';
  assert.equal(appendOrganizationFilter(left,{kind:'logical',value:'or'},'P.org',' 合丰优品 '),`(${left}) 并且 组织包含(P.org, '合丰优品')`);
  assert.equal(appendOrganizationFilter('',null,'P.org',"A'B\\C"),String.raw`组织包含(P.org, 'A\'B\\C')`);
  for(const bad of ['','   ','A,B','A，B'])assert.throws(()=>appendOrganizationFilter('',null,'P.org',bad),/一个组织/);
  assert.throws(()=>appendOrganizationFilter('...',node,'P.org','另一组织'),/已有/);
  assert.throws(()=>appendOrganizationFilter('...',{kind:'comparison',value:'eq',args:node.args},'P.org','另一组织'),/已有/);
});
test('organization condition survives save, reopen and source rename',()=>{
  const config={source_entities:[{name:'MMPO',alias:'P'}],filters:[structuredClone(node)],mappings:[],joins:[]};
  const text=filterText(config.filters);
  assert.equal(text,"组织包含(P.org, '合丰优品')");
  const payload=draftSavePayload(config,{step:'filters',filterText:text});
  assert.equal(savedFilterText(payload),text);
  renameSourceAlias(payload,0,'PO');
  assert.equal(savedFilterText(payload),"组织包含(PO.org, '合丰优品')");
});
