/* Подразделения, отделы, места.
   Часть страницы «Athena-отдела»; порядок файлов задан в web/index.html. */
"use strict";

/* ================== подразделения и отделы ================== */
var SIMPLE = {
  divisions: {field:"division", userField:"divisionId", title:"подразделение"},
  departments:{field:"department", userField:"departmentId", title:"отдел", division:true},
  places:     {field:"place", userField:"placeId", title:"место", building:true}
};
/* чей это отдел или место: подразделение отдела, здание места */
function simpleGrp(key, o){
  return SIMPLE[key].building ? placeBld(o) : SIMPLE[key].division ? (o.divisionId || "") : "";
}
/* список подразделений: и в форме добавления отдела, и в каждой строке таблицы */
function divOptions(sel){
  return '<option value="">— не указано —</option>' +
    cfg.divisions.slice().sort(function(a,b){
      return a.name.toLowerCase()<b.name.toLowerCase()?-1:1; }).map(function(d){
      return '<option value="'+esc(d.id)+'"'+(d.id===sel?' selected':'')+'>'+esc(d.name)+'</option>';
    }).join("");
}
/* Такой же уже есть? Для отдела — только в том же подразделении: ООТиЗ может
   быть и в Филиал-1, и в Филиал-2, а два ООТиЗ в одном Филиал-1 — уже путаница.
   Для места — так же внутри здания: «Каб. 101» есть в каждом корпусе. */
function simpleDup(key, name, grp, exceptId){
  var n = String(name || "").trim().toLowerCase(), split = SIMPLE[key].division || SIMPLE[key].building;
  return cfg[key].find(function(o){
    return o.id !== exceptId && o.name.trim().toLowerCase() === n &&
           (!split || simpleGrp(key, o) === (grp || ""));
  });
}
function simpleDupMsg(key, grp){
  if(SIMPLE[key].building)
    return "Такое место уже есть " + (nameById("buildings", grp) ? "в здании «" + nameById("buildings", grp) + "»" : "среди мест без здания");
  return SIMPLE[key].division
    ? "Такой отдел уже есть в " + (nameById("divisions", grp) ? "«" + nameById("divisions", grp) + "»" : "списке без подразделения")
    : "Уже есть в списке";
}
/* Отделы идут группами по подразделениям — одинаковые названия не стоят подряд
   и сразу видно, чей это ООТиЗ. Над списком — поиск и выбор подразделения. */
