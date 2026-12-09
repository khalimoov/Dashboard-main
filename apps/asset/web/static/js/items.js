/* Записи раздела: список, фильтры, поиск.
   Часть страницы «Athena-отдела»; порядок файлов задан в web/index.html. */
"use strict";

/* ================== записи раздела ================== */
function decorated(){
  return regItems().map(function(it){
    var o = Object.assign({}, it);
    o.catId = catOfType(it.type);
    o.catName = nameById("categories", o.catId);
    o.subId = subOfType(it.type);
    o.subName = nameById("subcategories", o.subId);
    o.typeName = typeName(it.type);
    o.modelName = modelName(it.model);
    o.whName = whCode(it.warehouse);
    /* За местом — в колонке ответственного стоит место; за оборудованием —
       показатели того, к чему прикреплено, с пометкой. */
    var h = holderOf(it);
    o.holderKind = h.kind;
    if(h.kind === "place"){
      o.ownerName = "⌖ " + (h.placeName || "место не указано");
      o.divName = ""; o.depName = "";
    } else if(h.kind === "item"){
      var pr = h.root;
      o.ownerName = (pr ? ownerName(pr.owner) : "") + (h.parent ? " (за инв. " + (h.parent.inv || "—") + ")" : "");
      o.divName = pr ? nameById("divisions", pr.division) : "";
      o.depName = pr ? nameById("departments", pr.department) : "";
      o.attachedTo = h.parent ? (h.parent.inv || "") : "";
    } else {
      o.ownerName = ownerName(it.owner);
      o.divName = nameById("divisions", it.division);
      o.depName = nameById("departments", it.department);
    }
    return o;
  });
}
/* За кем закреплена единица. Для прикреплённого оборудования поднимаемся к
   корню цепочки (диск → компьютер → сотрудник), не глубже пяти шагов. */
