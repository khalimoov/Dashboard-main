/* План зданий: выделение нескольких зданий и помещений и общее изменение их размера.
   Часть страницы «Athena-отдела»; порядок файлов задан в web/index.html (после plan.js). */
"use strict";

/* ================== размер сразу многих ==================
   Только в правке и только на открытой схеме. Выделяем Ctrl + кликом, рамкой по
   пустому месту или кнопками «Все здания» / «Все помещения»; размер — числом,
   процентом, «как у первого» или мышью за уголок любого выделенного.
   Левый верхний угол стоит на месте; кто вырос и упёрся в соседей — сдвигает их
   вправо и вниз (planPush). Здания и помещения друг на друга не заходят никогда:
   перетаскиваемое встаёт рядом (planFreeNear), старые нахлёсты убирает кнопка.
   «Отменить» помнит прошлые размеры и места, пока страницу не закрыли. */
var planSel = [], planSelKey = "";   /* id выделенных по порядку: первый — образец для «Как у первого» */
var planHist = [], PLAN_HIST_MAX = 50;
var planBand = null;
var PUSH_GAP = 10;                   /* зазор между соседями сохраняем, но не больше этого */

/* какая схема открыта: учреждение, здание, этаж */
function planKey(){ return cfgOrg + "/" + planBld + "/" + (curFloor() ? planFloor : ""); }
function planBoxes(kind){
  var b = kind === "room" ? [] : kidsOf(planBld), f = curFloor();
  if(f) b = [];
  return kind === "bld" ? b : b.concat(f ? roomsOf(f.id) : siteRooms(planBld));
}
function planSelObjs(){
  var by = {};
  planBoxes().forEach(function(o){ by[o.id] = o; });
  return planSel.map(function(id){ return by[id]; }).filter(Boolean);
}
function planSelected(id){ return planSel.indexOf(id) !== -1; }
function planSelSet(ids){ planSel = ids; planSelRender(); }
function planSelToggle(id){
  var i = planSel.indexOf(id);
  if(i === -1) planSel.push(id); else planSel.splice(i, 1);
  planSelRender();
}

/* Рамки выделенных и строка под инструментами. Строка видна всё время правки: появись
   она с первым выделением, схема прыгала бы под мышью */
function planSelRender(){
  if(!planEdit || planSelKey !== planKey()) planSel = [];
  planSelKey = planKey();
  var list = planSelObjs(), n = list.length, blds = planBoxes("bld").length, rooms = planBoxes("room").length;
  planSel = list.map(function(o){ return o.id; });
  $("planGrid").querySelectorAll(".pb").forEach(function(pb){
    pb.classList.toggle("sel", planSelected(pb.dataset.id));
    pb.classList.toggle("sel1", n > 1 && pb.dataset.id === planSel[0]);
  });
  $("planSelBar").hidden = !planEdit;
  if(!planEdit) return;
  $("psCount").textContent = "Выделено: " + n;
  $("psAllBld").hidden = !blds; $("psAllBld").textContent = "Все здания (" + blds + ")";
  $("psAllRoom").hidden = !rooms; $("psAllRoom").textContent = "Все помещения (" + rooms + ")";
  ["psNone", "psW", "psH", "psApply", "psPct", "psPctApply"].forEach(function(id){ $(id).disabled = !n; });
  $("psFirst").disabled = n < 2;
  $("psFirst").title = n > 1 ? "Размер как у «" + list[0].name + "»: " + list[0].w + " × " + list[0].h
                             : "Выделите несколько: размер возьмётся у выделенного первым";
  /* в пустых полях — нынешний размер, если он у всех один */
  var same = function(k){ return !n ? "" : list.every(function(o){ return o[k] === list[0][k]; }) ? list[0][k] : "разн."; };
  $("psW").placeholder = same("w"); $("psH").placeholder = same("h");
  var laps = planLaps();
  $("psLaps").hidden = !laps; $("psLaps").textContent = "Убрать наложения (" + laps + ")";
  $("psUndo").disabled = !planHist.some(function(x){ return x.key === planSelKey; });
}

/* ---------- раздвинуть соседей ----------
   b: [{x, y, w, h — как было; nw, nh — новый размер}] → nx, ny. Кто был правее — остаётся
   правее, кто ниже — ниже; двигаем только вправо и вниз и только если иначе
   наложатся. Стоявшие наискосок разводим, лишь когда они и вправду встретились, —
   туда, куда ближе. Здания и помещения (solid), лежавшие внахлёст, разводим —
   туда, куда меньше двигать. Надпись — не стена: чуть заехала — нахлёст остаётся
   каким был, лежит поверх (перекрёсток, дорога через здание) — не трогаем. */
