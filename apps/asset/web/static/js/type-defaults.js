/* Типовые значения характеристик наименования: один раз выбрали и сохранили — в новой записи с этим
   наименованием они подставляются сами, отличия правят прямо в карточке.
   Задают в «Наименованиях» (★) или из карточки («★ Запомнить для наименования»).
   Хранится у наименования (item_type.spec_defaults) и пишется своим запросом /api/types/<id>/defaults, а не
   общим saveCfg: вкладка, открытая раньше, не затрёт чужие. Часть страницы «Athena». */
"use strict";

/* у каждой единицы своё — в типовые не берём: адреса, учётка и ПК из AD, «не повторяется» */
function specOwn(sp){ return !!(sp.uniq || AD_KIND[sp.kind] || sp.kind === "ip" || sp.kind === "mac"); }
function defSpecsOf(typeId){ return specsOf(typeId).filter(function(sp){ return !specOwn(sp); }); }
/* то, что сейчас можно подставить: характеристику могли удалить, отключить у типа, убрать вариант из списка */
function typeDefs(typeId){
  var t = byId("types", typeId), d = (t && t.specDefaults) || {}, out = {specs:{}, none:{}, count:0};
  if(!t) return out;
  var by = {};
  defSpecsOf(typeId).forEach(function(sp){ by[sp.id] = sp; });
  Object.keys(d.specs || {}).forEach(function(k){
    var sp = by[k.split("#")[0]], v = d.specs[k];
    if(!sp || !v || (k.indexOf("#") !== -1 && !sp.multi)) return;
    if(sp.kind === "list" && (sp.options||[]).indexOf(v) === -1) return;
    out.specs[k] = v; out.count++;
  });
  Object.keys(d.none || {}).forEach(function(k){
    if(by[k] && by[k].opt && !out.specs[k]){ out.none[k] = true; out.count++; }
  });
  return out;
}

/* ---------- подстановка в карточку новой записи ---------- */
var autoSpecs = {}, autoNone = {};   /* что подставили сами: сменили наименование, а это не трогали — заменим */
function resetTypeDefs(){ autoSpecs = {}; autoNone = {}; typeDefsUi(0); }
/* cur, none — введённое в карточке; дополняем их типовыми. Вписанное руками не трогаем, у заведённых записей
   ничего не подставляем */
function applyTypeDefs(typeId, cur, none){
  if(editingId){ typeDefsUi(0); return; }
  Object.keys(autoSpecs).forEach(function(k){ if(cur[k] === autoSpecs[k]) delete cur[k]; });
  Object.keys(autoNone).forEach(function(k){ delete none[k]; });
  autoSpecs = {}; autoNone = {};
  var d = typeDefs(typeId), n = 0;
  Object.keys(d.specs).forEach(function(k){
    if(cur[k] || none[k]) return;
    cur[k] = autoSpecs[k] = d.specs[k]; n++;
  });
  Object.keys(d.none).forEach(function(k){
    if(cur[k] || none[k]) return;
    none[k] = autoNone[k] = true; n++;
  });
  typeDefsUi(n);
}
function typeDefsUi(n){
  var t = $("f_type").value;
  $("typeDefNote").hidden = !n;
  $("typeDefNote").textContent = n ? "Подставлены типовые значения наименования: " + n + ". Измените, если у этой единицы что-то другое." : "";
  $("btnTypeDef").hidden = !t || !cardEditable || !defSpecsOf(t).length;
}

