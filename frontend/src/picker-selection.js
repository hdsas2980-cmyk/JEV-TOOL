export function createPickerSelection(items,{multiple=false,value=''}={}) {
  const selected=new Set(multiple?[]:[String(value)]);
  const allowed=new Map(items.filter(x=>!x.disabled).map(x=>[String(x.value),x]));
  return {selected,toggle(key){key=String(key);if(!allowed.has(key))return;if(!multiple)selected.clear();if(multiple&&selected.has(key))selected.delete(key);else selected.add(key);},
    selectVisible(rows){for(const row of rows)if(allowed.has(String(row.value)))selected.add(String(row.value));},
    clearVisible(rows){for(const row of rows)selected.delete(String(row.value));},
    result(){const rows=items.filter(x=>allowed.has(String(x.value))&&selected.has(String(x.value)));return multiple?rows:rows[0]||null;}};
}
