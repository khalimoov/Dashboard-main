/* Справочники раздела: категории, подкатегории, типы, модели, характеристики, наборы.
   Часть страницы «Athena-отдела»; порядок файлов задан в web/index.html. */
"use strict";

/* ================== категории ================== */
function acts(list){ return '<td class="act">'+list.join("")+'</td>'; }
/* Раздел открыт только на просмотр (#v-reg.ro): в таблицах категорий, подкатегорий,
   типов, характеристик и наборов ничего не нажимается — клики и смену значений
   гасим до обработчиков. Выбор, что смотреть (уровень характеристик, набор), работает. */
["click", "change"].forEach(function(ev){
  $("v-reg").addEventListener(ev, function(e){
    if(!$("v-reg").classList.contains("ro") || !e.target.closest(".reg-dict")) return;
    if(e.target.closest("#specScope, #presetSel")) return;
    if(!e.target.closest("tbody, .edit-only, button, input, select")) return;
    e.stopPropagation(); e.preventDefault();
  }, true);
});
function renderCategories(){
  $("categoriesBody").innerHTML = regCats().map(function(c, i){
    var tIds = typesOf(c.id).map(function(t){ return t.id; });
    var used = regItems().filter(function(i){ return tIds.indexOf(i.type)!==-1; }).length;
    return '<tr data-id="'+esc(c.id)+'"><td class="num">'+(i+1)+'</td>'+cellText(c.name)+
      '<td>'+subsOf(c.id).length+'</td><td>'+tIds.length+'</td><td>'+used+'</td>'+
      acts(['<button class="ic js-ren" title="Переименовать">✎</button>',
            '<button class="ic btn-danger js-del" title="Удалить">✕</button>'])+'</tr>';
  }).join("");
  $("categoriesEmpty").hidden = regCats().length > 0;
}
function addCategory(){
  var el = $("newCategories"), n = el.value.trim();
  if(!n){ toast("Введите название категории"); return; }
  if(regCats().some(function(c){ return c.name.toLowerCase()===n.toLowerCase(); })){ toast("Такая категория уже есть"); return; }
  cfg.categories.push({id:uid("c"), name:n, registryId:curReg}); el.value=""; saveCfg(); toast("Категория добавлена");
}
document.querySelector('[data-add="categories"]').onclick = addCategory;
$("newCategories").addEventListener("keydown", function(e){ if(e.key==="Enter") addCategory(); });
$("categoriesBody").addEventListener("click", function(e){
  var tr = e.target.closest("tr"); if(!tr) return;
  var c = byId("categories", tr.dataset.id); if(!c) return;
  if(e.target.classList.contains("js-ren")){ var n=prompt("Новое название категории:", c.name); if(!n) return; c.name=n.trim(); saveCfg(); }
  if(e.target.classList.contains("js-del")){
    var cnt = typesOf(c.id).length, sub = subsOf(c.id).length;
    if(!confirm("Удалить категорию «"+c.name+"»?"+
        (sub?"\nПодкатегорий внутри: "+sub+" — они останутся, но без категории.":"")+
        (cnt?"\nУ "+cnt+" типов категория станет пустой (сами типы останутся).":""))) return;
    cfg.categories = cfg.categories.filter(function(x){ return x.id!==c.id; });
    cfg.ipPools.forEach(function(x){ if(x.categoryId===c.id) x.categoryId=""; });
    cfg.subcategories.forEach(function(g){ if(g.categoryId===c.id) g.categoryId=""; });
    cfg.types.forEach(function(t){ if(t.categoryId===c.id) t.categoryId=""; });
    saveCfg();
  }
});

/* ================== подкатегории ================== */
function catOptions(sel, empty){
  return '<option value="">'+esc(empty)+'</option>' + regCats().map(function(c){
    return '<option value="'+esc(c.id)+'"'+(c.id===sel?' selected':'')+'>'+esc(c.name)+'</option>'; }).join("");
}
function subOptions(catId, sel, empty){
  return '<option value="">'+esc(empty)+'</option>' + subsOf(catId).map(function(g){
    return '<option value="'+esc(g.id)+'"'+(g.id===sel?' selected':'')+'>'+esc(g.name)+'</option>'; }).join("");
}
function renderSubcategories(){
  var prev = $("newSubCat").value;
  $("newSubCat").innerHTML = catOptions("", regCats().length ? "— без категории —" : "— категории не заведены —");
  if(prev) $("newSubCat").value = prev;
  var sorted = regSubs().slice().sort(function(a,b){
    var ka=(nameById("categories",a.categoryId)+"|"+a.name).toLowerCase(),
        kb=(nameById("categories",b.categoryId)+"|"+b.name).toLowerCase();
    return ka<kb?-1:ka>kb?1:0;
  });
  $("subcategoriesBody").innerHTML = sorted.map(function(g, i){
    var tIds = regTypes().filter(function(t){ return (t.subcategoryId||"")===g.id; }).map(function(t){ return t.id; });
    var used = regItems().filter(function(i){ return tIds.indexOf(i.type)!==-1; }).length;
    return '<tr data-g="'+esc(g.id)+'"><td class="num">'+(i+1)+'</td>'+cellText(g.name)+
      '<td><select class="js-cat">'+catOptions(g.categoryId||"", "— без категории —")+'</select></td>'+
      '<td>'+subSpecs(g.id).length+'</td><td>'+tIds.length+'</td><td>'+used+'</td>'+
      acts(['<button class="ic js-ren" title="Переименовать">✎</button>',
            '<button class="ic js-spec" title="Стандартные характеристики">≡</button>',
            '<button class="ic btn-danger js-del" title="Удалить">✕</button>'])+'</tr>';
  }).join("");
  $("subcategoriesEmpty").hidden = regSubs().length > 0;
}
function addSubcategory(){
  var el = $("newSubcategories"), nm = el.value.trim(), cid = $("newSubCat").value;
  if(!nm){ toast("Введите название подкатегории"); return; }
  if(regSubs().some(function(g){ return g.name.toLowerCase()===nm.toLowerCase() && (g.categoryId||"")===cid; })){
    toast("Такая подкатегория уже есть в этой категории"); return; }
  cfg.subcategories.push({id:uid("g"), name:nm, categoryId:cid, registryId:curReg});
  el.value=""; saveCfg(); toast("Подкатегория добавлена");
}
$("btnAddSub").onclick = addSubcategory;
$("newSubcategories").addEventListener("keydown", function(e){ if(e.key==="Enter") addSubcategory(); });
$("subcategoriesBody").addEventListener("change", function(e){
  if(!e.target.classList.contains("js-cat")) return;
  var g = byId("subcategories", e.target.closest("tr").dataset.g); if(!g) return;
  g.categoryId = e.target.value;
  cfg.types.forEach(function(t){ if(t.subcategoryId===g.id) t.categoryId = g.categoryId; });
  saveCfg();
});
$("subcategoriesBody").addEventListener("click", function(e){
  var tr = e.target.closest("tr"); if(!tr) return;
  var g = byId("subcategories", tr.dataset.g); if(!g) return;
  if(e.target.classList.contains("js-ren")){ var nm=prompt("Новое название подкатегории:", g.name); if(!nm) return; g.name=nm.trim(); saveCfg(); }
  if(e.target.classList.contains("js-spec")){ curSpecScope="sub:"+g.id; goTab("specs"); renderSpecs(); }
  if(e.target.classList.contains("js-del")){
    var tCnt = regTypes().filter(function(t){ return (t.subcategoryId||"")===g.id; }).length,
        sCnt = subSpecs(g.id).length;
    if(!confirm("Удалить подкатегорию «"+g.name+"»?"+
        (sCnt?"\nБудут удалены её стандартные характеристики: "+sCnt+".":"")+
        (tCnt?"\nНаименований внутри: "+tCnt+" — они останутся, но потеряют стандартные характеристики.":""))) return;
    cfg.types.forEach(function(t){ if(t.subcategoryId===g.id){ t.categoryId = t.categoryId || g.categoryId || ""; t.subcategoryId=""; } });
    cfg.specs = cfg.specs.filter(function(x){ return x.subcategoryId!==g.id; });
    cfg.subcategories = cfg.subcategories.filter(function(x){ return x.id!==g.id; });
    if(curSpecScope==="sub:"+g.id) curSpecScope="";
    saveCfg();
  }
});

