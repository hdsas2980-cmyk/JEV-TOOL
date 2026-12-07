import test from 'node:test';
import assert from 'node:assert/strict';
import {savedFilterText,draftSavePayload,expressionFingerprint,rememberMappingText,mappingExpressionText,expressionText,filterText} from '../src/editor-model.js';
const node={kind:'comparison',value:'eq',args:[{kind:'field',value:'s.code'},{kind:'constant',value:null}]};
test('parsed filter spelling survives draft save and AST property normalization',()=>{
 const config={filters:[node],mappings:[]};
 const raw='  [s.code] = NULL  ';
 const saved=draftSavePayload(config,{filterText:raw});
 saved.filters[0].args[1]={kind:'constant'};
 assert.equal(savedFilterText(saved),raw);
 saved.filters[0].value='ne';
 assert.notEqual(savedFilterText(saved),raw);
});
test('mapping raw spelling binds to target and semantic node, not row index',()=>{
 const row={target:'Model.Code',expression:node};const config={mappings:[row]};
 rememberMappingText(config,row,'if([s.code]=NULL,1,2)');
 assert.equal(mappingExpressionText(config,row),'if([s.code]=NULL,1,2)');
 const saved=draftSavePayload(config);
 assert.equal(saved.editor_state.mapping_texts.length,1);
 assert.equal(expressionFingerprint({kind:'constant'}),expressionFingerprint({kind:'constant',value:null,args:[]}));
 row.expression={kind:'constant',value:1};
 assert.equal(mappingExpressionText(config,row),'1');
});
test('keyword fields remain fields and formatter emits no hard line breaks',()=>{
 assert.equal(expressionText({kind:'field',value:'NULL'}),'[NULL]');
 assert.equal(expressionText({kind:'field',value:'当前时间'}),'[当前时间]');
 assert.ok(!filterText([node,node]).includes('\n'));
});