function depsOrdered(){
  var fd = $("fDepsDiv") ? $("fDepsDiv").value : "", q = $("qDeps") ? $("qDeps").value.trim().toLowerCase() : "";
  var groups = cfg.divisions.slice().sort(byName).map(function(v){
    return {id:v.id, name:v.name, list:cfg.departments.filter(function(d){ return d.divisionId === v.id; })};
  });
  groups.push({id:"-", name:"Без подразделения", list:cfg.departments.filter(function(d){
    return !d.divisionId || !byId("divisions", d.divisionId); })});
  return groups.filter(function(g){ return !fd || g.id === fd; }).map(function(g){
    g.list = g.list.filter(function(d){ return !q || d.name.toLowerCase().indexOf(q) !== -1; }).sort(byName);
    return g;
  }).filter(function(g){ return g.list.length; });
}
/* ---------- места: по зданиям, внутри — по этажам ---------- */
/* здания по пути от верха: «Филиал-1», «Филиал-1 › Цех № 1» — вложенные идут за своим */
function bldsByPath(){
  return cfg.buildings.map(function(b){ return {b:b, path:bldPath(b.id)}; })
    .sort(function(x, y){ return x.path.localeCompare(y.path, "ru", {numeric:true}); });
}
function bldOptions(sel, empty){
  return '<option value="">'+esc(empty)+'</option>' + bldsByPath().map(function(x){
    return '<option value="'+esc(x.b.id)+'"'+(x.b.id===sel?' selected':'')+'>'+esc(x.path)+'</option>'; }).join("");
}
function floorOptions(bid, sel){
  return '<option value="">'+(bid ? '— без этажа —' : '—')+'</option>' + (bid ? floorsOf(bid) : []).map(function(f){
    return '<option value="'+esc(f.id)+'"'+(f.id===sel?' selected':'')+'>'+esc(f.name)+'</option>'; }).join("");
}
function placesOrdered(){
  var fb = $("fPlacesBld").value, q = $("qPlaces").value.trim().toLowerCase();
  var groups = bldsByPath().map(function(x){
    var b = x.b;
    return {id:b.id, name:x.path, sub:floorsText(floorsOf(b.id).length),
            list:cfg.places.filter(function(p){ return placeBld(p) === b.id; })};
  });
  groups.push({id:"-", name:"Без здания", sub:"", list:cfg.places.filter(function(p){ return !placeBld(p); })});
  return groups.filter(function(g){ return !fb || g.id === fb; }).map(function(g){
    var fl = g.id === "-" ? [] : floorsOf(g.id).map(function(f){ return f.id; });
    /* по этажам снизу вверх, места без этажа — в конце; внутри — по номеру */
    var fi = function(p){ var i = fl.indexOf(p.floorId); return i === -1 ? fl.length : i; };
    g.list = g.list.filter(function(p){
      return !q || p.name.toLowerCase().indexOf(q) !== -1 || String(p.note || "").toLowerCase().indexOf(q) !== -1;
    }).sort(function(a, b){ return fi(a) - fi(b) || byNameNum(a, b); });
    return g;
  }).filter(function(g){ return g.list.length; });
}
function renderPlaces(){
  var keep = $("newPlacesBld").value;
  $("newPlacesBld").innerHTML = bldOptions(keep, "— без здания —");
  var keepF = $("newPlacesFloor").value;
  $("newPlacesFloor").innerHTML = floorOptions($("newPlacesBld").value, keepF);
  $("newPlacesFloor").disabled = !$("newPlacesBld").value;
  var keepB = $("fPlacesBld").value;
  $("fPlacesBld").innerHTML = '<option value="">Все здания</option>' +
    bldsByPath().map(function(x){
      return '<option value="'+esc(x.b.id)+'">'+esc(x.path)+'</option>'; }).join("") +
    '<option value="-">Без здания</option>';
  $("fPlacesBld").value = keepB && $("fPlacesBld").querySelector('option[value="'+keepB+'"]') ? keepB : "";
  /* техника по тем же правилам, что на плане: по месту в карточке или по кабинету сотрудника */
  var ok = canDict("places"), rows = [], heads = {}, st = planStats("");
  var nAt = function(id){ return st.by[id] ? st.by[id].list.length : 0; };
  placesOrdered().forEach(function(g){ heads[rows.length] = g; rows = rows.concat(g.list); });
  $("placesBody").innerHTML = rows.map(function(o, i){
    var g = heads[i], bid = placeBld(o);
    var head = g ? '<tr class="grp-row"><td colspan="7">'+esc(g.name)+' <span class="cnt">'+
      esc((g.sub ? g.sub + " · " : "") + g.list.length + " " + plural(g.list.length, "место", "места", "мест") + " · " +
          g.list.reduce(function(a, p){ return a + nAt(p.id); }, 0) + " шт")+'</span></td></tr>' : "";
    var used = nAt(o.id);
    var staff = cfg.users.filter(function(u){ return u.placeId===o.id; }).length;
    return head + '<tr data-id="'+esc(o.id)+'"><td class="num">'+(i+1)+'</td>'+
      cellText(o.name)+
      '<td><select class="js-plbld"'+(ok?'':' disabled')+'>'+bldOptions(bid, "— без здания —")+'</select></td>'+
      '<td><select class="js-plfloor"'+(ok && bid?'':' disabled')+(onPlan(o) ? ' title="Нарисовано на плане"' : '')+'>'+
        floorOptions(bid, o.floorId || "")+'</select></td>'+
      '<td>'+staff+'</td><td>'+used+'</td>'+
      acts(ok ? ['<button class="ic js-ren" title="Переименовать">✎</button>',
                 '<button class="ic btn-danger js-del" title="Удалить">✕</button>'] : [])+'</tr>';
  }).join("");
  $("placesEmpty").hidden = rows.length > 0;
  $("placesEmpty").textContent = cfg.places.length ? "Ничего не найдено." : "Места пока не заведены.";
}
/* Место переехало на другой этаж. Было нарисовано на схеме — рисуем на новом
   этаже того же размера на свободном месте, иначе просто числится на этаже. */