/* ================== типы ================== */
function renderTypes(){
  var pc = $("newTypeCat").value, pg = $("newTypeSub").value;
  $("newTypeCat").innerHTML = catOptions("", regCats().length ? "— без категории —" : "— категории не заведены —");
  if(pc) $("newTypeCat").value = pc;
  $("newTypeSub").innerHTML = subOptions($("newTypeCat").value, "", "— без подкатегории —");
  if(pg && subsOf($("newTypeCat").value).some(function(g){ return g.id===pg; })) $("newTypeSub").value = pg;
  var sorted = regTypes().slice().sort(function(a,b){
    var ka=(nameById("categories",catOfType(a.id))+"|"+nameById("subcategories",a.subcategoryId)+"|"+a.name).toLowerCase(),
        kb=(nameById("categories",catOfType(b.id))+"|"+nameById("subcategories",b.subcategoryId)+"|"+b.name).toLowerCase();
    return ka<kb?-1:ka>kb?1:0;
  });
  $("typesBody").innerHTML = sorted.map(function(t, i){
    var used = regItems().filter(function(i){return i.type===t.id;}).length, cid = catOfType(t.id);
    var std = t.subcategoryId ? subSpecs(t.subcategoryId).length : 0, own = ownSpecs(t.id).length, defs = typeDefs(t.id).count;
    return '<tr data-t="'+esc(t.id)+'"><td class="num">'+(i+1)+'</td>'+cellText(t.name)+
      '<td><select class="js-cat">'+catOptions(cid, "— без категории —")+'</select></td>'+
      '<td><select class="js-sub">'+subOptions(cid, t.subcategoryId||"", "— без подкатегории —")+'</select></td>'+
      '<td>'+(std+own)+(std?' <span class="chip">станд. '+std+'</span>':'')+'</td><td>'+used+'</td>'+
      acts(['<button class="ic js-defs" title="Типовые значения характеристик: '+(defs ? 'задано '+defs+', подставляются в новую запись" style="color:var(--accent)">★' : 'не заданы">☆')+'</button>',
            '<button class="ic js-ren" title="Переименовать">✎</button>',
            '<button class="ic js-spec" title="Характеристики типа">≡</button>',
            '<button class="ic btn-danger js-del" title="Удалить">✕</button>'])+'</tr>';
  }).join("");
  $("typesEmpty").hidden = regTypes().length > 0;
}
/* ================== модели ==================
   Модель — справочник раздела, как и тип, но отдельный: в карточке она идёт
   перед типом. Фото хранится на сервере и в состояние не попадает. */
/* Область применения модели: «раздел + категория + подкатегория». Областей
   может быть несколько; у старых моделей их нет — тогда считаем, что модель
   годится всему своему разделу. Категория и подкатегория необязательны:
   пустая означает «любая». */
function modelScopes(m){
  var sc = (m.scopes || []).filter(function(x){ return x.registryId; });
  return sc.length ? sc : [{registryId: rid(m), categoryId:"", subcategoryId:""}];
}
function modelFits(m, regId, catId, subId){
  return modelScopes(m).some(function(x){
    if((x.registryId||"") !== regId) return false;
    /* сужение учитываем только когда есть с чем сравнивать: пока категория
       в карточке не выбрана, прятать модель рано */
    if(x.categoryId && catId && x.categoryId !== catId) return false;
    if(x.subcategoryId && subId && x.subcategoryId !== subId) return false;
    return true;
  });
}
function regModels(id){
  id = id || curReg;
  return cfg.models.filter(function(m){ return modelFits(m, id, "", ""); });
}
function cardModels(){
  return cfg.models.filter(function(m){
    return modelFits(m, curReg, $("f_cat").value || "", $("f_sub").value || "");
  });
}
function modelName(id){ return nameById("models", id); }
var editingModel = null;
function renderModels(){
  if(!$("modelsBody")) return;
  var keepReg = $("newModelReg").value;
  $("newModelReg").innerHTML = assetRegs().map(function(r){
    return '<option value="'+esc(r.id)+'">'+esc(r.name)+'</option>'; }).join("");
  if(keepReg) $("newModelReg").value = keepReg;
  var list = cfg.models.slice().sort(function(a,b){
    var ka = (nameById("registries", rid(a)) + "|" + a.name).toLowerCase(), kb = (nameById("registries", rid(b)) + "|" + b.name).toLowerCase();
    return ka<kb?-1:ka>kb?1:0; });
  var mayEdit = canDict("models");
  $("modelsBody").innerHTML = list.map(function(m, i){
    var used = items.filter(function(x){ return x.model===m.id; }).length;
    var pic = m.hasPhoto
      ? '<img class="mthumb js-thumb" data-m="'+esc(m.id)+'" src="'+APP_BASE+'/api/models/'+encodeURIComponent(m.id)+'/photo?v='+Date.now()+'" alt="" title="">'
      : '<div class="mthumb-none" title="фото нет">▣</div>';
    return '<tr data-m="'+esc(m.id)+'"><td class="num">'+(i+1)+'</td><td>'+pic+'</td>'+
      '<td class="pick js-open" title="Показать оборудование этой модели">'+esc(m.name)+'</td>'+
      cellText(nameById("registries", rid(m))||"—") +
      cellText(m.note||"")+'<td class="pick js-open">'+used+'</td>'+
      acts(mayEdit
        ? ['<button class="ic js-edit" title="Изменить, фото">✎</button>',
           '<button class="ic btn-danger js-del"'+(used?' disabled title="Модель используется"':' title="Удалить"')+'>✕</button>']
        : [])+'</tr>';
  }).join("");
  $("modelsEmpty").hidden = list.length > 0;
}
$("btnAddModel").onclick = function(){
  var n = $("newModel").value.trim(), rg = $("newModelReg").value;
  if(!rg){ toast("Выберите раздел учёта"); return; }
  if(!n){ toast("Введите название модели"); return; }
  if(regModels(rg).some(function(m){ return m.name.toLowerCase()===n.toLowerCase(); })){ toast("Такая модель уже есть в этом разделе"); return; }
  cfg.models.push({id:uid("mdl"), name:n, note:$("newModelNote").value.trim(), registryId:rg, hasPhoto:false});
  $("newModel").value=""; $("newModelNote").value="";
  $("addModel").hidden = true;
  saveCfg(); toast("Модель добавлена");
};
$("btnShowModel").onclick = function(){
  $("addModel").hidden = !$("addModel").hidden;
  if(!$("addModel").hidden) $("newModel").focus();
};
$("newModel").addEventListener("keydown", function(e){ if(e.key==="Enter") $("btnAddModel").click(); });
$("modelsBody").addEventListener("click", function(e){
  var tr = e.target.closest("tr[data-m]"); if(!tr) return;
  var m = byId("models", tr.dataset.m); if(!m) return;
  if(e.target.closest(".js-del") && canDict("models")){
    if(!confirm("Удалить модель «"+m.name+"»?")) return;
    cfg.models = cfg.models.filter(function(x){ return x.id!==m.id; });
    saveCfg(); toast("Удалено"); return;
  }
  if(e.target.closest(".js-edit") && canDict("models")){ openModel(m); return; }
  if(e.target.closest(".js-open") || e.target.closest(".js-thumb")){ openModelItems(m); }
});
/* наведение на миниатюру — фото побольше рядом с курсором */
(function(){
  var pop = $("photoPop"), img = $("photoPopImg");
  function move(e){
    var w = pop.offsetWidth || 380, h = pop.offsetHeight || 380;
    var x = e.clientX + 18, y = e.clientY + 18;
    if(x + w > window.innerWidth - 8) x = e.clientX - w - 18;
    if(y + h > window.innerHeight - 8) y = Math.max(8, window.innerHeight - h - 8);
    pop.style.left = x + "px"; pop.style.top = y + "px";
  }
  $("modelsBody").addEventListener("mouseover", function(e){
    var t = e.target.closest(".js-thumb"); if(!t) return;
    img.src = t.src; pop.hidden = false; move(e);
  });
  $("modelsBody").addEventListener("mousemove", function(e){
    if(!pop.hidden && e.target.closest(".js-thumb")) move(e);
  });
  $("modelsBody").addEventListener("mouseout", function(e){
    if(e.target.closest(".js-thumb")) pop.hidden = true;
  });
})();
/* карточка модели: фото, сведения и всё оборудование этой модели */
var curModelItems = null;
function openModelItems(m){
  curModelItems = m.id;
  $("dlgMiTitle").textContent = "Модель: " + m.name;
  $("mi_photo").hidden = !m.hasPhoto;
  if(m.hasPhoto) $("mi_photo").src = APP_BASE+"/api/models/"+encodeURIComponent(m.id)+"/photo?v="+Date.now();
  var list = items.filter(function(x){ return x.model===m.id; });
  var kv = function(k, v){ return '<div><span>'+esc(k)+'</span><b>'+esc(v||"—")+'</b></div>'; };
  $("mi_kv").innerHTML = kv("Раздел", nameById("registries", rid(m))) + kv("Примечание", m.note) +
    kv("Единиц", String(list.length)) +
    kv("В эксплуатации", String(list.filter(function(x){ return x.status===ST_USE; }).length)) +
    kv("На складе", String(list.filter(function(x){ return x.status===ST_STOCK; }).length));
  $("mi_count").textContent = list.length ? "всего: " + list.length : "";
  $("mi_items").innerHTML = miniTable(
    ["Инв. номер","Наименование","Статус","Ответственный","Склад","Подразделение"],
    list.map(function(x){
      var h = holderOf(x), who = h.kind==="place" ? "⌖ " + (h.placeName||"") : h.kind==="item" ? (h.root ? ownerName(h.root.owner) : "") + (h.parent ? " (за инв. " + (h.parent.inv||"—") + ")" : "") : ownerName(x.owner);
      return [x.inv||"", typeName(x.type)||"", x.status||"", who, whCode(x.warehouse)||"", nameById("divisions", (h.kind==="item" && h.root) ? h.root.division : x.division)||""];
    }),
    "Оборудования этой модели пока нет.", list.map(function(x){ return x.id; }));
  $("btnMiEdit").hidden = !canDict("models");
  $("dlgModelItems").showModal();
}
$("mi_items").addEventListener("click", function(e){
  var tr = e.target.closest("tr[data-open]"); if(!tr) return;
  var it = items.find(function(x){ return x.id===tr.dataset.open; }); if(!it) return;
  $("dlgModelItems").close();
  if(rid(it) !== curReg) openReg(rid(it), "items");
  openDlg(it);
});
$("btnMiClose").onclick = function(){ $("dlgModelItems").close(); };
$("btnMiEdit").onclick = function(){
  var m = byId("models", curModelItems); $("dlgModelItems").close(); if(m) openModel(m); };
