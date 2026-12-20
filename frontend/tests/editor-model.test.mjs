import {confirmationText} from '../src/editor-model.js';
import test from 'node:test';
import assert from 'node:assert/strict';
import {clone, cleanConfig, detachSourceReferences, requiredMapping, syncTargetFields, localIssues, referencedFields, previewRecordKey, expressionText, hasExpression, mappingFilled, mappingChecks, setConfigPath, sourceBusinessField,confirmationRows,applyConfirmationReview,invalidateConfirmations,confirmationBindingChanged,confirmationReviewMatches,isTargetOrganizationCodeParameter,TARGET_ORGANIZATION_CODE_PATH,stepComplete,renameSourceAlias,clearAccountBoundOrganizationMappings} from '../src/editor-model.js';
const requiredRule={level:'interface_required',hard_required:true,source:'isolated target operation definition'};
const catalog={field_authority:'target',fields:[{path:'Model.FNumber',label:'编号',required:true,requirement:requiredRule,scope:'header',value_type:'text'},{path:'Model.Entry[].FQty',label:'数量',required:true,requirement:requiredRule,scope:'detail',value_type:'decimal'},{path:'Model.FNote',label:'备注',required:false,scope:'header',value_type:'text'}]};
const field=value=>({kind:'field',value});
test('预览检查只按真实后端校验结果显示完成，历史业务确认不再构成门禁',()=>{assert.equal(stepComplete('preview',{validation:null}),false);assert.equal(stepComplete('preview',{validation:{valid:false}}),false);assert.equal(stepComplete('preview',{validation:{valid:true},pendingConfirmations:true}),true);assert.equal(stepComplete('preview',{validation:{valid:true}}),true);});
test('普通步骤进度仍由当前步骤问题数决定',()=>{assert.equal(stepComplete('source',{issueCount:0}),true);assert.equal(stepComplete('mapping',{issueCount:1}),false);});
test('账套组织枚举绑定到基本信息的真实任务参数路径',()=>{assert.equal(TARGET_ORGANIZATION_CODE_PATH,'target_options/business_parameters/target/organization_code');assert.equal(isTargetOrganizationCodeParameter(TARGET_ORGANIZATION_CODE_PATH),true);assert.equal(isTargetOrganizationCodeParameter('target.organization_code'),false);});
const base=()=>({name:'边界单元测试',source_id:'local',source_database:'YP',target_profile_id:'target',target_account:'isolated',target_type:'test',target_actions:['Save','Submit','Audit'],source_entities:[{name:'MMPO',schema:'dbo',alias:'p'},{name:'IO',schema:'dbo',alias:'i'}],joins:[{left_entity:'p',left_field:'id',right_entity:'i',right_field:'id',join_type:'LEFT'}],mappings:[],filters:[],target_options:{business_parameters:{source:{business_field:'p.poNo'}},route_review:{}}});
test('目标引用字段旧路径提示正确FNumber替代项',()=>{const c=base();c.mappings=[{target:'Model.FMaterialGroup',expression:field('p.poNo')}];const type={fields:[{path:'Model.FMaterialGroup',available:false,required:false,deprecated_path:'Model.FMaterialGroup.FNumber'}],additional_required:[]};assert.ok(localIssues(c,{type}).some(issue=>issue.message.includes('Model.FMaterialGroup.FNumber')));});
test('目标必填约束不依赖行内可编辑标志',()=>{assert.equal(requiredMapping({target:'Model.FNumber',required:false},catalog),true);assert.equal(requiredMapping({target:'Model.FNote'},catalog),false);});
test('未经核对的默认值不能满足必填但允许保留草稿',()=>{const c=base();c.mappings=[{target:'Model.FNumber',expression:field('missing.source'),use_target_default:true}];assert.equal(mappingFilled(c.mappings[0]),true);assert.equal(mappingChecks(c,catalog).missing.length,1);assert.ok(!localIssues(c,{type:catalog}).some(e=>e.message.includes('第 1 行缺少')));});
test('真实元数据将目标字段从必填改为可选后解除旧锁定',()=>{const c=base();c.mappings=[{target:'Model.FNote',expression:field('p.note'),required:true,scope:'header'}];const optional={fields:[{path:'Model.FNote',label:'备注',required:false,scope:'header',value_type:'text'}]};assert.equal(requiredMapping(c.mappings[0],optional),false);assert.deepEqual(syncTargetFields(c,optional),{added:0,updated:0});assert.equal(c.mappings[0].required,true);assert.equal(requiredMapping(c.mappings[0],optional),false);});
test('目标未提供操作约束时不把旧任务必填标记冒充目标锁定',()=>{const c=base();c.mappings=[{target:'Model.FNote',expression:field('p.note'),required:true,scope:'header'}];const partial={fields:[{path:'Model.FNote',label:'备注',scope:'header',value_type:'text'}]};assert.equal(requiredMapping(c.mappings[0],partial),false);assert.deepEqual(syncTargetFields(c,partial),{added:0,updated:0});assert.equal(c.mappings[0].required,true);});
test('目标字段刷新保留现有映射并仅补入激活集合的目标必填',()=>{const c=base();c.mappings=[{target:'Model.FNumber',expression:field('p.poNo'),required:false,scope:'detail'},{target:'Model.Entry[].FCode',scope:'detail',expression:field('i.code')}];const before=clone(c.mappings);const r=syncTargetFields(c,catalog);assert.deepEqual(r,{added:1,updated:0});assert.deepEqual(c.mappings.slice(0,2),before);assert.equal(c.mappings[2].target,'Model.Entry[].FQty');assert.equal(c.mappings[2].required,true);assert.deepEqual(syncTargetFields(c,catalog),{added:0,updated:0});});
test('清理来源只清空填充，不删除任何目标行',()=>{const c=base();c.mappings=[{target:'Model.FNumber',required:true,expression:field('p.poNo')},{target:'Model.FNote',expression:{kind:'constant',value:'p.poNo'}},{target:'Model.Entry[].FQty',expression:field('i.qty')}];const result=detachSourceReferences(c,c.source_entities[0]);assert.equal(result.mappings,1);assert.equal(c.mappings.length,3);assert.equal(c.mappings[0].required,true);assert.equal(c.mappings[0].expression.value,'');assert.equal(c.mappings[1].expression.value,'p.poNo');assert.equal(c.mappings[2].expression.value,'i.qty');assert.equal(result.parameters,1);assert.equal(sourceBusinessField(c),'');assert.equal(result.joins,1);});
test('清理筛选引用保留条件结构且检查明确报错',()=>{const c=base();c.filters=[{kind:'logical',value:'and',args:[{kind:'comparison',value:'eq',args:[field('p.status'),{kind:'constant',value:1}]},{kind:'comparison',value:'gt',args:[field('i.qty'),{kind:'constant',value:0}]}]}];detachSourceReferences(c,c.source_entities[0]);assert.equal(c.filters.length,1);assert.equal(c.filters[0].args.length,2);assert.deepEqual(referencedFields(c.filters[0]),['','i.qty']);assert.ok(localIssues(c).some(issue=>issue.step==='filters'&&issue.message.includes('不会静默取消过滤')));});
test('同名字段字串或相似别名不会误清理',()=>{const c=base();c.mappings=[{target:'Model.FNote',expression:{kind:'function',value:'拼接',args:[{kind:'constant',value:'p.code'},field('p2.code'),{kind:'variable',value:'p.variable'}]}}];const before=clone(c.mappings);detachSourceReferences(c,c.source_entities[0]);assert.deepEqual(c.mappings,before);});
test('多表明细来源删除时清空明细选择',()=>{const c=base();c.detail_entity='p';const result=detachSourceReferences(c,c.source_entities[0]);assert.equal(result.detail,true);assert.equal(c.detail_entity,'');});