function placeToFloor(p, fid){
  var drawn = onPlan(p), w = p.w, h = p.h, f = fid ? byId("floors", fid) : null;
  p.floorId = f ? f.id : "";
  p.w = 0; p.h = 0;
  if(!f || !drawn) return;
  var busy = roomsOf(f.id).concat(f.marks || []), at = spotOnFloor(f, busy, w, h);
  if(at){ p.x = at.x; p.y = at.y; p.w = w; p.h = h; }
}
$("qPlaces").oninput = renderPlaces;
$("fPlacesBld").onchange = function(){
  /* выбрали здание — новое место по умолчанию заводится в нём же */
  var v = $("fPlacesBld").value;
  if(v && v !== "-"){ $("newPlacesBld").value = v; $("newPlacesFloor").value = ""; }
  renderPlaces();
};
$("newPlacesBld").onchange = function(){
  $("newPlacesFloor").innerHTML = floorOptions($("newPlacesBld").value, "");
  $("newPlacesFloor").disabled = !$("newPlacesBld").value;
};
$("placesBody").addEventListener("change", function(e){
  var t = e.target, tr = t.closest("tr"); if(!tr || !canDict("places")) return;
  var o = byId("places", tr.dataset.id); if(!o) return;
  if(t.classList.contains("js-plbld")){
    if(simpleDup("places", o.name, t.value, o.id)){
      toast(simpleDupMsg("places", t.value)); t.value = placeBld(o); return; }
    var wasDrawn = onPlan(o);
    o.buildingId = t.value || ""; o.floorId = ""; o.w = 0; o.h = 0;
    saveCfg();
    toast(o.name + " → " + (nameById("buildings", o.buildingId) || "без здания") +
          (wasDrawn ? "; с плана убрано" : "") + (o.buildingId ? " — этаж выберите в строке" : ""));
  }
  if(t.classList.contains("js-plfloor")){
    var drawn = onPlan(o);
    placeToFloor(o, t.value);
    saveCfg();
    toast(o.name + " → " + (nameById("floors", o.floorId) || "без этажа") +
          (drawn ? (onPlan(o) ? "; на схеме нового этажа — на свободном месте" : "; со схемы убрано") : ""));
  }
});