var PUSH_LAP = 20;                   /* «чуть» — не глубже этого и не больше четверти меньшего из двух */
function planPush(b){
  var cx = b.map(function(){ return []; }), cy = b.map(function(){ return []; }), diag = [];
  var gap = function(v){ return Math.min(v, PUSH_GAP); };
  var i, j;
  for(i = 0; i < b.length; i++) for(j = i + 1; j < b.length; j++){
    var l = b[i].x <= b[j].x ? i : j, r = l === i ? j : i, t = b[i].y <= b[j].y ? i : j, d = t === i ? j : i;
    var gx = b[r].x - b[l].x - b[l].w, gy = b[d].y - b[t].y - b[t].h;
    if(gx >= 0 && gy >= 0) diag.push({l:l, r:r, t:t, d:d, gx:gap(gx), gy:gap(gy)});
    else if(gx >= 0) cx[r].push({a:l, g:gap(gx)});
    else if(gy >= 0) cy[d].push({a:t, g:gap(gy)});
    else if(b[i].solid && b[j].solid){ if(gx >= gy) cx[r].push({a:l, g:0}); else cy[d].push({a:t, g:0}); }
    else {
      var okX = -gx <= Math.min(PUSH_LAP, Math.min(b[i].w, b[j].w) / 4), okY = -gy <= Math.min(PUSH_LAP, Math.min(b[i].h, b[j].h) / 4);
      if(okX && (!okY || gx >= gy)) cx[r].push({a:l, g:gx});
      else if(okY) cy[d].push({a:t, g:gy});
    }
  }
  var idx = b.map(function(_, k){ return k; });
  var byX = idx.slice().sort(function(p, q){ return b[p].x - b[q].x || p - q; });
  var byY = idx.slice().sort(function(p, q){ return b[p].y - b[q].y || p - q; });
  for(;;){
    byX.forEach(function(k){ b[k].nx = cx[k].reduce(function(m, c){ return Math.max(m, b[c.a].nx + b[c.a].nw + c.g); }, b[k].x); });
    byY.forEach(function(k){ b[k].ny = cy[k].reduce(function(m, c){ return Math.max(m, b[c.a].ny + b[c.a].nh + c.g); }, b[k].y); });
    var left = diag.filter(function(p){
      var dx = b[p.l].nx + b[p.l].nw - b[p.r].nx, dy = b[p.t].ny + b[p.t].nh - b[p.d].ny;
      if(dx <= 0 || dy <= 0) return true;
      if(dx <= dy) cx[p.r].push({a:p.l, g:p.gx}); else cy[p.d].push({a:p.t, g:p.gy});
      return false;
    });
    if(left.length === diag.length) return b;
    diag = left;
  }
}

/* ---------- изменить размер выделенных ---------- */
function planRemember(){
  var a = planArea();
  planHist.push({key:planKey(), cols:a.cols, rows:a.rows,
                 boxes:planBusy().map(function(o){ return {id:o.id, x:o.x, y:o.y, w:o.w, h:o.h}; })});
  if(planHist.length > PLAN_HIST_MAX) planHist.shift();
}
/* как лягут все прямоугольники схемы, если list получит размер size(o) → {w, h} */
function planLayout(list, size){
  var lim = function(v, max){ return Math.max(BOX_MIN, Math.min(max, Math.round(v))); }, solid = planBoxes();
  return planPush(planBusy().map(function(o){
    var s = list.indexOf(o) !== -1 ? size(o) : null;
    return {o:o, solid:solid.indexOf(o) !== -1, x:o.x, y:o.y, w:o.w, h:o.h,
            nw:s ? lim(s.w, FLOOR_MAX.cols) : o.w, nh:s ? lim(s.h, FLOOR_MAX.rows) : o.h};
  }));
}
/* записать новую раскладку. Всё или ничего: не влезло в самую большую схему — не меняем ни одного */
function planApply(b, done){
  var c = 0, r = 0, moved = 0;
  b.forEach(function(t){ c = Math.max(c, t.nx + t.nw); r = Math.max(r, t.ny + t.nh); });
  if(c > FLOOR_MAX.cols || r > FLOOR_MAX.rows){
    toast("Не поместится: нужна схема " + c + " × " + r + ", а больше " + FLOOR_MAX.cols + " × " + FLOOR_MAX.rows + " нельзя. Ничего не изменено");
    renderPlan(); return false;
  }
  planRemember();
  b.forEach(function(t){
    if(t.nx !== t.x || t.ny !== t.y) moved++;
    t.o.x = t.nx; t.o.y = t.ny; t.o.w = t.nw; t.o.h = t.nh;
  });
  /* верхняя территория растёт сама (terrArea), этаж и схему здания растим здесь */
  if(planBld){ var a = planArea(); a.cols = Math.max(a.cols, c); a.rows = Math.max(a.rows, r); }
  saveCfg();
  toast(done + (moved ? ", сдвинуто: " + moved : ""));
  return true;
}
function planResize(list, size){
  if(!list.length) return false;
  var b = planLayout(list, size);
  var sized = b.filter(function(t){ return t.nw !== t.w || t.nh !== t.h; }).length;
  if(!sized){ toast("Размер уже такой"); renderPlan(); return false; }
  return planApply(b, "Размер изменён: " + sized);
}

