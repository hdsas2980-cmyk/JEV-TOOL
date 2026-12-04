// Isolated shell: all requests are synthetic, including mutation rejection.
window.fetch=async(path,options={})=>{
 if(options.method&&options.method!=='GET')return new Response(JSON.stringify({detail:'隔离页面不保存或执行业务'}),{status:422});
 if(path==='/v1/workspace/session')return new Response(JSON.stringify({authenticated:true,username:'隔离管理员',role:'admin',access_token:'synthetic-only',csrf_token:'synthetic-only'}));
 if(path==='/v1/workspace/status')return new Response(JSON.stringify({ready:true,service:'JEV',version:'源码隔离验证'}));
 if(String(path).startsWith('/v1/workspace/ocr/templates'))return new Response(JSON.stringify({items:[{id:'synthetic-id-card',name:'身份证模板',kind:'identity',version:1,status:'ready',sample_count:0,parameters:{threshold:0.9}}]}));
 return new Response(JSON.stringify({detail:'隔离页未实现此读取'}),{status:422});
};
await import('../../src/main.js');
