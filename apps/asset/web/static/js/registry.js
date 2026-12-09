/* Раздел учёта: настройки раздела и его дашборд.
   Часть страницы «Athena-отдела»; порядок файлов задан в web/index.html. */
"use strict";

/* ================== настройки раздела ================== */
var editingReg = null, regStatusDraft = [];
var SPECIAL_ST = [ST_USE, ST_STOCK, ST_REPAIR, ST_READY, ST_TOOFF, ST_OFF];

function renderRegStatuses(){
  if(!regStatusDraft.length){
    $("rg_stList").innerHTML = '<div class="note">Статусы не заданы — добавьте хотя бы один.</div>';
    return;
  }
  $("rg_stList").innerHTML = regStatusDraft.map(function(d, i){
    var sp = SPECIAL_ST.indexOf(d.cur) !== -1;
    return '<div class="stat-row" data-i="'+i+'">'+
      '<span class="num" style="width:16px;text-align:center">'+(i+1)+'</span>'+
      '<span class="nm">'+esc(d.cur)+(sp?' <span class="chip">особый</span>':'')+
        (d.old && d.old!==d.cur ? ' <span class="chip">было: '+esc(d.old)+'</span>' : '')+'</span>'+
      '<button class="ic js-up" title="Выше"'+(i===0?' disabled':'')+'>↑</button>'+
      '<button class="ic js-down" title="Ниже"'+(i===regStatusDraft.length-1?' disabled':'')+'>↓</button>'+
      (sp?'':'<button class="ic js-ren" title="Переименовать">✎</button>')+
      '<button class="ic btn-danger js-delst" title="Убрать">✕</button></div>';
  }).join("");
}
$("rg_stList").addEventListener("click", function(e){
  var row = e.target.closest(".stat-row"); if(!row) return;
  var i = parseInt(row.dataset.i, 10);
  if(e.target.classList.contains("js-up") && i>0){
    var t = regStatusDraft[i-1]; regStatusDraft[i-1] = regStatusDraft[i]; regStatusDraft[i] = t;
  }
  else if(e.target.classList.contains("js-down") && i<regStatusDraft.length-1){
    var t2 = regStatusDraft[i+1]; regStatusDraft[i+1] = regStatusDraft[i]; regStatusDraft[i] = t2;
  }
  else if(e.target.classList.contains("js-ren")){
    var nm = prompt("Название статуса:", regStatusDraft[i].cur);
    if(nm===null || !nm.trim()) return;
    nm = nm.trim();
    if(regStatusDraft.some(function(d, k){ return k!==i && d.cur.toLowerCase()===nm.toLowerCase(); })){
      toast("Такой статус уже есть"); return; }
    if(SPECIAL_ST.indexOf(nm)!==-1){ toast("Это имя зарезервировано за особым статусом"); return; }
    regStatusDraft[i].cur = nm;
  }
  else if(e.target.classList.contains("js-delst")){
    regStatusDraft.splice(i, 1);
  }
  else return;
  renderRegStatuses();
});
$("btnAddRegStatus").onclick = function(){
  var nm = $("rg_stNew").value.trim();
  if(!nm){ toast("Введите название статуса"); return; }
  if(regStatusDraft.some(function(d){ return d.cur.toLowerCase()===nm.toLowerCase(); })){
    toast("Такой статус уже есть"); return; }
  regStatusDraft.push({old:null, cur:nm});
  $("rg_stNew").value = ""; renderRegStatuses();
};
$("rg_stNew").addEventListener("keydown", function(e){ if(e.key==="Enter") $("btnAddRegStatus").click(); });

function currentKind(){ return document.querySelector('input[name="rgkind"]:checked').value; }
function syncRegKind(){
  var k = currentKind();
  $("rg_parts").hidden = k!=="assets";
  $("rg_stSec").hidden = k!=="assets";
  $("rg_kindHint").textContent = k==="assets"
    ? "Категории → типы → записи с характеристиками, статусами, историей и выгрузкой в CSV."
    : "Две вкладки: приход материалов с остатками и списание на сотрудников. Категорий и характеристик нет.";
}
document.querySelectorAll('input[name="rgkind"]').forEach(function(el){ el.onchange = syncRegKind; });

