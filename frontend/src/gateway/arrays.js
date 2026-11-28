/** G6-2 flat-array contract shared by defaults, wire examples and the editor. */
export const arrayTypes = [['array_string','文本数组'],['array_integer','整数数组'],['array_number','小数数组'],['array_date','日期数组']];
export const isArrayType = type => arrayTypes.some(([key])=>key===type);
export const arrayExample = type => ({array_string:['华东','华南'],array_integer:[1,2],array_number:['1.25','2.50'],array_date:['2024-02-29','2024-03-01']}[type]??[]);
export const arrayContract = '数组仅用于 IN (:参数) / NOT IN (:参数)，每组1～100项，合计500项、全部SQL绑定900项（含重复引用）。不接受空数组、null、嵌套对象；可选数组须配置默认值。JSON传原生数组，GET/表单使用单键JSON数组编码，不使用重复键或逗号文本。超安全整数及高精度小数请用字符串；小数最多38位有效数字。';
export function isDateValue(value) {
  if(typeof value!=='string'||!/^\d{4}-\d{2}-\d{2}$/.test(value)||Number(value.slice(0,4))<1)return false;
  const parsed=new Date(value+'T00:00:00.000Z');
  return !Number.isNaN(parsed.getTime())&&parsed.toISOString().slice(0,10)===value;
}
export function validateArray(type,values) {
  if(!isArrayType(type)||!Array.isArray(values)||values.length<1||values.length>100)throw new Error('须为1～100项的JSON数组；不接受空数组或null。');
  for(const [i,v] of values.entries()){
    let valid=false;
    if(type==='array_string')valid=typeof v==='string'&&[...v].length<=4000&&(!v.isWellFormed||v.isWellFormed());
    if(type==='array_date')valid=isDateValue(v);
    if(type==='array_integer'){
      valid=(typeof v==='string'||(typeof v==='number'&&Number.isSafeInteger(v)))&&/^-?[0-9]{1,19}$/.test(String(v));
      if(valid){const n=BigInt(v);valid=n>=-(2n**63n)&&n<2n**63n;}
    }
    if(type==='array_number'&&(typeof v==='number'||typeof v==='string')){
      const text=String(v),m=text.match(/^-?([0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE]([+-]?[0-9]+))?$/);
      if(m&&text.length<=80){
        const [whole,fraction='']=m[1].split('.'),digits=(whole+fraction).replace(/^0+/,''),exp=Number(m[2]||0)-fraction.length;
        const adjusted=digits.length?exp+digits.length-1:exp;
        valid=Number.isFinite(Number(v))&&digits.length<=38&&Math.abs(adjusted)<=38;
      }
    }
    if(!valid)throw new Error(`第${i+1}项类型或范围不正确${type==='array_integer'?'；超安全整数请用十进制字符串':''}。`);
  }
  if(new TextEncoder().encode(JSON.stringify(values)).length>64000)throw new Error('单组JSON编码不能超过64,000字节。');
  return values;
}
export function arrayDefault(p) {
  let values=p.default;
  if(p._defaultText!==undefined){try{values=JSON.parse(p._defaultText);}catch{throw new Error('JSON数组格式错误，请检查引号、逗号和方括号。');}}
  return validateArray(p.type,values);
}
export function arrayHint(p) {
  if(!isArrayType(p.type))return '';
  const example='示例 '+JSON.stringify(arrayExample(p.type));
  if(!(p._defaultEnabled??(p.default!=null)))return `${example} · 每组1～100项 · IN (:${p.name})`;
  try{return `${arrayDefault(p).length} 项 · ${example}`;}catch(error){return error.message+' '+example;}
}
export function wireValues(endpoint,values) {
  const specs=new Map((endpoint.parameters||[]).map(p=>[p.name,p]));
  const encoded={};let total=0;
  for(const [key,value] of Object.entries(values)){
    const p=specs.get(key);
    if(isArrayType(p?.type)){
      validateArray(p.type,value);total+=value.length;
      encoded[key]=JSON.stringify(value);
    }else{
      if(value===null||typeof value==='object')throw new Error('Query/表单参数只能是标量或已声明数组；null和对象不能隐式转为空字符串。缺省参数请省略。');
      encoded[key]=String(value);
    }
  }
  if(total>500)throw new Error('请求数组元素合计不能超过500项。');
  return encoded;
}
