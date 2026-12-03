const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
export function previewRequest(values,revision,applicationRef){
 const user=String(values.user_id||'').trim();
 if(!applicationRef)throw new Error('请先选择已保存的钉钉应用。');
 if(!user||user.length>128||/[\s,，]/.test(user))throw new Error('预览仅接受一个人员ID。');
 if(!/^\d{4}-\d{2}-\d{2}$/.test(values.work_date||''))throw new Error('请选择预览日期。');
 return {expected_revision:revision,application_ref:applicationRef,user_id:user,work_date:values.work_date,confirm:true};
}
export function renderDingTalkPreview(result){
 const summary='<p>'+esc('返回 '+result.record_count+' 条；'+(result.has_more?'仍有更多记录，本次不翻页。':'首批读取结束。'))+'</p><p class="collection-hint">'+esc(result.message)+'</p>';
 if(!result.samples?.length)return summary+'<p>没有可展示的记录；未写入数据库。</p>';
 return summary+result.samples.map((sample,index)=>'<section><h3>样例 '+(index+1)+'</h3><div class="collection-preview-columns">'+[['来源字段（脱敏）','source'],['适配器记录（脱敏）','parsed'],['目标行（脱敏，未写入）','target']].map(([title,key])=>'<article><h4>'+title+'</h4><pre>'+esc(JSON.stringify(sample[key],null,2))+'</pre></article>').join('')+'</div></section>').join('');
}
