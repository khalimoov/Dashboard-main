/* Выгрузка и загрузка: Excel, CSV.
   Часть страницы «Athena-отдела»; порядок файлов задан в web/index.html. */
"use strict";

/* ================== выгрузка в Excel (.xlsx) ==================
   Книга собирается вручную: xlsx — это обычный zip с несколькими xml.
   Внешних библиотек нет намеренно: приложение должно оставаться одним файлом.
   Складываем без сжатия (метод 0) — Excel такие архивы открывает,
   а кода на дефлейт не нужно вовсе. */

function crc32(d){
  var t = crc32.tab;
  if(!t){
    t = crc32.tab = new Int32Array(256);
    for(var i=0;i<256;i++){
      var c = i;
      for(var k=0;k<8;k++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1);
      t[i] = c;
    }
  }
  var crc = -1;
  for(var j=0;j<d.length;j++) crc = (crc >>> 8) ^ t[(crc ^ d[j]) & 0xFF];
  return (crc ^ -1) >>> 0;
}

/* files: [{name, data:Uint8Array}] → Blob с zip-архивом */
function zipStore(files){
  var enc = new TextEncoder(), parts = [], central = [], offset = 0;
  /* дата в zip хранится в формате MS-DOS: секунды с шагом 2 */
  var now = new Date();
  var dosTime = (now.getHours()<<11) | (now.getMinutes()<<5) | (now.getSeconds()>>1);
  var dosDate = ((now.getFullYear()-1980)<<9) | ((now.getMonth()+1)<<5) | now.getDate();

  files.forEach(function(f){
    var name = enc.encode(f.name), crc = crc32(f.data), sz = f.data.length;
    var h = new DataView(new ArrayBuffer(30));
    h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true);
    h.setUint16(6, 0x0800, true);            /* имена в utf-8 */
    h.setUint16(8, 0, true);                 /* без сжатия */
    h.setUint16(10, dosTime, true); h.setUint16(12, dosDate, true);
    h.setUint32(14, crc, true); h.setUint32(18, sz, true); h.setUint32(22, sz, true);
    h.setUint16(26, name.length, true); h.setUint16(28, 0, true);
    parts.push(new Uint8Array(h.buffer), name, f.data);

    var c = new DataView(new ArrayBuffer(46));
    c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true);
    c.setUint16(8, 0x0800, true); c.setUint16(10, 0, true);
    c.setUint16(12, dosTime, true); c.setUint16(14, dosDate, true);
    c.setUint32(16, crc, true); c.setUint32(20, sz, true); c.setUint32(24, sz, true);
    c.setUint16(28, name.length, true);
    c.setUint32(42, offset, true);
    central.push(new Uint8Array(c.buffer), name);
    offset += 30 + name.length + sz;
  });

  var cdSize = central.reduce(function(a,x){ return a + x.length; }, 0);
  var end = new DataView(new ArrayBuffer(22));
  end.setUint32(0, 0x06054b50, true);
  end.setUint16(8, files.length, true); end.setUint16(10, files.length, true);
  end.setUint32(12, cdSize, true); end.setUint32(16, offset, true);
  return new Blob(parts.concat(central, [new Uint8Array(end.buffer)]),
                  {type:"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"});
}

function xesc(v){
  return String(v==null ? "" : v).replace(/&/g,"&amp;").replace(/</g,"&lt;")
    .replace(/>/g,"&gt;").replace(/"/g,"&quot;")
    .replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g,"");
}
function colLetter(i){
  var s = "";
  for(i = i + 1; i > 0; i = Math.floor((i - 1) / 26)) s = String.fromCharCode(65 + (i - 1) % 26) + s;
  return s;
}
/* Числом пишем только то, что числом и является: инвентарные номера
   и всё с ведущим нулём остаётся текстом, иначе Excel съест нули. */
function asNumber(v, textCol){
  if(textCol) return null;
  var t = String(v == null ? "" : v).trim().replace(",", ".");
  if(!t || t.length > 15 || !/^-?\d+(\.\d+)?$/.test(t)) return null;
  if(/^-?0\d/.test(t)) return null;
  return t;
}

/* ячейка листа: числа — числом (кроме текстовых колонок), остальное — строкой */
function xCell(ref, style, val, textCol){
  var num = asNumber(val, textCol);
  if(num !== null) return '<c r="'+ref+'" s="'+style+'"><v>'+num+'</v></c>';
  var txt = String(val == null ? "" : val);
  if(!txt) return '<c r="'+ref+'" s="'+style+'"/>';
  return '<c r="'+ref+'" s="'+style+'" t="inlineStr"><is><t xml:space="preserve">'+
         xesc(txt)+'</t></is></c>';
}
function xCols(widths){
  return widths.map(function(w, i){
    return '<col min="'+(i+1)+'" max="'+(i+1)+'" width="'+Math.min(46, Math.max(9, w + 2))+'" customWidth="1"/>';
  }).join("");
}

/* t = {sheet, head, rows, band:{from,title}, textCols:[i,...]}; несколько списков — t.blocks (xlsxBlocks) */
function xlsxSheet(t){
  if(t.blocks) return xlsxBlocks(t);
  var head = t.head, rows = t.rows;
  /* сводный отчёт приходит «рваным» — строки разной длины; дотягиваем до общей ширины */
  var nc = head.length;
  rows.forEach(function(r){ if(r.length > nc) nc = r.length; });
  var band = (!t.plain && t.band && t.band.from < nc - 1) ? t.band : null;
  var hRow = band ? 2 : 1, textCols = t.textCols || [];
  var out = [];

  /* ширина колонок — по самому длинному значению, с разумными пределами */
  var cols = [];
  for(var i=0;i<nc;i++){
    var w = String(head[i] || "").length;
    rows.forEach(function(r){ var v = String(r[i] == null ? "" : r[i]); if(v.length > w) w = v.length; });
    cols.push('<col min="'+(i+1)+'" max="'+(i+1)+'" width="'+
              Math.min(46, Math.max(9, w + 2))+'" customWidth="1"/>');
  }

  var cell = xCell;

  if(band){
    var b = ['<row r="1" ht="18" customHeight="1">'];
    for(var k=0;k<nc;k++)
      b.push('<c r="'+colLetter(k)+'1" s="'+(k >= band.from ? 2 : 1)+'"'+
             (k === band.from ? ' t="inlineStr"><is><t>'+xesc(band.title)+'</t></is></c>' : '/>'));
    out.push(b.join("") + '</row>');
  }
  var h = ['<row r="'+hRow+'" ht="28" customHeight="1">'];
  head.forEach(function(v, i){ h.push(cell(colLetter(i)+hRow, 1, v, true)); });
  out.push(h.join("") + '</row>');

  rows.forEach(function(r, ri){
    var rn = ri + hRow + 1, line = ['<row r="'+rn+'">'];
    for(var i=0;i<nc;i++)
      line.push(cell(colLetter(i)+rn, 3, r[i], textCols.indexOf(i) !== -1));
    out.push(line.join("") + '</row>');
  });

  var last = colLetter(nc - 1), lastRow = rows.length + hRow;
  return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
    '<sheetViews><sheetView tabSelected="1" workbookViewId="0">' +
    (t.plain ? '' :
      '<pane ySplit="'+hRow+'" topLeftCell="A'+(hRow+1)+'" activePane="bottomLeft" state="frozen"/>') +
    '</sheetView></sheetViews>' +
    '<sheetFormatPr defaultRowHeight="15"/>' +
    '<cols>'+cols.join("")+'</cols>' +
    '<sheetData>'+out.join("")+'</sheetData>' +
    (t.plain ? '' : '<autoFilter ref="A'+hRow+':'+last+Math.max(lastRow, hRow)+'"/>') +
    (band ? '<mergeCells count="1"><mergeCell ref="'+colLetter(band.from)+'1:'+last+'1"/></mergeCells>' : '') +
    '</worksheet>';
}

