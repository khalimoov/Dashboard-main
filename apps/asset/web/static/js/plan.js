/* План зданий: территория → здания (внутри — ещё здания) → этаж → помещение.
   Часть страницы «Athena-отдела»; порядок файлов задан в web/index.html. */
"use strict";

/* ================== план зданий ==================
   Здание лежит на схеме того, внутри чего стоит: верхнее (завод Филиал-1) — на
   территории учреждения, вложенное (Управляющий корпус, цех) — на своей схеме
   родителя (parentId; cols × rows — размер её холста). У здания может быть своя схема
   с зданиями и помещениями и этажи, у каждого этажа — своя схема. Помещение
   лежит на схеме этажа или прямо на схеме здания (без этажа);
   x, y, w, h — в точках (точка = пиксель в масштабе 100 %): клеток нет,
   прямоугольники двигаются и тянутся свободно, как на карте Zabbix. Помещение — обычное место из справочника. Место
   знает своё здание (buildingId) и, необязательно, этаж (floorId) — так же, как
   отдел знает подразделение: «Каб. 101» есть в каждом корпусе. На схеме этажа
   только места с прямоугольником (w > 0); убрали с плана — здание и этаж у
   места остались. У каждого учреждения своя схема — здания приходят в cfg
   вместе с остальными справочниками.

   Где стоит техника (roomOf): за местом — в этом месте; за сотрудником — там,
   где указано у самой единицы, иначе в кабинете сотрудника; прикреплённое —
   там же, где то, к чему прикреплено. На складе и списанная — нигде. */
var planBld = "", planFloor = "", planRoom = "";
var SITE = "site";                   /* planFloor: своя схема здания, а не этаж */
var planEdit = false, planReg = "", planQ = "";
var TERR = {cols:960, rows:560};      /* холст верхней территории — не меньше этого, см. terrArea */
var FLOOR_MAX = {cols:6000, rows:4000}; /* больше не даёт и сервер */
var FLOOR_MIN = {cols:200, rows:120};
var BOX = {w:160, h:120};            /* новое здание или помещение */
var MARK = {w:240, h:32};            /* новая надпись */
var BOX_MIN = 20;                    /* мельче не сжать — не за что будет ухватить */
/* шрифт надписей плана, px — один на всё учреждение (cfg.planFs); 0 — обычный (13) */
var FS_STEPS = [10, 11, 12, 14, 16, 18, 20, 24, 28, 32, 40], FS_BASE = 13;
/* «По сетке»: края встают на шаг SNAP, как «Выравнивать по сетке» в Zabbix.
   Выключено — двигается свободно, по точке. Запоминается в браузере. */
var SNAP = 20, planSnap = false;
var planDrag = null, planDragItem = "", planClickOff = 0, planScrollTo = false;
/* Масштаб: пикселей на точку, не меньше — большой этаж не сжимается
   в кашу, а прокручивается. Самый мелкий — «по ширине». Запоминается в браузере. */
var PLAN_SCALE = [0.55, 0.8, 1.1, 1.5], planZoom = 0;
try{ planZoom = Math.min(PLAN_SCALE.length - 1, Math.max(0, +localStorage.getItem("it_inv_planzoom") || 0)); }catch(e){}
try{ planSnap = localStorage.getItem("it_inv_plansnap") === "1"; }catch(e){}

/* ---------- данные ---------- */
function floorsOf(bid){
  return cfg.floors.filter(function(f){ return f.buildingId === bid; })
    .sort(function(a, b){ return (a.sort||0) - (b.sort||0) || byName(a, b); });
}
function roomsOf(fid){
  return cfg.places.filter(function(p){ return p.floorId === fid && p.w > 0 && p.h > 0; });
}
function curFloor(){ return planFloor === SITE ? null : byId("floors", planFloor) || null; }
/* вложенность зданий: родитель, дети, цепочка от верха, всё дерево */
function bldParent(b){ return b && b.parentId && b.parentId !== b.id && byId("buildings", b.parentId) ? b.parentId : ""; }
function kidsOf(pid){ return cfg.buildings.filter(function(b){ return bldParent(b) === (pid || ""); }); }
function bldChain(bid){
  var out = [], b = byId("buildings", bid);
  while(b && out.length < 20 && out.indexOf(b) === -1){ out.unshift(b); b = byId("buildings", bldParent(b)); }
  return out;
}
/* подразделение здания: своё или ближайшего здания выше */
function bldDiv(bid){
  var c = bldChain(bid);
  for(var i = c.length - 1; i >= 0; i--) if(c[i].divisionId && byId("divisions", c[i].divisionId)) return c[i].divisionId;
  return "";
}
function bldPath(bid){ return bldChain(bid).map(function(b){ return b.name; }).join(" › "); }
function bldTree(bid){
  var out = [bid];
  for(var i = 0; i < out.length; i++)
    kidsOf(out[i]).forEach(function(k){ if(out.indexOf(k.id) === -1) out.push(k.id); });
  return out;
}
/* помещения прямо на схеме здания, без этажа; у верхней территории (bid "") —
   без здания: проходная, склад, пост — то, что отдельным зданием не заведёшь */
function siteRooms(bid){
  return cfg.places.filter(function(p){ return !p.floorId && placeBld(p) === (bid || "") && p.w > 0 && p.h > 0; });
}
/* все помещения на схемах здания и того, что внутри него */
function roomsUnder(bid){
  var all = [];
  bldTree(bid).forEach(function(id){
    all = all.concat(siteRooms(id));
    floorsOf(id).forEach(function(f){ all = all.concat(roomsOf(f.id)); });
  });
  return all;
}
/* все места здания и того, что внутри, — и нарисованные, и только привязанные
   в «Место»: по ним считается техника на здании */
function placesUnder(bid){
  var ids = bldTree(bid);
  return cfg.places.filter(function(p){ var x = placeBld(p); return x && ids.indexOf(x) !== -1; });
}
/* надписи без техники (коридор, дорога, ворота) — у этажа, у схемы здания и у территории */
function marksHere(){
  if(!planBld) return cfg.terrMarks || [];
  var a = curFloor() || byId("buildings", planBld);
  return a ? a.marks || [] : [];
}
function setMarksHere(list){
  if(!planBld){ cfg.terrMarks = list; return; }
  var a = curFloor() || byId("buildings", planBld);
  if(a) a.marks = list;
}
function marksHtml(list, d){
  return list.map(function(m){ return boxHtml("mark", m, d, m.text, "", "", 0, 0, 0, 0, false, false); }).join("");
}
/* что сейчас открыто: этаж или схема здания (у верхней территории — null) */
function planArea(){ return planBld ? (curFloor() || byId("buildings", planBld) || null) : terrArea(); }
/* Размер верхней территории не хранится: не меньше TERR и растёт под то, что на
   ней стоит, — «+ Списком» может положить помещения дальше края */
function terrArea(){
  return kidsOf("").concat(siteRooms(""), cfg.terrMarks || []).reduce(function(a, o){
    return {id:"", cols:Math.min(FLOOR_MAX.cols, Math.max(a.cols, o.x + o.w)), rows:Math.min(FLOOR_MAX.rows, Math.max(a.rows, o.y + o.h))};
  }, {id:"", cols:TERR.cols, rows:TERR.rows});
}
/* здание места: этаж главнее — место не стоит на этаже чужого корпуса */
function placeBld(p){
  var f = p && p.floorId ? byId("floors", p.floorId) : null;
  var bid = f ? f.buildingId : (p && p.buildingId) || "";
  return byId("buildings", bid) ? bid : "";
}
function onPlan(p){ return !!(p.w > 0 && p.h > 0 && (!p.floorId || byId("floors", p.floorId))); }
function floorsText(n){ return n ? n + " " + plural(n, "этаж", "этажа", "этажей") : "этажей нет"; }
/* «3 здания, 2 этажа» — подпись здания на схеме, в списке и в «крошках» */
function bldSub(b, noFloors){
  var k = kidsOf(b.id).length, f = floorsOf(b.id).length, r = siteRooms(b.id).length, a = [];
  if(k) a.push(k + " " + plural(k, "здание", "здания", "зданий"));
  if(f && !noFloors) a.push(floorsText(f));
  if(r) a.push(r + " пом.");
  return a.join(", ") || (f ? "" : "пусто");
}
function placeWhere(p){
  var bid = p ? placeBld(p) : ""; if(!bid) return "";
  var f = p.floorId ? byId("floors", p.floorId) : null;
  return bldPath(bid) + (f && f.name ? ", " + f.name : "");
}
/* «Каб. 120 · Филиал-1 › Корпус А, 1 этаж» — в карточках и в истории */
function placeLabel(id){
  var p = id ? byId("places", id) : null; if(!p) return "";
  var w = placeWhere(p);
  return p.name + (w ? " · " + w : "");
}
/* места списком для выбора — по зданиям и этажам; без плана — сверху */
function placeOptions(empty, only){
  var groups = {}, order = [];
  cfg.places.slice().sort(byNameNum).forEach(function(p){
    if(only && !only(p)) return;
    var g = placeWhere(p);
    if(!groups[g]){ groups[g] = []; order.push(g); }
    groups[g].push(p);
  });
  order.sort(function(a, b){ return !a ? -1 : !b ? 1 : a.localeCompare(b, "ru"); });
  return '<option value="">'+esc(empty)+'</option>' + order.map(function(g){
    var o = groups[g].map(function(p){ return '<option value="'+esc(p.id)+'">'+esc(p.name)+'</option>'; }).join("");
    return g ? '<optgroup label="'+esc(g)+'">'+o+'</optgroup>' : o;
  }).join("");
}
function roomOf(it, depth){
  if(!it || ownerless(it.status)) return "";
  var k = it.holder || "person";
  if(k === "item"){
    if((depth||0) > 5 || !it.parent) return "";
    return roomOf(items.find(function(x){ return x.id === it.parent; }), (depth||0) + 1);
  }
  if(k === "place") return it.place || "";
  if(it.place) return it.place;
  var u = it.owner ? byId("users", it.owner) : null;
  return u ? (u.placeId || "") : "";
}
function itemTitle(it){
  return [typeName(it.type), modelName(it.model)].filter(Boolean).join(" · ") || (reg(rid(it))||{}).name || "—";
}
/* Что где стоит — один проход по технике на отрисовку. Прикреплённое
   (диск в компьютере) в штуки не считаем: оно внутри своего компьютера. */