function renderSimple(key){
  var conf = SIMPLE[key];
  if(!$(key+"Body")) return;
  if(conf.building){ renderPlaces(); return; }
  if(conf.division && $("newDepartmentsDiv")){
    var keepNew = $("newDepartmentsDiv").value;
    $("newDepartmentsDiv").innerHTML = divOptions("");
    if(keepNew) $("newDepartmentsDiv").value = keepNew;
  }
  if(conf.division && $("fDepsDiv")){
    var keepF = $("fDepsDiv").value;
    $("fDepsDiv").innerHTML = '<option value="">Все подразделения</option>' +
      cfg.divisions.slice().sort(byName).map(function(v){
        return '<option value="'+esc(v.id)+'">'+esc(v.name)+'</option>'; }).join("") +
      '<option value="-">Без подразделения</option>';
    $("fDepsDiv").value = keepF && $("fDepsDiv").querySelector('option[value="'+keepF+'"]') ? keepF : "";
  }
  var rows = cfg[key], heads = null, cols = 3 + (conf.division ? 1 : 0) + (conf.userField ? 1 : 0) + 1;
  if(conf.division){
    rows = []; heads = {};
    depsOrdered().forEach(function(g){ heads[rows.length] = g; rows = rows.concat(g.list); });
  }
  $(key+"Body").innerHTML = rows.map(function(o, i){
    var head = heads && heads[i] ? '<tr class="grp-row"><td colspan="'+cols+'">'+esc(heads[i].name)+
      ' <span class="cnt">'+heads[i].list.length+'</span></td></tr>' : "";
    return head + (function(){
    var used = items.filter(function(i){ return i[conf.field]===o.id; }).length;
    var staff = conf.userField ? cfg.users.filter(function(u){ return u[conf.userField]===o.id; }).length : null;
    /* у подразделения — его вторые имена: названия из AD, слитые в него кнопкой «Объединить» */
    var al = key === "divisions" && (o.aliases||[]).length ? o.aliases : null;
    return '<tr data-id="'+esc(o.id)+'"><td class="num">'+(i+1)+'</td>'+
      (al ? '<td title="'+esc(o.name+" · также: "+al.join(", "))+'">'+esc(o.name)+
              ' <span class="chip" title="Так это подразделение называется в AD у части сотрудников">также: '+
              esc(al.join(", "))+'</span></td>'
          : cellText(o.name))+
      (conf.division ? '<td><select class="js-depdiv"'+(canDict(key)?'':' disabled')+'>'+
                       divOptions(o.divisionId||"")+'</select></td>' : '')+
      (staff===null ? '' : '<td>'+staff+'</td>')+'<td>'+used+'</td>'+
      acts(canDict(key)
        ? (key === "divisions" && cfg.divisions.length > 1
            ? ['<button class="ic js-merge" title="Объединить с другим подразделением">⇄</button>'] : []).concat(
          ['<button class="ic js-ren" title="Переименовать">✎</button>',
           '<button class="ic btn-danger js-del" title="Удалить">✕</button>'])
        : [])+'</tr>';
    })();
  }).join("");
  $(key+"Empty").hidden = rows.length > 0;
  if(conf.division) $(key+"Empty").textContent = cfg[key].length ? "Ничего не найдено." : "Отделы пока не заведены.";
}
$("qDeps").oninput = function(){ renderSimple("departments"); };
$("fDepsDiv").onchange = function(){
  /* выбрали подразделение — новый отдел по умолчанию заводится в нём же */
  var v = $("fDepsDiv").value;
  if(v && v !== "-") $("newDepartmentsDiv").value = v;
  renderSimple("departments");
};
Object.keys(SIMPLE).forEach(function(key){
  var conf = SIMPLE[key], inpId = "new"+key.charAt(0).toUpperCase()+key.slice(1);
  var add = function(){
    var n = $(inpId).value.trim();
    if(!n){ toast("Введите название"); return; }
    var dv = conf.division && $("newDepartmentsDiv") ? ($("newDepartmentsDiv").value || "") :
             conf.building ? ($("newPlacesBld").value || "") : "";
    if(simpleDup(key, n, dv)){ toast(simpleDupMsg(key, dv)); return; }
    var rec = {id:uid(key[0]), name:n};
    if(conf.division) rec.divisionId = dv;
    if(conf.building){
      rec.note = ""; rec.buildingId = dv; rec.x = 0; rec.y = 0; rec.w = 0; rec.h = 0;
      rec.floorId = dv && byId("floors", $("newPlacesFloor").value) ? $("newPlacesFloor").value : "";
    }
    cfg[key].push(rec); $(inpId).value=""; saveCfg(); toast("Добавлено");
    var card = $("add"+key.charAt(0).toUpperCase()+key.slice(1)); if(card) card.hidden = true;
  };
  document.querySelector('[data-add="'+key+'"]').onclick = add;
  /* форма добавления показывается по кнопке, а не висит постоянно */
  var showBtn = $("btnShow"+key.charAt(0).toUpperCase()+key.slice(1));
  if(showBtn) showBtn.onclick = function(){
    var card = $("add"+key.charAt(0).toUpperCase()+key.slice(1));
    card.hidden = !card.hidden;
    if(!card.hidden) $(inpId).focus();
  };
  $(inpId).addEventListener("keydown", function(e){ if(e.key==="Enter") add(); });
  /* подразделение меняется прямо в строке: отдельного окна ради одного поля не нужно */
  if(conf.division) $(key+"Body").addEventListener("change", function(e){
    if(!e.target.classList.contains("js-depdiv") || !canDict(key)) return;
    var tr = e.target.closest("tr"); if(!tr) return;
    var o = cfg[key].find(function(x){ return x.id===tr.dataset.id; }); if(!o) return;
    if(simpleDup(key, o.name, e.target.value, o.id)){
      toast(simpleDupMsg(key, e.target.value)); e.target.value = o.divisionId || ""; return; }
    o.divisionId = e.target.value || "";
    saveCfg(); toast(o.name + " → " + (nameById("divisions", o.divisionId) || "без подразделения"));
  });
  $(key+"Body").addEventListener("click", function(e){
    if(!canDict(key)) return;
    var tr = e.target.closest("tr"); if(!tr) return;
    var o = cfg[key].find(function(x){ return x.id===tr.dataset.id; }); if(!o) return;
    if(e.target.classList.contains("js-merge")){ openDivMerge(o); return; }
    if(e.target.classList.contains("js-ren")){
      var n = prompt("Новое название:", o.name); if(!n || !n.trim()) return;
      if(simpleDup(key, n, simpleGrp(key, o), o.id)){ toast(simpleDupMsg(key, simpleGrp(key, o))); return; }
      o.name = n.trim(); saveCfg(); }
    if(e.target.classList.contains("js-del")){
      var used = items.filter(function(i){ return i[conf.field]===o.id; }).length;
      if(!confirm("Удалить "+conf.title+" «"+o.name+"»?"+(used?"\nИспользуется в "+used+" позициях.":""))) return;
      cfg[key] = cfg[key].filter(function(x){ return x.id!==o.id; });
      if(conf.userField) cfg.users.forEach(function(u){ if(u[conf.userField]===o.id) u[conf.userField]=""; });
      dropSimpleRefs(key, [o.id]);
      saveCfg();
    }
  });
});

