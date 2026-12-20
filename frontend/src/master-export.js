import {zipSync,strToU8} from 'fflate';

// Export the displayed projection only. Inline strings preserve identifiers and never execute formulas.
const headers=['任务','版本','来源','组织','组织编码','数据中心','RecordID','业务编码','检查结果','提示','差异字段','目标路径','系统拟写入值','金蝶当前值','值来源','说明'];
export function* resultRows(items,info,describe){
  yield headers;
  for(const item of items){
    const {branch,row}=item,{label,tip}=describe(item);
    const base=[info.name,info.version,info.source,branch.name,branch.code,branch.route.account_id,row.record_id,row.number,label,tip];
    if(!row.differences?.length){yield [...base,(row.fields||[]).join('、')];continue;}
    for(const d of row.differences)yield [...base,d.label,d.path,d.note?'':d.expected,d.note?'':d.actual,d.source,d.note];
  }
}
const xml=value=>String(value??'').replace(/[\x00-\x08\x0B\x0C\x0E-\x1F\uFFFE\uFFFF]/gu,'').replace(/_x([0-9a-f]{4})_/gi,'_x005F_x$1_').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('\r','&#13;');
export function workbook(rows){
  const main='http://schemas.openxmlformats.org/spreadsheetml/2006/main';
  const rel='http://schemas.openxmlformats.org/officeDocument/2006/relationships';
  const link=(type,target)=>strToU8(`<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="${rel}/${type}" Target="${target}"/></Relationships>`);
  const cols=[24,9,24,16,14,14,23,21,26,38,22,32,30,30,30,24].map((w,i)=>`<col min="${i+1}" max="${i+1}" width="${w}" customWidth="1"/>`).join('');
  const data=[];
  for(const row of rows){
    if(data.length>=1048576)throw new Error('结果超出 Excel 行数限制，请按日期分段导出。');
    data.push(`<row r="${data.length+1}">${row.map(v=>`<c t="inlineStr"><is><t xml:space="preserve">${xml(v)}</t></is></c>`).join('')}</row>`);
  }
  const mime='application/vnd.openxmlformats-officedocument.spreadsheetml';
  return zipSync({
    '[Content_Types].xml':strToU8(`<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName="/xl/workbook.xml" ContentType="${mime}.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="${mime}.worksheet+xml"/></Types>`),
    '_rels/.rels':link('officeDocument','xl/workbook.xml'),
    'xl/workbook.xml':strToU8(`<workbook xmlns="${main}" xmlns:r="${rel}"><sheets><sheet name="核对结果" sheetId="1" r:id="rId1"/></sheets></workbook>`),
    'xl/_rels/workbook.xml.rels':link('worksheet','worksheets/sheet1.xml'),
    'xl/worksheets/sheet1.xml':strToU8(`<worksheet xmlns="${main}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" state="frozen"/></sheetView></sheetViews><cols>${cols}</cols><sheetData>${data.join('')}</sheetData><autoFilter ref="A1:P${data.length}"/></worksheet>`),
  },{level:1});
}
export function exportResults(items,info,describe){
  const file=new Blob([workbook(resultRows(items,info,describe))],{type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'});
  const link=document.createElement('a');link.href=URL.createObjectURL(file);
  link.download=`${info.name}-核对结果-${Date.now()}.xlsx`;link.click();setTimeout(()=>URL.revokeObjectURL(link.href),30000);
}