function planStats(only){
  var by = {}, loose = 0;
  assetItems().forEach(function(it){
    if(only && rid(it) !== only) return;
    if((it.holder || "person") === "item") return;
    var r = roomOf(it);
    if(!r || !byId("places", r)){ if(it.status === ST_USE) loose++; return; }
    var s = by[r] || (by[r] = {list:[], rep:0});
    s.list.push(it);
    if(it.status === ST_REPAIR) s.rep++;
  });
  return {by:by, loose:loose};
}
/* что стоит в помещении: «Компьютер 3 · Монитор 3 · Принтер 1» — сначала чего больше */
function kindsText(list){
  var m = {};
  list.forEach(function(it){ var t = typeName(it.type) || "Без типа"; m[t] = (m[t] || 0) + 1; });
  return Object.keys(m).sort(function(a, b){ return m[b] - m[a] || a.localeCompare(b, "ru"); })
    .map(function(t){ return t + "\u00a0" + m[t]; }).join("\u00a0· ");   /* «Монитор 5» не рвётся */
}
function sumRooms(st, rooms){
  return rooms.reduce(function(a, p){
    var s = st.by[p.id]; if(s){ a.n += s.list.length; a.rep += s.rep; }
    return a;
  }, {n:0, rep:0});
}
function listOf(st, rooms){
  return rooms.reduce(function(a, p){ var s = st.by[p.id]; return s ? a.concat(s.list) : a; }, []);
}
/* техника этажа: все его места, и нарисованные, и пока без схемы — как в итоге справа */
function floorSum(st, fid){
  return sumRooms(st, cfg.places.filter(function(p){ return p.floorId === fid; }));
}
/* поиск: инвентарный номер, ФИО, тип, модель или само помещение */
function planHits(){
  var q = planQ.trim().toLowerCase(), hit = {};
  if(!q) return null;
  var has = function(s){ return String(s||"").toLowerCase().indexOf(q) !== -1; };
  cfg.places.forEach(function(p){ if(has(p.name) || has(p.note)) hit[p.id] = 1; });
  cfg.users.forEach(function(u){ if(u.placeId && has(u.name)) hit[u.placeId] = 1; });
  assetItems().forEach(function(it){
    if(has(it.inv) || has(ownerName(it.owner)) || has(typeName(it.type)) || has(modelName(it.model))){
      var r = roomOf(it); if(r) hit[r] = 1;
    }
  });
  return hit;
}
function canPlanEdit(){ return planOk && canDict("places"); }
/* выбранное здание и этаж есть на самом деле — иначе уходим уровнем выше */
function planFix(){
  if(planBld && !byId("buildings", planBld)){ planBld = ""; planFloor = ""; }
  var p = planRoom ? byId("places", planRoom) : null;
  if(!planBld){ planFloor = ""; if(!p || !onPlan(p) || p.floorId || placeBld(p)) planRoom = ""; return; }
  var fl = floorsOf(planBld);
  /* этаж не указан: есть что-то на своей схеме или этажей нет — она, иначе первый этаж */
  if(planFloor !== SITE && !fl.some(function(f){ return f.id === planFloor; }))
    planFloor = fl.length && !kidsOf(planBld).length && !siteRooms(planBld).length ? fl[0].id : SITE;
  if(!p || !onPlan(p) || (planFloor === SITE ? (p.floorId || placeBld(p) !== planBld) : p.floorId !== planFloor)) planRoom = "";
}
function gridDims(){
  var a = planArea();
  return {cols:a.cols || 24, rows:a.rows || 14};
}
/* свободное место под новый прямоугольник: первое, где он ни с чем не
   пересекается; нет такого — null. Ищем с шагом SPOT_STEP точек по карте
   занятого: помещений на этаже бывают сотни, перебирать их на каждую точку долго. */
var SPOT_STEP = 10;
function freeSpot(busy, cols, rows, w, h){
  var S = SPOT_STEP, C = Math.floor(cols / S), R = Math.floor(rows / S);
  var cw = Math.ceil(w / S), ch = Math.ceil(h / S), occ = [], x, y, i, j;
  for(y = 0; y < R; y++) occ.push(new Uint8Array(C));
  busy.forEach(function(o){
    for(y = Math.max(0, Math.floor(o.y / S)); y < Math.min(R, Math.ceil((o.y + o.h) / S)); y++)
      for(x = Math.max(0, Math.floor(o.x / S)); x < Math.min(C, Math.ceil((o.x + o.w) / S)); x++) occ[y][x] = 1;
  });
  for(y = 0; y + ch <= R; y++)
    next: for(x = 0; x + cw <= C; x++){
      for(j = 0; j < ch; j++) for(i = 0; i < cw; i++) if(occ[y + j][x + i]) continue next;
      return {x:x * S, y:y * S};
    }
  return null;
}
/* место на этаже или схеме здания; не влезает — холст растёт вниз, потом вправо */
function spotOnFloor(f, busy, w, h){
  for(;;){
    var at = freeSpot(busy, f.cols, f.rows, w, h);
    if(at) return at;
    if(f.rows < FLOOR_MAX.rows) f.rows = Math.min(FLOOR_MAX.rows, f.rows + h);
    else if(f.cols < FLOOR_MAX.cols) f.cols = Math.min(FLOOR_MAX.cols, f.cols + w);
    else return null;
  }
}
/* «Каб. 9» раньше «Каб. 10» */
function byNameNum(a, b){ return a.name.localeCompare(b.name, "ru", {numeric:true, sensitivity:"base"}); }
function cellStyle(o, d){
  return 'left:'+(o.x/d.cols*100)+'%;top:'+(o.y/d.rows*100)+'%;width:'+(o.w/d.cols*100)+'%;height:'+(o.h/d.rows*100)+'%';
}

/* ---------- отрисовка ---------- */
function renderPlan(){
  if(nav !== "plan") return;
  planFix();
  if(!canPlanEdit()) planEdit = false;
  var st = planStats(planReg), hits = planHits(), b = byId("buildings", planBld), f = curFloor();

  var regs = cfg.registries.filter(function(r){ return r.kind !== "supplies"; });
  if(!regs.some(function(r){ return r.id === planReg; })) planReg = "";
  $("planReg").innerHTML = '<option value="">Вся техника</option>' + regs.map(function(r){
    return '<option value="'+esc(r.id)+'">'+esc(r.name)+'</option>'; }).join("");
  $("planReg").value = planReg;
  $("btnPlanEdit").hidden = !canPlanEdit();
  $("btnPlanEdit").textContent = planEdit ? "Готово" : "Редактировать план";
  $("btnPlanEdit").classList.toggle("btn-primary", planEdit);
  $("btnPlanEdit").classList.toggle("btn-accent", !planEdit);

  /* Территория / Филиал-1 / Цех № 1 — каждое звено, кроме последнего, открывается */
  var chain = b ? bldChain(b.id) : [];
  /* путь — на месте заголовка страницы: «План территории / Филиал-1 / Цех № 1» */
  $("planCrumbs").innerHTML = (b ? '<button class="crumb" data-pact="terr">План территории</button>' : 'План территории') +
    chain.map(function(x, i){
      return '<span class="sep">/</span>' + (i < chain.length - 1
        ? '<button class="crumb" data-bld="'+esc(x.id)+'">'+esc(x.name)+'</button>' : '<b>'+esc(x.name)+'</b>');
    }).join("") + (b ? '<span class="crumb-sub">'+esc(bldSub(b))+'</span>' : '');

  /* вкладки: своя схема здания (если на ней что-то есть, этажей нет или идёт правка) и этажи */
  var fl = b ? floorsOf(b.id) : [], kids = b ? kidsOf(b.id) : [];
  var showSite = !!b && (planEdit || !fl.length || kids.length > 0 || siteRooms(b.id).length > 0);
  var hitIn = function(list){ return hits && list.some(function(p){ return hits[p.id]; }); };
  $("planFloors").hidden = !b;
  $("planFloors").innerHTML = (showSite
    ? '<button data-floor="'+SITE+'" class="'+(planFloor === SITE ? "on" : "")+'" title="Здания и помещения прямо на схеме, без этажа">Схема'+
      (hitIn(siteRooms(b.id).concat([].concat.apply([], kids.map(function(k){ return roomsUnder(k.id); })))) ? '<i class="dot"></i>' : '')+'</button>'
    : '') + fl.map(function(x){
    var fs = floorSum(st, x.id);
    return '<button data-floor="'+esc(x.id)+'" class="'+(x.id === planFloor ? "on" : "")+'"'+
      ' title="'+fs.n+' шт'+(fs.rep ? ', '+fs.rep+' в ремонте' : '')+'">'+esc(x.name)+
      '<span class="seg-n'+(fs.rep ? ' rep' : '')+'">'+fs.n+'</span>'+
      (hitIn(roomsOf(x.id)) ? '<i class="dot"></i>' : '')+'</button>';
  }).join("") + (planEdit && b ? '<button data-pact="addFloor" title="Добавить этаж">+ Этаж</button>' : '');

  renderPlanEditBar(b, f);
  planHintToPath();

  var d = gridDims(), grid = $("planGrid");
  grid.style.setProperty("--cols", d.cols);
  grid.style.setProperty("--rows", d.rows);
  grid.style.setProperty("--cell", PLAN_SCALE[planZoom] + "px");
  grid.style.setProperty("--snap-x", d.cols / SNAP);
  grid.style.setProperty("--snap-y", d.rows / SNAP);
  grid.classList.toggle("editing", planEdit);
  grid.classList.toggle("snap", planEdit && planSnap);
  grid.classList.toggle("fs", cfg.planFs > 0);
  if(cfg.planFs > 0) grid.style.setProperty("--fs", cfg.planFs + "px"); else grid.style.removeProperty("--fs");
  $("btnZoomOut").disabled = planZoom === 0;
  $("btnZoomFit").disabled = planZoom === 0;
  $("btnZoomIn").disabled = planZoom === PLAN_SCALE.length - 1;
  var html = "";
  if(!b){
    $("planTitle").textContent = "";
    $("planHint").textContent = planEdit
      ? "тяните здание или помещение мышкой, за уголок — меняйте размер; двойной клик — название; Ctrl + клик или рамка — выделить несколько"
      : "нажмите на здание — откроется то, что внутри; на помещение — справа покажется, что в нём";
    html = marksHtml(cfg.terrMarks || [], d) + bldBoxes(kidsOf(""), siteRooms(""), d, st, hits);
    if(!kidsOf("").length && !siteRooms("").length && !(cfg.terrMarks || []).length)
      html = '<div class="plan-empty">'+(canPlanEdit()
        ? 'Пока пусто. Нажмите «Редактировать план» → «+ Здание»: например, завод Филиал-1, а внутри — его корпуса и цеха. ' +
          'Проходную, склад или пост, которые зданием не назовёшь, — «+ Помещение».'
        : 'Здания пока не заведены.')+'</div>';
  } else if(!f){
    $("planTitle").textContent = b.name;
    $("planHint").textContent = planEdit
      ? "тяните здание или помещение мышкой, за уголок — меняйте размер; двойной клик — переименовать; Ctrl + клик или рамка — выделить несколько"
      : "нажмите на здание — откроется то, что внутри; на помещение — справа покажется, что в нём";
    html = marksHtml(b.marks || [], d) + bldBoxes(kids, siteRooms(b.id), d, st, hits);
    if(!kids.length && !siteRooms(b.id).length && !(b.marks || []).length)
      html = '<div class="plan-empty">'+(planEdit
        ? 'Пусто — добавьте здания кнопкой «+ Здание», помещения — «+ Помещение», этажи — «+ Этаж».'
        : fl.length ? 'Здесь ничего не нарисовано — откройте этаж вкладкой сверху.' : 'Здесь пока ничего нет.')+'</div>';
  } else {
    $("planTitle").textContent = f.name + " · " + b.name;
    $("planHint").textContent = planEdit
      ? "тяните помещение мышкой, за уголок — меняйте размер; двойной клик — переименовать; Ctrl + клик или рамка — выделить несколько"
      : "нажмите на помещение — справа покажется, что в нём; плотность цвета — сколько там техники";
    var rooms = roomsOf(f.id), mx = 1, ppl = pplByPlace();
    rooms.forEach(function(p){ var s = st.by[p.id]; if(s) mx = Math.max(mx, s.list.length); });
    html = marksHtml(f.marks || [], d) +
      rooms.map(function(p){
        var s = st.by[p.id] || {list:[], rep:0};
        return boxHtml("room", p, d, p.name, p.note || "", kindsText(s.list), s.list.length, s.rep, ppl[p.id] || 0,
                       s.list.length / mx, hits && hits[p.id], p.id === planRoom);
      }).join("");
    if(!rooms.length && !(f.marks || []).length)
      html = '<div class="plan-empty">'+(planEdit ? 'На этаже пусто — добавьте помещения кнопкой «+ Помещение».'
                                                  : 'На этаже пока нет помещений.')+'</div>';
  }
  if(!planOk){
    planEdit = false; $("planEditBar").hidden = true;
    html = '<div class="plan-empty"><b>Сервер не обновлён — план не сохраняется.</b> ' +
      'Перезапустите сервер учёта: при запуске он сам добавит в базу таблицы плана. До этого рисовать нельзя — ' +
      'нарисованное пропало бы при обновлении страницы.</div>';
  }
  grid.innerHTML = html;
  planSelRender();   /* plan-size.js: выделенные и строка «Размер» — до planFit, она выше схемы */
  planFit();
  fitMarks(grid);
  renderPlanSide(st, b, f, hits);
  /* выбрали помещение в списке или поиском — прокручиваем план к нему */
  if(planScrollTo){
    planScrollTo = false;
    var on = grid.querySelector(".pb.on");
    if(on && on.scrollIntoView) on.scrollIntoView({block:"nearest", inline:"center"});
  }
}
/* здания и помещения на одной схеме: территория или своя схема здания */
function bldBoxes(blds, rooms, d, st, hits){
  var max = 1, sums = {}, ppl = pplByPlace();
  blds.forEach(function(x){
    var all = placesUnder(x.id);
    sums[x.id] = sumRooms(st, all); sums[x.id].hit = hits && all.some(function(p){ return hits[p.id]; });
    max = Math.max(max, sums[x.id].n);
  });
  rooms.forEach(function(p){ var s = st.by[p.id]; if(s) max = Math.max(max, s.list.length); });
  return blds.map(function(x){
    var s = sums[x.id];
    /* этажи — прямо в здании, клик открывает этаж; в сводке их тогда не повторяем */
    var fl = floorsOf(x.id).map(function(f){ var fs = floorSum(st, f.id); return {id:f.id, name:f.name, n:fs.n, rep:fs.rep}; });
    return boxHtml("bld", x, d, x.name, x.note || "", bldSub(x, fl.length > 0),
                   s.n, s.rep, 0, s.n / max, s.hit, false, fl);
  }).join("") + rooms.map(function(p){
    var s = st.by[p.id] || {list:[], rep:0};
    return boxHtml("room", p, d, p.name, p.note || "", kindsText(s.list), s.list.length, s.rep, ppl[p.id] || 0,
                   s.list.length / max, hits && hits[p.id], p.id === planRoom);
  }).join("");
}
function pplByPlace(){
  var m = {};
  cfg.users.forEach(function(u){ if(u.placeId) m[u.placeId] = (m[u.placeId] || 0) + 1; });
  return m;
}
function plural(n, one, few, many){
  var a = n % 10, b = n % 100;
  return a === 1 && b !== 11 ? one : a >= 2 && a <= 4 && (b < 12 || b > 14) ? few : many;
}
/* значки, чтобы здание и помещение не путались ни на схеме, ни в списке справа */
var ICO = {
  bld:  '<svg class="pico" viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 14.5v-10l5-3 5 3v10M1 14.5h14M5.5 7h1M9.5 7h1M5.5 10h1M9.5 10h1M7 14.5v-2h2v2"/></svg>',
  room: '<svg class="pico" viewBox="0 0 16 16" aria-hidden="true"><path d="M2.5 2.5h11v11h-11zM2.5 9.5h4v4M9.5 2.5v3"/></svg>'
};
/* На схеме — только надписи: название, «Подпись» из окна здания или помещения и
   этажи здания. Сколько и чего внутри — в подсказке и в панели справа: здание
   открывается, помещение выбирается кликом. sub, n, rep, ppl идут в подсказку */