/* Удалённое подразделение / отдел — убрать и ссылки на него: иначе сохранение прислало бы отделы и списания со
   ссылкой на то, чего уже нет (сервер такие ссылки и сам обнуляет). В базе у записей ссылка обнуляется сама. */
function dropSimpleRefs(key, ids){
  var f = key==="divisions" ? ["divisionId", "division"] : key==="departments" ? ["departmentId", "department"] : null;
  if(!f) return;
  var clr = function(o, k){ if(o && ids.indexOf(o[k]) !== -1) o[k] = ""; };
  if(key==="divisions") (cfg.departments||[]).forEach(function(d){ clr(d, f[0]); });
  (cfg.writeoffs||[]).forEach(function(w){ clr(w, f[0]); });
  (cfg.buildings||[]).forEach(function(b){ clr(b, f[0]); });
  (items||[]).forEach(function(i){ clr(i, f[1]); });
}

/* ---------- массовые действия ----------
   Удалить разом; отделу — подразделение, месту — здание и этаж. Название, которое
   в новом подразделении или здании уже есть, не переносим — как и при правке в строке. */
var SIMPLE_NOUN = {divisions:["подразделение", "подразделения", "подразделений"],
                   departments:["отдел", "отдела", "отделов"], places:["место", "места", "мест"]};