/* ---------- здания и помещения не заходят друг на друга ---------- */
function boxesMeet(a, b){ return a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h; }
/* сколько пар уже лежит внахлёст: план рисовали, когда это было можно */
function planLaps(){
  var b = planBoxes(), n = 0;
  for(var i = 0; i < b.length; i++) for(var j = 0; j < i; j++) if(boxesMeet(b[i], b[j])) n++;
  return n;
}
/* ближайшее к n место, где прямоугольник ни на кого не заходит и не вылезает за схему.
   Оно всегда у чьего-то края (или там, где n и был), поэтому перебираем края от
   ближних к дальним и бросаем, как только дальше уже найденного. Нет такого — null */
function planFreeNear(n, busy, d){
  var free = function(x, y){
    var t = {x:x, y:y, w:n.w, h:n.h};
    return !busy.some(function(o){ return boxesMeet(t, o); });
  };
  if(free(n.x, n.y)) return n;
  var edges = function(k, s, max){
    var seen = {}, out = [];
    [n[k], 0, max - n[s]].concat([].concat.apply([], busy.map(function(o){ return [o[k] - n[s], o[k] + o[s]]; }))).forEach(function(v){
      if(v < 0 || v > max - n[s] || seen[v]) return;
      seen[v] = 1; out.push(v);
    });
    return out.sort(function(p, q){ return Math.abs(p - n[k]) - Math.abs(q - n[k]); });
  };
  var xs = edges("x", "w", d.cols), ys = edges("y", "h", d.rows), best = null, bd = Infinity;
  for(var i = 0; i < xs.length; i++){
    var dx = (xs[i] - n.x) * (xs[i] - n.x); if(dx >= bd) break;
    for(var j = 0; j < ys.length; j++){
      var dd = dx + (ys[j] - n.y) * (ys[j] - n.y); if(dd >= bd) break;
      if(free(xs[i], ys[j])){ best = {x:xs[i], y:ys[j], w:n.w, h:n.h}; bd = dd; break; }
    }
  }
  return best;
}
$("psLaps").onclick = function(){ planApply(planLayout([], null), "Наложения убраны"); };

function planUndo(){
  var key = planKey(), i = planHist.length - 1;
  while(i >= 0 && planHist[i].key !== key) i--;
  if(i < 0) return;
  var was = planHist.splice(i, 1)[0], by = {}, c = FLOOR_MIN.cols, r = FLOOR_MIN.rows;
  was.boxes.forEach(function(o){ by[o.id] = o; });
  planBusy().forEach(function(o){
    var p = by[o.id];
    if(p){ o.x = p.x; o.y = p.y; o.w = p.w; o.h = p.h; }
    c = Math.max(c, o.x + o.w); r = Math.max(r, o.y + o.h);
  });
  if(planBld){ var a = planArea(); a.cols = Math.max(was.cols, c); a.rows = Math.max(was.rows, r); }
  saveCfg();
  toast("Возвращено, как было");
}