function boxHtml(kind, o, d, name, note, sub, n, rep, ppl, dens, hit, on, fl){
  var pct = n ? Math.round(6 + 30 * dens) : 0;
  /* «Каб. 214», «Кабинет № 5», «Ауд. 12» → номер: в мелком помещении влезает только он */
  var short = kind === "room" ? name.replace(/^(каб(инет)?|комн(ата)?|пом(ещение)?|ауд(итория)?)\.?\s*(№\s*)?(?=\d)/i, "") : "";
  if(short === name) short = "";
  /* в маленьком помещении подписи не видно — всё есть в подсказке */
  fl = fl || [];
  var tip = [name, note, fl.length ? fl.map(function(f){ return f.name + " — " + f.n + " шт"; }).join(", ") : "", sub, n ? n + " шт" : "", rep ? rep + " в ремонте" : "",
             ppl ? ppl + " " + plural(ppl, "сотрудник", "сотрудника", "сотрудников") : ""].filter(Boolean).join(" · ");
  return '<div class="pc" style="'+cellStyle(o, d)+'">'+
    '<div class="pb '+kind+(hit ? ' hit' : '')+(on ? ' on' : '')+(n ? ' full' : '')+'" data-kind="'+kind+'" data-id="'+esc(o.id)+'"'+
      (kind !== "mark" ? ' tabindex="0" role="button"' : '')+' style="--pct:'+pct+'%" title="'+esc(kind === "mark" ? name : tip)+'">'+
      '<b class="pb-name'+(short ? ' has-short' : '')+'">'+(kind === "bld" ? ICO.bld : "")+esc(name)+'</b>'+
      (short ? '<b class="pb-name pb-short">'+esc(short)+'</b>' : '')+
      (note ? '<span class="pb-note">'+esc(note)+'</span>' : '')+
      (fl.length ? '<span class="pb-fls">'+fl.map(function(f){
        return '<button class="pb-fl" data-fl="'+esc(f.id)+'" tabindex="-1" title="Открыть этаж: '+f.n+' шт'+(f.rep ? ', '+f.rep+' в ремонте' : '')+'">'+
          esc(f.name)+'</button>';
      }).join("")+'</span>' : '')+
      (planEdit ? '<button class="pb-x" title="'+(kind === "bld" ? "Удалить здание" : kind === "room" ? "Убрать с плана" : "Удалить надпись")+'">✕</button>'+
                  '<i class="pb-rs" title="Потяните, чтобы изменить размер"></i>' : '')+
    '</div></div>';
}
/* надпись не влезла в ширину, а в высоту места больше (дорога, проезд вдоль стены) — пишем вертикально */
function fitMarks(root){
  root.querySelectorAll(".pb.mark").forEach(function(pb){
    var t = pb.querySelector(".pb-name");
    pb.classList.remove("vert");
    if(t.scrollWidth > t.clientWidth && pb.clientHeight > pb.clientWidth) pb.classList.add("vert");
  });
}
if(window.ResizeObserver) new ResizeObserver(function(){ fitMarks($("planGrid")); }).observe($("planGrid"));
/* в просмотре этаж целиком на экране — без прокрутки ни страницы, ни схемы: высота
   схемы — сколько осталось до низа окна, ширина — по пропорциям этажа. Правка и
   увеличение — по ширине, а что не влезло, прокручивается внутри схемы */
function planFit(){
  var wrap = $("v-plan").querySelector(".plan-gridwrap"), side = $("planSide");
  if(!wrap.offsetParent) return;
  var main = wrap.closest("main"), pad = main ? parseFloat(getComputedStyle(main).paddingBottom) || 0 : 0;
  var y = window.pageYOffset, wide = window.innerWidth > 1000;
  /* 17 — отступ под схемой и рамка карточки */
  var h = Math.floor(window.innerHeight - (wrap.getBoundingClientRect().top + y) - pad - 17);
  var fit = wide && !planEdit && planZoom === 0 && h > 200;
  wrap.style.setProperty("--plan-h", Math.max(h, 200) + "px");
  wrap.classList.toggle("fit", fit);
  side.style.maxHeight = fit ? Math.floor(window.innerHeight - (side.getBoundingClientRect().top + y) - pad) + "px" : "";
}
window.addEventListener("resize", function(){ if(nav === "plan") planFit(); });
/* подсказка («нажмите на здание…») — не строкой над схемой, а при наведении на путь; при правке — ещё и
   в строке инструментов правки. Текст ставит renderPlan в #planHint (скрыт) — переносим его после отрисовки. */
