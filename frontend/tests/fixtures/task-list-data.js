export const connections={
 sources:[{id:'nx-primary',name:'NX 主链接'},{id:'nx-other',name:'NX 备用链接'}],
 targets:[{id:'kd-primary',name:'金蝶主链接'},{id:'kd-other',name:'金蝶备用链接'}],
};
export const tasks=[
 {id:'material-group',name:'存货组同步',source_id:'nx-primary',source_database:'业务库',target_type:'material_group',target_profile_id:'kd-primary',target_account:'测试账套',source_entities:[{name:'WMMG'}],target_actions:['Save'],version:1,revision:1,published_version:1,enabled:false,created_at:'2026-12-05T02:00:00Z',created_at_source:'first_modified'},
 {id:'material',name:'物料同步',source_id:'nx-primary',source_database:'资料库',target_type:'material',target_profile_id:'kd-primary',source_entities:[{name:'WMM'}],target_actions:['Save'],version:1,revision:1,published_version:1,enabled:false,created_at:'2026-12-04T02:00:00Z',created_at_source:'created'},
 {id:'other-group',name:'备用存货组',source_id:'nx-other',source_database:'业务库',target_type:'material_group',target_profile_id:'kd-other',source_entities:[{name:'WMMG'}],target_actions:['Save'],version:1,revision:1,published_version:1,enabled:false,created_at:'2026-12-03T02:00:00Z',created_at_source:'created'},
 {id:'draft',name:'待配置任务',source_id:'',target_type:'material',source_entities:[],target_actions:[],version:1,revision:1,published_version:null,enabled:false},
];