Object.keys(SIMPLE).forEach(function(key){
  var conf = SIMPLE[key];
  var list = function(ids){ return ids.map(function(id){ return byId(key, id); }).filter(Boolean); };
  var move = function(ids, v, cur, set){
    var n = 0, dup = 0;
    list(ids).forEach(function(o){
      if(cur(o) === v) return;
      if(simpleDup(key, o.name, v, o.id)){ dup++; return; }
      set(o); n++;
    });
    if(n) saveCfg();
    return bulkDone(n, dup, "такое название там уже есть");
  };
  var fields = [];
  if(conf.division) fields.push({label:"Подразделение",
    options:function(){
      return [["", "— без подразделения —"]].concat(cfg.divisions.slice().sort(byName).map(function(d){ return [d.id, d.name]; }));
    },
    apply:function(ids, v){
      return move(ids, v, function(o){ return o.divisionId || ""; }, function(o){ o.divisionId = v; });
    }});
  if(conf.building){
    fields.push({label:"Здание",
      note:"Этаж у мест сбросится, нарисованные — уйдут с плана.",
      options:function(){
        return [["", "— без здания —"]].concat(bldsByPath().map(function(x){ return [x.b.id, x.path]; }));
      },
      apply:function(ids, v){
        return move(ids, v, placeBld, function(o){ o.buildingId = v; o.floorId = ""; o.w = 0; o.h = 0; });
      }});
    fields.push({label:"Этаж",
      note:"Нарисованные на плане встанут на свободное место нового этажа.",
      empty:"Этаж выбирается у мест одного здания: отберите их фильтром «Здание».",
      options:function(ids){
        var b = "", one = list(ids).every(function(o, i){ var x = placeBld(o); if(!i) b = x; return x && x === b; });
        if(!one) return [];
        return [["", "— без этажа —"]].concat(floorsOf(b).map(function(f){ return [f.id, f.name]; }));
      },
      apply:function(ids, v){
        var n = 0;
        list(ids).forEach(function(o){ if((o.floorId || "") !== v){ placeToFloor(o, v); n++; } });
        if(n) saveCfg();
        return bulkDone(n, 0);
      }});
  }
  bulkList(key+"Body", {
    attr:"id", noun:SIMPLE_NOUN[key],
    can:function(){ return canDict(key); },
    del:function(ids, done){
      var used = items.filter(function(i){ return ids.indexOf(i[conf.field]) !== -1; }).length;
      var staff = cfg.users.filter(function(u){ return ids.indexOf(u[conf.userField]) !== -1; }).length;
      if(!confirm("Удалить: "+bulkNoun(BULK[key+"Body"], ids.length)+"?"+
        (used ? "\nИспользуются в "+used+" позициях." : "")+
        (staff ? "\nУ сотрудников ("+staff+") это поле очистится." : ""))) return;
      cfg[key] = cfg[key].filter(function(x){ return ids.indexOf(x.id) === -1; });
      cfg.users.forEach(function(u){ if(ids.indexOf(u[conf.userField]) !== -1) u[conf.userField] = ""; });
      dropSimpleRefs(key, ids);
      saveCfg(); toast("Удалено: "+ids.length); done();
    },
    fields:fields
  });
});

/* ---------- «Объединить с…»: одно подразделение под разными названиями ----------
   В AD поле «Организация» пишут по-разному («Рудник Северный», «Рудник "Северный"», «Компания» у части
   людей площадки) — каждое название становилось своим подразделением. Объединяем на сервере: сотрудники,
   техника, отделы, здания и списания переходят к выбранному, а название остаётся у него вторым именем —
   следующая загрузка из AD с ним попадёт сюда же. Одинаковые с точностью до кавычек сервер сливает сам. */
var divMergeFrom = null;
function openDivMerge(o){
  divMergeFrom = o;
  var cnt = function(id){
    return cfg.users.filter(function(u){ return u.divisionId===id; }).length + " сотр., " +
           items.filter(function(i){ return i.division===id; }).length + " поз.";
  };
  $("dm_from").textContent = o.name + " (" + cnt(o.id) + ")";
  $("dm_into").innerHTML = cfg.divisions.filter(function(d){ return d.id !== o.id; }).sort(byName)
    .map(function(d){ return '<option value="'+esc(d.id)+'">'+esc(d.name)+' — '+esc(cnt(d.id))+'</option>'; }).join("");
  $("dm_err").textContent = "";
  $("dlgDivMerge").showModal();
}
$("btnDmCancel").onclick = function(){ $("dlgDivMerge").close(); };
$("btnDmOk").onclick = function(){
  var o = divMergeFrom, into = $("dm_into").value; if(!o || !into) return;
  $("btnDmOk").disabled = true;
  api("/api/divisions/merge", {fromId:o.id, intoId:into}).then(function(j){
    $("dlgDivMerge").close();
    toast("«" + j.from + "» объединено с «" + j.into + "»");
    return loadState();
  }).catch(function(e){
    $("dm_err").textContent = "Не объединено" + (e && e.message ? " — " + e.message : apiWhy(e));
  }).then(function(){ $("btnDmOk").disabled = false; });
};
