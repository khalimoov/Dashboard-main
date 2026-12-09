/* Роли и доступ.
   Часть страницы «Athena-отдела»; порядок файлов задан в web/index.html. */
"use strict";

/* ================== роли и доступ ==================
   Роль — таблица доступа и несколько галочек. В таблице у каждого раздела
   учёта, у IP-адресов, накладных и справочников свой уровень. Разделы учёта
   видят все, поэтому у них только «просмотр» и «редактирование»; справочник
   можно и закрыть. Строки, не связанные с разделом, — ключи с «@» (areaList
   приходит с сервера, там же уровень по умолчанию). */
var editingRole = null;

function staffOfRole(id){ return (cfg.staff||[]).filter(function(x){ return x.role===id; }).length; }
function permTitle(code){
  var p = permList.find(function(x){ return x.code===code; });
  return p ? p.title : code;
}
/* уровень строки «@…» у роли: не задан — по умолчанию строки */
function areaLevel(acc, a){
  var v = (acc || {})[a.key];
  if(["none","view","edit"].indexOf(v) === -1) v = a.def;
  if(a.group === "ledger" && v === "none") v = "view";
  return v;
}
/* кратко, что роль правит и что ей закрыто — для таблицы ролей */
function roleAccessText(r){
  var acc = r.regAccess || {};
  var edit = cfg.registries.filter(function(rg){ return roleRegLevel(acc, rg.id) === "edit"; })
    .map(function(rg){ return rg.name; })
    .concat(areaList.filter(function(a){ return areaLevel(acc, a) === "edit"; })
      .map(function(a){ return a.title; }));
  var shut = areaList.filter(function(a){ return areaLevel(acc, a) === "none"; })
    .map(function(a){ return a.title; });
  return (edit.length ? "правка: " + edit.join(", ") : "только просмотр") +
         (shut.length ? "; закрыто: " + shut.join(", ") : "");
}
/* Строка таблицы доступа: «Видит» и «Правит» галочками. Правит — значит и видит; у разделов учёта и
   IP/накладных «Видит» не снимается (их видят все). grp — regs | dicts (для кнопок «Всё правит»…). */
function accessRow(grp, attr, key, title, value, canHide){
  var see = value !== "none", edit = value === "edit";
  return '<tr data-grp="'+grp+'" '+attr+'="'+esc(key)+'">'+cellText(title)+
    '<td class="c"><input type="checkbox" class="js-see"'+(see?' checked':'')+(canHide?'':' disabled title="Видят все"')+
      ' aria-label="'+esc(title)+': видит"></td>'+
    '<td class="c"><input type="checkbox" class="js-edit"'+(edit?' checked':'')+' aria-label="'+esc(title)+': правит"></td></tr>';
}
function accessOf(tr){
  return tr.querySelector(".js-edit").checked ? "edit" : tr.querySelector(".js-see").checked ? "view" : "none";
}
$("dlgRole").addEventListener("change", function(e){
  var tr = e.target.closest("tr[data-grp]"); if(!tr) return;
  if(e.target.classList.contains("js-edit") && e.target.checked) tr.querySelector(".js-see").checked = true;
  if(e.target.classList.contains("js-see") && !e.target.checked) tr.querySelector(".js-edit").checked = false;
});
$("dlgRole").addEventListener("click", function(e){
  var b = e.target.closest("[data-all]"); if(!b || b.disabled) return;
  var p = b.dataset.all.split(":"), grp = p[0], lvl = p[1];
  $("dlgRole").querySelectorAll('tr[data-grp="'+grp+'"]').forEach(function(tr){
    var see = tr.querySelector(".js-see");
    tr.querySelector(".js-edit").checked = lvl === "edit";
    if(!see.disabled) see.checked = lvl !== "none";
  });
});
function renderRoles(){
  var q = $("qRole").value.trim().toLowerCase();
  var list = (cfg.roles||[]).filter(function(r){
    if(!q) return true;
    return [r.name, r.descr].join(" ").toLowerCase().indexOf(q)!==-1;
  });
  $("rolesBody").innerHTML = list.map(function(r, i){
    var perms = (r.perms||[]);
    var adm = perms.indexOf("admin")!==-1;
    var pText = adm ? "полный доступ"
      : (perms.length ? perms.map(permTitle).join(", ") : "—");
    var rText = adm ? "все разделы и справочники" : roleAccessText(r);
    return '<tr class="pick" data-r="'+esc(r.id)+'"><td class="num">'+(i+1)+'</td>'+
      '<td title="'+esc(r.name)+'">'+esc(r.name)+
        (r.builtin?' <span class="chip">заводская</span>':'')+
        (staffOfRole(r.id)?' <span class="chip">сотрудников: '+staffOfRole(r.id)+'</span>':'')+'</td>'+
      cellText(r.descr||"") + cellText(pText) +
      '<td class="hide-md" title="'+esc(rText)+'">'+esc(rText)+'</td>'+
      acts(!can("staff.manage") ? [] : ['<button class="ic js-redit" title="Изменить">✎</button>'].concat(
        r.builtin ? ['<button class="ic" disabled title="Заводская роль — удалить нельзя">✕</button>']
                  : ['<button class="ic btn-danger js-rdel" title="Удалить роль">✕</button>']))+'</tr>';
  }).join("");
  var e = $("rolesEmpty"); e.hidden = list.length>0;
  e.textContent = (cfg.roles||[]).length ? "Ничего не найдено." : "Роли не заведены.";
}
$("qRole").oninput = renderRoles;

