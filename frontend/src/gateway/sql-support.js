import {EditorState} from '@codemirror/state';
import {CompletionContext} from '@codemirror/autocomplete';
import {sql} from '@codemirror/lang-sql';
import {MSSQL, MySQL, SQLite, keywordCompletionSource, schemaCompletionSource} from '@codemirror/lang-sql';
import {syntaxTree} from '@codemirror/language';

export const dialectFor = driver => driver === 'sqlite' ? SQLite : driver === 'mysql' ? MySQL : MSSQL;
export const tableKey = table => table.schema === 'main' ? table.name : `${table.schema}.${table.name}`;
export function quoteIdentifier(name, driver) {
  return driver === 'sqlite' ? `"${String(name).replaceAll('"', '""')}"` : driver === 'mysql' ? `\`${String(name).replaceAll('`', '``')}\`` : `[${String(name).replaceAll(']', ']]')}]`;
}
export function quoteTable(table, driver) {
  return (table.schema === 'main' ? [table.name] : [table.schema, table.name]).map(x => quoteIdentifier(x, driver)).join('.');
}
export function schemaFor(tables, columns) {
  const schema = Object.create(null);
  for (const table of tables) {
    const ns = table.schema || 'dbo';
    schema[ns] ||= Object.create(null);
    schema[ns][table.name] = (columns[tableKey(table)] || []).map(c => ({label:c.name, type:'property', detail:c.type || '字段'}));
  }
  return schema;
}
const unquote = text => text.startsWith('[') ? text.slice(1,-1).replaceAll(']]',']') : /^["`]/.test(text) ? text.slice(1,-1).replaceAll(text[0]+text[0],text[0]) : text;
// Parse syntax tokens, not FROM-like text inside SQL strings/comments. Scope is ordinary
// FROM/JOIN/UPDATE/INTO references; CTE/subquery semantic resolution is not an SQL IDE.
export function referencedTables(text, tables, driver) {
  const keys = new Set(), tree = dialectFor(driver).language.parser.parse(text);
  tree.iterate({enter(node) {
    if (node.name !== 'Keyword' || !/^(FROM|JOIN|UPDATE|INTO)$/i.test(text.slice(node.from,node.to))) return;
    let next = node.node.nextSibling;
    while (next && /Comment/.test(next.name)) next = next.nextSibling;
    if (!next || !/^(CompositeIdentifier|Identifier|QuotedIdentifier)$/.test(next.name)) return;
    const path = [];
    if (next.name === 'CompositeIdentifier') {
      for (let child=next.firstChild;child;child=child.nextSibling) if (/^(Identifier|QuotedIdentifier)$/.test(child.name)) path.push(unquote(text.slice(child.from,child.to)));
    } else path.push(unquote(text.slice(next.from,next.to)));
    const lower=path.map(x=>x.toLowerCase());
    const matches=tables.filter(t=>t.name.toLowerCase()===lower.at(-1) && (lower.length===1 || t.schema.toLowerCase()===lower.at(-2)));
    const selected=matches.length===1?matches[0]:matches.find(t=>t.schema===(driver==='sqlite'?'main':driver==='mysql'?matches[0]?.schema:'dbo'));
    if(selected)keys.add(tableKey(selected));
  }});
  return [...keys].slice(0,8);
}
export function parameterCompletion(parameters) {
  return context => {
    const node = syntaxTree(context.state).resolveInner(context.pos,-1);
    if (/String|Comment|QuotedIdentifier/.test(node.name)) return null;
    const word=context.matchBefore(/:[A-Za-z_0-9]*/);
    if(!word || (word.from>0 && context.state.sliceDoc(word.from-1,word.from)===':'))return null;
    return {from:word.from+1,options:parameters.map(p=>({label:p.name,displayLabel:`:${p.name}`,type:'variable',detail:p.description||p.type||'参数',boost:10})),validFor:/^[A-Za-z_0-9]*$/};
  };
}

export function completionSources(config, parameters) {
  const keywords=keywordCompletionSource(config.dialect,true),schema=schemaCompletionSource(config),params=parameterCompletion(parameters);
  return [params, context=>context.matchBefore(/[.:][A-Za-z_0-9]*$/)?null:keywords(context),context=>context.matchBefore(/:[A-Za-z_0-9]*$/)?null:schema(context)];
}

// Semicolons inside strings/comments do not separate the active statement.
export function statementAt(text, pos) {
  const tokens=/(--[^\r\n]*|\/\*[\s\S]*?\*\/|'(?:''|[^'])*'|"(?:""|[^"])*"|\[(?:\]\]|[^\]])*\]|;)/g;
  let from=0,to=text.length;
  for(const match of text.matchAll(tokens))if(match[0]===';'){
    if(match.index<pos)from=match.index+1;else{to=match.index;break;}
  }
  return {from,to,text:text.slice(from,to)};
}
export function referencePaths(text, driver) {
  const paths=[];
  dialectFor(driver).language.parser.parse(text).iterate({enter(node){
    if(node.name!=='Keyword'||!/^(FROM|JOIN|UPDATE|INTO)$/i.test(text.slice(node.from,node.to)))return;
    let next=node.node.nextSibling;while(next&&/Comment/.test(next.name))next=next.nextSibling;
    if(!next||!/^(CompositeIdentifier|Identifier|QuotedIdentifier)$/.test(next.name))return;
    const path=[];
    if(next.name==='CompositeIdentifier'){
      for(let c=next.firstChild;c;c=c.nextSibling)if(/^(Identifier|QuotedIdentifier)$/.test(c.name))path.push(unquote(text.slice(c.from,c.to)));
    }else path.push(unquote(text.slice(next.from,next.to)));
    if(path.length)paths.push(path);
  }});
  return paths.slice(0,8);
}
export function contextualSchemaCompletion(getData) {
  return context=>{
    if(context.matchBefore(/:[A-Za-z_0-9]*$/))return null;
    const {driver,tables,columns}=getData(),scope=statementAt(context.state.doc.toString(),context.pos);
    const refs=referencedTables(scope.text,tables,driver);
    const scopedColumns=Object.fromEntries(refs.map(key=>[key,columns[key]||[]]));
    const single=refs.length===1?tables.find(t=>tableKey(t)===refs[0]):null;
    const config={dialect:dialectFor(driver),schema:schemaFor(tables,scopedColumns),defaultSchema:single?.schema||(driver==='sqlite'?'main':driver==='mysql'?tables[0]?.schema:'dbo'),defaultTable:single?.name};
    const local=new CompletionContext(EditorState.create({doc:scope.text,extensions:[sql(config)]}),context.pos-scope.from,context.explicit);
    const result=schemaCompletionSource(config)(local);
    if(!result)return null;
    return {...result,from:result.from+scope.from,...(result.to==null?{}:{to:result.to+scope.from}),validFor:undefined};
  };
}