$("btnMiList").onclick = function(){
  var m = byId("models", curModelItems); $("dlgModelItems").close(); if(!m) return;
  openReg(rid(m), "items");
  $("fModel").value = m.id; markFilters(); renderItems();
};
var msDraft = [];
function msRender(){
  /* только разделы техники: у материала модель не своя, он берёт её из железа */
  var regs = assetRegs();
  $("msBody").innerHTML = msDraft.map(function(x, i){
    var cats = cfg.categories.filter(function(c){ return (c.registryId||"") === x.registryId; });
    var subs = cfg.subcategories.filter(function(g){
      return (g.registryId||"") === x.registryId &&
             (!x.categoryId || (g.categoryId||"") === x.categoryId); });
    var pick = function(cls, list, sel, empty){
      return '<select class="'+cls+'"><option value="">'+esc(empty)+'</option>' +
        list.map(function(o){
          return '<option value="'+esc(o.id)+'"'+(o.id===sel?' selected':'')+'>'+esc(o.name)+'</option>';
        }).join("") + '</select>';
    };
    return '<tr data-s="'+i+'"><td class="num">'+(i+1)+'</td>'+
      '<td>'+pick("js-msreg", regs, x.registryId, "— выберите —")+'</td>'+
      '<td>'+pick("js-mscat", cats, x.categoryId, "любая")+'</td>'+
      '<td>'+pick("js-mssub", subs, x.subcategoryId, "любая")+'</td>'+
      '<td class="act"><button class="ic btn-danger js-msdel" title="Убрать область">✕</button></td></tr>';
  }).join("");
  $("msEmpty").hidden = msDraft.length > 0;
}
function msRead(){
  var out = [];
  document.querySelectorAll("#msBody tr").forEach(function(tr){
    out.push({id: msDraft[parseInt(tr.dataset.s, 10)] && msDraft[parseInt(tr.dataset.s, 10)].id || "",
              registryId: tr.querySelector(".js-msreg").value,
              categoryId: tr.querySelector(".js-mscat").value,
              subcategoryId: tr.querySelector(".js-mssub").value});
  });
  return out;
}
$("btnMsAdd").onclick = function(){
  msDraft = msRead();
  msDraft.push({id:"", registryId: rid(byId("models", editingModel) || {}) || curReg,
                categoryId:"", subcategoryId:""});
  msRender();
};
$("msBody").addEventListener("click", function(e){
  if(!e.target.classList.contains("js-msdel")) return;
  var i = parseInt(e.target.closest("tr").dataset.s, 10);
  msDraft = msRead(); msDraft.splice(i, 1); msRender();
});
$("msBody").addEventListener("change", function(e){
  /* сменили раздел или категорию — списки ниже надо пересобрать */
  var i = parseInt(e.target.closest("tr").dataset.s, 10);
  msDraft = msRead();
  if(e.target.classList.contains("js-msreg")){
    msDraft[i].categoryId = ""; msDraft[i].subcategoryId = "";
  } else if(e.target.classList.contains("js-mscat")){
    msDraft[i].subcategoryId = "";
  }
  msRender();
});

function openModel(m){
  editingModel = m.id;
  msDraft = modelScopes(m).map(function(x){
    return {id:x.id||"", registryId:x.registryId||"",
            categoryId:x.categoryId||"", subcategoryId:x.subcategoryId||""};
  });
  msRender();
  $("dlgModelTitle").textContent = "Модель: " + m.name;
  $("m_name").value = m.name; $("m_note").value = m.note||""; $("m_file").value = "";
  $("m_err").textContent = "";
  $("m_photoWrap").hidden = !m.hasPhoto;
  if(m.hasPhoto) $("m_preview").src = APP_BASE+"/api/models/"+encodeURIComponent(m.id)+"/photo?v="+Date.now();
  $("btnModelDel").hidden = items.some(function(x){ return x.model===m.id; });
  $("dlgModel").showModal();
}
$("btnModelCancel").onclick = function(){ $("dlgModel").close(); };
$("btnModelDel").onclick = function(){
  var m = byId("models", editingModel); if(!m) return;
  if(!confirm("Удалить модель «"+m.name+"»?")) return;
  cfg.models = cfg.models.filter(function(x){ return x.id!==m.id; });
  $("dlgModel").close(); saveCfg(); toast("Удалено");
};
$("btnModelPhotoDel").onclick = function(){
  var m = byId("models", editingModel); if(!m) return;
  api("/api/models/"+encodeURIComponent(m.id)+"/photo/delete", {})
    .then(function(){ m.hasPhoto = false; $("m_photoWrap").hidden = true; renderModels(); toast("Фото убрано"); })
    .catch(apiError);
};
$("btnModelSave").onclick = function(){
  var m = byId("models", editingModel); if(!m) return;
  var n = $("m_name").value.trim();
  if(!n){ $("m_err").textContent = "Введите название"; return; }
  if(regModels(rid(m)).some(function(x){ return x.id!==m.id && x.name.toLowerCase()===n.toLowerCase(); })){
    $("m_err").textContent = "Такая модель уже есть"; return; }
  m.name = n; m.note = $("m_note").value.trim();
  m.scopes = msRead().filter(function(x){ return x.registryId; });
  /* раздел самой модели держим первым из областей: по нему она попадает
     в выборку состояния, и без него сервер её просто не отдаст */
  if(m.scopes.length) m.registryId = m.scopes[0].registryId;
  var f = $("m_file").files && $("m_file").files[0];
  var p = saveCfg();
  if(f){
    var fd = new FormData(); fd.append("file", f);
    p = p.then(function(){
      return fetch(APP_BASE+"/api/models/"+encodeURIComponent(m.id)+"/photo", {method:"POST", body:fd, credentials:"same-origin"})
        .then(function(r){ return r.json().catch(function(){ return {}; })
          .then(function(j){ if(!r.ok){ j.status = r.status; throw j; } return j; }); })
        .then(function(){ m.hasPhoto = true; renderModels(); toast("Фото сохранено"); });
    }).catch(function(e){ toast("Фото не загрузилось" + (e && e.message ? " — " + e.message : apiWhy(e))); });
  }
  $("dlgModel").close(); toast("Сохранено");
};

$("btnAddType").onclick = function(){
  var n = $("newType").value.trim();
  if(!n){ toast("Введите название типа"); return; }
  var gid = $("newTypeSub").value, g = byId("subcategories", gid);
  if(regTypes().some(function(t){ return t.name.toLowerCase()===n.toLowerCase() && (t.subcategoryId||"")===gid; })){
    toast("Такой тип уже есть в этой подкатегории"); return; }
  cfg.types.push({id:uid("t"), name:n, subcategoryId:gid, registryId:curReg,
    categoryId: g ? (g.categoryId||"") : $("newTypeCat").value});
  $("newType").value=""; saveCfg(); toast("Наименование добавлено");
};
$("newTypeCat").onchange = function(){ $("newTypeSub").innerHTML = subOptions(this.value, "", "— без подкатегории —"); };
$("newType").addEventListener("keydown", function(e){ if(e.key==="Enter") $("btnAddType").click(); });
$("typesBody").addEventListener("change", function(e){
  var tr = e.target.closest("tr"); if(!tr) return;
  var t = byId("types", tr.dataset.t); if(!t) return;
  if(e.target.classList.contains("js-cat")){
    t.categoryId = e.target.value;
    var g = byId("subcategories", t.subcategoryId);
    if(g && (g.categoryId||"") !== t.categoryId) t.subcategoryId = "";
    saveCfg();
  }
  if(e.target.classList.contains("js-sub")){
    t.subcategoryId = e.target.value;
    var g2 = byId("subcategories", t.subcategoryId);
    if(g2) t.categoryId = g2.categoryId||"";
    saveCfg();
  }
});
$("typesBody").addEventListener("click", function(e){
  var tr = e.target.closest("tr"); if(!tr) return;
  var t = byId("types", tr.dataset.t); if(!t) return;
  if(e.target.classList.contains("js-ren")){ var n=prompt("Новое название типа:", t.name); if(!n) return; t.name=n.trim(); saveCfg(); }
  if(e.target.classList.contains("js-defs")) openTypeDefs(t.id);
  if(e.target.classList.contains("js-spec")){ curSpecScope="type:"+t.id; goTab("specs"); renderSpecs(); }
  if(e.target.classList.contains("js-del")){
    var used = regItems().filter(function(i){ return i.type===t.id; }).length;
    if(!confirm("Удалить тип «"+t.name+"»?"+(used?"\nОн используется в "+used+" позициях.":"")+
                "\nЕго собственные характеристики тоже будут удалены (стандартные останутся у подкатегории).")) return;
    cfg.types = cfg.types.filter(function(x){ return x.id!==t.id; });
    cfg.specs = cfg.specs.filter(function(s){ return s.typeId!==t.id; });
    if(curSpecScope==="type:"+t.id) curSpecScope=""; saveCfg();
  }
});