/* Несколько списков на одном листе — записи разных наименований, у каждого свои характеристики:
   t = {sheet, blocks:[{title, head, rows, band:{from,title}}], textCols}. Список — строка с названием
   (над его характеристиками — полоса «Характеристики»), свои заголовки, записи; между списками — пустая строка.
   Автофильтр в Excel бывает один на лист, поэтому у списков его нет. Импорт такой файл читает (importRows). */
function xlsxBlocks(t){
  var widths = [], out = [], merges = [], rn = 0, textCols = t.textCols || [];
  t.blocks.forEach(function(b){
    [b.head].concat(b.rows).forEach(function(r){
      r.forEach(function(v, i){
        var w = String(v == null ? "" : v).length;
        if(!(widths[i] >= w)) widths[i] = w;
      });
    });
  });
  t.blocks.forEach(function(b, bi){
    if(bi) rn++;
    rn++;
    var nc = b.head.length, from = b.band ? b.band.from : nc;
    var line = ['<row r="'+rn+'" ht="22" customHeight="1">', xCell("A"+rn, 4, b.title, true)];
    for(var k = Math.max(from, 1); k < nc; k++)
      line.push('<c r="'+colLetter(k)+rn+'" s="2"'+
                (k === from ? ' t="inlineStr"><is><t>'+xesc(b.band.title)+'</t></is></c>' : '/>'));
    if(nc - from > 1) merges.push(colLetter(from)+rn+':'+colLetter(nc-1)+rn);
    out.push(line.join("") + '</row>');
    rn++;
    out.push('<row r="'+rn+'" ht="28" customHeight="1">' +
             b.head.map(function(v, i){ return xCell(colLetter(i)+rn, 1, v, true); }).join("") + '</row>');
    b.rows.forEach(function(r){
      rn++;
      var cells = [];
      for(var i=0; i<nc; i++) cells.push(xCell(colLetter(i)+rn, 3, r[i], textCols.indexOf(i) !== -1));
      out.push('<row r="'+rn+'">' + cells.join("") + '</row>');
    });
  });
  return '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
    '<sheetViews><sheetView tabSelected="1" workbookViewId="0"/></sheetViews>' +
    '<sheetFormatPr defaultRowHeight="15"/>' +
    '<cols>'+xCols(widths)+'</cols>' +
    '<sheetData>'+out.join("")+'</sheetData>' +
    (merges.length ? '<mergeCells count="'+merges.length+'">' +
      merges.map(function(m){ return '<mergeCell ref="'+m+'"/>'; }).join("") + '</mergeCells>' : '') +
    '</worksheet>';
}

var XL_STYLES = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
  '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">' +
  '<fonts count="3"><font><sz val="11"/><name val="Calibri"/></font>' +
  '<font><b/><sz val="11"/><name val="Calibri"/></font>' +
  '<font><b/><sz val="12"/><name val="Calibri"/></font></fonts>' +
  '<fills count="4"><fill><patternFill patternType="none"/></fill>' +
  '<fill><patternFill patternType="gray125"/></fill>' +
  '<fill><patternFill patternType="solid"><fgColor rgb="FFDDEBF7"/><bgColor indexed="64"/></patternFill></fill>' +
  '<fill><patternFill patternType="solid"><fgColor rgb="FFFFE699"/><bgColor indexed="64"/></patternFill></fill></fills>' +
  '<borders count="2"><border><left/><right/><top/><bottom/><diagonal/></border>' +
  '<border><left style="thin"><color rgb="FFB7B7B7"/></left><right style="thin"><color rgb="FFB7B7B7"/></right>' +
  '<top style="thin"><color rgb="FFB7B7B7"/></top><bottom style="thin"><color rgb="FFB7B7B7"/></bottom>' +
  '<diagonal/></border></borders>' +
  '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>' +
  '<cellXfs count="5">' +
  '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>' +
  '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>' +
  '<xf numFmtId="0" fontId="1" fillId="3" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center"/></xf>' +
  '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top"/></xf>' +
  '<xf numFmtId="0" fontId="2" fillId="0" borderId="0" xfId="0" applyFont="1" applyAlignment="1"><alignment vertical="center"/></xf>' +
  '</cellXfs><cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>';

function saveXlsx(t, fname){
  var enc = new TextEncoder();
  var name = String(t.sheet || "Лист1").replace(/[\\\/\?\*\[\]:]/g, " ").slice(0, 31) || "Лист1";
  var f = function(n, x){ return {name:n, data:enc.encode(x)}; };
  var blob = zipStore([
    f("[Content_Types].xml",
      '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
      '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">' +
      '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>' +
      '<Default Extension="xml" ContentType="application/xml"/>' +
      '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>' +
      '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' +
      '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>' +
      '</Types>'),
    f("_rels/.rels",
      '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
      '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>' +
      '</Relationships>'),
    f("xl/workbook.xml",
      '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
      '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" ' +
      'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">' +
      '<sheets><sheet name="'+xesc(name)+'" sheetId="1" r:id="rId1"/></sheets></workbook>'),
    f("xl/_rels/workbook.xml.rels",
      '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' +
      '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' +
      '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>' +
      '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>' +
      '</Relationships>'),
    f("xl/styles.xml", XL_STYLES),
    f("xl/worksheets/sheet1.xml", xlsxSheet(t)),
  ]);
  saveBlob(blob, fname);
}

/* ================== выгрузка: один набор данных, два формата ==================
   Кнопки «Экспорт CSV» и «Экспорт Excel» зовут одни и те же сборщики данных,
   а формат выбирает expFmt — чтобы не держать две ветки на каждый отчёт. */
var expFmt = "csv";
function saveTable(t, base){
  if(expFmt === "xlsx") saveXlsx(t, base + ".xlsx");
  else if(t.blocks) saveCSV(t.blocks.map(function(b){
    return csvBlock([[b.title]]) + "\r\n" + csvLines(b.head, b.rows); }).join("\r\n\r\n"), base + ".csv");
  else saveCSV(csvLines(t.head, t.rows), base + ".csv");
}
/* отчёты со строками разной длины (сводка, карта пула) */
function saveBlock(sheet, rows, base){
  if(expFmt === "xlsx")
    saveXlsx({sheet:sheet, head:rows[0]||[], rows:rows.slice(1), plain:true}, base + ".xlsx");
  else saveCSV(csvBlock(rows), base + ".csv");
}

/* ================== CSV ================== */
var BASE = [["inv","Инвентарный номер"],["cost","Стоимость"],
  ["receivedAt","Дата прихода"],["warrantyUntil","Гарантия до"],
  ["catName","Категория"],["subName","Подкатегория"],
  ["modelName","Модель"],["typeName","Наименование"],["status","Статус"],["ownerName","Ответственный сотрудник"],
  ["whName","Склад"],["divName","Подразделение"],["depName","Отдел"],["notes","Примечание"]];

/* Каждая характеристика уезжает в собственную колонку: ОЗУ, диск, IP, имя ПК —
   так их видно в Excel по отдельности. Одноимённые характеристики из разных
   подкатегорий сводим в одну колонку, чтобы их не размножилось на пол-листа. */