function holderOf(it){
  var kind = it.holder || "person";
  /* с зданием и этажом: «Каб. 101» есть в каждом корпусе */
  if(kind === "place") return {kind:"place", placeName:placeLabel(it.place)};
  if(kind === "item"){
    var parent = it.parent ? items.find(function(x){ return x.id===it.parent; }) : null;
    if(!parent) return {kind:"person"};
    var root = parent, n = 0;
    while(root && (root.holder||"person")==="item" && root.parent && n < 5){
      var up = items.find(function(x){ return x.id===root.parent; });
      if(!up) break;
      root = up; n++;
    }
    return {kind:"item", parent:parent, root:root};
  }
  return {kind:"person"};
}
/* всё, что прикреплено к записи, и то, что прикреплено к прикреплённому */
function attachedTo(id){
  return items.filter(function(x){ return (x.holder||"person")==="item" && x.parent===id; });
}
/* техника сотрудника: своя плюс прикреплённая к его технике */
function itemsOfPerson(uid){
  return items.filter(function(i){
    if(i.status===ST_OFF) return false;
    var h = holderOf(i);
    if(h.kind === "person") return i.owner===uid;
    if(h.kind === "item") return !!(h.root && (h.root.holder||"person")==="person" && h.root.owner===uid);
    return false;
  });
}
function specVal(it, sp){
  if(it.specsNone && it.specsNone[sp.id]) return "нет";
  var v = it.specs && it.specs[sp.id];
  return v ? String(v) : "";
}
function specText(it){
  return specsOf(it.type).map(function(s){
    var v = specVal(it, s); return v ? s.name+": "+v : "";
  }).filter(Boolean).join("; ");
}
var xferOnly = false;      /* показывать только переданное; живёт до перезагрузки */
/* отбор по клику в таблице: сотрудник (id) и номенклатурный номер — своих списков-фильтров у них нет */
var fltOwner = "", fltNom = "";
var showHiddenAttached = false;   /* выгрузка берёт и скрытое прикреплённое */
function filtered(){
  var q = $("q").value.trim().toLowerCase(), qf = $("qField").value;
  var fc = $("fCat").value, fg = $("fSub").value, ft = $("fType").value,
      fs = $("fStatus").value, fd = $("fDiv").value, fp = $("fDep").value, fm = $("fModel").value;
  var fa = $("fAttach") ? $("fAttach").value : "";
  var list = decorated().filter(function(it){
    /* Прикреплённое с галочкой «убрать из списка» живёт в карточке того, к чему
       прикреплено. Раньше его нельзя было увидеть в списке вовсе — и найти,
       что к чему прикрепили, получалось только перебором карточек. Теперь это
       выбирается фильтром, а в строке стоит метка. */
    var att = it.holder==="item" && !!it.parent, hid = att && !!it.hideAttached;
    if(fa === "att" && !att) return false;
    if(fa === "hid" && !hid) return false;
    if(fa === "own" && att) return false;
    if(hid && !showHiddenAttached && fa !== "all" && fa !== "hid" && fa !== "att") return false;
    if(xferOnly && !it.transferred) return false;
    if(fltOwner && !(it.holderKind === "person" && it.owner === fltOwner)) return false;
    if(fltNom && nomOf(it.inv) !== fltNom) return false;
    if(fm && it.model !== fm) return false;
    if(fc && it.catId !== fc) return false;
    if(fg && it.subId !== fg) return false;
    if(ft && it.type !== ft) return false;
    if(fs && it.status !== fs) return false;
    if(fd && it.division !== fd) return false;
    if(fp && it.department !== fp) return false;
    if(!q) return true;
    var hay = qf ? (it[qf] || "")
      : [it.inv,it.catName,it.subName,it.typeName,it.modelName,it.status,it.ownerName,
         it.divName,it.depName,it.notes,specText(it),
         /* по номеру основного тоже ищем: «что прикреплено к 3613501» */
         it.attachedTo ? "прикреплено " + it.attachedTo : ""].join(" ");
    return String(hay).toLowerCase().indexOf(q) !== -1;
  });
  list.sort(function(a,b){
    /* стоимость — число: по строке «9» оказалось бы больше «28769000» */
    if(sortKey === "cost"){
      var na = numVal(a.cost), nb = numVal(b.cost);
      if(na === null && nb === null) return 0;
      if(na === null) return sortDir;
      if(nb === null) return -sortDir;
      return na < nb ? -sortDir : na > nb ? sortDir : 0;
    }
    var x=(a[sortKey]||"").toString().toLowerCase(), y=(b[sortKey]||"").toString().toLowerCase();
    return x<y ? -sortDir : x>y ? sortDir : 0;
  });
  return list;
}
/* Метка «в составе другого»: к чему прикреплено и убрано ли из общего списка.
   Без неё скрытое прикреплённое нигде не видно, а найти его потом трудно. */
function attachMark(it){
  if(!it.attachedTo) return "";
  return ' <span class="chip" title="В составе инв. ' + esc(it.attachedTo) +
    (it.hideAttached ? ", скрыто из общего списка" : "") + '">⛓' +
    (it.hideAttached ? "" : "") + '</span>';
}
function statusBadge(s){
  var c = s===ST_READY ? "b-info"
        : s===ST_TOOFF ? "b-warn"
        : s==="В эксплуатации"||s==="Выдано" ? "b-ok"
        : s==="На складе" ? "b-info"
        : s==="В ремонте" ? "b-warn"
        : s==="Закончилось" ? "b-danger" : "b-mute";
  return '<td title="'+esc(s||"")+'"><span class="badge '+c+'">'+esc(s||"—")+'</span></td>';
}
/* Подсказка к бейджу «передано»: откуда и когда — из последней передачи,
   если список передач уже загружен; без него — просто «передано». */