/* ================== характеристики ================== */
function scopeOptions(){
  var html = "", subs = regSubs(), tps = regTypes();
  if(subs.length){
    html += '<optgroup label="Стандартные — для всей подкатегории">' + subs.map(function(g){
      var c = nameById("categories", g.categoryId);
      return '<option value="sub:'+esc(g.id)+'">'+esc(g.name)+(c?" — "+esc(c):"")+'</option>';
    }).join("") + '</optgroup>';
  }
  if(tps.length){
    html += '<optgroup label="Только для одного типа">' + tps.map(function(t){
      var g = nameById("subcategories", t.subcategoryId) || nameById("categories", t.categoryId);
      return '<option value="type:'+esc(t.id)+'">'+esc(t.name)+(g?" — "+esc(g):"")+'</option>';
    }).join("") + '</optgroup>';
  }
  return html;
}
function kindCell(sp, editable){
  if(!editable) return '<td title="'+esc(KIND[sp.kind]||sp.kind)+'">'+esc(KIND[sp.kind]||sp.kind)+'</td>';
  return '<td><select data-kindsel>'+Object.keys(KIND).map(function(k){
    return '<option value="'+k+'"'+(k===sp.kind?' selected':'')+'>'+esc(KIND[k])+'</option>'; }).join("")+'</select></td>';
}
/* Единицу можно поправить в любой момент: это только подпись к значению, сами значения в записях не меняются */
function unitCell(sp, editable){
  if(sp.kind!=="ip"){
    if(editable) return '<td><input class="unit-in" data-unitin value="'+esc(sp.unit||"")+'" list="unitHints" '+
      'maxlength="20" placeholder="—" title="Единица измерения — исправьте и нажмите Enter"></td>';
    return '<td title="'+esc(sp.unit||"—")+'">'+esc(sp.unit||"—")+'</td>';
  }
  if(!editable) return '<td title="'+esc(poolLabel(sp.poolId))+'">'+esc(poolLabel(sp.poolId))+'</td>';
  return '<td><select data-poolsel>'+poolOptions(sp.poolId||"")+'</select></td>';
}
/* Варианты выбора: правятся в любой момент кнопкой ✎ (окно dlgOpts) — добавить, переименовать, переставить, убрать */
function optsCell(sp, editable){
  /* весь список виден: ячейка переносит строки, кнопка — первой, чтобы не уезжала за край */
  var chips = (sp.options&&sp.options.length)
    ? sp.options.map(function(o){ return '<span class="chip">'+esc(o)+'</span>'; }).join("") : "—";
  var btn = (editable && sp.kind==="list")
    ? '<button class="ic js-opts" title="Изменить варианты">✎</button>' : "";
  return '<td class="opts" title="'+esc((sp.options||[]).join(", "))+'">'+btn+chips+'</td>';
}
var optsTarget = null, optsDraft = [];
function openOptsDlg(sp, inPreset){
  optsTarget = {sp:sp, preset:!!inPreset};
  optsDraft = (sp.options||[]).map(function(o){ return {old:o, cur:o}; });
  $("opTitle").textContent = "Варианты: " + sp.name;
  $("opNote").textContent = inPreset
    ? "Набор — заготовка: новые варианты попадут в характеристики при следующем «Применить». Уже заведённые характеристики правятся на вкладке «Характеристики»."
    : "Переименованный вариант поменяется и в уже заведённых записях. Убранный вариант в записях останется как было — его просто нельзя будет выбрать заново.";
  $("opNew").value = ""; $("opErr").textContent = "";
  renderOpts();
  $("dlgOpts").showModal();
  setTimeout(function(){ $("opNew").focus(); }, 30);
}
function renderOpts(){
  if(!optsDraft.length){ $("opList").innerHTML = '<div class="note">Вариантов пока нет — добавьте ниже.</div>'; return; }
  $("opList").innerHTML = optsDraft.map(function(d, i){
    return '<div class="stat-row" data-i="'+i+'">'+
      '<span class="num" style="width:16px;text-align:center">'+(i+1)+'</span>'+
      '<input class="op-in" value="'+esc(d.cur)+'" maxlength="120">'+
      (d.old && d.old!==d.cur.trim() ? '<span class="chip" title="было">было: '+esc(d.old)+'</span>' : '')+
      '<button class="ic js-up" title="Выше"'+(i===0?' disabled':'')+'>↑</button>'+
      '<button class="ic js-down" title="Ниже"'+(i===optsDraft.length-1?' disabled':'')+'>↓</button>'+
      '<button class="ic btn-danger js-delop" title="Убрать">✕</button></div>';
  }).join("");
}
$("opList").addEventListener("input", function(e){
  var row = e.target.closest(".stat-row"); if(!row || !e.target.classList.contains("op-in")) return;
  optsDraft[parseInt(row.dataset.i, 10)].cur = e.target.value;
});
$("opList").addEventListener("change", function(e){ if(e.target.classList.contains("op-in")) renderOpts(); });
$("opList").addEventListener("click", function(e){
  var row = e.target.closest(".stat-row"); if(!row) return;
  var i = parseInt(row.dataset.i, 10), t;
  if(e.target.classList.contains("js-up") && i>0){ t = optsDraft[i-1]; optsDraft[i-1] = optsDraft[i]; optsDraft[i] = t; }
  else if(e.target.classList.contains("js-down") && i<optsDraft.length-1){ t = optsDraft[i+1]; optsDraft[i+1] = optsDraft[i]; optsDraft[i] = t; }
  else if(e.target.classList.contains("js-delop")) optsDraft.splice(i, 1);
  else return;
  renderOpts();
});
$("btnOpAdd").onclick = function(){
  /* можно вставить сразу несколько — через запятую */
  var add = $("opNew").value.split(",").map(function(x){ return x.trim(); }).filter(Boolean);
  if(!add.length){ $("opNew").focus(); return; }
  var dup = [];
  add.forEach(function(v){
    if(optsDraft.some(function(d){ return d.cur.trim().toLowerCase()===v.toLowerCase(); })) dup.push(v);
    else optsDraft.push({old:null, cur:v});
  });
  $("opNew").value = ""; $("opErr").textContent = dup.length ? "Уже есть: " + dup.join(", ") : "";
  renderOpts(); $("opNew").focus();
};
$("opNew").addEventListener("keydown", function(e){ if(e.key==="Enter"){ e.preventDefault(); $("btnOpAdd").click(); } });
$("btnOpCancel").onclick = function(){ $("dlgOpts").close(); };
$("btnOpSave").onclick = function(){
  if(!optsTarget) return;
  var sp = optsTarget.sp, seen = {}, out = [], renames = {};
  for(var i = 0; i < optsDraft.length; i++){
    var v = optsDraft[i].cur.trim();
    if(!v){ $("opErr").textContent = "Пустой вариант №" + (i+1) + " — впишите название или уберите его"; return; }
    if(seen[v.toLowerCase()]){ $("opErr").textContent = "Вариант «" + v + "» повторяется"; return; }
    seen[v.toLowerCase()] = 1; out.push(v);
    if(optsDraft[i].old && optsDraft[i].old !== v) renames[optsDraft[i].old] = v;
  }
  if(!optsTarget.preset && !canEdit(curReg)){ toast("Раздел открыт вам только на просмотр"); return; }
  sp.options = out;
  var touched = [];
  if(!optsTarget.preset && Object.keys(renames).length){
    /* переименование — и в заведённых записях (ключи значений: id характеристики или «id#2» у нескольких) */
    items.forEach(function(it){
      var hit = false;
      Object.keys(it.specs || {}).forEach(function(k){
        if(k.split("#")[0] !== sp.id) return;
        var was = it.specs[k], nv = renames[was];
        if(nv !== undefined){
          it.specs[k] = nv; hit = true;
          addHistory(it, "«" + sp.name + "»: вариант «" + was + "» переименован в «" + nv + "»");
        }
      });
      if(hit) touched.push(it);
    });
  }
  saveCfg();
  if(touched.length) saveItems(touched);
  if(!optsTarget.preset) renameTypeDefs(sp.id, renames);
  $("dlgOpts").close();
  toast("Варианты сохранены" + (touched.length ? " · исправлено записей: " + touched.length : ""));
};
function reqChip(sp){
  if(!sp.req) return "";
  var rs = sp.reqStatuses;
  /* «всегда» не пишем: обязательность и так видна по галочке. Подпись
     оставляем только когда она сужена статусами — это не очевидно. */
  if(!rs || !rs.length) return "";
  return '<span class="chip" title="обязательна при: '+esc(rs.join(", "))+'">при: '+esc(rs.join(", "))+'</span>';
}
/* подсказки единиц: все, что уже где-то заведены, и обычные */
function fillUnitHints(){
  var dl = $("unitHints"); if(!dl) return;
  var seen = {}, out = [];
  ["ГБ", "ТБ", "МБ", "ГГц", "МГц", "дюйм", "Вт", "мм", "шт"].concat(
    cfg.specs.map(function(s){ return s.unit; }),
    [].concat.apply([], cfg.presets.map(function(p){ return (p.specs||[]).map(function(s){ return s.unit; }); }))
  ).forEach(function(u){
    u = (u||"").trim(); if(!u || seen[u.toLowerCase()]) return;
    seen[u.toLowerCase()] = 1; out.push(u);
  });
  dl.innerHTML = out.map(function(u){ return '<option value="'+esc(u)+'">'; }).join("");
}
/* стрелки порядка: first/last — крайняя строка, туда двигать некуда */
function moveBtns(first, last){
  return '<button class="ic js-up" title="Выше"'+(first?' disabled':'')+'>↑</button>'+
         '<button class="ic js-down" title="Ниже"'+(last?' disabled':'')+'>↓</button>';
}
/* Переставить элемент на шаг внутри своей группы (list — элементы arr в их порядке):
   меняем местами в общем массиве его и соседа по группе — порядок остальных не трогается. */