function planHintToPath(){
  setTimeout(function(){
    var t = $("planHint").textContent || "";
    $("planCrumbs").title = t;
    var bar = $("planEditBar"), n = bar.querySelector(".plan-hint");
    if(planEdit && t){
      if(!n){ n = document.createElement("span"); n.className = "note plan-hint"; bar.appendChild(n); }
      n.textContent = t;
    } else if(n) n.remove();
  }, 0);
}
function renderPlanEditBar(b, f){
  var bar = $("planEditBar");
  bar.hidden = !planEdit;
  if(!planEdit){ bar.innerHTML = ""; return; }
  var snap = '<label class="chk plan-snap" title="Края встают на шаг '+SNAP+' точек — удобно ровнять стены. Выключено — двигается свободно">' +
    '<input type="checkbox" id="planSnap"'+(planSnap ? ' checked' : '')+'> По сетке</label>';
  var grid = function(a){
    return '<span class="lbl">Размер</span>' +
      '<input id="planCols" type="number" min="'+FLOOR_MIN.cols+'" max="'+FLOOR_MAX.cols+'" step="10" value="'+(a.cols || TERR.cols)+'" title="Ширина схемы, точек">' +
      '<span class="lbl">×</span>' +
      '<input id="planRows" type="number" min="'+FLOOR_MIN.rows+'" max="'+FLOOR_MAX.rows+'" step="10" value="'+(a.rows || TERR.rows)+'" title="Высота схемы, точек">' + snap;
  };
  if(!b){
    bar.innerHTML = '<button class="btn-sm btn-primary" data-pact="addBld">+ Здание</button>' +
      '<button class="btn-sm btn-primary" data-pact="addRoom" title="Помещение прямо на территории, без здания: проходная, склад, пост">+ Помещение</button>' +
      '<button class="btn-sm" data-pact="addRooms" title="Сразу много: списком, диапазоном номеров или все места без здания, которых ещё нет на плане">+ Списком</button>' +
      '<button class="btn-sm" data-pact="addMark" title="Дорога, ворота, проезд — подпись без техники">+ Надпись</button>' +
      '<span class="sep"></span>' + snap + fsCtl() +
      '';
    return;
  }
  var fl = floorsOf(b.id), i = f ? fl.indexOf(f) : -1;
  bar.innerHTML =
    '<button class="btn-sm" data-pact="renBld" title="Название и число этажей">'+esc(b.name)+': '+(fl.length ? esc(floorsText(fl.length)) : 'название, этажи')+'…</button>' +
    '<span class="sep"></span>' +
    (f ? '<button class="btn-sm btn-primary" data-pact="addRoom">+ Помещение</button>' +
      '<button class="btn-sm" data-pact="addRooms" title="Сразу много: списком, диапазоном номеров или все места, которых ещё нет на плане">+ Списком</button>' +
      '<button class="btn-sm" data-pact="addMark" title="Коридор, лестница, холл — подпись без техники">+ Надпись</button>' +
      '<span class="sep"></span>' +
      '<span class="lbl">Этаж:</span>' +
      '<button class="btn-sm" data-pact="renFloor">Переименовать</button>' +
      '<button class="btn-sm ic" data-pact="floorL" title="Сдвинуть этаж левее"'+(i > 0 ? '' : ' disabled')+'>◀</button>' +
      '<button class="btn-sm ic" data-pact="floorR" title="Сдвинуть этаж правее"'+(i < fl.length - 1 ? '' : ' disabled')+'>▶</button>' +
      grid(f) + fsCtl() +
      '<button class="btn-sm btn-danger" data-pact="delFloor">Удалить этаж</button>'
    : '<button class="btn-sm btn-primary" data-pact="addBld" title="Здание внутри «'+esc(b.name)+'»: корпус, цех">+ Здание</button>' +
      '<button class="btn-sm btn-primary" data-pact="addRoom" title="Помещение прямо на схеме, без этажа: пост охраны, КПП">+ Помещение</button>' +
      '<button class="btn-sm" data-pact="addRooms" title="Сразу много: списком, диапазоном номеров или все места, которых ещё нет на плане">+ Списком</button>' +
      '<button class="btn-sm" data-pact="addMark" title="Дорога, ворота, проезд — подпись без техники">+ Надпись</button>' +
      '<span class="sep"></span>' + grid(b) + fsCtl());
}
/* шрифт — один на весь план учреждения: территория, схемы зданий, все этажи */
function fsCtl(){
  var v = cfg.planFs > 0 ? cfg.planFs : 0;
  return '<span class="sep"></span><label class="lbl" for="planFs">Шрифт</label>' +
    '<select id="planFs" class="plan-fs" title="Размер надписей на всём плане: здания, помещения, этажи, надписи">' +
    '<option value="0">Обычный ('+FS_BASE+')</option>' +
    FS_STEPS.map(function(x){ return '<option value="'+x+'"'+(x === v ? ' selected' : '')+'>'+x+'</option>'; }).join("") +
    '</select>';
}

function renderPlanSide(st, b, f, hits){
  var side = $("planSide"), h = "";
  var p = planRoom ? byId("places", planRoom) : null;
  if(p){ side.innerHTML = roomSideHtml(st, p); return; }
  if(!b){
    var unplaced = cfg.places.filter(function(x){ return !onPlan(x); }), top = kidsOf("").sort(byName);
    var tr = siteRooms("").sort(byNameNum), trs = hits ? tr.filter(function(x){ return hits[x.id]; }) : tr, ppT = pplByPlace();
    h = '<div class="ps-head"><b>Здания</b><span>'+top.length+'</span></div>';
    h += top.length ? '<div class="ps-list">' + top.map(function(x){ return bldRowHtml(st, x); }).join("") + '</div>'
                    : '<div class="ps-empty">Зданий пока нет.</div>';
    if(trs.length) h += '<div class="ps-sec"><b>Помещения на территории</b></div>' +
      '<div class="ps-list">' + trs.map(function(x){ return roomRowHtml(st, x, ppT); }).join("") + '</div>';
    h += '<div class="ps-sec"><b>Без помещения</b>' +
      '<div class="ps-kv"><span>Техника в эксплуатации</span><b>'+st.loose+'</b></div>' +
      '<div class="ps-kv"><span>Мест не на плане</span><b>'+unplaced.length+'</b></div>' +
      '</div>';
    side.innerHTML = h; return;
  }
  if(!f){
    /* своя схема здания: здания внутри и помещения без этажа */
    var kids = kidsOf(b.id).sort(byName), site = siteRooms(b.id).sort(byNameNum), pp0 = pplByPlace();
    var sh = hits ? site.filter(function(x){ return hits[x.id]; }) : site;
    h = '<div class="ps-head"><div><b>'+esc(b.name)+'</b>'+(b.note ? '<small>'+esc(b.note)+'</small>' : '')+'<small>'+esc(bldSub(b))+'</small></div>'+
        '<span>'+sumRooms(st, placesUnder(b.id)).n+' шт</span></div>';
    h += psSumHtml(listOf(st, placesUnder(b.id)), sumRooms(st, placesUnder(b.id)).rep, 0);
    if(kids.length) h += '<div class="ps-list">' + kids.map(function(x){ return bldRowHtml(st, x); }).join("") + '</div>';
    if(sh.length) h += (kids.length ? '<div class="ps-sec"><b>Помещения на схеме</b></div>' : '') +
      '<div class="ps-list">' + sh.map(function(x){ return roomRowHtml(st, x, pp0); }).join("") + '</div>';
    if(!kids.length && !sh.length)
      h += '<div class="ps-empty">'+(hits && site.length ? 'Ничего не найдено.' : floorsOf(b.id).length ? 'Всё — на этажах: откройте этаж вкладкой.' : 'Здесь пока ничего нет.')+'</div>';
    side.innerHTML = h; return;
  }
  /* Помещения этажа списком: на плане их может быть сотня, а здесь видно
     по порядку номеров и при поиске остаются только найденные */
  var rooms = roomsOf(f.id).sort(byNameNum), ppl = pplByPlace();
  var shown = hits ? rooms.filter(function(x){ return hits[x.id]; }) : rooms;
  var offs = cfg.places.filter(function(x){ return x.floorId === f.id && !onPlan(x); }), off = offs.length;
  var s = sumRooms(st, rooms.concat(offs)), offN = sumRooms(st, offs).n;
  h = '<div class="ps-head"><div><b>'+esc(f.name)+'</b><small>'+esc(bldPath(b.id))+'</small></div>'+
      '<span>'+rooms.length+' пом. · '+s.n+' шт'+(s.rep ? ' · '+s.rep+' в рем.' : '')+'</span></div>';
  h += psSumHtml(listOf(st, rooms.concat(offs)), 0, 0);
  if(hits) h += '<div class="ps-found">Найдено на этаже: '+shown.length+' из '+rooms.length+'</div>';
  h += shown.length ? '<div class="ps-list">' + shown.map(function(x){ return roomRowHtml(st, x, ppl); }).join("") + '</div>'
    : '<div class="ps-empty">'+(hits ? 'На этом этаже ничего не найдено.' : 'Помещений пока нет.')+'</div>';
  if(off) h += '<div class="ps-sec"><div class="note">Ещё '+off+' '+plural(off, "место числится", "места числятся", "мест числятся")+
    ' на этом этаже, но не нарисовано на схеме'+(offN ? ' (там '+offN+' шт — входят в итог этажа)' : '')+
    (planEdit ? ' — «+ Списком» → «Все места без плана».' : '.')+'</div></div>';
  side.innerHTML = h;
}
function bldRowHtml(st, x){
  var s = sumRooms(st, placesUnder(x.id));
  return '<button class="ps-row bld" data-bld="'+esc(x.id)+'"><span class="ps-t">'+ICO.bld+esc(x.name)+
      ' <small>'+esc(bldSub(x) + (x.note ? " · " + x.note : ""))+'</small></span>'+
    '<span class="ps-n">'+(s.rep ? '<span class="pb-tag rep">'+s.rep+' в рем.</span>' : '')+'<span class="pb-tag">'+s.n+' шт</span></span></button>';
}
function roomRowHtml(st, x, ppl){
  var r = st.by[x.id] || {list:[], rep:0}, n = r.list.length, pp = ppl[x.id] || 0;
  return '<button class="ps-row room" data-room="'+esc(x.id)+'"><span class="ps-t">'+ICO.room+esc(x.name)+
      (x.note ? ' <small>'+esc(x.note)+'</small>' : '')+'</span>'+
    '<span class="ps-n">'+(r.rep ? '<span class="pb-tag rep">'+r.rep+' в рем.</span>' : '')+
      (pp ? '<span class="pb-tag ppl" title="Сотрудников в кабинете">☺ '+pp+'</span>' : '')+
      '<span class="pb-tag'+(n ? '' : ' none')+'">'+n+' шт</span></span></button>';
}
/* Помещение: техника по ответственным. Сначала те, кто здесь сидит, потом
   чужая техника, которая стоит здесь, и то, что закреплено за самим местом. */
function roomSideHtml(st, p){
  var list = (st.by[p.id] || {list:[]}).list, groups = {}, order = [];
  var add = function(key, title, sub){
    if(!groups[key]){ groups[key] = {title:title, sub:sub, list:[]}; order.push(key); }
    return groups[key];
  };
  cfg.users.filter(function(u){ return u.placeId === p.id; }).sort(byName).forEach(function(u){
    add("u:" + u.id, u.name, u.position || "");
  });
  list.forEach(function(it){
    if((it.holder || "person") === "place"){ add("place", "За местом", "без ответственного").list.push(it); return; }
    var u = byId("users", it.owner);
    var g = add("u:" + (it.owner || ""), u ? u.name : "Без ответственного",
                u ? (u.placeId && u.placeId !== p.id ? "кабинет: " + (byId("places", u.placeId)||{}).name : (u.position || "")) : "");
    g.list.push(it);
  });
  var where = placeWhere(p), rep = (st.by[p.id] || {rep:0}).rep, ppl = cfg.users.filter(function(u){ return u.placeId === p.id; }).length;
  var h = '<div class="ps-head"><div><b>'+ICO.room+esc(p.name)+'</b>'+(p.note ? '<small>'+esc(p.note)+'</small>' : '')+
            (where ? '<small>'+esc(where)+'</small>' : '')+'</div>'+
          '<span>'+list.length+' '+plural(list.length, "единица", "единицы", "единиц")+'</span>'+
          '<button class="ic" data-pact="unroom" title="Закрыть (Esc)">✕</button></div>';
  h += psSumHtml(list, rep, ppl);
  if(canDict("employees"))
    h += '<div class="ps-acts"><button class="btn-sm" data-pact="seat" title="Отметить сотрудников, которые сидят в этом кабинете">☺ Кто здесь сидит…</button></div>';
  if(!order.length) return h + '<div class="ps-empty">Здесь пока ничего нет и никто не сидит.</div>';
  return h + order.map(function(k){
    var g = groups[k], uid = k.indexOf("u:") === 0 ? k.slice(2) : "";
    return '<div class="pl-grp">' +
      '<div class="ps-who'+(uid ? ' link' : '')+'"'+(uid ? ' data-user="'+esc(uid)+'"' : '')+'><b>'+esc(g.title)+'</b>'+
        (g.sub ? '<small>'+esc(g.sub)+'</small>' : '')+'</div>' +
      (g.list.length ? g.list.map(itemRowHtml).join("") : '<div class="ps-none">техники нет</div>') +
    '</div>';
  }).join("");
}
/* «Системный блок 3 · Монитор 3», в ремонте, сколько сидит — то, что раньше было надписями на схеме */
function psSumHtml(list, rep, ppl){
  if(!list.length && !rep && !ppl) return "";
  return '<div class="ps-sum">' + (list.length ? '<div class="ps-kinds">'+esc(kindsText(list))+'</div>' : '') +
    ((rep || ppl) ? '<div class="ps-n">'+(rep ? '<span class="pb-tag rep">'+rep+' в ремонте</span>' : '')+
      (ppl ? '<span class="pb-tag ppl">☺ '+ppl+' '+plural(ppl, "сотрудник", "сотрудника", "сотрудников")+'</span>' : '')+'</div>' : '') +
  '</div>';
}
function itemRowHtml(it){
  var r = reg(rid(it)), att = attachedTo(it.id).length, mv = canEdit(rid(it));
  return '<div class="ps-it" data-item="'+esc(it.id)+'"'+(mv ? ' draggable="true"' : '')+'>' +
    '<span class="ps-ico">'+esc((r && r.icon) || "▣")+'</span>' +
    '<span class="ps-t">'+esc(itemTitle(it))+
      (att ? ' <small title="Прикреплённое оборудование">+'+att+'</small>' : '')+
      (it.status !== ST_USE ? ' '+statusBadge(it.status) : '')+'</span>' +
    '<span class="ps-inv">'+esc(it.inv || "—")+'</span>' +
    (mv ? '<button class="ic" data-move="'+esc(it.id)+'" title="Переместить в другое помещение">⇄</button>' : '') +
  '</div>';
}

