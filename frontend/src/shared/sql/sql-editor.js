import {Compartment, EditorState, StateEffect, Prec} from '@codemirror/state';
import {EditorView, keymap, lineNumbers, highlightActiveLine, highlightActiveLineGutter, drawSelection, highlightSpecialChars, placeholder} from '@codemirror/view';
import {syntaxHighlighting, HighlightStyle, bracketMatching, indentOnInput, indentUnit} from '@codemirror/language';
import {history, defaultKeymap, historyKeymap, indentWithTab, isolateHistory} from '@codemirror/commands';
import {autocompletion, completionKeymap, closeBrackets, closeBracketsKeymap, acceptCompletion, startCompletion} from '@codemirror/autocomplete';
import {searchKeymap, search} from '@codemirror/search';
import {sql} from '@codemirror/lang-sql';
import {tags} from '@lezer/highlight';
import {dialectFor, schemaFor, completionSources, referencedTables, quoteIdentifier, quoteTable, contextualSchemaCompletion, statementAt, referencePaths} from './sql-support.js';
export {referencedTables, quoteIdentifier, quoteTable, statementAt, referencePaths};
const colors=HighlightStyle.define([
  {tag:tags.keyword,color:'#8a3c9e',fontWeight:'600'}, {tag:[tags.string,tags.special(tags.string)],color:'#9a5724'},
  {tag:[tags.number,tags.bool,tags.null],color:'#216d9d'}, {tag:tags.comment,color:'#84978b',fontStyle:'italic'},
  {tag:[tags.operator,tags.punctuation],color:'#687b71'}, {tag:[tags.variableName,tags.name],color:'#295e47'},
  {tag:[tags.typeName,tags.standard(tags.name)],color:'#287580'},
]);
const theme=EditorView.theme({
  '&':{fontSize:'13px',color:'#345548',backgroundColor:'#fff',height:'100%'},
  '&.cm-focused':{outline:'1px solid #9fc9b2',outlineOffset:'-1px'},
  '.cm-scroller':{fontFamily:'Consolas, "Cascadia Code", monospace',lineHeight:'23px',overflow:'auto'},
  '.cm-content':{padding:'8px 0',minHeight:'100%',caretColor:'#007a52'},
  '.cm-line':{padding:'0 14px'},'.cm-gutters':{backgroundColor:'#fafcfb',color:'#a0afa5',border:'none'},
  '.cm-lineNumbers .cm-gutterElement':{padding:'0 8px',minWidth:'38px'},
  '.cm-activeLine':{backgroundColor:'#f2f8f5'},'.cm-activeLineGutter':{backgroundColor:'#eaf3ed',color:'#4f7d65'},
  '.cm-cursor':{borderLeftColor:'#007a52'},'&.cm-focused .cm-selectionBackground, .cm-selectionBackground':{backgroundColor:'#d6ece0'},
  '.cm-matchingBracket':{backgroundColor:'#d9eee2',outline:'1px solid #acd1bb'},
  '.cm-tooltip':{border:'1px solid #dce6df',borderRadius:'6px',backgroundColor:'#fff',boxShadow:'0 4px 16px #1c4f3420'},
  '.cm-tooltip-autocomplete > ul':{fontFamily:'Consolas, monospace',fontSize:'12px',maxHeight:'200px'},
  '.cm-tooltip-autocomplete ul li[aria-selected]':{backgroundColor:'#e5f3eb',color:'#166b48'},
  '.cm-completionDetail':{color:'#809488',fontSize:'11px'},'.cm-panels':{backgroundColor:'#f4f9f6',color:'#426652'},
  '.cm-search input':{minHeight:'26px',padding:'3px 6px'},'.cm-search button':{fontSize:'12px'},
});
const phrases={'Find':'查找','Replace':'替换','next':'下一个','previous':'上一个','all':'全部','match case':'区分大小写','by word':'全词匹配','regexp':'正则','replace':'替换','replace all':'全部替换','close':'关闭','No diagnostics':'无诊断'};

export function createSqlEditor({parent, root, value, saved, driver, tables=[], columns={}, parameters=[], onChange, onExecute, onCursor=()=>{}, placeholderText='SELECT code, name\nFROM dbo.Warehouse\nWHERE active = :active'}) {
  const language=new Compartment(), params=new Compartment();
  let currentSql=value;
  let metadataSignature=JSON.stringify({driver,tables,columns,parameters});
  const config=()=>{
    const refs=referencedTables(currentSql,tables,driver);
    const single=refs.length===1?tables.find(t=>(t.schema==='main'?t.name:`${t.schema}.${t.name}`)===refs[0]):null;
    return {dialect:dialectFor(driver),schema:schemaFor(tables,columns),defaultSchema:single?.schema||(driver==='sqlite'?'main':driver==='mysql'?tables[0]?.schema:'dbo'),defaultTable:single?.name,upperCaseKeywords:true};
  };
  const completions=()=>autocompletion({activateOnTyping:true,maxRenderedOptions:40,override:[...completionSources(config(),parameters).slice(0,2),contextualSchemaCompletion(()=>({driver,tables,columns}))]});
  const extensions=[lineNumbers(),highlightActiveLine(),highlightActiveLineGutter(),drawSelection(),highlightSpecialChars(),
    history(),indentOnInput(),indentUnit.of('  '),bracketMatching(),closeBrackets(),search({top:true}),
    language.of(sql(config())),params.of(completions()),
    syntaxHighlighting(colors),theme,EditorState.phrases.of(phrases),
    Prec.highest(keymap.of([{key:'Mod-Enter',run:()=>{onExecute();return true;}},{key:'Tab',run:view=>acceptCompletion(view)||indentWithTab.run(view)}, {key:'Ctrl-Space',run:startCompletion}])),
    keymap.of([...closeBracketsKeymap,...defaultKeymap,...historyKeymap,...searchKeymap,...completionKeymap,indentWithTab]),
    placeholder(placeholderText),
    EditorView.contentAttributes.of({'aria-label':'SQL编辑器','aria-multiline':'true','spellcheck':'false'}),
    EditorView.updateListener.of(update=>{if(update.docChanged){currentSql=update.state.doc.toString();onChange(currentSql);}if(update.selectionSet)onCursor();}),
  ];
  // Preserve the history/selection on layout-only renders; reset only for another API.
  const initial=saved && saved.doc.toString()===value ? saved.update({effects:StateEffect.reconfigure.of(extensions)}).state : EditorState.create({doc:value,extensions});
  const view=new EditorView({state:initial,parent,root});
  return {
    activeStatement:()=>statementAt(view.state.doc.toString(),view.state.selection.main.head).text,
    focus:()=>view.focus(), destroy:()=>view.destroy(), snapshot:()=>view.state,
    update(data){const signature=JSON.stringify(data);if(signature===metadataSignature)return;metadataSignature=signature;({driver,tables,columns,parameters}=data);view.dispatch({effects:[language.reconfigure(sql(config())),params.reconfigure(completions())]});},
    insert(text){view.dispatch(view.state.replaceSelection(text),{scrollIntoView:true,userEvent:'input'});view.focus();},
    async format(){
      const before=view.state.doc.toString();
      const {formatSql}=await import('./sql-format.js');
      if(!view.dom.isConnected)return false;
      const next=formatSql(before,driver);
      if(view.state.doc.toString()!==before)throw new Error('SQL 已变化，本次格式化未应用，请重试。');
      if(next!==before)view.dispatch({changes:{from:0,to:before.length,insert:next},annotations:[isolateHistory.of('full')],userEvent:'input.format'});
      view.focus();return true;
    },
  };
}