function moveIn(arr, list, id, dir){
  var i = list.findIndex(function(x){ return x.id===id; }), j = i + dir;
  if(i < 0 || j < 0 || j >= list.length) return false;
  var a = arr.indexOf(list[i]), b = arr.indexOf(list[j]);
  arr[a] = list[j]; arr[b] = list[i];
  return true;
}
/* off — унаследованная характеристика, отключённая у этого типа;
   pos — {first, last}: место строки среди тех, что двигаются вместе */
function specRow(sp, std, editable, i, inheritType, off, pos){
  return '<tr data-s="'+esc(sp.id)+'"><td class="num">'+((i|0)+1)+'</td>'+
    '<td title="'+esc(sp.name)+(sp.group?" · "+esc(sp.group):"")+'">'+esc(sp.name)+
      (sp.group?' <span class="chip">'+esc(sp.group)+'</span>':'')+'</td>'+
    '<td>'+(std?'<span class="badge b-info">стандартная</span>':'<span class="badge b-mute">только тип</span>')+
      (off?' <span class="badge b-warn">не используется</span>':'')+'</td>'+
    '<td class="rules">'+(editable
      ? '<label class="chk"><input type="checkbox" data-rule="req"'+(sp.req?' checked':'')+'> обяз.</label>'+
        '<label class="chk"><input type="checkbox" data-rule="uniq"'+(sp.uniq?' checked':'')+'> уник.</label>'+
        '<label class="chk"><input type="checkbox" data-rule="opt"'+(sp.opt?' checked':'')+'> «нет значения»</label>'+
        '<label class="chk"><input type="checkbox" data-rule="multi"'+(sp.multi?' checked':'')+'> несколько</label>'+
        reqChip(sp)
      : ((sp.req?'<span class="chip">обяз.</span>'+reqChip(sp):'')+(sp.uniq?'<span class="chip">уник.</span>':'')+
         (sp.opt?'<span class="chip">можно без значения</span>':'')+
         (sp.multi?'<span class="chip">несколько</span>':'') || "—"))+'</td>'+
    kindCell(sp, editable) + unitCell(sp, editable) + optsCell(sp, editable) +
    acts(editable
      ? [moveBtns(pos && pos.first, pos && pos.last),
         '<button class="ic js-reqcfg" title="Группа и статусы обязательности">⚙</button>',
         '<button class="ic btn-danger js-delspec" title="Удалить">✕</button>']
      : (inheritType
          ? [off
              ? '<button class="btn-sm js-specback" title="Вернуть эту характеристику типу">Вернуть</button>'
              : '<button class="btn-sm btn-danger js-specoff" title="Не использовать у этого типа">Убрать</button>']
          : ['<span class="chip">в подкат.</span>']))+'</tr>';
}
function renderSpecs(){
  syncSpecForm();
  var sel = $("specScope"), prev = curSpecScope || sel.value;
  sel.innerHTML = scopeOptions() || '<option value="">— сначала заведите подкатегории или типы —</option>';
  if(prev && sel.querySelector('option[value="'+prev+'"]')) sel.value = prev;
  curSpecScope = sel.value;
  var lvl = curSpecScope.split(":")[0], id = curSpecScope.slice(lvl.length+1);
  var rows = [], hint = "", emptyMsg = "";
  if(lvl==="sub"){
    var g = byId("subcategories", id) || {};
    var tCnt = regTypes().filter(function(t){ return (t.subcategoryId||"")===g.id; }).length;
    hint = "Эти характеристики автоматически действуют для всех наименований подкатегории «"+(g.name||"")+"». Наименований внутри: "+tCnt+".";
    var ss = subSpecs(id);
    rows = ss.map(function(sp, i){ return specRow(sp, true, true, i, null, false, {first:i===0, last:i===ss.length-1}); });
    emptyMsg = "Стандартные характеристики для этой подкатегории ещё не заданы.";
  } else if(lvl==="type"){
    var t = byId("types", id) || {}, gname = nameById("subcategories", t.subcategoryId);
    hint = t.subcategoryId
      ? "Стандартные характеристики подкатегории «"+gname+"» действуют здесь автоматически и меняются только на её уровне. Ниже можно добавить характеристики, уникальные для типа."
      : "У типа нет подкатегории — укажите её на вкладке «Наименования», чтобы он получил стандартные характеристики.";
    /* показываем и отключённые: иначе их не вернуть */
    var inh = (t.subcategoryId ? subSpecs(t.subcategoryId) : []);
    rows = inh.map(function(sp, i){
        return specRow(sp, true, false, i, t, specHidden(t, sp.id)); })
      .concat(ownSpecs(id).map(function(sp, i, own){
        return specRow(sp, false, true, inh.length + i, null, false, {first:i===0, last:i===own.length-1}); }));
    emptyMsg = "Для этого типа характеристики ещё не заданы.";
  } else {
    emptyMsg = "Сначала заведите подкатегории или типы.";
  }
  $("specHint").textContent = hint;
  $("presetRow").hidden = (lvl !== "sub" && lvl !== "type");
  if(!$("presetRow").hidden){
    var ap = $("applyPreset"), keepP = ap.value, mine = regPresets();
    ap.innerHTML = mine.length
      ? mine.map(function(pr){
          return '<option value="'+esc(pr.id)+'">'+esc(pr.name)+' — характеристик: '+((pr.specs||[]).length)+'</option>'; }).join("")
      : '<option value="">— наборы не созданы —</option>';
    if(keepP && mine.some(function(pr){ return pr.id===keepP; })) ap.value = keepP;
    $("btnApplyPreset").disabled = !mine.length;
    $("btnTagPreset").disabled = !mine.length;
    $("applyHint").textContent = mine.length
      ? (lvl==="sub" ? "станут стандартными для всей подкатегории" : "добавятся только этому типу")
      : "создайте набор на вкладке «Наборы»";
  }
  fillUnitHints();
  $("specsBody").innerHTML = rows.join("");
  var se = $("specsEmpty"); se.hidden = rows.length>0; se.textContent = emptyMsg;
}
$("specsBody").addEventListener("click", function(e){
  var off = e.target.closest(".js-specoff"), back = e.target.closest(".js-specback");
  if(!off && !back) return;
  var lvl = curSpecScope.split(":")[0], id = curSpecScope.slice(lvl.length + 1);
  if(lvl !== "type") return;
  var t = byId("types", id); if(!t) return;
  var specId = e.target.closest("tr").dataset.s;
  var sp = cfg.specs.find(function(x){ return x.id === specId; });
  t.hiddenSpecs = hiddenOf(t).slice();
  if(off){
    if(t.hiddenSpecs.indexOf(specId) === -1) t.hiddenSpecs.push(specId);
    toast("«" + (sp ? sp.name : "характеристика") + "» больше не используется у этого типа");
  } else {
    t.hiddenSpecs = t.hiddenSpecs.filter(function(x){ return x !== specId; });
    toast("«" + (sp ? sp.name : "характеристика") + "» снова используется");
  }
  saveCfg();
});
$("specScope").onchange = function(){ curSpecScope=this.value; renderSpecs(); };
function statusChecks(boxId, statuses, checked){
  $(boxId).innerHTML = statuses.map(function(st, i){
    return '<label class="chk"><input type="checkbox" data-st="'+esc(st)+'"'+
      ((!checked || checked.indexOf(st)!==-1) ? ' checked' : '')+'> '+esc(st)+'</label>';
  }).join("");
}
function pickedStatuses(boxId, statuses){
  var out = [];
  $(boxId).querySelectorAll("[data-st]").forEach(function(el){ if(el.checked) out.push(el.dataset.st); });
  return out.length===statuses.length ? [] : out;   /* все отмечены — значит «всегда» */
}
function syncSpecForm(){
  var k = $("newSpecKind").value;
  $("optWrap").hidden = k!=="list";
  $("poolWrap").hidden = k!=="ip";
  if(k==="ip"){ var keep = $("newSpecPool").value; $("newSpecPool").innerHTML = poolOptions(keep); }
  $("adKindNote").hidden = !AD_KIND[k];
  $("adKindNote").textContent = k==="adlogin"
    ? "В карточке выбрали ответственного сотрудника — подставится его логин из AD."
    : "В карточке выбрали ответственного сотрудника — подставится его компьютер из AD " +
      "(у которого в «Описании» Ф.И.О. сотрудника); если их несколько — предложит выбрать.";
  var req = $("newSpecReq").checked;
  $("reqStWrap").hidden = !req;
  if(req && !$("newSpecReqSts").children.length) statusChecks("newSpecReqSts", statusesOf(), null);
}
$("newSpecReq").onchange = syncSpecForm;
$("newSpecKind").onchange = syncSpecForm;
$("btnAddSpec").onclick = function(){
  var lvl = curSpecScope.split(":")[0], id = curSpecScope.slice(lvl.length+1);
  if(lvl!=="sub" && lvl!=="type"){ toast("Сначала выберите подкатегорию или тип"); return; }
  var nm = $("newSpecName").value.trim();
  if(!nm){ toast("Введите название характеристики"); return; }
  if((lvl==="sub" ? subSpecs(id) : specsOf(id)).some(function(sp){ return sp.name.toLowerCase()===nm.toLowerCase(); })){
    toast("Такая характеристика уже есть"); return; }
  var k = $("newSpecKind").value;
  var rec = {id:uid("s"), name:nm, kind:k, unit:$("newSpecUnit").value.trim(),
    options: k==="list" ? $("newSpecOpts").value.split(",").map(function(x){return x.trim();}).filter(Boolean) : [],
    req: $("newSpecReq").checked, uniq: $("newSpecUniq").checked, opt: $("newSpecOpt").checked,
    multi: $("newSpecMulti").checked,
    poolId: k==="ip" ? $("newSpecPool").value : "",
    group: $("newSpecGroup").value.trim(),
    reqStatuses: $("newSpecReq").checked ? pickedStatuses("newSpecReqSts", statusesOf()) : []};
  if(lvl==="sub") rec.subcategoryId = id; else rec.typeId = id;
  cfg.specs.push(rec);
  $("newSpecName").value=""; $("newSpecUnit").value=""; $("newSpecOpts").value="";
  $("newSpecReq").checked=false; $("newSpecUniq").checked=false; $("newSpecOpt").checked=false;
  $("newSpecMulti").checked=false;
  $("newSpecPool").value=""; $("newSpecGroup").value="";
  statusChecks("newSpecReqSts", statusesOf(), null); $("reqStWrap").hidden = true;
  saveCfg(); toast(lvl==="sub" ? "Стандартная характеристика добавлена" : "Характеристика добавлена");
};
$("newSpecName").addEventListener("keydown", function(e){ if(e.key==="Enter") $("btnAddSpec").click(); });
$("specsBody").addEventListener("change", function(e){
  if(!canEdit(curReg)){ toast("Раздел открыт вам только на просмотр"); renderSpecs(); return; }
  var tr0 = e.target.closest("tr"); if(!tr0) return;
  var target = cfg.specs.find(function(x){ return x.id===tr0.dataset.s; }); if(!target) return;
  if(e.target.hasAttribute("data-kindsel")){
    target.kind = e.target.value;
    if(target.kind!=="ip") target.poolId = "";
    saveCfg(); toast("Вид значения изменён");
    if(target.kind==="list" && !(target.options||[]).length) openOptsDlg(target, false);
    return;
  }
  if(e.target.hasAttribute("data-poolsel")){ target.poolId = e.target.value; saveCfg(); return; }
  if(e.target.hasAttribute("data-unitin")){
    var nu = e.target.value.trim();
    if(nu === (target.unit||"")) return;
    target.unit = nu; saveCfg(); toast(nu ? "Единица: " + nu : "Единица убрана"); return;
  }
  var rule = e.target.dataset && e.target.dataset.rule; if(!rule) return;
  var sp = target;
  sp[rule] = e.target.checked;
  if(rule==="uniq" && e.target.checked){
    var seen = {}, dupes = 0;
    items.forEach(function(it){
      if(it.specsNone && it.specsNone[sp.id]) return;
      var v = it.specs && it.specs[sp.id]; if(!v) return;
      var k = normVal(sp, v); if(seen[k]) dupes++; else seen[k] = 1;
    });
    if(dupes) toast("Внимание: среди заведённых позиций есть повторы — "+dupes);
  }
  saveCfg();
});
var editingReq = null;
$("specsBody").addEventListener("click", function(e){
  if(e.target.closest(".js-opts")){
    if(!canEdit(curReg)){ toast("Раздел открыт вам только на просмотр"); return; }
    var os = cfg.specs.find(function(x){ return x.id===e.target.closest("tr").dataset.s; });
    if(os) openOptsDlg(os, false);
    return;
  }
  var mv = e.target.closest(".js-up, .js-down");
  if(mv){
    var ms = cfg.specs.find(function(x){ return x.id===mv.closest("tr").dataset.s; }); if(!ms) return;
    var grp = ms.subcategoryId ? subSpecs(ms.subcategoryId) : ownSpecs(ms.typeId);
    if(moveIn(cfg.specs, grp, ms.id, mv.classList.contains("js-up") ? -1 : 1)) saveCfg();
    return;
  }
  if(e.target.classList.contains("js-reqcfg")){
    var sp = cfg.specs.find(function(x){ return x.id===e.target.closest("tr").dataset.s; }); if(!sp) return;
    editingReq = sp.id;
    $("reqTitle").textContent = "Правила: " + sp.name;
    $("req_group").value = sp.group || "";
    statusChecks("req_sts", statusesForSpec(sp), (sp.reqStatuses && sp.reqStatuses.length) ? sp.reqStatuses : null);
    $("reqAllWrap").hidden = !sp.group;
    $("req_all").checked = !!sp.group;
    $("dlgReq").showModal();
    return;
  }
  if(!e.target.classList.contains("js-delspec")) return;
  var sp = cfg.specs.find(function(x){ return x.id===e.target.closest("tr").dataset.s; }); if(!sp) return;
  if(!confirm("Удалить характеристику «"+sp.name+"»?"+
     (sp.subcategoryId?"\nОна исчезнет у всех типов этой подкатегории.":""))) return;
  cfg.specs = cfg.specs.filter(function(x){ return x.id!==sp.id; }); saveCfg();
});
$("btnReqCancel").onclick = function(){ $("dlgReq").close(); };
$("btnReqSave").onclick = function(){
  var sp = cfg.specs.find(function(x){ return x.id===editingReq; }); if(!sp) return;
  var oldGroup = sp.group || "", newGroup = $("req_group").value.trim();
  var rs = pickedStatuses("req_sts", statusesForSpec(sp));
  var targets = [sp];
  if($("req_all").checked && oldGroup){
    targets = cfg.specs.filter(function(x){
      return (x.group||"")===oldGroup && regOfSpec(x)===regOfSpec(sp); });
  }
  targets.forEach(function(x){ x.group = newGroup; x.reqStatuses = rs.slice(); });
  saveCfg(); $("dlgReq").close();
  toast(targets.length>1 ? "Правила применены к группе: "+targets.length : "Правила сохранены");
};