/* ---------- переходы и действия ---------- */
function planGo(bid, fid, room){
  planBld = bid || ""; planFloor = fid || ""; planRoom = room || "";
  nav = "plan"; rememberScreen(); renderAll();
}
function planOpenItem(id){
  var it = items.find(function(x){ return x.id === id; }); if(!it) return;
  /* карточка берёт справочники текущего раздела — переключаем его, но с плана не уходим */
  if(rid(it) !== curReg){ curReg = rid(it); resetRegState(); }
  openDlg(it);
}
function planObj(kind, id){
  if(kind === "bld") return byId("buildings", id);
  if(kind === "room") return byId("places", id);
  return marksHere().find(function(m){ return m.id === id; }) || null;
}
function planBusy(){
  if(!planBld) return kidsOf("").concat(siteRooms(""), marksHere());
  var f = curFloor();
  if(!f) return kidsOf(planBld).concat(siteRooms(planBld), marksHere());
  return roomsOf(f.id).concat(marksHere());
}
/* ---------- окно здания: название и сколько этажей ----------
   Новое здание встаёт туда, что сейчас открыто: на территорию или на схему
   здания (Филиал-1 → Цех № 1). Этажи заводятся сразу «1 этаж» … «N этаж», у
   каждого своя схема; 0 — только своя схема (завод, площадка). Меньше
   этажей — убираются верхние; места с них остаются в здании, без этажа. */
var FLOORS_MAX = 60;
var pbEditing = "";
function openBldDlg(b){
  pbEditing = b ? b.id : "";
  var par = b ? bldParent(b) : planBld, sib = kidsOf(par).length;
  $("pbTitle").textContent = b ? "Здание: " + b.name : par ? "Новое здание в «" + bldPath(par) + "»" : "Новое: территория или здание";
  $("pb_name").value = b ? b.name : par ? "Корпус " + (sib + 1) : "";
  $("pb_name").placeholder = par ? "Управляющий корпус, Цех № 1" : "Завод Филиал-1, Площадка Северная, Главный корпус";
  /* верхнее — обычно завод или площадка: этажей нет, внутри свои здания */
  $("pb_floors").value = b ? floorsOf(b.id).length : par ? 1 : 0;
  $("pb_note").value = b ? (b.note || "") : "";
  /* не задано — как у здания выше: так Филиал-1 задаёт подразделение всем своим цехам */
  var up = b ? bldParent(b) : par, upDiv = up ? bldDiv(up) : "";
  $("pb_div").innerHTML = '<option value="">'+esc(upDiv ? "— как у «" + nameById("buildings", up) + "»: " + nameById("divisions", upDiv) + " —" : "— не указано —")+'</option>' +
    cfg.divisions.slice().sort(byName).map(function(d){ return '<option value="'+esc(d.id)+'">'+esc(d.name)+'</option>'; }).join("");
  $("pb_div").value = b && b.divisionId && byId("divisions", b.divisionId) ? b.divisionId : "";
  bldNote();
  $("dlgPlanBld").showModal();
  setTimeout(function(){ $("pb_name").focus(); $("pb_name").select(); }, 30);
}
function bldNote(){
  var b = byId("buildings", pbEditing), n = parseInt($("pb_floors").value, 10) || 0;
  var fl = b ? floorsOf(b.id) : [], gone = fl.slice(Math.max(0, n));
  var rooms = cfg.places.filter(function(p){ return gone.some(function(f){ return f.id === p.floorId; }); }).length;
  $("pb_hint").textContent = n < 0 || n > FLOORS_MAX ? "Этажей — от 0 до " + FLOORS_MAX + "." :
    !n && !fl.length ? "Без этажей — только своя схема: на ней здания и помещения." :
    !b || n === fl.length ? "Этажи откроются вкладками; у каждого — своя схема. Своя схема здания тоже остаётся." :
    n > fl.length ? "Добавятся этажи: " + (n - fl.length) + "." :
    "Уберутся верхние этажи: " + gone.map(function(f){ return f.name; }).join(", ") +
      (rooms ? ". Места с них (" + rooms + ") останутся в здании, без этажа." : ".");
}
$("pb_floors").oninput = bldNote;
$("btnPbCancel").onclick = function(){ $("dlgPlanBld").close(); };
$("btnPbSave").onclick = function(){
  var n = $("pb_name").value.trim(), cnt = parseInt($("pb_floors").value, 10);
  if(!n){ toast("Введите название"); $("pb_name").focus(); return; }
  if(!(cnt >= 0 && cnt <= FLOORS_MAX)){ toast("Этажей — от 0 до " + FLOORS_MAX); $("pb_floors").focus(); return; }
  var b = byId("buildings", pbEditing), fl = b ? floorsOf(b.id) : [], par = b ? bldParent(b) : planBld;
  /* «Цех № 1» может быть и в Филиал-1, и в Филиал-2 — дубль только рядом */
  if(kidsOf(par).some(function(x){ return x.id !== pbEditing && x.name.trim().toLowerCase() === n.toLowerCase(); })){
    toast("«" + n + "» здесь уже есть"); return; }
  /* схемы верхних этажей пропадут — спрашиваем, если на них что-то нарисовано */
  var lost = fl.slice(cnt).filter(function(f){ return roomsOf(f.id).length || (f.marks || []).length; });
  if(lost.length && !confirm("Убрать этажи: " + fl.slice(cnt).map(function(f){ return f.name; }).join(", ") + "?\n" +
     "Их схемы удалятся; места останутся в справочнике «Место» — в этом здании, без этажа.")) return;
  if(!b){
    var pb = byId("buildings", par);
    var at = spotOnFloor(pb || terrArea(), planBusy(), BOX.w, BOX.h) || {x:0, y:0};
    b = {id:uid("b"), parentId:par, name:n, note:"", x:at.x, y:at.y, w:BOX.w, h:BOX.h, cols:TERR.cols, rows:TERR.rows};
    cfg.buildings.push(b);
  }
  b.name = n; b.note = $("pb_note").value.trim(); b.divisionId = $("pb_div").value;
  setFloorCount(b, cnt);
  $("dlgPlanBld").close();
  saveCfg();
};
function setFloorCount(b, cnt){
  var fl = floorsOf(b.id), last = fl[fl.length - 1];
  for(var i = fl.length; i < cnt; i++){
    var f = {id:uid("f"), buildingId:b.id, name:(i + 1) + " этаж", sort:(last ? (last.sort||0) : i) + 1,
             cols:last ? last.cols : TERR.cols, rows:last ? last.rows : TERR.rows, marks:[]};
    cfg.floors.push(f); last = f;
  }
  var gone = fl.slice(cnt).map(function(f){ return f.id; });
  if(!gone.length) return;
  cfg.places.forEach(function(p){ if(gone.indexOf(p.floorId) !== -1){ p.floorId = ""; p.w = 0; p.h = 0; } });
  cfg.floors = cfg.floors.filter(function(f){ return gone.indexOf(f.id) === -1; });
  if(gone.indexOf(planFloor) !== -1){ planFloor = ""; planRoom = ""; }
}
function addFloor(){
  var fl = floorsOf(planBld), last = fl[fl.length - 1];
  var n = prompt("Название этажа:", (fl.length + 1) + " этаж");
  if(!n || !n.trim()) return;
  var f = {id:uid("f"), buildingId:planBld, name:n.trim(), sort:(last ? (last.sort||0) : 0) + 1,
           cols:last ? last.cols : TERR.cols, rows:last ? last.rows : TERR.rows, marks:[]};
  cfg.floors.push(f);
  planFloor = f.id; rememberScreen();
  saveCfg();
}
function moveFloor(dir){
  var fl = floorsOf(planBld), i = fl.findIndex(function(x){ return x.id === planFloor; }), j = i + dir;
  if(i < 0 || j < 0 || j >= fl.length) return;
  fl.forEach(function(x, k){ x.sort = k + 1; });
  fl[i].sort = j + 1; fl[j].sort = i + 1;
  saveCfg();
}
function delFloor(){
  var f = curFloor(); if(!f) return;
  var rooms = roomsOf(f.id);
  if(!confirm("Удалить «" + f.name + "»?" + (rooms.length ? "\nПомещения (" + rooms.length + ") уйдут с плана, но останутся в справочнике «Место» — в этом здании, без этажа." : ""))) return;
  cfg.places.forEach(function(p){ if(p.floorId === f.id){ p.floorId = ""; p.w = 0; p.h = 0; } });
  cfg.floors = cfg.floors.filter(function(x){ return x.id !== f.id; });
  planFloor = ""; planRoom = "";
  saveCfg();
}
function delBuilding(b){
  var tree = bldTree(b.id), fl = cfg.floors.filter(function(x){ return tree.indexOf(x.buildingId) !== -1; });
  var rooms = cfg.places.filter(function(p){ return tree.indexOf(placeBld(p)) !== -1; }).length;
  if(!confirm("Удалить «" + b.name + "»" + (tree.length > 1 ? " и всё, что внутри (зданий: " + (tree.length - 1) + ")" : "") +
              " вместе с этажами (" + fl.length + ")?" +
              (rooms ? "\nМеста (" + rooms + ") останутся в справочнике «Место», но без здания." : ""))) return;
  cfg.places.forEach(function(p){
    if(tree.indexOf(placeBld(p)) !== -1){ p.buildingId = ""; p.floorId = ""; p.w = 0; p.h = 0; }
  });
  cfg.floors = cfg.floors.filter(function(x){ return tree.indexOf(x.buildingId) === -1; });
  cfg.buildings = cfg.buildings.filter(function(x){ return tree.indexOf(x.id) === -1; });
  if(tree.indexOf(planBld) !== -1){ planBld = bldParent(b); planFloor = ""; planRoom = ""; }
  saveCfg();
}
function addMark(){
  var a = planArea(), fl = !!curFloor(); if(!a) return;
  var t = prompt(fl ? "Надпись (коридор, лестница, холл):" : "Надпись (дорога, ворота, проезд):", fl ? "Коридор" : "Дорога");
  if(!t || !t.trim()) return;
  var w = Math.min(MARK.w, a.cols), at = spotOnFloor(a, planBusy(), w, MARK.h) || {x:0, y:0};
  setMarksHere(marksHere().concat([{id:uid("m"), text:t.trim(), x:at.x, y:at.y, w:w, h:MARK.h}]));
  saveCfg();
}
/* Схему этажа или здания нельзя сделать меньше, чем занято: ничего не должно вылезти за край */
function setFloorSize(){
  var f = planArea(); if(!f) return;
  var used = planBusy().reduce(function(a, o){ return {c:Math.max(a.c, o.x + o.w), r:Math.max(a.r, o.y + o.h)}; }, {c:FLOOR_MIN.cols, r:FLOOR_MIN.rows});
  var c = Math.min(FLOOR_MAX.cols, Math.max(used.c, parseInt($("planCols").value, 10) || f.cols));
  var r = Math.min(FLOOR_MAX.rows, Math.max(used.r, parseInt($("planRows").value, 10) || f.rows));
  if(+$("planCols").value < used.c || +$("planRows").value < used.r) toast("Меньше нельзя — не всё поместится");
  else if(c !== +$("planCols").value || r !== +$("planRows").value) toast("Больше " + FLOOR_MAX.cols + " × " + FLOOR_MAX.rows + " нельзя");
  if(c === f.cols && r === f.rows){ renderPlan(); return; }
  f.cols = c; f.rows = r;
  saveCfg();
}
function delPlanBox(kind, id){
  if(kind === "bld"){ var b = byId("buildings", id); if(b) delBuilding(b); return; }
  if(kind === "room"){
    var p = byId("places", id); if(!p) return;
    p.w = 0; p.h = 0; if(planRoom === id) planRoom = "";
    saveCfg(); toast("«" + p.name + "» убрано со схемы — в справочнике оно осталось " + (p.floorId ? "на этом этаже" : placeBld(p) ? "в этом здании" : "без здания"));
    return;
  }
  setMarksHere(marksHere().filter(function(m){ return m.id !== id; }));
  saveCfg();
}
function renamePlanBox(kind, id){
  if(kind === "room"){ openRoomDlg(byId("places", id)); return; }
  if(kind === "bld"){ var b = byId("buildings", id); if(b) openBldDlg(b); return; }
  var o = planObj(kind, id); if(!o) return;
  var n = prompt("Надпись:", o.text);
  if(!n || !n.trim()) return;
  o.text = n.trim(); saveCfg();
}