test('预览遵守触发参数类型，数字业务编号不得丢失前导零',()=>{assert.equal(previewRecordKey('001234','business_no'),'001234');assert.equal(previewRecordKey('1234','record_id'),1234);assert.equal(previewRecordKey('90071992547409999','record_id'),'90071992547409999');assert.throws(()=>previewRecordKey('1234',''),/触发参数类型/);});

test('后端省略空常量value仍是合法表达式，不得阻断已有任务保存',()=>{const expression={kind:'function',value:'条件取值',args:[{kind:'comparison',value:'eq',args:[field('p.status'),{kind:'constant',value:1}]},{kind:'constant',value:'100'},{kind:'constant'}]};assert.equal(hasExpression(expression),true);assert.equal(expressionText({kind:'constant'}),'空');assert.ok(expressionText(expression).endsWith("'100', 空)"));assert.equal(expressionText(expression).includes('undefined'),false);});

test('目录刷新后同名表中的失效字段必须显式报错',()=>{const c=base();c.mappings=[{target:'Model.FNumber',expression:field('p.removed')}];const errors=localIssues(c,{availableFields:['p.id','i.id']});assert.ok(errors.some(e=>e.step==='mapping'&&e.message.includes('p.removed')));assert.equal(c.mappings[0].expression.value,'p.removed');});
test('失效业务定位字段提示唯一权威配置位置',()=>{const c=base();const errors=localIssues(c,{availableFields:['p.id','i.id']});assert.ok(errors.some(e=>e.field==='target_options/business_parameters/source/business_field'&&e.message.includes('p.poNo')));});