function openRole(r){
  if(!can("staff.manage") && !r){ toast("Роли настраивает тот, кому выдано право"); return; }
  editingRole = r ? r.id : null;
  $("dlgRoleTitle").textContent = r ? ("Роль: "+r.name) : "Новая роль";
  $("rl_name").value = r ? r.name : "";
  $("rl_descr").value = r ? (r.descr||"") : "";
  var perms = r ? (r.perms||[]) : [];
  $("rl_perms").innerHTML = permList.map(function(pp){
    return '<label class="chk" style="display:flex;margin:0 0 6px"><input type="checkbox" data-perm="'+
      esc(pp.code)+'"'+(perms.indexOf(pp.code)!==-1?' checked':'')+'> '+esc(pp.title)+'</label>';
  }).join("");
  var acc = r ? (r.regAccess||{}) : {};
  /* разделы — все разделы учёта этого учреждения: заведённый новый раздел появится здесь сам */
  $("rl_regs").innerHTML = cfg.registries.map(function(rg){
    return accessRow("regs", "data-reg", rg.id, (rg.icon ? rg.icon + " " : "") + rg.name, roleRegLevel(acc, rg.id), false);
  }).concat(areaList.filter(function(a){ return a.group === "ledger"; }).map(function(a){
    return accessRow("regs", "data-area", a.key, a.title, areaLevel(acc, a), false);
  })).join("");
  $("rl_dicts").innerHTML = areaList.filter(function(a){ return a.group !== "ledger"; }).map(function(a){
    return accessRow("dicts", "data-area", a.key, a.title, areaLevel(acc, a), true);
  }).join("");
  $("btnRoleDel").hidden = !r || r.builtin;
  var mayRoles = can("staff.manage");
  $("dlgRole").querySelectorAll("input:not(.js-see),select,textarea,[data-all]").forEach(function(el){ el.disabled = !mayRoles; });
  if(!mayRoles) $("dlgRole").querySelectorAll(".js-see").forEach(function(el){ el.disabled = true; });
  $("btnRoleSave").hidden = !mayRoles;
  if(!mayRoles) $("btnRoleDel").hidden = true;
  $("dlgRole").showModal();
  setTimeout(function(){ $("rl_name").focus(); }, 30);
}
$("btnAddRole").onclick = function(){ openRole(null); };
$("btnRoleCancel").onclick = function(){ $("dlgRole").close(); };
$("rolesBody").addEventListener("click", function(e){
  var tr = e.target.closest("tr[data-r]"); if(!tr) return;
  var r = (cfg.roles||[]).find(function(x){ return x.id===tr.dataset.r; }); if(!r) return;
  if(e.target.classList.contains("js-rdel") && can("staff.manage")){
    if(staffOfRole(r.id)){ toast("Роль назначена сотрудникам — сначала переведите их на другую"); return; }
    if(!confirm("Удалить роль «"+r.name+"»?")) return;
    api("/api/roles/delete", {id:r.id})
      .then(function(){ toast("Роль удалена"); return loadState(); })
      .catch(function(err){
        if(err && err.error === "in_use") toast("Роль назначена сотрудникам");
        else if(err && err.error === "builtin") toast("Заводскую роль удалить нельзя");
        else apiError(err);
      });
    return;
  }
  openRole(r);
});
$("btnRoleDel").onclick = function(){
  var r = (cfg.roles||[]).find(function(x){ return x.id===editingRole; }); if(!r) return;
  $("dlgRole").close();
  if(staffOfRole(r.id)){ toast("Роль назначена сотрудникам — сначала переведите их на другую"); return; }
  if(!confirm("Удалить роль «"+r.name+"»?")) return;
  api("/api/roles/delete", {id:r.id})
    .then(function(){ toast("Роль удалена"); return loadState(); }).catch(apiError);
};
$("btnRoleSave").onclick = function(){
  var nm = $("rl_name").value.trim();
  if(!nm){ toast("Введите название роли"); return; }
  var perms = [];
  $("rl_perms").querySelectorAll("input:checked").forEach(function(el){ perms.push(el.dataset.perm); });
  /* роли общие на всю базу, а в окне — разделы только этого учреждения:
     уровни разделов других учреждений сохраняем как были */
  var old = (cfg.roles||[]).find(function(x){ return x.id===editingRole; });
  var access = JSON.parse(JSON.stringify((old && old.regAccess) || {}));
  $("dlgRole").querySelectorAll("tr[data-reg]").forEach(function(tr){
    access[tr.dataset.reg] = accessOf(tr) === "edit" ? "edit" : "view";
  });
  $("dlgRole").querySelectorAll("tr[data-area]").forEach(function(tr){
    access[tr.dataset.area] = accessOf(tr);
  });
  api("/api/roles", {id: editingRole || uid("role"), name: nm,
                     descr: $("rl_descr").value.trim(), perms: perms, regAccess: access})
    .then(function(){ $("dlgRole").close(); toast("Роль сохранена"); return loadState(); })
    .catch(apiError);
};

/* массовое удаление ролей: назначенные сотрудникам и заводские остаются */
bulkList("rolesBody", {
  attr:"r", noun:["роль", "роли", "ролей"],
  can:function(){ return can("staff.manage"); },
  del:function(ids, done){
    var busy = ids.filter(function(id){ return staffOfRole(id); });
    var rest = ids.filter(function(id){ return busy.indexOf(id) === -1; });
    if(!rest.length){ toast("Все выбранные роли назначены сотрудникам — сначала переведите их на другие"); return; }
    if(!confirm("Удалить: "+bulkNoun(BULK.rolesBody, rest.length)+"?"+
        (busy.length ? "\nОстанутся — назначены сотрудникам: "+busy.length+"." : ""))) return;
    bulkSeq(rest, function(id){ return api("/api/roles/delete", {id:id}); }).then(function(r){
      var builtin = r.bad.filter(function(e){ return e && e.error === "builtin"; }).length;
      toast("Удалено ролей: "+r.ok+(builtin ? "; заводские не удаляются: "+builtin : "")+
            (r.bad.length - builtin ? "; не получилось: "+(r.bad.length - builtin) : ""));
      done(); return loadState();
    });
  }
});