function xferHint(it){
  var t = null;
  (transfers || []).forEach(function(x){ if(x.itemId === it.id && (!t || x.at > t.at)) t = x; });
  return t ? ("Передано " + fmtWhen(t.at) + " со склада " + (t.fromLabel || "—") +
              " на склад " + (t.toLabel || "—") + (t.note ? ". Примечание: " + t.note : ""))
           : "Передано с другого склада";
}
function statusCell(it){
  if(!it.transferred) return statusBadge(it.status);
  return '<td class="st-x" title="'+esc(it.status||"")+'"><span class="badge b-info">'+esc(it.status||"—")+'</span>'+
         '<span class="badge b-xfer" title="'+esc(xferHint(it))+'">⇢ передано</span></td>';
}
/* Номенклатурный номер записи: 7 цифр без хвоста «/N» (у 10-значного инвентарного — пусто) */
function nomOf(inv){
  var m = /^\s*(\d{7})(\/\d+)?\s*$/.exec(inv || "");
  return m ? m[1] : "";
}
/* Значение в ячейке, по клику — отбор списка по нему (item-card.js: listFilterClick) */
function fltCell(f, v, text, cls){
  var c = cls ? ' class="'+cls+'"' : "";
  if(!text) return '<td'+c+'></td>';
  if(!v) return '<td'+c+' title="'+esc(text)+'">'+esc(text)+'</td>';
  return '<td'+c+'><span class="flt" data-f="'+f+'" data-v="'+esc(v)+'" title="'+esc(text)+' — показать только такие">'+
    esc(text)+'</span></td>';
}
/* ---------- ширина колонок записей ----------
   Тянуть за правый край заголовка; двойной щелчок по краю — вернуть как было. Одна на все разделы «Athena»
   и запоминается в браузере (localStorage), в процентах — на любом экране таблица остаётся во всю ширину. */
var COLW_KEY = "athena.itemsColW", colDragEnd = 0;
function colWSaved(){ try{ return JSON.parse(localStorage.getItem(COLW_KEY) || "{}") || {}; }catch(e){ return {}; } }
function colKeys(){
  return Array.prototype.map.call(document.querySelectorAll("#tbl thead th"), function(th){ return th.dataset.s || "num"; });
}
function applyColW(){
  var saved = colWSaved(), keys = colKeys();
  document.querySelectorAll("#tbl colgroup col").forEach(function(c, i){
    if(c.dataset.def === undefined) c.dataset.def = c.style.width;
    c.style.width = saved[keys[i]] ? saved[keys[i]] + "%" : c.dataset.def;
  });
}
(function(){
  var ths = document.querySelectorAll("#tbl thead th");
  ths.forEach(function(th, i){
    if(i === ths.length - 1) return;               /* у последней колонки правый край — край таблицы */
    var h = document.createElement("span");
    h.className = "col-rsz"; h.title = "Тяните, чтобы изменить ширину · двойной щелчок — как было";
    th.appendChild(h);
  });
  /* после перетаскивания щелчок по заголовку не должен сортировать */
  document.addEventListener("click", function(e){
    if(Date.now() - colDragEnd < 250 && e.target.closest("#tbl thead")){ e.stopPropagation(); e.preventDefault(); }
  }, true);
  $("tbl").querySelector("thead").addEventListener("dblclick", function(e){
    if(!e.target.classList.contains("col-rsz")) return;
    e.stopPropagation();
    localStorage.removeItem(COLW_KEY); applyColW(); colDragEnd = Date.now();
    toast("Ширина колонок — как было");
  });
  $("tbl").querySelector("thead").addEventListener("mousedown", function(e){
    if(!e.target.classList.contains("col-rsz") || e.button !== 0) return;
    e.preventDefault(); e.stopPropagation();
    var all = Array.prototype.slice.call(document.querySelectorAll("#tbl thead th"));
    var cols = document.querySelectorAll("#tbl colgroup col"), keys = colKeys();
    var th = e.target.parentNode, i = all.indexOf(th), j = i + 1;
    while(j < all.length && !all[j].offsetWidth) j++;   /* соседняя видимая колонка справа */
    if(j >= all.length) return;
    var total = $("tbl").offsetWidth, pct = function(px){ return px * 100 / total; };
    /* фиксируем все видимые колонки в их настоящей доле — иначе браузер перераспределит ширину скачком */
    all.forEach(function(x, k){ if(x.offsetWidth) cols[k].style.width = pct(x.offsetWidth) + "%"; });
    var x0 = e.clientX, w1 = th.offsetWidth, w2 = all[j].offsetWidth, MIN = 40;
    document.body.classList.add("col-resizing");
    function move(ev){
      var d = Math.max(MIN - w1, Math.min(w2 - MIN, ev.clientX - x0));
      cols[i].style.width = pct(w1 + d) + "%"; cols[j].style.width = pct(w2 - d) + "%";
    }
    function up(){
      document.removeEventListener("mousemove", move); document.removeEventListener("mouseup", up);
      document.body.classList.remove("col-resizing");
      colDragEnd = Date.now();
      var saved = colWSaved();
      all.forEach(function(x, k){ if(x.offsetWidth) saved[keys[k]] = Math.round(pct(x.offsetWidth) * 100) / 100; });
      try{ localStorage.setItem(COLW_KEY, JSON.stringify(saved)); }catch(err){}
    }
    document.addEventListener("mousemove", move); document.addEventListener("mouseup", up);
  });
  applyColW();
})();

