import {quickSearchMap, quickOriginalRange, quickSourceAnchor} from '../assets/quick-targets.js';

export function quickTableContext(document) {
  const tables = [];
  for (const table of (document.tables || []).slice(0,8)) {
    const page = document.pages.find(item=>item.page===table.page);
    if (!page || !Array.isArray(table.rows)) continue;
    const index = quickSearchMap(page.text), rows = [];
    for (const [r, cells] of table.rows.entries()) {
      if (!Array.isArray(cells) || !cells.length) continue;
      let joined = '';
      const bounds = cells.map(cell => {
        const text = cell.trim();
        if (joined) joined += ' ';
        const start = joined.length;
        joined += text;
        return {start, end:joined.length};
      });
      const rowIndex = quickSearchMap(joined), needle = rowIndex.text;
      if (!needle) continue;
      const start = index.text.indexOf(needle);
      if (start < 0 || index.text.indexOf(needle,start+1) >= 0) continue;
      const rowRange = quickOriginalRange(index,start,start+needle.length);
      // Normalization can join adjacent CJK rows; boundaries belong to original text.
      const before = page.text.slice(Math.max(0,rowRange.start-2),rowRange.start).match(/.$/u)?.[0];
      const after = page.text.slice(rowRange.end,rowRange.end+2).match(/^./u)?.[0];
      if ((before && /[\p{L}\p{N}_]/u.test(before)) || (after && /[\p{L}\p{N}_]/u.test(after))) continue;
      const rowAnchor = quickSourceAnchor(page.page,page.text,rowRange.start,rowRange.end,page.source_text_version);
      const values = [];
      for (let c=0;c<cells.length;c++) {
        if (bounds[c].start === bounds[c].end) {values.push(null);continue;}
        const first = rowIndex.ends.findIndex(offset => offset > bounds[c].start);
        const last = rowIndex.starts.findLastIndex(offset => offset < bounds[c].end);
        if (first < 0 || last < first) {values.push(null);continue;}
        const range = quickOriginalRange(index,start+first,start+last+1);
        const anchor = quickSourceAnchor(page.page,page.text,range.start,range.end,page.source_text_version);
        values.push({id:`${rowAnchor.anchor}-c${c}`, column:c, text:page.text.slice(range.start,range.end), range:anchor});
      }
      rows.push({index:r, range:rowAnchor, cells:values});
    }
    for (let c=0;c<Math.max(0,...rows.map(row=>row.cells.length));c++) {
      const groups = new Map();
      for (const row of rows) {
        const cell = row.cells[c];
        if (!cell) continue;
        const parts = cell.text.includes('/') ? cell.text.split('/') : [cell.text];
        if (parts.length===2 || parts.length>4 || parts.some(part=>!decimal(part))) continue;
        const key = parts.length+':'+parts.map(part=>decimal(part).unit).join(',');
        if(!groups.has(key)) groups.set(key,[]);
        cell.numeric_parts = parts.map(part=>part.trim());
        cell.numeric_order = [];
        groups.get(key).push(cell);
      }
      for(const group of groups.values()) for(let part=0;part<group[0].numeric_parts.length;part++) {
        const sorted = [...group].sort((a,b)=>compareDecimal(decimal(a.numeric_parts[part]),decimal(b.numeric_parts[part])));
        let rank=0;
        for(let i=0;i<sorted.length;i++) {
          if(i && compareDecimal(decimal(sorted[i-1].numeric_parts[part]),decimal(sorted[i].numeric_parts[part]))) rank++;
          sorted[i].numeric_order.push(rank);
        }
      }
    }
    if (rows.length) tables.push({id:table.id,page:page.page,caption:table.caption,rows,
      complete:table.complete === true && rows.length===table.rows.length,
      note:'Native-text-aligned parser rows. numeric_order ranks observed values low to high in the same column and slash position, not quality. Interpret headers and footnotes; parser row meaning is not verified.'});
  }
  return tables;
}

function decimal(text) {
  const value = text.trim();
  if (value.length > 40) return null;
  const parsed = /^([+-]?)(\d+)(?:\.(\d+))?(%)?$/.exec(value);
  if (!parsed) return null;
  return {n:BigInt((parsed[1]==='-'?'-':'')+parsed[2]+(parsed[3]||'')),
    d:10n**BigInt((parsed[3]||'').length),unit:parsed[4]||''};
}

function compareDecimal(a,b) {
  const difference = a.n*b.d-b.n*a.d;
  return difference<0n?-1:difference>0n?1:0;
}

export function quickCompareCells(tables, pairs) {
  if (!Array.isArray(pairs) || !pairs.length || pairs.length>8 || pairs.some(pair=>!pair
      || Object.keys(pair).sort().join(',')!=='left,right' || typeof pair.left!=='string' || typeof pair.right!=='string')) {
    throw Error('Invalid bounded table comparison.');
  }
  const cells = new Map();
  for (const table of tables) for (const row of table.rows) for (const cell of row.cells) {
    if (cell) cells.set(cell.id,{...cell,table:table.id});
  }
  return pairs.map(pair=>{
    const left = cells.get(pair.left), right = cells.get(pair.right);
    const a = left && decimal(left.text), b = right && decimal(right.text);
    if (!a || !b || a.unit!==b.unit || left.table!==right.table || left.column!==right.column) {
      return {...pair,status:'unavailable',reason:'Both observed cells must be unambiguous decimals in the same table column and unit.'};
    }
    const difference = a.n*b.d-b.n*a.d;
    return {...pair,status:'compared',left_text:left.text,right_text:right.text,
      relation:difference<0n?'less':difference>0n?'greater':'equal',
      note:'Numeric ordering only; not a judgment that one method is better.'};
  });
}