/* ---------- окно помещения: добавить на этаж или переименовать ---------- */
var prEditing = "";
function openRoomDlg(p){
  prEditing = p ? p.id : "";
  $("prTitle").textContent = p ? "Помещение: " + p.name : "Новое помещение на плане";
  $("prPickWrap").hidden = !!p;
  $("prNote").hidden = !!p;
  $("pr_pick").innerHTML = cfg.places.some(placeFree) ? placeOptions("— новое место —", placeFree)
                                                       : '<option value="">— все места здания уже на плане —</option>';
  $("pr_pick").value = "";
  $("pr_name").value = p ? p.name : "";
  $("pr_note").value = p ? (p.note || "") : "";
  $("dlgPlanRoom").showModal();
  setTimeout(function(){ (p ? $("pr_name") : $("pr_pick")).focus(); }, 30);
}
$("pr_pick").onchange = function(){
  var p = byId("places", $("pr_pick").value);
  if(p){ $("pr_name").value = p.name; $("pr_note").value = p.note || ""; }
};
$("btnPrCancel").onclick = function(){ $("dlgPlanRoom").close(); };
$("btnPrSave").onclick = function(){
  var n = $("pr_name").value.trim(), note = $("pr_note").value.trim();
  if(!n){ toast("Введите название"); $("pr_name").focus(); return; }
  var p = byId("places", prEditing || $("pr_pick").value);
  /* одинаковые названия — только в разных зданиях */
  var dup = simpleDup("places", n, p && prEditing ? placeBld(p) : planBld, p ? p.id : "");
  if(dup){
    /* то же название, что у места этого здания не на плане — его и ставим, а не заводим двойника */
    if(!p && placeFree(dup)) p = dup;
    else { toast("Место «" + dup.name + "» уже есть" + (placeWhere(dup) ? " — " + placeWhere(dup) : "")); return; }
  }
  if(!p){ p = {id:uid("p"), name:n, note:""}; cfg.places.push(p); }
  p.name = n; p.note = note;
  if(!prEditing){
    var a = planArea(); if(!a) return;
    var at = spotOnFloor(a, planBusy(), BOX.w, BOX.h) || {x:0, y:0};
    p.buildingId = planBld; p.floorId = curFloor() ? a.id : ""; p.x = at.x; p.y = at.y; p.w = BOX.w; p.h = BOX.h;
    planRoom = p.id;
  }
  $("dlgPlanRoom").close();
  saveCfg();
};

/* ---------- много помещений сразу ----------
   Названия по одному в строке, номера диапазоном («Каб. » 101–130) или все
   места справочника, которых ещё нет на плане. Место с таким названием уже
   есть — ставим его, а не заводим двойника; оно уже на плане — пропускаем.
   Встают рядами на свободные места; не хватает — этаж растёт. */
/* Место, которое можно поставить на открытый этаж или схему здания: не
   нарисовано, и либо ещё без здания, либо в этом здании (на этом этаже или без
   этажа; на схему здания — только без этажа). Места других корпусов сюда не
   тянем — у них свой «Каб. 101». */