test('基本信息的选择直接更新唯一权威业务参数',()=>{const c=base();c.target_options.business_parameters={target:{form_id:'old'},source:{business_field:'p.old'}};setConfigPath(c,'target_options/route_review/form_id','PUR_PurchaseOrder');setConfigPath(c,'target_options/business_parameters/source/business_field','p.poNo');assert.equal(c.target_options.business_parameters.target.form_id,'PUR_PurchaseOrder');assert.equal(sourceBusinessField(c),'p.poNo');detachSourceReferences(c,c.source_entities[0]);assert.equal(sourceBusinessField(c),'');});
test('保存模型只包含唯一业务定位字段',()=>{const c=base();c.target_options.route_review={form_id:'PUR_PurchaseOrder',bill_type:'CGDD01_SYS'};const saved=cleanConfig(c);assert.equal(saved.target_options.business_parameters.source.business_field,'p.poNo');assert.deepEqual(saved.target_options.route_review,{form_id:'PUR_PurchaseOrder',bill_type:'CGDD01_SYS'});});

test('换表清除关联后，不能把未连接的多表来源标成已通过',()=>{const c=base();c.joins=[];assert.ok(localIssues(c).some(e=>e.step==='source'&&e.field==='joins'));});

test('共享变量及嵌套变量引用旧表必须清空关联填充并显式报错',()=>{
 const c=base();c.target_options.shared_context={variables:{单号:{type:'text',expression:'p.poNo'},间接:{type:'text',expression:'任务.单号'}}};
 const nodes={单号:field('p.poNo'),间接:{kind:'variable',value:'任务.单号'}};
 c.mappings=[{target:'Model.FNumber',expression:{kind:'variable',value:'任务.间接'}}];
 const result=detachSourceReferences(c,c.source_entities[0],nodes);
 assert.equal(result.shared,2);assert.equal(result.mappings,1);assert.equal(c.mappings.length,1);assert.equal(c.target_options.shared_context.variables.单号.expression,'p.poNo');
 c.source_entities.splice(0,1);const errors=localIssues(c,{sharedVariableNodes:nodes,availableFields:['i.id']});
 assert.ok(errors.some(e=>e.field==='shared_context'&&e.message.includes('p.poNo')));
});
test('变量检查未加载不能显示为通过，字面常量不当作来源',()=>{const c=base();c.target_options.shared_context={variables:{文本:{type:'text',expression:"'p.poNo'"}}};assert.ok(localIssues(c).some(e=>e.field==='shared_context'));assert.deepEqual(referencedFields({kind:'variable',value:'任务.文本'},{文本:{kind:'constant',value:'p.poNo'}}),[]);});
test('换表仅清理失效业务字段',()=>{const c=base();c.target_options.business_parameters={mapping:{buyer_source_field:'p.creNumber',department_source_field:'i.wcID'}};const result=detachSourceReferences(c,c.source_entities[0]);assert.equal(result.parameters,1);assert.equal(c.target_options.business_parameters.mapping.buyer_source_field,'');assert.equal(c.target_options.business_parameters.mapping.department_source_field,'i.wcID');});
test('业务确认需要依据且支持撤销，绑定改变重新挂起',()=>{const c=base();c.target_options.pending_confirmations=['核对单据类型'];const rows=confirmationRows(c);assert.throws(()=>applyConfirmationReview(c,[{...rows[0],confirmed:true}]),/依据/);applyConfirmationReview(c,[{...rows[0],confirmed:true,evidence:'业务负责人已核对'}]);assert.equal(c.target_options.pending_confirmations.length,0);assert.equal(invalidateConfirmations(c),true);assert.deepEqual(c.target_options.pending_confirmations,['核对单据类型']);});
test('修改配置后逐项重新确认绑定当前草稿，后续改动会撤销旧确认标记',()=>{const c=base();c.target_options.pending_confirmations=['核对单据类型'];let rows=confirmationRows(c);applyConfirmationReview(c,[{...rows[0],confirmed:true,evidence:'原绑定已核对'}]);assert.equal(confirmationReviewMatches(c),true);c.mappings=[{target:'Model.FNumber',scope:'header',expression:field('p.newCode')}];assert.equal(confirmationReviewMatches(c),false);assert.equal(invalidateConfirmations(c),true);assert.deepEqual(c.target_options.pending_confirmations,['核对单据类型']);rows=confirmationRows(c);applyConfirmationReview(c,[{...rows[0],confirmed:true,evidence:'新映射已重新核对'}]);assert.equal(confirmationReviewMatches(c),true);});