$("psAllBld").onclick = function(){ planSelSet(planBoxes("bld").map(function(o){ return o.id; })); };
$("psAllRoom").onclick = function(){ planSelSet(planBoxes("room").map(function(o){ return o.id; })); };
$("psNone").onclick = function(){ planSelSet([]); };
$("psUndo").onclick = planUndo;
$("psApply").onclick = function(){
  var w = parseInt($("psW").value, 10), h = parseInt($("psH").value, 10);
  if(!(w > 0) && !(h > 0)){ toast("Укажите ширину, высоту или обе"); $("psW").focus(); return; }
  if((w > 0 && w < BOX_MIN) || (h > 0 && h < BOX_MIN)){ toast("Меньше " + BOX_MIN + " точек нельзя"); return; }
  if(planResize(planSelObjs(), function(o){ return {w:w > 0 ? w : o.w, h:h > 0 ? h : o.h}; })){ $("psW").value = ""; $("psH").value = ""; }
};
$("psPctApply").onclick = function(){
  var p = parseFloat($("psPct").value);
  if(!(p >= 10 && p <= 500)){ toast("Процент — от 10 до 500"); $("psPct").focus(); return; }
  if(planResize(planSelObjs(), function(o){ return {w:o.w * p / 100, h:o.h * p / 100}; })) $("psPct").value = "";
};
$("psFirst").onclick = function(){
  var f = planSelObjs()[0]; if(!f) return;
  var w = f.w, h = f.h;
  planResize(planSelObjs(), function(){ return {w:w, h:h}; });
};
[["psW", "psApply"], ["psH", "psApply"], ["psPct", "psPctApply"]].forEach(function(p){
  $(p[0]).onkeydown = function(e){ if(e.key === "Enter") $(p[1]).click(); };
});

/* ---------- за уголок (plan.js, planDrag): тянут выделенный — меняются все выделенные ----------
   Соседи раздвигаются сразу, пока тянем, — видно, что куда встанет. */
function planSizing(g){
  var dw = g.w - g.o.w, dh = g.h - g.o.h;
  return {list:planSelected(g.o.id) ? planSelObjs() : [g.o],
          size:function(o){ return {w:o.w + dw, h:o.h + dh}; }};
}
function planSizingShow(g){
  var s = planSizing(g), el = {};
  $("planGrid").querySelectorAll(".pb").forEach(function(pb){ el[pb.dataset.id] = pb.parentNode; });
  planLayout(s.list, s.size).forEach(function(t){
    if(el[t.o.id]) el[t.o.id].setAttribute("style", cellStyle({x:t.nx, y:t.ny, w:t.nw, h:t.nh}, g.d));
  });
}

/* ---------- рамка по пустому месту; просто клик по нему — снять выделение ---------- */
$("planGrid").addEventListener("pointerdown", function(e){
  if(!planEdit || e.button !== 0 || e.pointerType === "touch" || e.target.closest(".pb")) return;
  planBand = {sx:e.clientX, sy:e.clientY, keep:e.ctrlKey || e.metaKey ? planSel.slice() : [], el:null};
  $("planGrid").setPointerCapture(e.pointerId);
  e.preventDefault();
});
$("planGrid").addEventListener("pointermove", function(e){
  var s = planBand; if(!s) return;
  if(!s.el){
    if(Math.abs(e.clientX - s.sx) < 4 && Math.abs(e.clientY - s.sy) < 4) return;
    s.el = document.createElement("div"); s.el.className = "plan-band";
    $("planGrid").appendChild(s.el);
  }
  var g = $("planGrid").getBoundingClientRect();
  var x1 = Math.max(g.left, Math.min(s.sx, e.clientX)), x2 = Math.min(g.right, Math.max(s.sx, e.clientX));
  var y1 = Math.max(g.top, Math.min(s.sy, e.clientY)), y2 = Math.min(g.bottom, Math.max(s.sy, e.clientY));
  s.el.style.cssText = "left:"+(x1 - g.left)+"px;top:"+(y1 - g.top)+"px;width:"+Math.max(0, x2 - x1)+"px;height:"+Math.max(0, y2 - y1)+"px";
  var ids = s.keep.slice();
  $("planGrid").querySelectorAll(".pb.bld, .pb.room").forEach(function(pb){
    var r = pb.getBoundingClientRect();
    if(r.left < x2 && r.right > x1 && r.top < y2 && r.bottom > y1 && ids.indexOf(pb.dataset.id) === -1) ids.push(pb.dataset.id);
  });
  planSelSet(ids);
});
function planBandEnd(){
  var s = planBand; if(!s) return;
  planBand = null;
  if(s.el) s.el.remove(); else planSelSet(s.keep);
}
$("planGrid").addEventListener("pointerup", planBandEnd);
$("planGrid").addEventListener("pointercancel", planBandEnd);
document.addEventListener("keydown", function(e){
  if(e.key === "Escape" && nav === "plan" && planSel.length && !document.querySelector("dialog[open]")) planSelSet([]);
});