function openRegDlg(r){
  if(!canCfgReg()){ toast("Настройка разделов доступна только администратору"); return; }
  editingReg = r ? r.id : null;
  var isNew = !r, locked = !!(r && r.builtin);
  $("dlgRegTitle").textContent = r ? ("Настройки раздела: "+r.name) : "Новый раздел учёта";
  $("rg_name").value = r ? r.name : "";
  $("rg_icon").value = r ? (r.icon||"▣") : "▣";
  /* название и значок правит администратор у любого раздела, и у заводского тоже */
  $("rg_name").disabled = false; $("rg_icon").disabled = false;
  $("rg_lock").hidden = !locked;
  var kind = r ? (r.kind||"assets") : "assets";
  document.querySelectorAll('input[name="rgkind"]').forEach(function(el){
    el.checked = (el.value===kind);
    el.disabled = !isNew;                       /* тип раздела задаётся только при создании */
  });
  var L = r ? regLayout(r.id) : DEF_LAYOUT;
  $("rg_subs").checked = L.subs; $("rg_specs").checked = L.specs;
  $("rg_presets").checked = L.presets; $("rg_dash").checked = L.dash;
  regStatusDraft = ((r && r.statuses && r.statuses.length) ? r.statuses : DEF_STATUSES)
    .map(function(st){ return {old:(r?st:null), cur:st}; });
  $("rg_stNew").value = "";
  syncRegKind(); renderRegStatuses();
  $("btnRegDel").hidden = isNew || !canDelReg();
  $("dlgReg").showModal();
  if(!locked) setTimeout(function(){ $("rg_name").focus(); }, 30);
}
$("btnRegCancel").onclick = function(){ $("dlgReg").close(); };
$("btnAddReg").onclick = function(){ openRegDlg(null); };

/* переименование и удаление статусов переносится на уже заведённые записи */
function applyStatusChanges(r, draft){
  var fresh = draft.map(function(d){ return d.cur; });
  var renames = draft.filter(function(d){ return d.old && d.old!==d.cur; });
  var gone = (r.statuses||[]).filter(function(st){
    return !draft.some(function(d){ return d.old===st; }); });
  var touched = [], fallback = fresh[0] || "";
  regItems(r.id).forEach(function(it){
    var hit = renames.find(function(d){ return d.old===it.status; });
    if(hit){ it.status = hit.cur; touched.push(it); return; }
    if(gone.indexOf(it.status)!==-1){ it.status = fallback; touched.push(it); }
  });
  /* обязательность характеристик тоже завязана на тексты статусов */
  cfg.specs.forEach(function(sp){
    if(!sp.reqStatuses || !sp.reqStatuses.length) return;
    if(regOfSpec(sp) !== r.id) return;
    sp.reqStatuses = sp.reqStatuses.map(function(st){
      var hit2 = renames.find(function(d){ return d.old===st; });
      return hit2 ? hit2.cur : st;
    }).filter(function(st){ return fresh.indexOf(st)!==-1; });
  });
  r.statuses = fresh;
  return touched;
}

$("btnRegSave").onclick = function(){
  var r = editingReg ? cfg.registries.find(function(x){ return x.id===editingReg; }) : null;
  var kind = currentKind(), nm = $("rg_name").value.trim();
  if(!nm){ toast("Введите название раздела"); return; }
  if(cfg.registries.some(function(x){ return x.name.toLowerCase()===nm.toLowerCase() && x.id!==editingReg; })){
    toast("Раздел с таким названием уже есть"); return; }
  if(kind==="assets" && !regStatusDraft.length){ toast("Добавьте хотя бы один статус"); return; }
  var layout = {subs:$("rg_subs").checked, specs:$("rg_specs").checked,
                presets:$("rg_presets").checked, dash:$("rg_dash").checked};
  if(!r){
    r = {id:uid("r"), name:nm, icon:$("rg_icon").value.trim()||"▣", kind:kind, builtin:false,
         layout:layout, statuses: kind==="assets" ? regStatusDraft.map(function(d){ return d.cur; })
                                                 : DEF_STATUSES.slice()};
    cfg.registries.push(r);
    saveCfg(); $("dlgReg").close();
    openReg(r.id, "categories");
    toast("Раздел создан");
    return;
  }
  r.name = nm; r.icon = $("rg_icon").value.trim()||"▣";
  r.layout = layout;
  var touched = [];
  if((r.kind||"assets")==="assets"){
    var gone = (r.statuses||[]).filter(function(st){
      return !regStatusDraft.some(function(d){ return d.old===st; }); });
    var hitCount = gone.length ? regItems(r.id).filter(function(it){ return gone.indexOf(it.status)!==-1; }).length : 0;
    if(hitCount && !confirm("Убираются статусы: "+gone.join(", ")+"."+
      "\nЗаписей с ними: "+hitCount+" — они получат статус «"+(regStatusDraft[0].cur)+"».\nПродолжить?")) return;
    touched = applyStatusChanges(r, regStatusDraft);
  }
  saveCfg();
  if(touched.length) saveItems(touched);
  $("dlgReg").close();
  toast("Настройки сохранены");
};

/* Удаляет раздел только главный администратор портала (и заводской тоже). Пустой — сразу (справочник можно
   забрать в другой раздел); с записями — только с переносом всего в выбранный раздел (/api/registries/delete). */