test('打开既有任务只核对约束，不自动添加空白必填行阻断草稿保存',()=>{const c=base();c.mappings=[{target:'Model.FNumber',expression:field('p.poNo'),scope:'header'}];const result=syncTargetFields(c,catalog,{addMissing:false});assert.equal(result.added,0);assert.equal(c.mappings.length,1);assert.equal(c.mappings[0].required,undefined);assert.equal(requiredMapping(c.mappings[0],catalog),true);assert.ok(!localIssues(c,{type:catalog}).some(e=>e.field==='required'));});

test('更换目标对象后旧必填字段不再锁死，但必须显式报告不属于新对象',()=>{const c=base();const row={target:'Model.OldRequired',required:true,expression:field('p.poNo')};c.mappings=[row];assert.equal(requiredMapping(row,catalog),false);assert.ok(localIssues(c,{type:catalog}).some(e=>e.message.includes('不属于当前目标对象')));});

import {targetBillType,setMappingExpression} from '../src/editor-model.js';
test('已有单据类型映射回显基本信息，改变枚举同步填充行',()=>{
 const c=base();c.mappings=[{target:'Model.FBillTypeID.FNumber',expression:{kind:'constant',value:'CGDD01_SYS'}}];
 assert.equal(targetBillType(c),'CGDD01_SYS');
 setConfigPath(c,'target_options/route_review/bill_type','CGDD02_SYS');
 assert.equal(c.mappings[0].expression.value,'CGDD02_SYS');assert.equal(targetBillType(c),'CGDD02_SYS');
});
test('编辑单据类型表达式解除旧常量覆盖，不会保存后被旧参数改回',()=>{
 const c=base();c.mappings=[{target:'Model.FBillTypeID.FNumber',expression:{kind:'constant',value:'CGDD01_SYS'}}];
 setConfigPath(c,'target_options/route_review/bill_type','CGDD02_SYS');
 setMappingExpression(c,c.mappings[0],field('p.code'));
 assert.equal(targetBillType(c),'');assert.equal(c.target_options.business_parameters.target.bill_type,'');assert.deepEqual(c.mappings[0].expression,field('p.code'));
 setMappingExpression(c,c.mappings[0],{kind:'constant',value:'CGDD01_SYS'});
 assert.equal(targetBillType(c),'CGDD01_SYS');
});

import {syncOrganizationMappings} from '../src/editor-model.js';
test('修改任务组织编码后所有已有组织映射与执行逻辑同步',()=>{
 const c=base();c.target_options.business_parameters={target:{organization_code:'100'},mapping:{organization_source_field:'MMPO.org'}};c.mappings=[
  {target:'Model.FPurchaseOrgId.FNumber',expression:{kind:'constant',value:'100'}},
  {target:'Model.FPOOrderEntry[].FEntrySettleOrgId.FNumber',expression:{kind:'constant',value:'100'}},
  {target:'Model.FInStockEntry[].FStockId.FNumber',expression:field('IO.whID')}
 ];
 setConfigPath(c,'target_options/business_parameters/target/organization_code','200');
 assert.equal(c.mappings[0].expression.value,'target.organization:selected');assert.equal(c.mappings[1].expression.value,'target.organization:selected');assert.deepEqual(c.mappings[2].expression,field('IO.whID'));
 setConfigPath(c,'target_options/business_parameters/target/organization_code','');
 assert.deepEqual(c.mappings[0].expression,field('MMPO.org'));assert.deepEqual(c.mappings[1].expression,field('MMPO.org'));
});
test('没有任务组织编码或组织来源时不覆盖手工组织表达式',()=>{
 const c=base();c.mappings=[{target:'Model.FPurchaseOrgId.FNumber',expression:field('p.purchase_org')}];
 setConfigPath(c,'target_options/business_parameters/target/organization_code','');assert.deepEqual(c.mappings[0].expression,field('p.purchase_org'));
});