/* для наборов, применённых до появления групп: проставить группу по совпадению названий */
$("btnTagPreset").onclick = function(){
  var lvl = curSpecScope.split(":")[0], id = curSpecScope.slice(lvl.length+1);
  if(lvl!=="sub" && lvl!=="type"){ toast("Сначала выберите подкатегорию или тип"); return; }
  var pr = cfg.presets.find(function(x){ return x.id===$("applyPreset").value; });
  if(!pr || !(pr.specs||[]).length){ toast("В наборе нет характеристик"); return; }
  var names = pr.specs.map(function(t){ return t.name.trim().toLowerCase(); });
  var mine = (lvl==="sub" ? subSpecs(id) : ownSpecs(id)), tagged = 0;
  mine.forEach(function(sp){
    if(names.indexOf(sp.name.trim().toLowerCase())!==-1 && (sp.group||"")!==pr.name){
      sp.group = pr.name; tagged++;
    }
  });
  if(!tagged){ toast("Нечего отмечать — совпадений по названиям нет"); return; }
  saveCfg(); toast("Отмечено группой «"+pr.name+"»: "+tagged);
};

$("btnApplyPreset").onclick = function(){
  var lvl = curSpecScope.split(":")[0], id = curSpecScope.slice(lvl.length+1);
  if(lvl!=="sub" && lvl!=="type"){ toast("Сначала выберите подкатегорию или тип"); return; }
  var pr = cfg.presets.find(function(x){ return x.id===$("applyPreset").value; });
  if(!pr || !(pr.specs||[]).length){ toast("В наборе нет характеристик"); return; }
  var have = (lvl==="sub" ? subSpecs(id) : specsOf(id)), added = 0, skipped = 0;
  pr.specs.forEach(function(t){
    if(have.some(function(sp){ return sp.name.trim().toLowerCase()===t.name.trim().toLowerCase(); })){ skipped++; return; }
    var rec = {id:uid("s"), name:t.name, kind:t.kind, unit:t.unit||"", options:(t.options||[]).slice(),
      req:!!t.req, uniq:!!t.uniq, opt:!!t.opt, multi:!!t.multi, poolId:t.poolId||"",
      group: t.group || pr.name, reqStatuses: (t.reqStatuses||[]).slice()};
    if(lvl==="sub") rec.subcategoryId = id; else rec.typeId = id;
    cfg.specs.push(rec); added++;
  });
  if(!added){ toast("Эти характеристики уже заведены"); return; }
  saveCfg(); toast("Добавлено характеристик: "+added+(skipped?", пропущено: "+skipped:""));
};