function canDelReg(){ return !!(me && me.owner); }
var regDelFrom = null;
function deleteRegistry(r){
  if(!canDelReg()){ toast("Удалять разделы может только главный администратор"); return; }
  if(cfg.registries.length<=1){ toast("Это последний раздел — удалить нельзя"); return; }
  regDelFrom = r;
  var sup = r.kind==="supplies";
  var n = sup ? 0 : regItems(r.id).length;
  var cCnt = regCats(r.id).length, tCnt = regTypes(r.id).length;
  var mCnt = (cfg.models||[]).filter(function(m){ return m.registryId===r.id; }).length;
  var dict = cCnt + tCnt + mCnt;
  var targets = cfg.registries.filter(function(x){ return x.id!==r.id && x.kind!=="supplies"; });
  $("rd_name").textContent = (r.icon||"▣") + " " + r.name + (r.builtin ? " (заводской)" : "");
  $("rd_what").textContent = sup
    ? "Раздел склада расходных материалов. Приход и выдача материалов останутся в базе и снова появятся, если завести такой раздел заново."
    : "Записей: " + n + " · категорий: " + cCnt + " · типов: " + tCnt + " · моделей: " + mCnt + ".";
  $("rd_intoWrap").hidden = sup || (!n && !dict) || !targets.length;
  $("rd_intoLbl").textContent = n ? "Куда перенести всё из раздела (обязательно)" : "Перенести справочник в";
  $("rd_into").innerHTML = (n ? '<option value="">— выберите раздел —</option>'
                              : '<option value="">— не переносить, удалить вместе с разделом —</option>') +
    targets.map(function(x){ return '<option value="'+esc(x.id)+'">'+esc((x.icon||"▣")+" "+x.name)+'</option>'; }).join("");
  $("rd_hint").textContent = n
    ? "Записи переедут со всеми данными (сотрудник, история, ремонты, прикреплённое), как кнопкой «В другой раздел»: "+
      "категории, типы, характеристики и модели заведутся в выбранном разделе, если их там нет. Потом раздел удалится."
    : (sup ? "" : "Раздел пустой — записей в нём нет.");
  $("rd_err").textContent = (n && !targets.length) ? "Перенести записи некуда: в учреждении нет другого раздела оборудования." : "";
  $("btnRdOk").disabled = !!(n && !targets.length);
  $("dlgRegDel").showModal();
}
$("btnRdCancel").onclick = function(){ $("dlgRegDel").close(); };
$("btnRdOk").onclick = function(){
  var r = regDelFrom; if(!r) return;
  var into = $("rd_intoWrap").hidden ? "" : $("rd_into").value;
  var n = r.kind==="supplies" ? 0 : regItems(r.id).length;
  if(n && !into){ $("rd_err").textContent = "Выберите раздел, куда перенести записи"; return; }
  $("btnRdOk").disabled = true; $("rd_err").textContent = "";
  api("/api/registries/delete", {registryId:r.id, intoId:into}).then(function(j){
    $("dlgRegDel").close();
    if(curReg===r.id){
      curReg = into || (cfg.registries.find(function(x){ return x.id!==r.id; })||{}).id || "";
      resetRegState();
    }
    toast("Раздел «" + j.name + "» удалён" + (j.into ? " — записей перенесено в «" + j.into + "»: " + j.moved : ""));
    return loadState();
  }).catch(function(e){
    $("rd_err").textContent = "Не удалено" + (e && e.message ? " — " + e.message : apiWhy(e));
  }).then(function(){ $("btnRdOk").disabled = false; });
};
$("btnRegDel").onclick = function(){
  var r = cfg.registries.find(function(x){ return x.id===editingReg; }); if(!r) return;
  $("dlgReg").close();
  deleteRegistry(r);
};

/* ================== дашборд раздела ================== */
function renderRegDash(){
  var list = regItems(), total = list.length;
  var html = tile("Всего позиций", total);
  statusesOf().forEach(function(st){
    html += tile(st, list.filter(function(i){ return i.status===st; }).length);
  });
  $("regStats").innerHTML = html;
  var cats = regCats().map(function(c){
    var ids = typesOf(c.id).map(function(t){ return t.id; });
    return {name:c.name, cnt:list.filter(function(i){ return ids.indexOf(i.type)!==-1; }).length};
  }).sort(function(a,b){ return b.cnt-a.cnt; });
  $("regByCat").innerHTML = cats.map(function(c){ return barRow(c.name, c.cnt, total); }).join("");
  $("regByCatEmpty").hidden = cats.length>0;
  var divs = cfg.divisions.map(function(d){
    return {name:d.name, cnt:list.filter(function(i){ return i.division===d.id; }).length};
  }).sort(function(a,b){ return b.cnt-a.cnt; });
  $("regByDiv").innerHTML = divs.map(function(d){ return barRow(d.name, d.cnt, total); }).join("");
  $("regByDivEmpty").hidden = divs.length>0;
}