test('实时刷新新增目标必填组织字段时沿用任务当前组织选择',()=>{
 const c=base();c.target_options.business_parameters={target:{organization_code:'100'},mapping:{organization_source_field:'IO.org'}};
 const type={fields:[
  {path:'Model.FPurchaseOrgId.FNumber',label:'采购组织',required:true,requirement:requiredRule,scope:'header',value_type:'text'},
  {path:'Model.FPOOrderEntry[].FEntrySettleOrgId.FNumber',label:'明细结算组织',required:true,requirement:requiredRule,scope:'detail',value_type:'text'},
  {path:'Model.FMemo',label:'备注',required:true,requirement:requiredRule,scope:'header',value_type:'text'}
 ]};
 const result=syncTargetFields(c,type,{addMissing:true});
 assert.equal(result.added,2);
 assert.deepEqual(c.mappings.find(r=>r.target==='Model.FPurchaseOrgId.FNumber').expression,{kind:'target_parameter',value:'target.organization:selected'});
 assert.equal(c.mappings.find(r=>r.target==='Model.FPOOrderEntry[].FEntrySettleOrgId.FNumber'),undefined); // collection not activated
 assert.deepEqual(c.mappings.find(r=>r.target==='Model.FMemo').expression,{kind:'field',value:''});
});
test('没有统一组织编码时新增组织映射使用已选来源组织字段',()=>{
 const c=base();c.target_options.business_parameters={target:{organization_code:''},mapping:{organization_source_field:'IO.org'}};
 syncTargetFields(c,{fields:[{path:'Model.FPurchaseOrgId.FNumber',required:true,requirement:requiredRule,scope:'header',value_type:'text'}]},{addMissing:true});
 assert.deepEqual(c.mappings[0].expression,{kind:'field',value:'IO.org'});
});

test('换表清理唯一业务定位字段和嵌套动作参数，并保留共享变量供人工修正',()=>{
 const c=base();c.target_options.business_parameters={source:{business_field:'p.poNo'},mapping:{buyer_source_field:'p.buyer'}};c.target_options.action_parameters={source_fid_expression:{kind:'function',value:'拼接',args:[field('p.id'),{kind:'constant',value:'-x'}]},actions:[{source_field:'p.actionCode'}]};
 const result=detachSourceReferences(c,c.source_entities[0]);
 assert.equal(c.target_options.business_parameters.source.business_field,'');assert.equal(c.target_options.business_parameters.mapping.buyer_source_field,'');assert.equal(c.target_options.action_parameters.source_fid_expression.args[0].value,'');assert.equal(c.target_options.action_parameters.actions[0].source_field,'');assert.ok(result.parameters>=2);assert.ok(result.business>=1);
});

test('映射或共享业务语义变化立即识别确认失效，显示元数据标记不触发',()=>{
 const saved=base();saved.target_options.confirmation_records=[{item:'已核对',confirmed:true,evidence:'核对记录'}];saved.mappings=[{target:'Model.FNumber',scope:'header',required:false,target_type:'text',expression:field('p.poNo')}];
 const expressionChanged=clone(saved);expressionChanged.mappings[0].expression={kind:'constant',value:'X'};
 assert.equal(confirmationBindingChanged(saved,expressionChanged),true);
 const metadataOnly=clone(saved);metadataOnly.mappings[0].required=true;metadataOnly.mappings[0].target_type='integer';
 assert.equal(confirmationBindingChanged(saved,metadataOnly),false);
 const renamed=clone(saved);renamed.name='仅改显示名称';assert.equal(confirmationBindingChanged(saved,renamed),false);
});



for(const selector of ['record_id','business_no']) {
  for(const index of [0,1]) test(`所有来源都必须配置唯一键：${selector} 第${index+1}表`,()=>{
    const c=base(); c.target_options.trigger_selector=selector; c.source_entities.forEach(e=>e.key='id'); c.source_entities[index].key='';
    const found=localIssues(c).filter(issue=>issue.step==='source' && issue.message.includes('唯一键'));
    assert.equal(found.length,1); assert.equal(found[0].field,`entity-${index}`);
    c.source_entities[index].key='id'; assert.equal(localIssues(c).filter(issue=>issue.step==='source').length,0);
  });
}
test('触发参数类型空值和未知值都不能通过基本信息检查',()=>{
  for(const selector of ['',undefined,'guess']){const c=base();c.target_options.trigger_selector=selector;assert.ok(localIssues(c).some(issue=>issue.field==='target_options/trigger_selector'));}
});