function renderItems(){
  var list = filtered();
  $("tbody").innerHTML = list.map(function(it, i){
    return '<tr class="pick" data-id="'+esc(it.id)+'">'+
      '<td class="num">'+(i+1)+'</td>'+
      (nomOf(it.inv)
        ? '<td class="mono"><span class="flt" data-f="nom" data-v="'+esc(nomOf(it.inv))+'" title="'+esc(it.inv)+
          ' — показать все с номенклатурным '+esc(nomOf(it.inv))+'">'+esc(it.inv)+'</span>'+attachMark(it)+'</td>'
        : '<td class="mono" title="'+esc(it.inv||"")+'">'+esc(it.inv||"")+attachMark(it)+'</td>')+
      '<td class="mono hide-sm" title="'+esc(money(it.cost))+'">'+esc(money(it.cost))+'</td>'+
      fltCell("cat", it.catId, it.catName) +
      fltCell("sub", it.subId, it.subName, "hide-md") +
      fltCell("type", it.type, it.typeName) +
      statusCell(it) +
      fltCell("owner", it.holderKind === "person" && it.owner ? it.owner : "", it.ownerName) +
      '<td class="mono" title="'+esc(it.whName||"")+'">'+esc(it.whName||"")+'</td>'+
      '<td class="hide-md" title="'+esc(it.divName||"")+'">'+esc(it.divName||"")+'</td>'+
      '<td class="hide-sm" title="'+esc(it.depName||"")+'">'+esc(it.depName||"")+'</td></tr>';
  }).join("");
  var nx = regItems().filter(function(x){ return x.transferred; }).length;
  if(!nx) xferOnly = false;
  $("btnXferOnly").hidden = !nx;
  $("btnXferOnly").textContent = "⇢ Переданные" + (nx ? ": " + nx : "");
  $("btnXferOnly").classList.toggle("on", xferOnly);
  var e = $("itemsEmpty"), total = regItems().length;
  $("itemsCount").textContent = !total ? ""
    : (list.length===total ? "Всего записей: "+total
                           : "Показано: "+list.length+" из "+total);
  markFilters();
  if(!list.length){
    e.hidden=false; $("tbl").style.display="none";
    e.textContent = total ? "Ничего не найдено по текущим фильтрам."
      : "В этом разделе пока пусто. Заведите категории → подкатегории → наименования, затем нажмите «+ Добавить запись».";
  } else { e.hidden=true; $("tbl").style.display=""; }
  document.querySelectorAll("#tbl th[data-s]").forEach(function(th){
    th.querySelector(".arr").textContent = th.dataset.s===sortKey ? " ↑".replace("↑", sortDir===1?"↑":"↓") : "";
  });
}