/* ================== наборы ================== */
function curPresetObj(){ return cfg.presets.find(function(p){ return p.id===curPreset; }) || null; }
/* Набор принадлежит своему разделу учёта: набор для компьютеров незачем
   показывать в рациях. У наборов, заведённых до этого, раздела нет — они
   остаются общими, пока их не закрепят кнопкой. */
function regPresets(){
  return cfg.presets.filter(function(p){
    return !p.registryId || p.registryId === curReg;
  });
}
function renderPresets(){
  syncPresetForm();
  var mine = regPresets();
  var sel = $("presetSel"), prev = curPreset || sel.value;
  sel.innerHTML = mine.length
    ? mine.map(function(p){
        return '<option value="'+esc(p.id)+'">'+esc(p.name)+' — характеристик: '+((p.specs||[]).length)+
               (p.registryId ? '' : ' · общий')+'</option>'; }).join("")
    : '<option value="">— наборы не созданы —</option>';
  if(prev && mine.some(function(p){ return p.id===prev; })) sel.value = prev;
  curPreset = sel.value;
  var p = curPresetObj(), list = p ? (p.specs||[]) : [];
  fillUnitHints();
  $("presetSpecsBody").innerHTML = list.map(function(sp, i){
    return '<tr data-s="'+esc(sp.id)+'"><td class="num">'+(i+1)+'</td>'+cellText(sp.name)+
      '<td class="rules">'+
        '<label class="chk"><input type="checkbox" data-rule="req"'+(sp.req?' checked':'')+'> обяз.</label>'+
        '<label class="chk"><input type="checkbox" data-rule="uniq"'+(sp.uniq?' checked':'')+'> уник.</label>'+
        '<label class="chk"><input type="checkbox" data-rule="opt"'+(sp.opt?' checked':'')+'> «нет значения»</label>'+
        '<label class="chk"><input type="checkbox" data-rule="multi"'+(sp.multi?' checked':'')+'> несколько</label></td>'+
      kindCell(sp, true) + unitCell(sp, true) + optsCell(sp, true) +
      acts([moveBtns(i===0, i===list.length-1),
            '<button class="ic btn-danger js-delpspec" title="Убрать из набора">✕</button>'])+'</tr>';
  }).join("");
  var pe = $("presetsEmpty"); pe.hidden = list.length>0;
  pe.textContent = mine.length ? "В этом наборе ещё нет характеристик."
    : "Наборов пока нет. Создайте набор выше — например «Компьютер» или «Телефон».";
  $("btnRenPreset").disabled = !p; $("btnDelPreset").disabled = !p; $("btnAddPresetSpec").disabled = !p;
  /* общий набор можно закрепить за этим разделом — тогда в других он пропадёт */
  if($("btnPresetHere")) $("btnPresetHere").hidden = !(p && !p.registryId);
}
function addPreset(){
  var el = $("newPresets"), nm = el.value.trim();
  if(!nm){ toast("Введите название набора"); return; }
  /* одноимённые наборы в разных разделах допустимы: это разные наборы */
  if(regPresets().some(function(p){ return p.name.toLowerCase()===nm.toLowerCase(); })){
    toast("Такой набор уже есть в этом разделе"); return; }
  var p = {id:uid("n"), name:nm, specs:[], registryId:curReg};
  cfg.presets.push(p); curPreset = p.id; el.value=""; saveCfg(); toast("Набор создан");
}
document.querySelector('[data-add="presets"]').onclick = addPreset;
$("newPresets").addEventListener("keydown", function(e){ if(e.key==="Enter") addPreset(); });
$("presetSel").onchange = function(){ curPreset=this.value; renderPresets(); };
function syncPresetForm(){
  var k = $("pKind").value;
  $("pOptWrap").hidden = k!=="list";
  $("pPoolWrap").hidden = k!=="ip";
  if(k==="ip"){ var keep = $("pPool").value; $("pPool").innerHTML = poolOptions(keep); }
}
$("pKind").onchange = syncPresetForm;
$("btnRenPreset").onclick = function(){
  var p = curPresetObj(); if(!p) return;
  var nm = prompt("Новое название набора:", p.name); if(!nm) return;
  p.name = nm.trim(); saveCfg();
};
$("btnDelPreset").onclick = function(){
  var p = curPresetObj(); if(!p) return;
  if(!confirm("Удалить набор «"+p.name+"»?\nУже применённые характеристики останутся на месте.")) return;
  cfg.presets = cfg.presets.filter(function(x){ return x.id!==p.id; });
  curPreset = ""; saveCfg(); toast("Набор удалён");
};
$("btnAddPresetSpec").onclick = function(){
  var p = curPresetObj();
  if(!p){ toast("Сначала создайте или выберите набор"); return; }
  var nm = $("pName").value.trim();
  if(!nm){ toast("Введите название характеристики"); return; }
  if((p.specs||[]).some(function(sp){ return sp.name.toLowerCase()===nm.toLowerCase(); })){
    toast("В этом наборе такая характеристика уже есть"); return; }
  var k = $("pKind").value;
  p.specs = p.specs || [];
  p.specs.push({id:uid("ps"), name:nm, kind:k, unit:$("pUnit").value.trim(),
    options: k==="list" ? $("pOpts").value.split(",").map(function(x){return x.trim();}).filter(Boolean) : [],
    req:$("pReq").checked, uniq:$("pUniq").checked, opt:$("pOpt").checked,
    multi:$("pMulti").checked,
    poolId: k==="ip" ? $("pPool").value : ""});
  $("pName").value=""; $("pUnit").value=""; $("pOpts").value="";
  $("pReq").checked=false; $("pUniq").checked=false; $("pOpt").checked=false;
  $("pMulti").checked=false;
  $("pPool").value="";
  saveCfg(); toast("Добавлено в набор");
};
$("pName").addEventListener("keydown", function(e){ if(e.key==="Enter") $("btnAddPresetSpec").click(); });
$("btnPresetHere").onclick = function(){
  var p = curPresetObj(); if(!p) return;
  p.registryId = curReg;
  saveCfg(); toast("Набор «" + p.name + "» закреплён за разделом «" + (reg(curReg)||{}).name + "»");
};
$("presetSpecsBody").addEventListener("change", function(e){
  var p = curPresetObj(); if(!p) return;
  var sp = (p.specs||[]).find(function(x){ return x.id===e.target.closest("tr").dataset.s; }); if(!sp) return;
  /* набор — заготовка: правка здесь меняет то, что добавится при следующем «Применить»;
     уже заведённые по нему характеристики правятся на вкладке «Характеристики» */
  if(e.target.hasAttribute("data-unitin")){
    var nu = e.target.value.trim();
    if(nu === (sp.unit||"")) return;
    sp.unit = nu; saveCfg(); toast(nu ? "Единица: " + nu : "Единица убрана"); return;
  }
  if(e.target.hasAttribute("data-kindsel")){
    sp.kind = e.target.value;
    if(sp.kind!=="ip") sp.poolId = "";
    saveCfg();
    if(sp.kind==="list" && !(sp.options||[]).length) openOptsDlg(sp, true);
    return;
  }
  if(e.target.hasAttribute("data-poolsel")){ sp.poolId = e.target.value; saveCfg(); return; }
  var rule = e.target.dataset && e.target.dataset.rule; if(!rule) return;
  sp[rule] = e.target.checked; saveCfg();
});
$("presetSpecsBody").addEventListener("click", function(e){
  if(e.target.closest(".js-opts")){
    var po = curPresetObj(); if(!po) return;
    var ps = (po.specs||[]).find(function(x){ return x.id===e.target.closest("tr").dataset.s; });
    if(ps) openOptsDlg(ps, true);
    return;
  }
  var mv = e.target.closest(".js-up, .js-down");
  if(mv){
    var pp = curPresetObj(); if(!pp) return;
    if(moveIn(pp.specs, pp.specs.slice(), mv.closest("tr").dataset.s, mv.classList.contains("js-up") ? -1 : 1)) saveCfg();
    return;
  }
  if(!e.target.classList.contains("js-delpspec")) return;
  var p = curPresetObj(); if(!p) return;
  var id = e.target.closest("tr").dataset.s;
  var sp = (p.specs||[]).find(function(x){ return x.id===id; }); if(!sp) return;
  if(!confirm("Убрать «"+sp.name+"» из набора «"+p.name+"»?")) return;
  p.specs = p.specs.filter(function(x){ return x.id!==id; }); saveCfg();
});