function specColumns(list, seed){
  var cols = [], byKey = {};
  function add(sp){
    var key = sp.name.trim().toLowerCase() + "|" + (sp.unit||"").trim().toLowerCase();
    var col = byKey[key];
    if(!col){ col = byKey[key] = {title: sp.name + (sp.unit ? ", "+sp.unit : ""), ids: []};
              cols.push(col); }
    if(col.ids.indexOf(sp.id) === -1) col.ids.push(sp.id);
  }
  (seed||[]).forEach(add);
  list.forEach(function(it){ specsOf(it.type).forEach(add); });
  return cols;
}
function colVal(it, col){
  for(var i=0; i<col.ids.length; i++){
    if(it.specsNone && it.specsNone[col.ids[i]]) return "нет";
    var v = it.specs && it.specs[col.ids[i]];
    if(v) return String(v);
  }
  return "";
}

/* Записи — по наборам характеристик: у кого колонки характеристик одни и те же (одноимённые из разных
   подкатегорий — одна колонка, как в specColumns), те идут одним списком. Порядок — как в таблице. */
function specGroups(list){
  var groups = [], byKey = {}, keyOfType = {};
  list.forEach(function(it){
    var tk = it.type || "";
    if(keyOfType[tk] === undefined)
      keyOfType[tk] = specColumns([], specsOf(it.type)).map(function(c){ return c.title.toLowerCase(); }).join("\n");
    var g = byKey[keyOfType[tk]];
    if(!g){ g = byKey[keyOfType[tk]] = {items: [], types: []}; groups.push(g); }
    g.items.push(it);
    var tn = it.typeName || "без наименования";
    if(g.types.indexOf(tn) === -1) g.types.push(tn);
  });
  return groups;
}
function exportTable(list, seed){
  var cols = specColumns(list, seed);
  return {
    head: BASE.map(function(c){ return c[1]; }).concat(cols.map(function(c){ return c.title; })),
    rows: list.map(function(it){
      return BASE.map(function(c){
          if(DATE_COLS[c[0]]) return isoRu(it[c[0]]);
          return it[c[0]] == null ? "" : String(it[c[0]]); })
        .concat(cols.map(function(c){ return colVal(it, c); }));
    }),
    band: {from: BASE.length, title: "Характеристики"}
  };
}
/* Записи с разными характеристиками (системные блоки, мониторы, принтеры) — отдельными списками на одном листе:
   у каждого только свои колонки, а не все характеристики раздела подряд. Один набор — одна таблица, как раньше. */
function exportCSV(){
  showHiddenAttached = true;
  var list = filtered(); showHiddenAttached = false;
  var ft = $("fType").value, fg = $("fSub").value;
  var groups = specGroups(list);
  if(groups.length < 2){
    var t = exportTable(list, ft ? specsOf(ft) : fg ? subSpecs(fg) : []);
    t.sheet = reg().name; t.textCols = [0];
    saveTable(t, fileName(""));
    return;
  }
  var blocks = groups.map(function(g){
    var b = exportTable(g.items, []);
    b.title = (g.types.length > 4 ? g.types.slice(0, 4).join(", ") + " и ещё " + (g.types.length - 4)
                                  : g.types.join(", ")) + " — " + g.items.length + " шт.";
    return b;
  });
  saveTable({sheet: reg().name, blocks: blocks, textCols: [0]}, fileName(""));
}

/* «Шаблон»: пустая книга Excel с колонками раздела — заполнить и загрузить «Импортом». Характеристики — выбранного в
   фильтре наименования или подкатегории, иначе всех наименований раздела. Вторая строка — подсказка: что писать в
   колонке; при импорте она пропускается (номер начинается со слова «Подсказка»). */
function exportTemplate(){
  var ft = $("fType").value, fg = $("fSub").value, seed = [];
  if(ft) seed = specsOf(ft);
  else if(fg) seed = subSpecs(fg);
  else regTypes().forEach(function(t){ seed = seed.concat(specsOf(t.id)); });
  var cols = specColumns([], seed);
  var some = function(list, n){
    var names = list.map(function(x){ return x.name; }).filter(Boolean).slice(0, n || 3);
    return names.length ? "например: " + names.join("; ") + (list.length > names.length ? "…" : "") : "";
  };
  var hint = {
    inv: "Подсказка (строку можно не удалять). Номер: 10 цифр — инвентарный, 7 — номенклатурный",
    cost: "число, сум", receivedAt: "ДД.ММ.ГГГГ", warrantyUntil: "ДД.ММ.ГГГГ",
    catName: "как в «Категориях»; " + some(regCats()), subName: "как в «Подкатегориях»",
    modelName: "из справочника моделей",
    typeName: "обязательно, если нет номера; новое — заведётся. " + some(regTypes()),
    status: statusesOf().join(" / "), ownerName: "Ф.И.О. как в «Сотрудниках»",
    whName: "код или название склада", divName: "как в «Подразделениях»", depName: "как в «Отделах»",
    notes: "любой текст"
  };
  var specHint = function(c){
    var sp = cfg.specs.find(function(s){ return s.id === c.ids[0]; }) || {};
    if(sp.kind === "list" && (sp.options||[]).length) return sp.options.join(" / ");
    return (KIND[sp.kind] || "") + (sp.opt ? "; «нет» — нет значения" : "");
  };
  var head = BASE.map(function(c){ return c[1]; }).concat(cols.map(function(c){ return c.title; }));
  var row = BASE.map(function(c){ return hint[c[0]] || ""; }).concat(cols.map(specHint));
  var keep = expFmt; expFmt = "xlsx";
  saveTable({sheet: reg().name, head: head, rows: [row], textCols: [0],
             band: {from: BASE.length, title: "Характеристики"}}, fileName("шаблон"));
  expFmt = keep;
  toast("Шаблон скачан: заполните строки под подсказкой и загрузите кнопкой «Импорт»");
}
$("btnTemplate").onclick = exportTemplate;

