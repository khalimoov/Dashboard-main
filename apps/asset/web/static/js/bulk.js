/* Массовые действия в списках: выбрать строки галочками и изменить или удалить разом.
   Часть страницы «Учёт ИТ-отдела»; порядок файлов задан в web/index.html. */
"use strict";

/* ================== массовые действия ==================
   Страница отдаёт тело своей таблицы: bulkList("usersBody", {...}). Галочка встаёт
   в колонку «#»: в шапке — «выбрать все», в строке — по наведению (а когда что-то
   уже выбрано — у всех строк), Shift — выбрать подряд. Внизу экрана — панель
   «Выбрано: N · Изменить… · Удалить». Выбираются только видимые строки: сменили
   фильтр — то, что скрылось, из выбора ушло, чтобы не удалить невидимое.
   conf:
     attr     — data-атрибут строки с id: "id" → data-id, "u" → data-u
     can()    — есть ли право править; без него галочек нет
     noun     — [одна, две, пять]: «запись», «записи», «записей»
     del(ids, done) — удалить выбранное: спрашивает и удаляет сама, done() снимает выбор
     delLabel — надпись на кнопке удаления («Отменить», «Убрать из журнала»)
     fields   — что можно поменять разом: [{label, options(ids) → [[значение, текст]…],
                apply(ids, значение) → текст для уведомления, note}]; пустой options —
                поменять нельзя, в окне тогда note */
var BULK = {}, bulkSel = {}, bulkCur = "", bulkLast = {};

function bulkList(tbId, conf){
  BULK[tbId] = conf; bulkSel[tbId] = {};
  var tb = $(tbId); if(!tb) return;
  if(window.MutationObserver) new MutationObserver(function(){ bulkDecorate(tbId); }).observe(tb, {childList:true});
}
function bulkIds(tbId){ return Object.keys(bulkSel[tbId] || {}); }
function bulkNoun(conf, n){ return n + " " + plural(n, conf.noun[0], conf.noun[1], conf.noun[2]); }
function bulkRows(tbId){
  var conf = BULK[tbId], tb = $(tbId);
  return tb ? Array.prototype.filter.call(tb.rows, function(tr){
    return tr.dataset[conf.attr] && tr.cells[0] && tr.cells[0].classList.contains("num");
  }) : [];
}
/* после каждой перерисовки таблицы: галочки в «#», выбор — только из того, что видно */
function bulkDecorate(tbId){
  var conf = BULK[tbId], tb = $(tbId); if(!conf || !tb) return;
  var on = !!conf.can(), sel = bulkSel[tbId], seen = {};
  if(!on) bulkSel[tbId] = sel = {};
  tb.classList.toggle("bk-on", on);
  bulkRows(tbId).forEach(function(tr){
    var id = tr.dataset[conf.attr], c = tr.cells[0], box = c.querySelector(".bk");
    seen[id] = 1;
    if(!on){ if(box) c.textContent = c.querySelector(".bk-n").textContent; return; }
    if(!box){
      var n = c.textContent;
      c.innerHTML = '<input type="checkbox" class="bk" aria-label="Выбрать строку"><span class="bk-n"></span>';
      c.lastChild.textContent = n; box = c.firstChild;
    }
    box.checked = !!sel[id];
    tr.classList.toggle("bk-sel", !!sel[id]);
  });
  Object.keys(sel).forEach(function(k){ if(!seen[k]) delete sel[k]; });
  var t = tb.closest("table"), th = t && t.tHead && t.tHead.rows[0] && t.tHead.rows[0].cells[0];
  if(th && th.classList.contains("num")){
    var all = th.querySelector(".bk-all");
    if(on && !all){
      th.innerHTML = '<input type="checkbox" class="bk-all" title="Выбрать все" aria-label="Выбрать все строки">';
      all = th.firstChild;
    }
    if(!on && all) th.textContent = "#";
    if(all){
      var n = Object.keys(seen).length, k = Object.keys(sel).length;
      all.checked = n > 0 && k === n; all.indeterminate = k > 0 && k < n;
    }
  }
  tb.classList.toggle("bk-any", Object.keys(sel).length > 0);
  bulkBar();
}
function bulkSet(tbId, tr, on){
  var id = tr.dataset[BULK[tbId].attr];
  if(on) bulkSel[tbId][id] = 1; else delete bulkSel[tbId][id];
}
function bulkClear(tbId){ bulkSel[tbId] = {}; bulkDecorate(tbId); }