/* ---------- массовые действия в справочниках раздела ----------
   Удаление — с теми же последствиями, что у одной строки: подкатегории и типы
   остаются без категории, характеристики подкатегории или типа уходят вместе с ними. */
function dictIds(list, ids){ return list.filter(function(x){ return ids.indexOf(x.id) !== -1; }); }
function dictMove(list, ids, set){
  var n = 0;
  dictIds(list, ids).forEach(function(x){ if(set(x) !== false) n++; });
  if(n) saveCfg();
  return bulkDone(n, ids.length - n, "уже так");
}
bulkList("categoriesBody", {
  attr:"id", noun:["категория", "категории", "категорий"],
  can:function(){ return canEdit(curReg); },
  del:function(ids, done){
    var sub = cfg.subcategories.filter(function(g){ return ids.indexOf(g.categoryId) !== -1; }).length;
    var tps = cfg.types.filter(function(t){ return ids.indexOf(catOfType(t.id)) !== -1; }).length;
    if(!confirm("Удалить: "+bulkNoun(BULK.categoriesBody, ids.length)+"?"+
        (sub ? "\nПодкатегорий внутри: "+sub+" — они останутся, но без категории." : "")+
        (tps ? "\nУ "+tps+" типов категория станет пустой (сами типы останутся)." : ""))) return;
    cfg.categories = cfg.categories.filter(function(x){ return ids.indexOf(x.id) === -1; });
    cfg.ipPools.forEach(function(x){ if(ids.indexOf(x.categoryId) !== -1) x.categoryId = ""; });
    cfg.subcategories.forEach(function(g){ if(ids.indexOf(g.categoryId) !== -1) g.categoryId = ""; });
    cfg.types.forEach(function(t){ if(ids.indexOf(t.categoryId) !== -1) t.categoryId = ""; });
    saveCfg(); toast("Удалено: "+ids.length); done();
  }
});
bulkList("subcategoriesBody", {
  attr:"g", noun:["подкатегория", "подкатегории", "подкатегорий"],
  can:function(){ return canEdit(curReg); },
  del:function(ids, done){
    var tCnt = regTypes().filter(function(t){ return ids.indexOf(t.subcategoryId || "") !== -1; }).length,
        sCnt = cfg.specs.filter(function(s){ return ids.indexOf(s.subcategoryId) !== -1; }).length;
    if(!confirm("Удалить: "+bulkNoun(BULK.subcategoriesBody, ids.length)+"?"+
        (sCnt ? "\nБудут удалены их стандартные характеристики: "+sCnt+"." : "")+
        (tCnt ? "\nНаименований внутри: "+tCnt+" — они останутся, но потеряют стандартные характеристики." : ""))) return;
    cfg.types.forEach(function(t){
      if(ids.indexOf(t.subcategoryId) === -1) return;
      var g = byId("subcategories", t.subcategoryId);
      t.categoryId = t.categoryId || (g && g.categoryId) || ""; t.subcategoryId = "";
    });
    cfg.specs = cfg.specs.filter(function(x){ return ids.indexOf(x.subcategoryId) === -1; });
    cfg.subcategories = cfg.subcategories.filter(function(x){ return ids.indexOf(x.id) === -1; });
    if(ids.indexOf(curSpecScope.slice(4)) !== -1 && curSpecScope.indexOf("sub:") === 0) curSpecScope = "";
    saveCfg(); toast("Удалено: "+ids.length); done();
  },
  fields:[{label:"Категория",
    options:function(){ return regCats().slice().sort(byName).map(function(c){ return [c.id, c.name]; }); },
    apply:function(ids, v){
      return dictMove(cfg.subcategories, ids, function(g){ if(g.categoryId === v) return false; g.categoryId = v; });
    }}]
});
bulkList("typesBody", {
  attr:"t", noun:["тип", "типа", "типов"],
  can:function(){ return canEdit(curReg); },
  del:function(ids, done){
    var used = regItems().filter(function(i){ return ids.indexOf(i.type) !== -1; }).length;
    if(!confirm("Удалить: "+bulkNoun(BULK.typesBody, ids.length)+"?"+(used ? "\nОни используются в "+used+" позициях." : "")+
                "\nИх собственные характеристики тоже будут удалены (стандартные останутся у подкатегорий).")) return;
    cfg.types = cfg.types.filter(function(x){ return ids.indexOf(x.id) === -1; });
    cfg.specs = cfg.specs.filter(function(s){ return ids.indexOf(s.typeId) === -1; });
    if(curSpecScope.indexOf("type:") === 0 && ids.indexOf(curSpecScope.slice(5)) !== -1) curSpecScope = "";
    saveCfg(); toast("Удалено: "+ids.length); done();
  },
  fields:[
    {label:"Подкатегория",
     note:"Наименование получит стандартные характеристики новой подкатегории, категория — её же.",
     empty:"В разделе нет подкатегорий.",
     options:function(){
       return regSubs().map(function(g){ return [g.id, (nameById("categories", g.categoryId) ? nameById("categories", g.categoryId) + " › " : "") + g.name]; })
         .sort(function(a, b){ return a[1].localeCompare(b[1], "ru"); });
     },
     apply:function(ids, v){
       var g = byId("subcategories", v);
       return dictMove(cfg.types, ids, function(t){
         if(t.subcategoryId === v) return false;
         t.subcategoryId = v; t.categoryId = (g && g.categoryId) || t.categoryId || "";
       });
     }},
    {label:"Категория",
     note:"Подкатегория из другой категории снимется — вместе с её стандартными характеристиками.",
     options:function(){ return regCats().slice().sort(byName).map(function(c){ return [c.id, c.name]; }); },
     apply:function(ids, v){
       return dictMove(cfg.types, ids, function(t){
         if(catOfType(t.id) === v) return false;
         var g = byId("subcategories", t.subcategoryId);
         if(g && (g.categoryId || "") !== v) t.subcategoryId = "";
         t.categoryId = v;
       });
     }}
  ]
});
bulkList("modelsBody", {
  attr:"m", noun:["модель", "модели", "моделей"],
  can:function(){ return canDict("models"); },
  del:function(ids, done){
    var busy = ids.filter(function(id){ return items.some(function(x){ return x.model === id; }); });
    var free = ids.filter(function(id){ return busy.indexOf(id) === -1; });
    if(!free.length){ toast("Все выбранные модели указаны в записях — удалить их нельзя"); return; }
    if(!confirm("Удалить: "+bulkNoun(BULK.modelsBody, free.length)+"?"+
        (busy.length ? "\nОстанутся — указаны в записях: "+busy.length+"." : ""))) return;
    cfg.models = cfg.models.filter(function(x){ return free.indexOf(x.id) === -1; });
    saveCfg(); toast("Удалено: "+free.length); done();
  }
});
bulkList("specsBody", {
  attr:"s", noun:["характеристика", "характеристики", "характеристик"],
  can:function(){ return canEdit(curReg); },
  del:function(ids, done){
    /* у типа в списке есть и характеристики подкатегории — их удаляют на её уровне */
    var lvl = curSpecScope.split(":")[0], id = curSpecScope.slice(lvl.length + 1);
    var own = cfg.specs.filter(function(sp){
      return ids.indexOf(sp.id) !== -1 && (lvl === "sub" ? sp.subcategoryId === id : sp.typeId === id); });
    var inh = ids.length - own.length;
    if(!own.length){ toast("Это характеристики подкатегории — удаляются на её уровне"); return; }
    if(!confirm("Удалить: "+bulkNoun(BULK.specsBody, own.length)+"?"+
        (lvl === "sub" ? "\nОни исчезнут у всех типов этой подкатегории." : "")+
        (inh ? "\nОстанутся — это характеристики подкатегории: "+inh+"." : ""))) return;
    cfg.specs = cfg.specs.filter(function(x){ return own.indexOf(x) === -1; });
    saveCfg(); toast("Удалено: "+own.length); done();
  }
});