/* имя файла без расширения — его добавит saveTable по выбранному формату */
function fileName(suffix){
  return reg().name.replace(/[^\wа-яА-ЯёЁ]+/g,"-").toLowerCase() +
         (suffix ? "-"+suffix : "") + "-" + new Date().toISOString().slice(0,10);
}
function saveBlob(blob, fname){
  try{
    var a=document.createElement("a");
    a.href=URL.createObjectURL(blob); a.download=fname;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function(){ URL.revokeObjectURL(a.href); },1500);
  }catch(e){ toast("Экспорт недоступен в этом окне"); }
}
function saveCSV(body, fname){
  var data = "﻿" + body;
  if(downloads){
    downloads.save({filename:fname, data:data}).then(function(){ toast("Файл сохранён"); })
      .catch(function(){ toast("Сохранение отменено"); });
    return;
  }
  saveBlob(new Blob([data],{type:"text/csv;charset=utf-8"}), fname);
}
function csvBlock(rows){
  var sep=";", q=function(v){ return '"'+String(v==null?"":v).replace(/"/g,'""')+'"'; };
  return rows.map(function(r){ return r.map(q).join(sep); }).join("\r\n");
}
/* даты записей в файле — ДД.ММ.ГГГГ, как в карточке */
var DATE_COLS = {receivedAt:1, warrantyUntil:1};
function isoRu(v){
  var m = String(v||"").match(/^(\d{4})-(\d{2})-(\d{2})/);
  return m ? m[3]+"."+m[2]+"."+m[1] : "";
}
/* Дата из ячейки: ДД.ММ.ГГГГ (и Д.М.ГГ, через / или -), ГГГГ-ММ-ДД или число-дата Excel. null — не разобрать. */
function importDate(v){
  v = String(v==null ? "" : v).trim(); if(!v) return "";
  var m, y, mo, d;
  if((m = v.match(/^(\d{4})-(\d{1,2})-(\d{1,2})/))){ y = +m[1]; mo = +m[2]; d = +m[3]; }
  else if((m = v.match(/^(\d{1,2})[.\/-](\d{1,2})[.\/-](\d{2}|\d{4})$/))){
    d = +m[1]; mo = +m[2]; y = +m[3]; if(y < 100) y += 2000; }
  else if(/^\d{4,5}(\.\d+)?$/.test(v)){
    var t = new Date(Date.UTC(1899, 11, 30) + Math.floor(+v) * 86400000);
    y = t.getUTCFullYear(); mo = t.getUTCMonth() + 1; d = t.getUTCDate();
  } else return null;
  var chk = new Date(Date.UTC(y, mo - 1, d));
  if(y < 1980 || y > 2100 || chk.getUTCMonth() !== mo - 1 || chk.getUTCDate() !== d) return null;
  return y + "-" + (mo < 10 ? "0" : "") + mo + "-" + (d < 10 ? "0" : "") + d;
}
function parseDateCell(v){
  v = String(v||"").trim(); if(!v) return "";
  var m = v.match(/^(\d{2})\.(\d{2})\.(\d{4})$/);
  if(m) return m[3]+"-"+m[2]+"-"+m[1];
  return /^\d{4}-\d{2}-\d{2}$/.test(v) ? v : "";
}
function csvLines(head, rows){
  var sep=";", q=function(v){ return '"'+String(v==null?"":v).replace(/"/g,'""')+'"'; };
  return [head.map(q).join(sep)].concat(rows.map(function(r){ return r.map(q).join(sep); })).join("\r\n");
}

/* ---------- расходные материалы: склад и выдачи ----------
   Выгружается всё, что видно в таблицах вкладки, теми же колонками:
   строка остатков — связка «материал + номенклатурный номер + стоимость»
   (lots), у каждой свои «поступило / выдано / остаток». Так файл можно
   поправить в Excel и загрузить обратно — importSupplies читает те же колонки. */
function lotsSorted(){
  return lots().sort(function(a,b){
    var an = (supplyById(a.supplyId)||{}).name || "", bn = (supplyById(b.supplyId)||{}).name || "";
    if(an.toLowerCase() !== bn.toLowerCase()) return an.toLowerCase()<bn.toLowerCase()?-1:1;
    if(a.sku !== b.sku) return a.sku < b.sku ? -1 : 1;
    return (a.cost||0) - (b.cost||0);
  });
}
function supModelsText(m){ return supplyModelsOf(m).map(modelName).filter(Boolean).join(", "); }
var SUP_STOCK_HEAD = ["Материал","Номенклатурный","Стоимость","Единица","Поступило","Выдано","Остаток","Примечание","Модели"];
var SUP_ISSUED = "Выдано и установлено", SUP_ACTS = "Списания по актам";

function exportSupplies(){
  var byDate = function(a,b){ return (b.date||"").localeCompare(a.date||""); };
  if(supTab==="receipts"){
    var rows = cfg.receipts.slice().sort(byDate).map(function(x){
      var m = supplyById(x.supplyId) || {};
      return [fmtDate(x.date), m.name||"", x.sku||"", x.cost==null ? "" : x.cost, x.qty||0, m.unit||"шт",
              lineSum(x.cost, x.qty||0) == null ? "" : lineSum(x.cost, x.qty||0), x.note||""];
    });
    if(!rows.length){ toast("Выгружать нечего — список пуст"); return; }
    saveTable({sheet:"поступления", head:["Дата","Материал","Номенклатурный","Стоимость","Кол-во","Единица","Сумма","Примечание"],
               rows:rows, textCols:[0, 2]}, fileName("поступления"));
    return;
  }
  if(supTab==="wh"){
    /* «Таблица склада»: остатки по документам и списания по актам */
    var st = lotsSorted().filter(function(l){ return lotDocLeft(l) > 0; }).map(function(l){
      var m = supplyById(l.supplyId) || {}, left = lotDocLeft(l), sum = lineSum(l.cost, left);
      return [m.name||"", l.sku||"", l.cost===null ? "" : l.cost, m.unit||"шт", l.got, l.off, left,
              sum == null ? "" : sum, m.note||"", supModelsText(m)];
    });
    var acts = writeoffActs().map(function(x){
      return [x.act||"", fmtDate(x.date), x.kinds, x.qty, x.sum || "", x.note||""];
    });
    if(!st.length && !acts.length){ toast("Выгружать нечего — список пуст"); return; }
    saveBlock("склад", [["Материал","Номенклатурный","Стоимость","Единица","Поступило","Списано","Числится","Сумма","Примечание","Модели"]]
      .concat(st, [[], [SUP_ACTS], ["Номер акта","Дата","Материалов","Количество","Сумма","Примечание"]], acts), fileName("склад"));
    return;
  }
  /* «Таблица факт»: остатки по связкам, под ними — выдачи тем же листом */
  var rows2 = lotsSorted().map(function(l){
    var m = supplyById(l.supplyId) || {};
    return [m.name||"", l.sku||"", l.cost===null ? "" : l.cost, m.unit||"шт", l.got, l.out, lotLeft(l), m.note||"", supModelsText(m)];
  });
  var iss = cfg.issues.slice().sort(byDate).map(function(x){
    var t = issueTarget(x), m = supplyById(x.supplyId) || {};
    return [fmtDate(x.date), m.name||"", x.sku||"", x.cost==null ? "" : x.cost, x.qty||1, t.name||"", t.div||"", t.dep||"", x.note||""];
  });
  if(!rows2.length && !iss.length){ toast("Выгружать нечего — список пуст"); return; }
  saveBlock("факт", [SUP_STOCK_HEAD].concat(rows2, [[], [SUP_ISSUED],
    ["Дата","Материал","Номенклатурный","Стоимость","Кол-во","Кому","Подразделение","Отдел","Примечание"]], iss), fileName("факт"));
}

/* Загрузка материалов из файла — того же вида, что выгрузка.
   • Файл остатков («Таблица факт» / «Таблица склада»): строка — связка
     материал + номенклатурный + стоимость. Новой связки заводится приход
     на «Поступило» (нет колонки — на «Остаток»), а уже выданное до загрузки
     («Выдано») — выдачей без получателя, чтобы остаток сошёлся с файлом.
     У связки, что уже есть, количества не трогаем — они складываются из
     приходов и выдач; меняются единица, примечание, модели.
   • Файл «Истории поступлений» (есть «Дата» и «Кол-во»): строка — приход;
     такой же приход (дата, материал, номер, цена, количество) второй раз
     не заводится.
   Блоки под остатками («Выдано и установлено», «Списания по актам») не
   загружаются: выдачи уже учтены колонкой «Выдано», а акты заводят на складе. */
function importSupplies(rows){
  var hr = 0;
  for(var i=0; i<Math.min(rows.length, 5); i++){
    if(rows[i].some(function(c){ return /^(материал|наименование|название)$/i.test(String(c||"").trim()); })){ hr = i; break; }
  }
  if(rows.length < hr + 2){ toast("В файле нет данных"); return; }
  var head = rows[hr].map(function(h){ return String(h==null ? "" : h).trim().toLowerCase(); });
  var find = function(names){
    for(var i=0;i<names.length;i++){ var k = head.indexOf(names[i]); if(k!==-1) return k; }
    return -1;
  };
  var I = {
    name: find(["материал","название","наименование"]), unit: find(["единица","ед","ед. изм.","ед.изм."]),
    sku: find(["номенклатурный","номенклатурный номер","номенклатура"]), cost: find(["стоимость","цена"]),
    got: find(["поступило","приход"]), out: find(["выдано"]), left: find(["остаток","числится"]),
    qty: find(["кол-во","количество"]), note: find(["примечание","комментарий"]),
    date: find(["дата","дата поступления"]), models: find(["модели","модель"])
  };
  if(I.name===-1){ toast("Нужна колонка «Материал»"); return; }
  var receiptsFile = I.date !== -1 && I.qty !== -1 && I.got === -1 && I.left === -1;
  var cell = function(r, k){ return k===-1 ? "" : String(r[k]==null ? "" : r[k]).trim(); };
  var int = function(v){ return Math.max(0, parseInt(String(v||"").replace(/[^0-9-]/g,""), 10) || 0); };
  var known = {};
  lots().forEach(function(l){ if(l.got || l.out || l.off) known[l.key] = true; });
  var stats = {mat:0, lot:0, rec:0, same:0, upd:0, iss:0};

  var body = [];
  for(var j = hr + 1; j < rows.length; j++){
    var first = String(rows[j][0]==null ? "" : rows[j][0]).trim().toLowerCase();
    if(first === SUP_ISSUED.toLowerCase() || first === SUP_ACTS.toLowerCase()) break;  /* дальше — другие блоки */
    body.push(rows[j]);
  }
  body.forEach(function(r){
    var nm = cell(r, I.name); if(!nm) return;
    var unit = cell(r, I.unit), note = cell(r, I.note), sku = cell(r, I.sku), cost = numVal(cell(r, I.cost));
    var m = cfg.supplies.find(function(x){ return x.name.toLowerCase()===nm.toLowerCase(); });
    if(unit && cfg.units.indexOf(unit) === -1) cfg.units.push(unit);
    if(!m){
      m = {id:uid("m"), name:nm, unit:unit||"шт", qty:0, note:note};
      cfg.supplies.push(m); stats.mat++;
    } else {
      var ch = false;
      if(unit && unit !== m.unit){ m.unit = unit; ch = true; }
      if(note && note !== (m.note||"") && !receiptsFile){ m.note = note; ch = true; }
      if(ch) stats.upd++;
    }
    if(I.models !== -1 && !supplyModelsOf(m).length){
      var ids = cell(r, I.models).split(/\s*,\s*/).map(function(n){
        var mm = n && cfg.models.find(function(x){ return x.name.toLowerCase()===n.toLowerCase(); });
        return mm ? mm.id : "";
      }).filter(Boolean);
      if(ids.length){ m.models = ids; m.model = ids[0]; }
    }
    var date = parseDateCell(cell(r, I.date)) || today();
    if(receiptsFile){
      var q = int(cell(r, I.qty)); if(!q) return;
      var dup = cfg.receipts.some(function(x){
        return x.supplyId===m.id && (x.date||"")===date && String(x.sku||"").trim()===sku &&
               numVal(x.cost)===cost && (x.qty||0)===q;
      });
      if(dup){ stats.same++; return; }
      cfg.receipts.push({id:uid("rc"), supplyId:m.id, qty:q, sku:sku, cost:cost, date:date, note:note});
      stats.rec++;
    } else {
      var key = lotKey(m.id, sku, cost);
      if(known[key]){ stats.same++; return; }
      known[key] = true;
      var out = int(cell(r, I.out)), got = I.got !== -1 ? int(cell(r, I.got)) : int(cell(r, I.left)) + out;
      if(got > 0) cfg.receipts.push({id:uid("rc"), supplyId:m.id, qty:got, sku:sku, cost:cost, date:date,
                                     note: "загружено из файла"});
      if(out > 0){
        cfg.issues.push({id:uid("is"), supplyId:m.id, sku:sku, cost:cost, qty:Math.min(out, got || out), date:date,
                         note:"выдано до загрузки из файла"});
        stats.iss++;
      }
      if(got > 0 || out > 0) stats.lot++;
    }
    recalcSupply(m);
  });
  saveCfg();
  var msg = receiptsFile
    ? "Приходов добавлено: "+stats.rec+(stats.same ? ", уже были: "+stats.same : "")
    : "Строк остатков добавлено: "+stats.lot+(stats.same ? ", уже были (количество не менялось): "+stats.same : "");
  if(stats.mat) msg += ". Новых материалов: "+stats.mat;
  if(stats.upd) msg += ". Обновлено единиц и примечаний: "+stats.upd;
  if(stats.iss) msg += ". Выдачи до загрузки записаны без получателя: "+stats.iss;
  toast(msg);
}

function parseCSV(text){
  text = text.replace(/^﻿/,"");
  /* разделитель — по нескольким первым строкам: в выгрузке из нескольких списков первая — название списка
     («Системный блок, Моноблок — 24 шт.»), по одной ней запятая победила бы точку с запятой */
  var h = text.split("\n").slice(0, 5).join("\n"), sep = h.split(";").length > h.split(",").length ? ";" : ",";
  var rows=[], row=[], cur="", inQ=false;
  for(var i=0;i<text.length;i++){
    var ch=text[i];
    if(inQ){ if(ch==='"'){ if(text[i+1]==='"'){cur+='"';i++;} else inQ=false; } else cur+=ch; }
    else if(ch==='"') inQ=true;
    else if(ch===sep){ row.push(cur); cur=""; }
    else if(ch==="\n"){ row.push(cur); rows.push(row); row=[]; cur=""; }
    else if(ch!=="\r") cur+=ch;
  }
  if(cur.length||row.length){ row.push(cur); rows.push(row); }
  return rows.filter(function(r){ return r.some(function(c){ return c.trim()!==""; }); });
}
function findOrAdd(key, name, extra){
  if(!name) return "";
  var f = cfg[key].find(function(x){ return x.name.toLowerCase()===name.toLowerCase(); });
  if(f) return f.id;
  var o = Object.assign({id:uid(key[0]), name:name}, extra||{});
  cfg[key].push(o); return o.id;
}
/* Одноимённые отделы бывают в разных подразделениях — ищем в своём. Нет там —
   берём неразмеченный и приписываем к подразделению, нет и его — заводим. */
function findDep(name, divId){
  if(!name) return "";
  var low = name.toLowerCase();
  var same = cfg.departments.filter(function(d){ return d.name.toLowerCase()===low; });
  var d = same.find(function(x){ return divId && x.divisionId===divId; }) ||
          same.find(function(x){ return !x.divisionId || !byId("divisions", x.divisionId); }) ||
          (!divId ? same[0] : null);
  if(d){ if(divId && !d.divisionId) d.divisionId = divId; return d.id; }
  d = {id:uid("d"), name:name, divisionId:divId||""};
  cfg.departments.push(d); return d.id;
}
/* В колонке ответственного выгрузка пишет не только людей: «⌖ место» у
   закреплённого за местом и «Имя (за инв. …)» у прикреплённого. Место
   сотрудником не заводим, хвост про прикрепление отрезаем. */
function importOwner(name){
  name = String(name||"").replace(/\s*\(за инв\.[^)]*\)\s*$/, "").trim();
  if(!name || name.charAt(0) === "⌖") return "";
  var u = cfg.users.find(function(x){ return x.name.toLowerCase()===name.toLowerCase(); });
  if(!u){ u = {id:uid("u"), name:name, position:"", divisionId:"", departmentId:""}; cfg.users.push(u); }
  return u.id;
}
/* Склад по номеру или названию — только из справочника: склад принадлежит
   учреждению, заводится из накладной или вручную, а не из строки файла */
function importWarehouse(name){
  name = String(name||"").trim(); if(!name) return null;
  var low = name.toLowerCase();
  return (cfg.warehouses || []).find(function(w){
    return (w.code||"").toLowerCase() === low || (w.name||"").toLowerCase() === low ||
           ((w.code ? w.code + " · " : "") + (w.name||"")).toLowerCase() === low;
  }) || null;
}
/* Модель берём только из справочника: опечатка не должна плодить модели */
function importModel(name){
  if(!name) return null;
  var low = name.toLowerCase(), hit = function(m){ return m.name.toLowerCase()===low; };
  return cfg.models.filter(function(m){ return rid(m)===curReg; }).find(hit) || cfg.models.find(hit) || null;
}
/* Тип по названию; нет — заводим вместе с категорией и подкатегорией из строки */
function importType(g){
  var tn = g("typeName"); if(!tn) return "";
  var catName = g("catName"), catId = "";
  if(catName){
    var c = regCats().find(function(x){ return x.name.toLowerCase()===catName.toLowerCase(); });
    if(!c){ c = {id:uid("c"), name:catName, registryId:curReg}; cfg.categories.push(c); }
    catId = c.id;
  }
  var sn = g("subName"), subId = "";
  if(sn){
    var sub = regSubs().find(function(x){
      return x.name.toLowerCase()===sn.toLowerCase() && (!catId || (x.categoryId||"")===catId); });
    if(!sub){ sub = {id:uid("g"), name:sn, categoryId:catId, registryId:curReg}; cfg.subcategories.push(sub); }
    else if(!sub.categoryId && catId) sub.categoryId = catId;
    subId = sub.id;
  }
  var t = regTypes().find(function(x){ return x.name.toLowerCase()===tn.toLowerCase(); });
  if(!t){ t = {id:uid("t"), name:tn, categoryId:catId, subcategoryId:subId, registryId:curReg}; cfg.types.push(t); }
  else {
    if(!t.categoryId && catId) t.categoryId = catId;
    if(!t.subcategoryId && subId) t.subcategoryId = subId;
  }
  return t.id;
}
/* Ячейка характеристики — колонка с тем же заголовком, что пишет выгрузка */
function specCell(r, head, sp){
  var i = head.indexOf((sp.name+(sp.unit ? ", "+sp.unit : "")).toLowerCase());
  if(i === -1) i = head.indexOf(sp.name.toLowerCase());
  return i === -1 ? "" : String(r[i]==null ? "" : r[i]).trim();
}
/* Номер для сверки. Первой единице номенклатуры сервер хвост не пишет, а в
   таблице его дописывают: «3613500/1» и «3613500» — одна и та же единица. */
function invKey(v){
  return String(v==null ? "" : v).replace(/\s+/g, "").replace(/\/1$/, "");
}
/* В выгрузке Excel над заголовками стоит полоса «Характеристики» — заголовок
   ищем в первых строках, а не берём первую не глядя. */
function headRow(rows){
  for(var i=0; i<Math.min(rows.length, 5); i++){
    var h = rows[i].map(function(x){ return String(x==null ? "" : x).trim().toLowerCase(); });
    if(h.indexOf("инвентарный номер")!==-1 || h.indexOf("наименование")!==-1 || h.indexOf("тип")!==-1 ||
       h.indexOf("inv")!==-1) return i;
  }
  return 0;
}

/* Загрузка записей раздела из CSV или Excel. Выгрузку правят в Excel и
   заливают обратно, поэтому строка с номером, который в разделе уже есть,
   правит эту запись, а не заводит новую. Каждую запись берём один раз:
   скопированная строка с тем же номером — это ещё одна единица, сервер
   допишет ей следующий хвост /N. Пустая ячейка ничего не стирает, ячейка
   как в выгрузке ничего не меняет. */
/* Выгрузка с несколькими списками (exportCSV: свои колонки характеристик у каждого) — у каждого списка свои
   заголовки, а над ними строка с названием списка. Заголовок узнаём по «Инвентарный номер» вместе с «Статус»
   или «Наименование»; строку прямо над ним (одна-две заполненные ячейки — название и «Характеристики») пропускаем. */
function cellsLow(r){ return r.map(function(x){ return String(x==null ? "" : x).trim().toLowerCase(); }); }
function isHeadRow(r){
  var h = cellsLow(r);
  return h.indexOf("инвентарный номер") !== -1 && (h.indexOf("статус") !== -1 || h.indexOf("наименование") !== -1);
}
function importMap(head){
  var map = {};
  BASE.forEach(function(c){
    var i = head.indexOf(c[1].toLowerCase()); if(i===-1) i = head.indexOf(c[0]);
    /* файлы, выгруженные до переименования, — с колонкой «Тип» */
    if(i===-1 && c[0]==="typeName") i = head.indexOf("тип");
    if(i!==-1) map[c[0]] = i;
  });
  return map;
}
function importRows(rows){
  var hr = headRow(rows);
  if(rows.length < hr + 2){ toast("В файле нет данных"); return; }
  var head = cellsLow(rows[hr]);
  var map = importMap(head);
  if(map.inv===undefined && map.typeName===undefined){ toast("Нужна колонка «Инвентарный номер» или «Наименование»"); return; }
  var heads = {}, titles = {};
  for(var ri0 = hr + 1; ri0 < rows.length; ri0++){
    if(!isHeadRow(rows[ri0])) continue;
    heads[ri0] = true;
    var above = rows[ri0 - 1];
    if(ri0 - 1 > hr && above && cellsLow(above).filter(Boolean).length <= 2) titles[ri0 - 1] = true;
  }
  var sts = statusesOf(), queue = [], added = 0, updated = 0, same = 0;
  var badInv = [], badDate = [], noModel = {}, noWh = {}, shown = {}, byInv = {}, used = {};
  decorated().forEach(function(o){ shown[o.id] = o; });
  regItems().forEach(function(it){
    var k = invKey(it.inv); if(!k) return;
    (byInv[k] = byInv[k] || []).push(it);
  });
  var low = function(v){ return String(v==null ? "" : v).trim().toLowerCase(); };

  rows.slice(hr + 1).forEach(function(r, ri){
    if(titles[hr + 1 + ri]) return;
    if(heads[hr + 1 + ri]){ head = cellsLow(r); map = importMap(head); return; }
    var g = function(k){ return map[k]!==undefined ? String(r[map[k]]==null ? "" : r[map[k]]).trim() : ""; };
    var inv = g("inv"), tn = g("typeName");
    if(!inv && !tn) return;
    if(/^подсказка/i.test(inv)) return;              /* строка-подсказка из шаблона */
    var rd = importDate(g("receivedAt")), wd = importDate(g("warrantyUntil"));
    if(rd === null || wd === null){ badDate.push(hr + ri + 2); rd = rd || ""; wd = wd || ""; }
    var prev = inv ? (byInv[invKey(inv)] || []).find(function(x){ return !used[x.id]; }) : null;
    var mn = g("modelName"), model = importModel(mn);
    if(mn && !model) noModel[mn] = true;
    var wn = g("whName"), wh = importWarehouse(wn);
    if(wn && !wh) noWh[wn] = true;

    if(!prev){
      /* номер с ошибкой сервер отверг бы вместе со всей партией — такую строку
         пропускаем и называем, остальные загружаем */
      if(inv && invProblem(inv)){ badInv.push(hr + ri + 2); return; }
      var typeId = importType(g), st = g("status");
      var status = sts.indexOf(st)!==-1 ? st : sts[0], free = ownerless(status);
      var specs = {}, specsNone = {};
      specsOf(typeId).forEach(function(sp){
        var v = specCell(r, head, sp); if(!v) return;
        if(v.toLowerCase() === "нет" && sp.opt) specsNone[sp.id] = true;
        else specs[sp.id] = v;
      });
      var divId = free ? "" : findOrAdd("divisions", g("divName"));
      var row = {
        registryId: curReg, inv: inv, cost: numVal(g("cost")), type: typeId,
        receivedAt: rd, warrantyUntil: wd,
        status: status, model: model ? model.id : "",
        owner: free ? "" : importOwner(g("ownerName")),
        division: divId,
        department: free ? "" : findDep(g("depName"), divId),
        warehouse: wh ? wh.id : "",
        notes: g("notes"), specs: specs, specsNone: specsNone
      };
      addHistory(row, "Добавлено импортом из файла");
      queue.push(row); added++;
      return;
    }

    used[prev.id] = true;
    var o = JSON.parse(JSON.stringify(prev)), was = shown[prev.id] || {}, ch = [];
    delete o.historyAdd;
    if(tn && low(tn) !== low(was.typeName)){
      o.type = importType(g);
      ch.push("Наименование: "+(was.typeName||"—")+" → "+(typeName(o.type)||"—"));
    }
    if(model && model.id !== (prev.model||"")){
      o.model = model.id; ch.push("Модель: "+(was.modelName||"—")+" → "+model.name);
    }
    var cost = numVal(g("cost"));
    if(cost !== null && cost !== numVal(prev.cost)){
      o.cost = cost; ch.push("Стоимость: "+(prev.cost==null ? "—" : prev.cost)+" → "+cost);
    }
    if(rd && rd !== (prev.receivedAt||"")){
      o.receivedAt = rd; ch.push("Дата прихода: "+(isoRu(prev.receivedAt)||"—")+" → "+isoRu(rd));
    }
    if(wd && wd !== (prev.warrantyUntil||"")){
      o.warrantyUntil = wd; ch.push("Гарантия до: "+(isoRu(prev.warrantyUntil)||"—")+" → "+isoRu(wd));
    }
    /* склад прикреплённого берётся у основного — его из файла не меняем */
    if(wh && wh.id !== (prev.warehouse||"") && !(prev.holder === "item" && prev.parent)){
      o.warehouse = wh.id; ch.push("Склад: "+(was.whName||"—")+" → "+(wh.code||wh.name));
    }
    var st2 = g("status");
    if(st2 && st2 !== prev.status && sts.indexOf(st2)!==-1){
      o.status = st2; ch.push("Статус: "+(prev.status||"—")+" → "+st2);
    }
    if(ownerless(o.status)){
      /* на складе и на списании за сотрудником не числится — как в карточке */
      if(!ownerless(prev.status||"") && (prev.owner || prev.division || prev.department)){
        o.owner = o.division = o.department = "";
        ch.push("Снято с сотрудника: "+(ownerName(prev.owner)||"—"));
      }
    } else if((prev.holder||"person") === "person"){
      /* за местом и за оборудованием ответственный и отдел — чужие, не трогаем */
      var own = g("ownerName");
      if(own && low(own) !== low(was.ownerName)){
        var ownId = importOwner(own);
        if(ownId && ownId !== (prev.owner||"")){
          o.owner = ownId; ch.push("Ответственный: "+(ownerName(prev.owner)||"—")+" → "+ownerName(ownId));
        }
      }
      var dn = g("divName");
      if(dn && low(dn) !== low(was.divName)){
        o.division = findOrAdd("divisions", dn);
        ch.push("Подразделение: "+(was.divName||"—")+" → "+dn);
      }
      var pn = g("depName");
      if(pn && (low(pn) !== low(was.depName) || o.division !== (prev.division||""))){
        var depId = findDep(pn, o.division);
        if(depId !== (prev.department||"")){
          o.department = depId; ch.push("Отдел: "+(was.depName||"—")+" → "+pn);
        }
      }
    }
    var nt = g("notes");
    if(nt && nt !== (prev.notes||"")){ o.notes = nt; ch.push("Примечание"); }
    o.specs = o.specs || {}; o.specsNone = o.specsNone || {};
    specsOf(o.type).forEach(function(sp){
      var v = specCell(r, head, sp); if(!v) return;
      if(v.toLowerCase() === "нет" && sp.opt){
        if(!o.specsNone[sp.id]){ o.specsNone[sp.id] = true; delete o.specs[sp.id]; ch.push(sp.name+": нет"); }
      } else if(o.specsNone[sp.id] || v !== String(o.specs[sp.id]==null ? "" : o.specs[sp.id])){
        o.specs[sp.id] = v; delete o.specsNone[sp.id]; ch.push(sp.name+": "+v);
      }
    });
    if(!ch.length){ same++; return; }
    addHistory(o, "Изменено импортом из файла: " + ch.join("; "));
    queue.push(o); updated++;
  });

  saveCfg();
  var msg = "Добавлено: "+added+", обновлено: "+updated+(same ? ", без изменений: "+same : "");
  if(badInv.length) msg += ". Пропущены строки с неверным номером: "+badInv.slice(0,5).join(", ")+(badInv.length>5 ? "…" : "");
  if(badDate.length) msg += ". Дата не разобрана (нужно ДД.ММ.ГГГГ), строки: "+badDate.slice(0,5).join(", ")+
                            (badDate.length>5 ? "…" : "")+" — дата не записана";
  var nm = Object.keys(noModel);
  if(nm.length) msg += ". Нет в справочнике моделей: "+nm.slice(0,3).join(", ")+(nm.length>3 ? "…" : "");
  var nw = Object.keys(noWh);
  if(nw.length) msg += ". Нет таких складов: "+nw.slice(0,3).join(", ")+(nw.length>3 ? "…" : "")+" — склад не изменён";
  if(!queue.length){ toast(msg); return; }
  saveItems(queue).then(function(){ toast(msg); });
}

/* ================== чтение .xlsx ==================
   Excel пересохраняет книгу со сжатием (deflate) — разжимает сам браузер
   (DecompressionStream), своей распаковки не держим. */
function unzipEntries(buf){
  var dv = new DataView(buf), u8 = new Uint8Array(buf), dec = new TextDecoder();
  var eocd = -1;
  for(var i = u8.length - 22; i >= Math.max(0, u8.length - 65557); i--)
    if(dv.getUint32(i, true) === 0x06054b50){ eocd = i; break; }
  if(eocd < 0) throw new Error("not a zip");
  var n = dv.getUint16(eocd + 10, true), p = dv.getUint32(eocd + 16, true), out = {};
  for(var k=0; k<n; k++){
    if(dv.getUint32(p, true) !== 0x02014b50) break;
    var nl = dv.getUint16(p + 28, true), off = dv.getUint32(p + 42, true);
    var name = dec.decode(u8.subarray(p + 46, p + 46 + nl));
    /* размеры берём из центрального каталога: в локальном заголовке их может не быть */
    var start = off + 30 + dv.getUint16(off + 26, true) + dv.getUint16(off + 28, true);
    out[name] = {method: dv.getUint16(p + 10, true), data: u8.subarray(start, start + dv.getUint32(p + 20, true))};
    p += 46 + nl + dv.getUint16(p + 30, true) + dv.getUint16(p + 32, true);
  }
  return out;
}
function unzipText(e){
  if(!e) return Promise.resolve("");
  if(e.method === 0) return Promise.resolve(new TextDecoder().decode(e.data));
  try{
    var s = new Blob([e.data]).stream().pipeThrough(new DecompressionStream("deflate-raw"));
    return new Response(s).text();
  }catch(err){ return Promise.reject(err); }
}
function xmlTags(node, name){ return Array.prototype.slice.call(node.getElementsByTagNameNS("*", name)); }
function xmlDoc(t){ return new DOMParser().parseFromString(t || "<x/>", "application/xml"); }
function colIndex(ref){
  var m = /^[A-Z]+/.exec(ref || ""), n = 0;
  if(!m) return -1;
  for(var i=0; i<m[0].length; i++) n = n * 26 + m[0].charCodeAt(i) - 64;
  return n - 1;
}
function sheetRows(doc, ss){
  var rows = [];
  xmlTags(doc, "row").forEach(function(row){
    var line = [], next = 0;
    xmlTags(row, "c").forEach(function(c){
      var k = colIndex(c.getAttribute("r")); if(k < 0) k = next;
      next = k + 1;
      var t = c.getAttribute("t"), v = xmlTags(c, "v")[0], val = v ? v.textContent : "";
      if(t === "s") val = ss[parseInt(val, 10)] || "";
      else if(t === "inlineStr") val = xmlTags(c, "t").map(function(x){ return x.textContent; }).join("");
      line[k] = val;
    });
    for(var i=0; i<line.length; i++) if(line[i] === undefined) line[i] = "";
    if(line.some(function(x){ return String(x).trim() !== ""; })) rows.push(line);
  });
  return rows;
}
/* Строки первого листа книги — тем же видом, что отдаёт parseCSV */
function readXlsx(buf){
  var z = unzipEntries(buf), path = "xl/worksheets/sheet1.xml";
  return Promise.all([unzipText(z["xl/workbook.xml"]), unzipText(z["xl/_rels/workbook.xml.rels"]),
                      unzipText(z["xl/sharedStrings.xml"])]).then(function(a){
    /* первый лист по порядку в книге — не обязательно sheet1.xml */
    var sh = xmlTags(xmlDoc(a[0]), "sheet")[0];
    var rel = sh ? (sh.getAttributeNS("http://schemas.openxmlformats.org/officeDocument/2006/relationships", "id") ||
                    sh.getAttribute("r:id")) : "";
    xmlTags(xmlDoc(a[1]), "Relationship").forEach(function(r){
      if(rel && r.getAttribute("Id") === rel){
        var t = r.getAttribute("Target") || "";
        path = t.charAt(0) === "/" ? t.slice(1) : "xl/" + t;
      }
    });
    var ss = xmlTags(xmlDoc(a[2]), "si").map(function(si){
      return xmlTags(si, "t").filter(function(t){ return t.parentNode.localName !== "rPh"; })
        .map(function(t){ return t.textContent; }).join("");
    });
    if(!z[path]) throw new Error("no sheet");
    return unzipText(z[path]).then(function(x){ return sheetRows(xmlDoc(x), ss); });
  });
}
function exportDashboard(){
  var assets = assetItems(), rows = [];
  var onStock = cfg.supplies.reduce(function(a,m){ return a + Math.max(0, stockLeft(m)); }, 0);
  rows.push(["Сводка по учёту ИТ-отдела", new Date().toLocaleDateString("ru-RU")]);
  rows.push([""]);
  rows.push(["ИТОГИ"]);
  rows.push(["Показатель","Значение"]);
  rows.push(["Всего оборудование", assets.length]);
  rows.push(["Разделов учёта", cfg.registries.length]);
  rows.push(["Материалов на складе", onStock]);
  rows.push(["Поступлений материалов", cfg.receipts.length]);
  rows.push(["Списаний материалов", cfg.issues.length]);
  rows.push(["Сотрудников", cfg.users.length]);
  rows.push(["Пользователей ИТ", (cfg.staff||[]).length]);
  rows.push(["Подразделений", cfg.divisions.length]);
  rows.push(["Отделов", cfg.departments.length]);
  rows.push(["Занятых IP", usedIps().length]);
  rows.push(["Пулов IP", cfg.ipPools.length]);

  rows.push([""]);
  rows.push(["РАЗДЕЛЫ УЧЁТА"]);
  rows.push(["Раздел","Наименование","Позиций","Категорий","Наименований","Доля от оборудования, %"]);
  cfg.registries.forEach(function(r){
    var sup = r.kind==="supplies";
    var cnt = sup ? cfg.supplies.length : regItems(r.id).length;
    var pct = (!sup && assets.length) ? Math.round(cnt*100/assets.length) : "";
    rows.push([r.name, sup ? "склад материалов" : "учёт техники", cnt,
               regCats(r.id).length, regTypes(r.id).length, pct]);
  });

  rows.push([""]);
  rows.push(["ОБОРУДОВАНИЕ ПО СТАТУСАМ"]);
  rows.push(["Раздел","Статус","Позиций"]);
  cfg.registries.forEach(function(r){
    if(r.kind==="supplies") return;
    var list = regItems(r.id);
    statusesOf(r.id).forEach(function(st){
      rows.push([r.name, st, list.filter(function(i){ return i.status===st; }).length]);
    });
  });

  rows.push([""]);
  rows.push(["ПО ПОДРАЗДЕЛЕНИЯМ"]);
  rows.push(["Подразделение","Позиций","Сотрудников"]);
  cfg.divisions.forEach(function(d){
    rows.push([d.name,
      assets.filter(function(i){ return i.division===d.id; }).length,
      cfg.users.filter(function(u){ return u.divisionId===d.id; }).length]);
  });

  rows.push([""]);
  rows.push(["ПО ОТДЕЛАМ"]);
  rows.push(["Отдел","Позиций","Сотрудников"]);
  cfg.departments.forEach(function(d){
    rows.push([d.name,
      assets.filter(function(i){ return i.department===d.id; }).length,
      cfg.users.filter(function(u){ return u.departmentId===d.id; }).length]);
  });

  rows.push([""]);
  rows.push(["РАСХОДНЫЕ МАТЕРИАЛЫ"]);
  rows.push(["Материал","Номенклатурный","Стоимость","Единица","Поступило","Выдано","Остаток"]);
  lotsSorted().forEach(function(l){
    var m = supplyById(l.supplyId) || {};
    rows.push([m.name||"", l.sku||"", l.cost===null ? "" : l.cost, m.unit||"шт", l.got, l.out, lotLeft(l)]);
  });

  saveBlock("Сводка", rows, "сводка-" + new Date().toISOString().slice(0,10));
}
function runExport(fmt){
  expFmt = fmt;
  if(nav==="repairs") exportRepairs();
  else if(nav==="dels") exportDels();
  else if(nav==="ips") openIpExport();
  else if(nav==="dash") exportDashboard();
  else if(isSupplyReg(curReg)) exportSupplies();
  else exportCSV();
}
$("btnExport").onclick = function(){ runExport("csv"); };
$("btnExcel").onclick  = function(){ runExport("xlsx"); };
/* CSV из Excel бывает в кодировке Windows («CSV (разделители — точка с запятой)»):
   прочитанное как UTF-8 тогда полно знаков-заглушек — перечитываем как cp1251 */
function readCsvFile(f){
  return new Promise(function(ok){
    var fr = new FileReader();
    fr.onload = function(){
      var txt = String(fr.result);
      if(txt.indexOf(String.fromCharCode(0xFFFD)) === -1) return ok(parseCSV(txt));
      var fr2 = new FileReader();
      fr2.onload = function(){ ok(parseCSV(String(fr2.result))); };
      fr2.readAsText(f, "windows-1251");
    };
    fr.readAsText(f, "utf-8");
  });
}
$("btnImport").onclick = function(){
  var inp = document.createElement("input"); inp.type="file";
  inp.accept = ".csv,.xlsx,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet";
  inp.onchange = function(){
    var f = inp.files && inp.files[0]; if(!f) return;
    var rows;
    if(/\.xlsx$/i.test(f.name)){
      rows = f.arrayBuffer().then(readXlsx);
    } else if(/\.xls$/i.test(f.name)){
      toast("Старый формат .xls не читается — сохраните файл как .xlsx или CSV"); return;
    } else rows = readCsvFile(f);
    rows.then(function(r){ isSupplyReg(curReg) ? importSupplies(r) : importRows(r); },
              function(){ toast("Не удалось прочитать файл — сохраните его как .xlsx или CSV (UTF-8) и загрузите снова"); });
  };
  inp.click();
};