function placeFree(x){
  if(onPlan(x)) return false;
  var b = placeBld(x);
  if(!b) return true;
  if(b !== planBld) return false;
  return planFloor === SITE ? !x.floorId : (!x.floorId || x.floorId === planFloor || !byId("floors", x.floorId));
}
function unplacedPlaces(){ return cfg.places.filter(placeFree); }
function openRoomsDlg(){
  var free = unplacedPlaces().length;
  $("prsFree").textContent = free ? "+ Все места без плана (" + free + ")" : "Все места уже на плане";
  $("prsFree").disabled = !free;
  $("prs_list").value = "";
  roomsPreview();
  $("dlgPlanRooms").showModal();
  setTimeout(function(){ $("prs_list").focus(); }, 30);
}
function roomsParse(){
  var seen = {}, add = [], skip = [];
  $("prs_list").value.split(/\r?\n/).forEach(function(s){
    var n = s.trim().replace(/\s+/g, " "), k = n.toLowerCase();
    if(!n || seen[k]) return;
    seen[k] = 1;
    /* сначала — место этого здания, потом — ещё не разложенное по зданиям */
    var p = simpleDup("places", n, planBld, "") || simpleDup("places", n, "", "");
    if(p && !placeFree(p)) skip.push(p); else add.push(p || n);
  });
  return {add:add, skip:skip};
}
function roomsPreview(){
  var r = roomsParse(), fresh = r.add.filter(function(x){ return typeof x === "string"; }).length;
  $("prs_note").textContent = !r.add.length && !r.skip.length ? "Впишите названия — по одному в строке." :
    "Встанет на план: " + r.add.length + (fresh ? " (новых мест в справочнике: " + fresh + ")" : "") +
    (r.skip.length ? ". Уже на плане, пропустим: " + r.skip.slice(0, 5).map(function(p){ return p.name; }).join(", ") +
                     (r.skip.length > 5 ? " и ещё " + (r.skip.length - 5) : "") : "") + ".";
  $("btnPrsSave").disabled = !r.add.length;
}
function roomsAppend(lines){
  var v = $("prs_list").value.replace(/\s+$/, "");
  $("prs_list").value = (v ? v + "\n" : "") + lines.join("\n");
  roomsPreview();
}
$("prs_list").oninput = roomsPreview;
$("prsFree").onclick = function(){
  roomsAppend(unplacedPlaces().sort(byNameNum).map(function(p){ return p.name; }));
};
$("btnPrsRange").onclick = function(){
  var a = parseInt($("prs_from").value, 10), b = parseInt($("prs_to").value, 10);
  var pre = $("prs_pre").value.replace(/\s+$/, "");
  if(isNaN(a) || isNaN(b)){ toast("Укажите номера — с какого по какой"); return; }
  if(a > b){ var t = a; a = b; b = t; }
  if(b - a >= 500){ toast("За раз — не больше 500 номеров"); return; }
  if(pre && /[^\s№#-]$/.test(pre)) pre += " ";     /* «Каб.» + 101 → «Каб. 101» */
  var lines = [];
  for(var i = a; i <= b; i++) lines.push(pre + i);
  roomsAppend(lines);
};
$("btnPrsCancel").onclick = function(){ $("dlgPlanRooms").close(); };
$("btnPrsSave").onclick = function(){
  var f = planArea(); if(!f) return;
  var r = roomsParse(); if(!r.add.length) return;
  var w = Math.max(40, Math.min(800, parseInt($("prs_w").value, 10) || 120));
  var h = Math.max(30, Math.min(800, parseInt($("prs_h").value, 10) || 80));
  f.cols = Math.max(f.cols, w); f.rows = Math.max(f.rows, h);
  var busy = planBusy(), put = 0;
  /* не влезет — сначала раздаём этаж вширь (примерно 2 : 1, как экран), иначе
     узкий этаж вытянется лентой вниз */
  var need = busy.reduce(function(a, o){ return a + o.w * o.h; }, 0) + r.add.length * w * h;
  if(need > f.cols * f.rows) f.cols = Math.min(FLOOR_MAX.cols, Math.max(f.cols, Math.ceil(Math.sqrt(need * 2))));
  for(var i = 0; i < r.add.length; i++){
    var at = spotOnFloor(f, busy, w, h); if(!at) break;
    var p = r.add[i];
    if(typeof p === "string"){ p = {id:uid("p"), name:p, note:""}; cfg.places.push(p); }
    p.buildingId = planBld; p.floorId = curFloor() ? f.id : ""; p.x = at.x; p.y = at.y; p.w = w; p.h = h;
    busy.push(p); put++;
  }
  $("dlgPlanRooms").close();
  planRoom = "";
  saveCfg();
  toast("На план добавлено помещений: " + put + (put < r.add.length
    ? ". Не поместилось: " + (r.add.length - put) + " — схема уже " + f.cols + " × " + f.rows + ", больше нельзя" : ""));
};

/* ---------- окно «Кто сидит в кабинете» ----------
   Сразу многих: отметили галочками — у них этот кабинет, сняли галочку — кабинет
   у человека очищается. Список сужается поиском, подразделением и отделом; по
   умолчанию — подразделение здания, если оно задано. */
var SEAT_MAX = 300;
var seatRoom = "", seatOn = {};
function openSeatDlg(room){
  var p = byId("places", room); if(!p) return;
  seatRoom = p.id; seatOn = {};
  cfg.users.forEach(function(u){ if(u.placeId === p.id) seatOn[u.id] = 1; });
  $("seatTitle").textContent = "Кто сидит: " + placeLabel(p.id);
  $("seat_q").value = "";
  $("seat_div").innerHTML = opts(cfg.divisions.slice().sort(byName), "Все подразделения");
  $("seat_div").value = bldDiv(placeBld(p));
  fillDeps("seat_div", "seat_dep", "", "Все отделы");
  renderSeat();
  $("dlgPlanSeat").showModal();
  setTimeout(function(){ $("seat_q").focus(); }, 30);
}
function seatShown(){
  var q = $("seat_q").value.trim().toLowerCase(), dv = $("seat_div").value, dp = $("seat_dep").value;
  return cfg.users.filter(function(u){
    if(seatOn[u.id] && !q) return true;    /* отмеченных видно всегда — их можно снять */
    if(dv && u.divisionId !== dv) return false;
    if(dp && u.departmentId !== dp) return false;
    return !q || u.name.toLowerCase().indexOf(q) !== -1 || String(u.position || "").toLowerCase().indexOf(q) !== -1;
  }).sort(function(a, b){ return (seatOn[b.id] ? 1 : 0) - (seatOn[a.id] ? 1 : 0) || byName(a, b); });
}
function renderSeat(){
  var list = seatShown(), shown = list.slice(0, SEAT_MAX);
  $("seat_list").innerHTML = shown.length ? shown.map(function(u){
    var on = !!seatOn[u.id], was = u.placeId && u.placeId !== seatRoom ? byId("places", u.placeId) : null;
    var sub = [u.position, nameById("departments", u.departmentId) || nameById("divisions", u.divisionId)].filter(Boolean).join(" · ");
    return '<label class="seat-row'+(on ? ' on' : '')+'"><input type="checkbox" data-u="'+esc(u.id)+'"'+(on ? ' checked' : '')+'>' +
      '<span class="ps-t">'+esc(u.name)+(sub ? '<small>'+esc(sub)+'</small>' : '')+'</span>' +
      (was ? '<span class="seat-was" title="Сейчас сидит здесь">'+esc(was.name)+'</span>' : '')+'</label>';
  }).join("") + (list.length > SEAT_MAX ? '<div class="seat-more">Показаны первые '+SEAT_MAX+' из '+list.length+' — уточните поиск</div>' : '')
    : '<div class="seat-more">Никого не найдено</div>';
  $("seat_all").checked = shown.length > 0 && shown.every(function(u){ return seatOn[u.id]; });
  seatCount();
}
function seatCount(){
  var ids = Object.keys(seatOn), moved = ids.filter(function(id){ var u = byId("users", id); return u && u.placeId && u.placeId !== seatRoom; }).length;
  var off = cfg.users.filter(function(u){ return u.placeId === seatRoom && !seatOn[u.id]; }).length;
  $("seat_cnt").textContent = "Отмечено: " + ids.length;
  $("seat_note").textContent = [moved ? moved + " " + plural(moved, "пересядет", "пересядут", "пересядут") + " из других кабинетов" : "",
    off ? "у " + off + " кабинет очистится" : ""].filter(Boolean).join("; ");
}
$("seat_q").oninput = renderSeat;
$("seat_div").onchange = function(){ fillDeps("seat_div", "seat_dep", $("seat_dep").value, "Все отделы"); renderSeat(); };
$("seat_dep").onchange = function(){ depPicksDiv("seat_div", "seat_dep"); renderSeat(); };
$("seat_list").onchange = function(e){
  var id = e.target.dataset.u; if(!id) return;
  if(e.target.checked) seatOn[id] = 1; else delete seatOn[id];
  e.target.closest(".seat-row").classList.toggle("on", e.target.checked);
  $("seat_all").checked = [].every.call($("seat_list").querySelectorAll("input"), function(x){ return x.checked; });
  seatCount();
};
$("seat_all").onchange = function(){
  var on = $("seat_all").checked;
  seatShown().slice(0, SEAT_MAX).forEach(function(u){ if(on) seatOn[u.id] = 1; else delete seatOn[u.id]; });
  renderSeat();
};
$("btnSeatCancel").onclick = function(){ $("dlgPlanSeat").close(); };
$("btnSeatSave").onclick = function(){
  var n = 0;
  cfg.users.forEach(function(u){
    if(seatOn[u.id] && u.placeId !== seatRoom){ u.placeId = seatRoom; n++; }
    else if(!seatOn[u.id] && u.placeId === seatRoom){ u.placeId = ""; n++; }
  });
  $("dlgPlanSeat").close();
  if(!n) return;
  saveCfg();
  toast("«" + (byId("places", seatRoom) || {}).name + "»: сидят " + Object.keys(seatOn).length);
};

/* ---------- окно перемещения: куда и за кем ----------
   Перенесли в другое помещение — меняется и ответственный: по умолчанию
   тот, кто там сидит. Можно оставить технику «за местом», без человека. */
var pmItem = "";
function openMove(itemId, roomId){
  var it = items.find(function(x){ return x.id === itemId; }); if(!it) return;
  if(!canEdit(rid(it))){ toast("Раздел «" + reg(rid(it)).name + "» открыт только на просмотр"); return; }
  pmItem = it.id;
  $("pm_what").innerHTML = '<b>'+esc(itemTitle(it))+'</b> <span class="mono">'+esc(it.inv || "—")+'</span>' +
    '<div class="note" style="margin-top:4px">Сейчас: '+esc(placeLabel(roomOf(it)) || "без помещения")+
    ' · '+esc((it.holder || "person") === "place" ? "за местом" : (ownerName(it.owner) || "без ответственного"))+'</div>';
  $("pm_room").innerHTML = placeOptions("— выберите помещение —");
  $("pm_room").value = roomId || roomOf(it) || "";
  fillMoveOwners(true);
  $("dlgPlanMove").showModal();
  /* перетащили в помещение — всё уже подставлено, остаётся подтвердить */
  setTimeout(function(){ $(roomId ? "btnPmSave" : "pm_room").focus(); }, 30);
}
function fillMoveOwners(pickDefault){
  var it = items.find(function(x){ return x.id === pmItem; }); if(!it) return;
  var room = $("pm_room").value, keep = $("pm_owner").value;
  var here = cfg.users.filter(function(u){ return room && u.placeId === room; }).sort(byName);
  var rest = cfg.users.filter(function(u){ return here.indexOf(u) === -1; }).sort(byName);
  var o = function(u){ return '<option value="'+esc(u.id)+'">'+esc(u.name)+'</option>'; };
  $("pm_owner").innerHTML = '<option value="">— за местом, без ответственного —</option>' +
    (here.length ? '<optgroup label="Сидят в этом помещении">'+here.map(o).join("")+'</optgroup>' : '') +
    '<optgroup label="Остальные сотрудники">'+rest.map(o).join("")+'</optgroup>';
  var cur = (it.holder || "person") === "person" ? (it.owner || "") : "";
  var want = pickDefault
    ? (here.some(function(u){ return u.id === cur; }) ? cur : here.length ? here[0].id
       : room === roomOf(it) ? cur : (it.holder === "place" ? "" : cur))
    : keep;
  $("pm_owner").value = want;
  moveNote();
}
function moveNote(){
  var u = byId("users", $("pm_owner").value), room = $("pm_room").value;
  $("pm_note").textContent = !room ? "" : !u
    ? "Техника будет закреплена за помещением, без ответственного."
    : (u.placeId === room ? "Сотрудник сидит в этом помещении — техника будет числиться за ним."
       : "Кабинет сотрудника — " + (placeLabel(u.placeId) || "не указан") +
         "; у техники будет указано, что она стоит в выбранном помещении.");
}
$("pm_room").onchange = function(){ fillMoveOwners(true); };
$("pm_owner").onchange = moveNote;
$("btnPmCancel").onclick = function(){ $("dlgPlanMove").close(); };
$("btnPmSave").onclick = function(){
  var it = items.find(function(x){ return x.id === pmItem; }); if(!it) return;
  var room = $("pm_room").value, u = byId("users", $("pm_owner").value);
  if(!room){ toast("Выберите помещение"); $("pm_room").focus(); return; }
  var o = JSON.parse(JSON.stringify(it)), was = roomOf(it);
  delete o.historyAdd;
  if(u){
    o.holder = "person"; o.owner = u.id;
    o.division = u.divisionId || ""; o.department = u.departmentId || "";
    o.place = u.placeId === room ? "" : room;
  } else {
    o.holder = "place"; o.owner = ""; o.division = ""; o.department = ""; o.place = room;
  }
  o.parent = ""; o.hideAttached = false;
  var same = o.holder === (it.holder || "person") && (o.owner||"") === (it.owner||"") && (o.place||"") === (it.place||"") &&
             (o.division||"") === (it.division||"") && (o.department||"") === (it.department||"");
  if(same){ $("dlgPlanMove").close(); return; }
  if(was !== room) addHistory(o, "Перемещено: " + (placeLabel(was) || "без помещения") + " → " + placeLabel(room));
  if((it.owner||"") !== (o.owner||"")) addHistory(o, "Ответственный: " + (ownerName(it.owner) || "—") + " → " + (ownerName(o.owner) || "—"));
  if((it.holder || "person") !== o.holder) addHistory(o, "Закреплено: " + (o.holder === "place" ? "за сотрудником → за местом " + placeLabel(room) : "за местом → за сотрудником"));
  if((it.division||"") !== o.division) addHistory(o, "Подразделение: " + (nameById("divisions", it.division) || "—") + " → " + (nameById("divisions", o.division) || "—"));
  if((it.department||"") !== o.department) addHistory(o, "Отдел: " + (nameById("departments", it.department) || "—") + " → " + (nameById("departments", o.department) || "—"));
  $("dlgPlanMove").close();
  if(was !== room && byId("places", room) && onPlan(byId("places", room))) planRoom = room;
  saveItem(o);
};
["pm_room", "pm_owner", "pr_pick"].forEach(makePick);
["pb_name", "pb_floors"].forEach(function(id){
  $(id).addEventListener("keydown", function(e){ if(e.key === "Enter") $("btnPbSave").click(); });
});

/* ---------- мышь и клавиатура ---------- */
$("planReg").onchange = function(){ planReg = $("planReg").value; renderPlan(); };
$("planQ").oninput = function(){ planQ = $("planQ").value; renderPlan(); };
$("planQ").onkeydown = function(e){
  if(e.key !== "Enter") return;
  var hits = planHits(); if(!hits) return;
  /* Найденное по порядку: здание, этаж, номер помещения. Первый Enter —
     к первому на текущем этаже, следующие — дальше по кругу. */
  var found = Object.keys(hits).map(function(id){ return byId("places", id); }).filter(function(p){ return p && onPlan(p); });
  if(!found.length){ toast("На плане ничего не найдено"); return; }
  /* своя схема здания — раньше его этажей */
  var key = function(p){ var f = p.floorId ? byId("floors", p.floorId) : null; return [bldPath(placeBld(p)), placeBld(p), f ? f.sort || 0 : -1e9]; };
  found.sort(function(a, b){
    var x = key(a), y = key(b);
    return x[0].localeCompare(y[0], "ru") || (x[1] < y[1] ? -1 : x[1] > y[1] ? 1 : 0) || x[2] - y[2] || byNameNum(a, b);
  });
  var i = found.findIndex(function(p){ return p.id === planRoom; });
  var here = function(x){ return planFloor === SITE || !planBld ? !x.floorId && placeBld(x) === planBld : x.floorId === planFloor; };
  var p = i >= 0 ? found[(i + 1) % found.length] : found.find(here) || found[0];
  if(found.length > 1) toast("Найдено помещений: " + found.length + " — это " + (found.indexOf(p) + 1) + "-е; Enter — следующее");
  planScrollTo = true;
  planGo(placeBld(p), placeBld(p) ? p.floorId || SITE : "", p.id);
};
function setPlanZoom(z){
  z = Math.max(0, Math.min(PLAN_SCALE.length - 1, z));
  if(z === planZoom) return;
  planZoom = z;
  try{ localStorage.setItem("it_inv_planzoom", String(z)); }catch(e){}
  planScrollTo = true; renderPlan();
}
$("btnZoomIn").onclick = function(){ setPlanZoom(planZoom + 1); };
$("btnZoomOut").onclick = function(){ setPlanZoom(planZoom - 1); };
$("btnZoomFit").onclick = function(){ setPlanZoom(0); };
/* Ctrl + колесо — масштаб; тачпад шлёт событий пачкой, шагаем не чаще раза в 250 мс */
var planWheelAt = 0;
$("planGrid").addEventListener("wheel", function(e){
  if(!e.ctrlKey) return;
  e.preventDefault();
  if(Date.now() < planWheelAt) return;
  planWheelAt = Date.now() + 250;
  setPlanZoom(planZoom + (e.deltaY < 0 ? 1 : -1));
}, {passive:false});
$("btnPlanEdit").onclick = function(){ planEdit = !planEdit; renderPlan(); };

function planClick(e){
  var a = e.target.closest("[data-pact]");
  if(a){
    var act = a.dataset.pact, b = byId("buildings", planBld);
    if(act === "terr") planGo("");
    else if(act === "unroom"){ planRoom = ""; renderPlan(); }
    else if(act === "addBld") openBldDlg(null);
    else if(act === "addFloor") addFloor();
    else if(act === "renBld" && b) renamePlanBox("bld", b.id);
    else if(act === "renFloor"){
      var f = curFloor(); if(!f) return;
      var n = prompt("Название этажа:", f.name); if(n && n.trim()){ f.name = n.trim(); saveCfg(); }
    }
    else if(act === "floorL") moveFloor(-1);
    else if(act === "floorR") moveFloor(1);
    else if(act === "delFloor") delFloor();
    else if(act === "addRoom") openRoomDlg(null);
    else if(act === "addRooms") openRoomsDlg();
    else if(act === "addMark") addMark();
    else if(act === "seat") openSeatDlg(planRoom);
    return;
  }
  var rr = e.target.closest("[data-room]");
  if(rr){ planRoom = rr.dataset.room; planScrollTo = true; renderPlan(); return; }
  var fb = e.target.closest("[data-floor]");
  if(fb){ planGo(planBld, fb.dataset.floor); return; }
  var bb = e.target.closest("[data-bld]");
  if(bb){ planGo(bb.dataset.bld); return; }
  var mv = e.target.closest("[data-move]");
  if(mv){ openMove(mv.dataset.move); return; }
  var ir = e.target.closest("[data-item]");
  if(ir){ planOpenItem(ir.dataset.item); return; }
  var ur = e.target.closest("[data-user]");
  if(ur){ var u = byId("users", ur.dataset.user); if(u) openUserInfo(u); return; }
  var pb = e.target.closest(".pb");
  if(!pb || Date.now() < planClickOff) return;
  if(planEdit && (e.ctrlKey || e.metaKey)){ if(pb.dataset.kind !== "mark") planSelToggle(pb.dataset.id); return; }
  if(e.target.closest(".pb-x")){ delPlanBox(pb.dataset.kind, pb.dataset.id); return; }
  var fl = e.target.closest(".pb-fl");
  if(fl){ planGo(pb.dataset.id, fl.dataset.fl); return; }
  if(pb.dataset.kind === "bld") planGo(pb.dataset.id);
  else if(pb.dataset.kind === "room"){ planRoom = planRoom === pb.dataset.id ? "" : pb.dataset.id; renderPlan(); }
}
$("v-plan").addEventListener("click", planClick);
/* путь и этажи — в строке заголовка, вне #v-plan */
$("planPath").addEventListener("click", planClick);
$("planGrid").addEventListener("dblclick", function(e){
  var pb = e.target.closest(".pb");
  if(planEdit && pb && !e.ctrlKey && !e.metaKey && !e.target.closest(".pb-x")) renamePlanBox(pb.dataset.kind, pb.dataset.id);
});
document.addEventListener("keydown", function(e){
  if(e.key === "Escape" && nav === "plan" && planRoom && !document.querySelector("dialog[open]")){ planRoom = ""; renderPlan(); }
});
$("planGrid").addEventListener("keydown", function(e){
  var pb = e.target.closest(".pb");
  if(pb && (e.key === "Enter" || e.key === " ")){ e.preventDefault(); pb.click(); }
});
$("v-plan").addEventListener("change", function(e){
  if(e.target.id === "planCols" || e.target.id === "planRows") setFloorSize();
  if(e.target.id === "planFs"){ cfg.planFs = +e.target.value || 0; saveCfg(); }
  if(e.target.id === "planSnap"){
    planSnap = e.target.checked;
    try{ localStorage.setItem("it_inv_plansnap", planSnap ? "1" : "0"); }catch(x){}
    renderPlan();
  }
});

/* Правка плана мышью: тянем прямоугольник или его уголок — по точке или,
   с «По сетке», по шагу SNAP (Shift на время меняет одно на другое).
   Пишем в базу один раз, когда кнопку отпустили. */
$("planGrid").addEventListener("pointerdown", function(e){
  if(!planEdit || e.button !== 0 || e.ctrlKey || e.metaKey) return;   /* с Ctrl — выделение, planClick */
  var pb = e.target.closest(".pb"); if(!pb || e.target.closest(".pb-x, .pb-fl")) return;
  var o = planObj(pb.dataset.kind, pb.dataset.id); if(!o) return;
  var g = $("planGrid").getBoundingClientRect(), d = gridDims();
  var solid = pb.dataset.kind !== "mark";   /* надпись (дорога) может лежать где угодно */
  planDrag = {el:pb.parentNode, pb:pb, o:o, d:d, solid:solid,
              busy:solid ? planBoxes().filter(function(x){ return x !== o; }) : [], resize:!!e.target.closest(".pb-rs"),
              sx:e.clientX, sy:e.clientY, cw:g.width / d.cols, ch:g.height / d.rows,
              x:o.x, y:o.y, w:o.w, h:o.h, moved:false};
  pb.setPointerCapture(e.pointerId);
  pb.classList.add("drag");
  e.preventDefault();
});
$("planGrid").addEventListener("pointermove", function(e){
  var g = planDrag; if(!g) return;
  var dx = Math.round((e.clientX - g.sx) / g.cw), dy = Math.round((e.clientY - g.sy) / g.ch);
  var n = {x:g.o.x, y:g.o.y, w:g.o.w, h:g.o.h};
  var snap = planSnap !== e.shiftKey ? function(v){ return Math.round(v / SNAP) * SNAP; } : function(v){ return v; };
  if(g.resize){
    /* к сетке — правый нижний угол, левый верхний стоит где стоял */
    n.w = Math.max(BOX_MIN, Math.min(g.d.cols - n.x, snap(g.o.x + g.o.w + dx) - n.x));
    n.h = Math.max(BOX_MIN, Math.min(g.d.rows - n.y, snap(g.o.y + g.o.h + dy) - n.y));
  } else {
    n.x = Math.max(0, Math.min(g.d.cols - n.w, snap(g.o.x + dx)));
    n.y = Math.max(0, Math.min(g.d.rows - n.h, snap(g.o.y + dy)));
    /* на другое здание или помещение не заходим — встаём рядом с ним */
    n = planFreeNear(n, g.busy, g.d); if(!n) return;
  }
  if(n.x === g.x && n.y === g.y && n.w === g.w && n.h === g.h) return;
  g.x = n.x; g.y = n.y; g.w = n.w; g.h = n.h; g.moved = true;
  g.el.setAttribute("style", cellStyle(n, g.d));
  if(g.resize) fitMarks(g.el);
  if(g.resize && g.solid) planSizingShow(g);
});
function planDragEnd(){
  var g = planDrag; if(!g) return;
  planDrag = null;
  g.pb.classList.remove("drag");
  if(!g.moved || (g.x === g.o.x && g.y === g.o.y && g.w === g.o.w && g.h === g.o.h)) return;
  planClickOff = Date.now() + 300;     /* отпустили после перетаскивания — это не клик */
  if(g.resize && g.solid){ var s = planSizing(g); planResize(s.list, s.size); return; }   /* упёрлись — соседи сдвинутся */
  planRemember();
  g.o.x = g.x; g.o.y = g.y; g.o.w = g.w; g.o.h = g.h;
  saveCfg();
}
$("planGrid").addEventListener("pointerup", planDragEnd);
$("planGrid").addEventListener("pointercancel", planDragEnd);

/* Технику из списка справа тянем в помещение на плане */
$("planSide").addEventListener("dragstart", function(e){
  var r = e.target.closest("[data-item]"); if(!r) return;
  planDragItem = r.dataset.item;
  e.dataTransfer.effectAllowed = "move";
  try{ e.dataTransfer.setData("text/plain", planDragItem); }catch(x){}
  $("planGrid").classList.add("dropping");
});
$("planSide").addEventListener("dragend", function(){
  planDragItem = "";
  $("planGrid").classList.remove("dropping");
  document.querySelectorAll("#planGrid .pb.over").forEach(function(x){ x.classList.remove("over"); });
});
$("planGrid").addEventListener("dragover", function(e){
  var pb = planDragItem && e.target.closest(".pb.room"); if(!pb) return;
  e.preventDefault();
  e.dataTransfer.dropEffect = "move";
  document.querySelectorAll("#planGrid .pb.over").forEach(function(x){ if(x !== pb) x.classList.remove("over"); });
  pb.classList.add("over");
});
$("planGrid").addEventListener("dragleave", function(e){
  var pb = e.target.closest(".pb.room");
  if(pb && !pb.contains(e.relatedTarget)) pb.classList.remove("over");
});
$("planGrid").addEventListener("drop", function(e){
  var pb = planDragItem && e.target.closest(".pb.room"); if(!pb) return;
  e.preventDefault();
  var id = planDragItem;
  planDragItem = "";
  pb.classList.remove("over");
  $("planGrid").classList.remove("dropping");
  openMove(id, pb.dataset.id);
});
