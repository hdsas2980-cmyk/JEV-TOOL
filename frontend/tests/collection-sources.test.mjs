import test from 'node:test';
import assert from 'node:assert/strict';
import {collectionRows,cleanConfig,confirmationBinding,renameSourceAlias,detachSourceReferences,localIssues} from '../src/editor-model.js';
import {renderMappingView} from '../src/mapping-view.js';
const parent='Model.FEntity[]',serial=parent+'.FSerialSubEntity[]',trace='Model.FOutStockTrace[]';
const config=()=>({detail_entity:'L',target_options:{collection_sources:{[serial]:'S'}},
  source_entities:['H','L','S'].map(name=>({schema:'dbo',name,alias:name,key:'RecordID'})),
  mappings:[parent+'.FQty',serial+'.FSerialNo'].map(target=>({target,scope:'detail',expression:{kind:'constant',value:'ok'}}))});
test('nested row sources are reviewed, renamed, detached and pruned',()=>{
  const c=config(),before=confirmationBinding(c);
  assert.deepEqual(collectionRows(c),[{path:parent,source:'L'},{path:serial,source:'S'}]);
  renameSourceAlias(c,2,'Serial'); assert.equal(c.target_options.collection_sources[serial],'Serial');
  assert.notDeepEqual(confirmationBinding(c),before);
  assert.ok(detachSourceReferences(c,c.source_entities[2]).detail);
  assert.ok(localIssues(c).some(issue=>issue.message.includes(serial)));
  c.mappings.pop();assert.equal(cleanConfig(c).target_options.collection_sources,undefined);
});
test('parallel roots never inherit the same single detail source; Link stays on owner',()=>{
  const c=config();c.mappings.push({target:trace+'.FPhoneNumber'});
  assert.deepEqual(collectionRows(c).map(x=>x.source),['','S','']);
  c.mappings=[{target:'Model.FInStockEntry[].FInStockEntry_Link[].FInStockEntry_Link_FSId'}];
  assert.deepEqual(collectionRows(c),[]);
});
test('mapping panel shows target labels and source identity only for the selected branches',()=>{
  const c=config(),calls=[];
  const html=renderMappingView(c,{fields:[],collection_labels:{[parent]:'明细',[serial]:'序列号'}},{},[],(...args)=>{calls.push(args);return '';});
  assert.match(html,/明细来源/);assert.deepEqual(calls.map(x=>x[0]),['明细','序列号']);
  assert.equal(calls[1][1],'target_options/collection_sources/'+serial);
  assert.equal(calls[1][3][2][1],'S · RecordID');
});