test('RecordID 触发与 uGroupID 稳定唯一键可以同时配置',()=>{
 const c=base();c.target_options.trigger_selector='record_id';c.source_entities=[{kind:'table',name:'UNITGROUP',schema:'dbo',alias:'UNITGROUP',key:'uGroupID'}];c.joins=[];
 const errors=localIssues(c,{uniqueKeyCandidates:{'dbo::UNITGROUP':['uGroupID','RecordID']}});
 assert.ok(!errors.some(issue=>issue.message.includes('不是当前来源表的单字段主键或唯一索引')));
 assert.ok(!errors.some(issue=>issue.field==='target_options/trigger_selector'));
});

test('表的记录唯一键必须来自实时单字段主键或唯一索引目录',()=>{
 const c=base();c.target_options.trigger_selector='record_id';c.source_entities=[{kind:'table',name:'UNITGROUP',schema:'dbo',alias:'UNITGROUP',key:'displayName'}];c.joins=[];
 const errors=localIssues(c,{uniqueKeyCandidates:{'dbo::UNITGROUP':['uGroupID','RecordID']}});
 assert.ok(errors.some(issue=>issue.field==='entity-0'&&issue.message.includes('displayName 不是当前来源表的单字段主键或唯一索引')));
});

test('业务编号字段必须选择来源主表字段',()=>{
 const c=base();c.target_options.trigger_selector='business_no';c.target_options.business_parameters.source.business_field='i.code';c.source_entities.forEach(e=>e.key='id');
 const errors=localIssues(c,{availableFields:['p.id','p.poNo','i.id','i.code']});
 assert.ok(errors.some(issue=>issue.field==='target_options/business_parameters/source/business_field'&&issue.message.includes('必须来自来源主表')));
});

test('刷新目标字段不得把既有组织条件表达式覆盖成默认常量',()=>{
 const c=base();c.target_options.business_parameters={target:{organization_code:'100'}};
 const expression={kind:'function',value:'条件取值',args:[{kind:'constant',value:true},{kind:'constant',value:'100'},{kind:'constant',value:null}]};
 c.mappings=[{target:'Model.FPurchaseOrgId.FNumber',expression:clone(expression),scope:'header',required:true,target_type:'text'}];
 syncTargetFields(c,{fields:[{path:'Model.FPurchaseOrgId.FNumber',required:true,requirement:requiredRule,scope:'header',value_type:'text'},{path:'Model.FPOOrderEntry[].FEntrySettleOrgId.FNumber',required:true,requirement:requiredRule,scope:'detail',value_type:'text'}]});
 assert.deepEqual(c.mappings[0].expression,expression);
 assert.equal(c.mappings.length,1); // refresh does not activate an absent collection
});

test('只读核查载入实时元数据不得产生无法保存的编辑草稿',()=>{
 const c=base();c.mappings=[{target:'Model.FNumber',expression:field('p.poNo'),scope:'header',required:false}];const before=clone(c);
 assert.deepEqual(syncTargetFields(c,catalog,{readOnly:true}),{added:0,updated:0});
 assert.deepEqual(c,before);
});


test('仓库和单位必填字段刷新时保留已填表达式并补齐未映射字段',()=>{
 for(const kind of ['warehouse','unit']){
  const c=base();c.target_type=kind;c.mappings=[{target:'Model.FNumber',expression:field('p.code'),scope:'header',target_type:'text',required:false}];
  const path=kind==='warehouse'?'Model.FStockProperty':'Model.FUnitGroupId.FNumber';
  syncTargetFields(c,{fields:[{path:'Model.FNumber',required:true,requirement:requiredRule,scope:'header',value_type:'text'},{path,required:true,requirement:requiredRule,scope:'header',value_type:'text'}]});
  assert.deepEqual(c.mappings[0].expression,field('p.code'));assert.equal(c.mappings[0].required,false);
  assert.equal(c.mappings[1].target,path);assert.equal(c.mappings[1].required,true);
  assert.deepEqual(c.mappings[1].expression,{kind:'field',value:''});
 }
});


test('业务规则修订显示当前依据且保留原审计身份',()=>{
 const row={item:'旧状态规则',revised_item:'以任务筛选条件为准',confirmed:true,evidence:'用户本轮修订'};
 assert.equal(confirmationText(row),'以任务筛选条件为准');assert.equal(row.item,'旧状态规则');
 assert.equal(confirmationText({item:'原规则',revised_item:''}),'原规则');
});