/* клик по «#» — выбор, а не открытие карточки: ловим раньше обработчиков таблиц */
document.addEventListener("click", function(e){
  var t = e.target; if(!t.closest) return;
  var cell = t.closest("td.num, th.num"); if(!cell) return;
  var table = cell.closest("table"), tb = table && table.tBodies[0];
  if(!tb || !BULK[tb.id] || !tb.classList.contains("bk-on")) return;
  e.stopPropagation();
  var tbId = tb.id, rows = bulkRows(tbId);
  bulkCur = tbId;
  if(cell.tagName === "TH"){
    var all = cell.querySelector(".bk-all"); if(!all) return;
    if(t !== all) all.checked = !all.checked;
    rows.forEach(function(tr){ bulkSet(tbId, tr, all.checked); });
    bulkDecorate(tbId); return;
  }
  var box = cell.querySelector(".bk"), tr = cell.parentNode; if(!box) return;
  if(t !== box) box.checked = !box.checked;
  var i = rows.indexOf(tr), last = bulkLast[tbId];
  if(e.shiftKey && last != null && rows[last]){
    var a = Math.min(i, last), b = Math.max(i, last);
    for(var k = a; k <= b; k++) bulkSet(tbId, rows[k], box.checked);
  } else bulkSet(tbId, tr, box.checked);
  bulkLast[tbId] = i;
  bulkDecorate(tbId);
}, true);
/* ушли на другую страницу — панель прячется, выбор там сбрасывается */
document.addEventListener("click", function(){ setTimeout(bulkBar, 0); });
window.addEventListener("popstate", function(){ setTimeout(bulkBar, 0); });

function bulkBar(){
  var bar = $("bulkBar"); if(!bar) return;
  var tb = bulkCur && $(bulkCur), ids = bulkCur ? bulkIds(bulkCur) : [];
  if(tb && ids.length && !tb.offsetParent){ bulkCur = ""; bulkClear(tb.id); return; }
  if(!tb || !ids.length){ bar.hidden = true; document.body.classList.remove("bulk-on"); return; }
  var conf = BULK[bulkCur];
  $("bulkN").textContent = "Выбрано: " + bulkNoun(conf, ids.length);
  $("btnBulkEdit").hidden = !(conf.fields && conf.fields.length);
  $("btnBulkDel").hidden = !conf.del;
  $("btnBulkDel").textContent = conf.delLabel || "Удалить";
  bar.hidden = false;
  document.body.classList.add("bulk-on");   /* последние строки не прячутся под панелью */
}
$("btnBulkOff").onclick = function(){ if(bulkCur) bulkClear(bulkCur); };
$("btnBulkDel").onclick = function(){
  var tbId = bulkCur, conf = BULK[tbId], ids = bulkIds(tbId);
  if(conf && conf.del && ids.length) conf.del(ids, function(){ bulkClear(tbId); });
};

/* «Изменить…»: одно поле — одно значение для всех выбранных */
var bulkEditing = "";
function bulkFillVal(){
  var conf = BULK[bulkEditing], f = conf.fields[+$("bk_field").value], ids = bulkIds(bulkEditing);
  var opts = f.options(ids);
  $("bk_val").innerHTML = opts.map(function(o){
    return '<option value="'+esc(o[0])+'">'+esc(o[1])+'</option>'; }).join("");
  $("bk_val").disabled = !opts.length;
  $("btnBkOk").disabled = !opts.length;
  $("bk_note").textContent = opts.length ? (f.note || "") : (f.empty || "Для выбранных строк поменять это нельзя.");
}
$("btnBulkEdit").onclick = function(){
  var conf = BULK[bulkCur]; if(!conf || !conf.fields) return;
  bulkEditing = bulkCur;
  $("bkTitle").textContent = "Изменить: " + bulkNoun(conf, bulkIds(bulkCur).length);
  $("bk_field").innerHTML = conf.fields.map(function(f, i){
    return '<option value="'+i+'">'+esc(f.label)+'</option>'; }).join("");
  $("bk_err").textContent = "";
  bulkFillVal();
  $("dlgBulk").showModal();
};
$("bk_field").onchange = bulkFillVal;
$("btnBkCancel").onclick = function(){ $("dlgBulk").close(); };
$("btnBkOk").onclick = function(){
  var tbId = bulkEditing, conf = BULK[tbId], f = conf.fields[+$("bk_field").value];
  var msg = f.apply(bulkIds(tbId), $("bk_val").value);
  $("dlgBulk").close(); bulkClear(tbId);
  if(msg) toast(msg);
};

/* «Изменено: 5, пропущено: 2 — …» — у массовой правки всегда есть те, к кому она неприменима */
function bulkDone(done, skipped, why){
  return "Изменено: " + done + (skipped ? "; пропущено: " + skipped + (why ? " — " + why : "") : "");
}
/* вызовы на сервер по одному: у ролей, шаблонов, учёток ИТ нет пакетного удаления */
function bulkSeq(ids, fn){
  var okIds = [], bad = [];
  return ids.reduce(function(p, id){
    return p.then(function(){ return fn(id).then(function(){ okIds.push(id); }, function(e){ bad.push(e || {}); }); });
  }, Promise.resolve()).then(function(){ return {ok:okIds.length, okIds:okIds, bad:bad}; });
}