/* ---------- окно «Типовые значения» ---------- */
var tdType = "", tdVals = {}, tdNone = {};
function openTypeDefs(typeId, vals, none){
  var t = byId("types", typeId); if(!t) return;
  var d = typeDefs(typeId);
  tdType = typeId; tdVals = d.specs; tdNone = d.none;
  /* из карточки: её значения — поверх сохранённых раньше */
  var can = {}; defSpecsOf(typeId).forEach(function(sp){ can[sp.id] = sp; });
  var given = Object.keys(vals || {}).filter(function(k){ return can[k.split("#")[0]] && vals[k]; });
  given.forEach(function(k){   /* прежние строки этой характеристики (вторая планка…) не подмешиваем */
    var id = k.split("#")[0];
    Object.keys(tdVals).forEach(function(x){ if(x.split("#")[0] === id) delete tdVals[x]; });
    delete tdNone[id];
  });
  given.forEach(function(k){ tdVals[k] = vals[k]; });
  Object.keys(none || {}).forEach(function(k){ if(can[k]){ tdNone[k] = true; delete tdVals[k]; } });
  $("tdTitle").textContent = "Типовые значения: " + t.name;
  var own = specsOf(typeId).filter(specOwn).map(function(sp){ return sp.name; });
  $("tdOwn").hidden = !own.length;
  $("tdOwn").textContent = own.length ? "У каждой единицы свои, здесь не задаются: " + own.join(", ") + "." : "";
  $("tdErr").textContent = "";
  tdRender();
  $("dlgTypeDefs").showModal();
}
function tdKeys(sp){
  if(!sp.multi) return [sp.id];
  var ks = [sp.id];
  for(var n = 2; n <= 40; n++) if(tdVals[slotKey(sp.id, n)] !== undefined) ks.push(slotKey(sp.id, n));
  return ks;
}
function tdRender(){
  var list = defSpecsOf(tdType);
  $("btnTdSave").hidden = $("btnTdClear").hidden = !list.length;
  $("tdFields").innerHTML = !list.length
    ? '<div class="note">У этого наименования нет характеристик, которые можно запомнить. Заведите их на вкладке «Характеристики».</div>'
    : list.map(function(sp){
        var ks = tdKeys(sp);
        return ks.map(function(k, i){
          var v = tdVals[k] || "", off = !!tdNone[k], dis = off ? " disabled" : "", inp;
          if(sp.kind === "list"){
            var os = sp.options || [];
            inp = '<select data-td="'+esc(k)+'"'+dis+'><option value=""></option>'+
              (v && os.indexOf(v) === -1 ? '<option value="'+esc(v)+'" selected>'+esc(v)+' (нет в списке)</option>' : '')+
              os.map(function(o){ return '<option'+(o===v?' selected':'')+'>'+esc(o)+'</option>'; }).join("")+'</select>';
          } else {
            inp = '<input type="'+(sp.kind==="number" ? "number\" step=\"any" : sp.kind==="date" ? "date" : "text")+
              '" data-td="'+esc(k)+'"'+dis+' value="'+esc(v)+'">';
          }
          var lbl = '<label>'+esc(slotLabel(sp, slotNum(k)))+(sp.unit ? ', '+esc(sp.unit) : '')+'</label>';
          var more = sp.multi && i === ks.length - 1
            ? '<button type="button" class="spec-add js-tdadd" data-s="'+esc(sp.id)+'">+ ещё</button>' : '';
          return '<div class="field"><div class="spec-head">'+lbl+more+'</div>'+inp+
            (sp.opt && k === sp.id ? '<label class="chk"><input type="checkbox" data-tdnone="'+esc(k)+'"'+(off?' checked':'')+
              '> нет значения (не используется)</label>' : '')+'</div>';
        }).join("");
      }).join("");
}
function tdRead(){
  $("tdFields").querySelectorAll("[data-td]").forEach(function(el){ tdVals[el.dataset.td] = el.value.trim(); });
}
$("tdFields").addEventListener("click", function(e){
  var b = e.target.closest(".js-tdadd"); if(!b) return;
  tdRead();
  var n = 2; while(tdVals[slotKey(b.dataset.s, n)] !== undefined) n++;
  if(n > 40) return;
  tdVals[slotKey(b.dataset.s, n)] = "";
  tdRender();
});
$("tdFields").addEventListener("change", function(e){
  var k = e.target.dataset.tdnone; if(!k) return;
  tdRead();
  if(e.target.checked){ tdNone[k] = true; tdVals[k] = ""; } else delete tdNone[k];
  tdRender();
});
/* запись на сервер; t.specDefaults — сразу, чтобы следующая карточка уже подставляла */
function saveTypeDefs(typeId, d){
  return api("/api/types/" + encodeURIComponent(typeId) + "/defaults", d).then(function(r){
    var t = byId("types", typeId); if(t) t.specDefaults = r.defaults;
    renderTypes();
  });
}
/* вариант списка переименовали (reg-dicts.js dlgOpts) — и в типовых значениях */
function renameTypeDefs(specId, renames){
  cfg.types.forEach(function(t){
    var d = t.specDefaults || {}, hit = false, specs = Object.assign({}, d.specs || {});
    Object.keys(specs).forEach(function(k){
      var nv = k.split("#")[0] === specId ? renames[specs[k]] : undefined;
      if(nv !== undefined){ specs[k] = nv; hit = true; }
    });
    if(hit) saveTypeDefs(t.id, {specs: specs, none: d.none || {}}).catch(apiError);
  });
}
function tdSave(d, msg){
  $("btnTdSave").disabled = $("btnTdClear").disabled = true;
  saveTypeDefs(tdType, d).then(function(){ $("dlgTypeDefs").close(); toast(msg); })
    .catch(function(e){ if(!(e && e.auth)) $("tdErr").textContent = "Не сохранено" + apiWhy(e); })
    .then(function(){ $("btnTdSave").disabled = $("btnTdClear").disabled = false; });
}
$("btnTdSave").onclick = function(){
  tdRead();
  var specs = {}, n = 0;
  defSpecsOf(tdType).forEach(function(sp){
    /* строки подряд: вторую оставили пустой — третья становится второй */
    var i = 0;
    tdKeys(sp).forEach(function(k){
      if(!tdVals[k] || tdNone[sp.id]) return;
      i++; specs[slotKey(sp.id, i)] = tdVals[k]; n++;
    });
  });
  tdSave({specs: specs, none: tdNone},
         n || Object.keys(tdNone).length ? "Сохранено — подставится в новые записи" : "Типовых значений больше нет");
};
$("btnTdClear").onclick = function(){
  if(!confirm("Убрать типовые значения у этого наименования?\nУже заведённые записи не изменятся.")) return;
  tdSave({specs: {}, none: {}}, "Типовые значения убраны");
};
$("btnTdCancel").onclick = function(){ $("dlgTypeDefs").close(); };
$("btnTypeDef").onclick = function(){ openTypeDefs($("f_type").value, slotValues(), currentNone()); };