test('来源别名默认回归实际表名且修改时同步JOIN、映射、筛选和业务字段',()=>{
 const c=base();c.source_entities[1].name='UNITTABLE';c.source_entities[1].alias='unit_directory';c.detail_entity='unit_directory';
 c.joins=[{left_entity:'i',left_field:'UnitID',right_entity:'unit_directory',right_field:'UnitID',join_type:'LEFT'}];
 c.mappings=[{target:'Model.FUnit',expression:field('unit_directory.UnitID')}];
 c.filters=[{kind:'comparison',value:'eq',args:[field('unit_directory.UnitID'),{kind:'constant',value:'x'}]}];
 c.target_options.business_parameters={source:{business_field:'unit_directory.UnitID'}};c.editor_state={filter_text:'unit_directory.UnitID = 1',mapping_texts:[{target:'x',ast:'stale',text:'unit_directory.UnitID'}]};
 assert.equal(renameSourceAlias(c,1,''),true);assert.equal(c.source_entities[1].alias,'');assert.equal(c.detail_entity,'UNITTABLE');
 assert.equal(c.joins[0].right_entity,'UNITTABLE');assert.equal(c.mappings[0].expression.value,'UNITTABLE.UnitID');
 assert.equal(c.filters[0].args[0].value,'UNITTABLE.UnitID');assert.equal(c.target_options.business_parameters.source.business_field,'UNITTABLE.UnitID');assert.equal(c.editor_state.filter_text,'UNITTABLE.UnitID = 1');assert.equal(c.editor_state.mapping_texts[0].text,'UNITTABLE.UnitID');
});
test('来源别名拒绝非法标识符和与其他来源实体冲突的名称',()=>{const c=base();assert.throws(()=>renameSourceAlias(c,1,'bad alias'),/别名仅支持/);assert.throws(()=>renameSourceAlias(c,1,'p'),/别名重复/);});
test('来源查询别名修改后下方关联关系两侧实体名同步更新',()=>{const c=base();c.source_entities[0].alias='header';c.source_entities[1].name='UNITTABLE';c.source_entities[1].alias='unit_directory';c.joins=[{left_entity:'unit_directory',left_field:'ParentID',right_entity:'p',right_field:'ID',join_type:'LEFT'},{left_entity:'header',left_field:'UnitID',right_entity:'unit_directory',right_field:'UnitID',join_type:'LEFT'}];assert.equal(renameSourceAlias(c,1,'UNITTABLE'),true);assert.deepEqual(c.joins.map(j=>[j.left_entity,j.right_entity]),[['UNITTABLE','p'],['header','UNITTABLE']]);});
test('参数引用和手工填写相同字面值时仍保持不同表达式节点',()=>{const parameter={kind:'target_parameter',value:'target.enum:[\"Model.FStatus\",\"Active\"]'},literal={kind:'constant',value:'Active'};assert.notDeepEqual(parameter,literal);assert.equal(expressionText(parameter),"目标参数('target.enum:[\"Model.FStatus\",\"Active\"]')");assert.equal(expressionText(literal),"'Active'");});

test('更换目标连接前清除来源目标账套的组织常量而保留人工不同表达式',()=>{
 const c=base();c.mappings=[
  {target:'Model.FPurchaseOrgId.FNumber',expression:{kind:'constant',value:'100'}},
  {target:'Model.FPOOrderEntry[].FEntrySettleOrgId.FNumber',expression:{kind:'constant',value:'100'}},
  {target:'Model.FStockOrgId.FNumber',expression:field('MMPO.stockOrg')}
 ];
 assert.equal(clearAccountBoundOrganizationMappings(c,'100'),2);
 assert.deepEqual(c.mappings[0].expression,{kind:'field',value:''});
 assert.deepEqual(c.mappings[1].expression,{kind:'field',value:''});
 assert.deepEqual(c.mappings[2].expression,field('MMPO.stockOrg'));
});

test('目标目录大小写差异不否定原映射，也不生成重复项',()=>{
  const c=base(),saved='Model.FPOOrderEntry[].FUnitID.FNumber',current='Model.FPOOrderEntry[].FUnitId.FNumber';
  const type={field_authority:'target',fields:[{path:current,label:'单位',scope:'detail',requirement:requiredRule}]};
  c.mappings=[{target:saved,scope:'detail',expression:field('i.unit')}];
  assert.equal(requiredMapping(c.mappings[0],type),true);
  assert.equal(mappingChecks(c,type).missing.length,0);
  assert.equal(syncTargetFields(c,type).added,0);
  assert.equal(c.mappings[0].target,saved);
  assert.ok(!localIssues(c,{type}).some(issue=>issue.step==='mapping'));
  c.mappings.push({...c.mappings[0],target:current});
  assert.equal(localIssues(c,{type}).filter(issue=>issue.message.includes('重复')).length,2);
  c.mappings.pop();c.mappings[0].target='Model.FPOOrderEntry[].FWrong.FNumber';
  assert.equal(localIssues(c,{type}).filter(issue=>issue.message.includes('不属于当前目标对象')).length,1);
});

test('筛选字段无别名时仅接受来源目录中的唯一字段名',()=>{
  const c=base();c.filters=[{kind:'comparison',value:'ge',args:[field('ReportStatus'),{kind:'constant',value:1}]}];
  const fieldIssues=availableFields=>localIssues(c,{availableFields}).filter(issue=>issue.step==='filters');
  assert.deepEqual(fieldIssues(['p.ReportStatus']),[]);
  assert.match(fieldIssues(['p.ReportStatus','i.ReportStatus'])[0].message,/ReportStatus.*别名.字段/);
});

import {mappedBillTypeExpression} from '../src/editor-model.js';
import {targetFieldPriority,addTargetMappings} from '../src/target-field-model.js';
const billField=key=>({path:`Model.${key}.FNumber`,scope:'header',reference_form:'BOS_BillType',value_type:'text'});
const billPath='target_options/route_review/bill_type';
test('只按当前表单真实单据类型路径带入第四步，切换对象不改写旧映射',()=>{
 const c=base(),sp={fields:[billField('FBillType')]},sal={fields:[billField('FBillTypeID')]};
 setConfigPath(c,'target_type','production_in_stock');
 setConfigPath(c,billPath,'JDSCRK01_SYS',sp);
 assert.equal(c.mappings[0].target,'Model.FBillType.FNumber');
 assert.equal(c.mappings[0].required,false);
 assert.equal(addTargetMappings(c,sp.fields),0);
 c.target_options.route_review.candidates=[{bill_type:'OLD'}];
 setConfigPath(c,'target_type','sales_out_stock');
 assert.equal(targetBillType(c,sal),'');assert.equal(targetBillType(c),'');
 assert.equal(c.target_options.route_review.candidates,undefined);
 setConfigPath(c,billPath,'XSCKD01_SYS',sal);
 assert.deepEqual(c.mappings.map(row=>[row.target,row.expression.value]),[['Model.FBillType.FNumber','JDSCRK01_SYS'],['Model.FBillTypeID.FNumber','XSCKD01_SYS']]);
 setMappingExpression(c,c.mappings[1],{kind:'target_parameter',value:'target.bill_type:["SAL_OUTSTOCK","标准销售出库单"]'});
 assert.equal(mappedBillTypeExpression(c,sal),true);
 setConfigPath(c,billPath,'OTHER',sal);
 assert.equal(c.mappings[1].expression.kind,'target_parameter');assert.equal(targetBillType(c,sal),'');
});
test('未绑定或单据类型路径不唯一时不凭空生成映射；后选字段可带入显式选择',()=>{
 const c=base(),sp=billField('FBillType');
 setConfigPath(c,billPath,'TYPE',{fields:[]});
 setConfigPath(c,billPath,'TYPE',{fields:[sp,billField('FBillTypeID')]});
 assert.equal(c.mappings.length,0);addTargetMappings(c,[sp]);
 assert.deepEqual(c.mappings[0].expression,{kind:'constant',value:'TYPE'});
});
test('销售出库未配置物流时，物流条件必填项不挤占常用字段',()=>{
 const f={collection_paths:['Model.FOutStockTrace[]'],requirement:{level:'conditional_required',conditional_rule:{entity_participation:true}}};
 assert.equal(targetFieldPriority(f),3);assert.equal(targetFieldPriority(f,[{target:'Model.FOutStockTrace[].FCarryBillNo'}]),1);
});

test('真实单据类型选择写入当前表单的参数，不把组织或单据类型目录值固化',()=>{
 const c=base(),type={form_id:'PUR_PurchaseOrder',fields:[billField('FBillTypeID')],bill_types:[{value:'X',label:'标准采购订单'}]};
 setConfigPath(c,billPath,'X',type);
 assert.deepEqual(c.mappings[0].expression,{kind:'target_parameter',value:'target.bill_type:["PUR_PurchaseOrder","标准采购订单"]'});
 assert.equal(targetBillType(c,type),'');
 c.mappings.push({target:'Model.FPurchaseOrgId.FNumber',expression:{kind:'target_parameter',value:'target.organization:default'}});
 setConfigPath(c,TARGET_ORGANIZATION_CODE_PATH,'300');
 assert.equal(c.mappings[1].expression.value,'target.organization:default');
});
