/* Карточка записи оборудования.
   Часть страницы «Athena-отдела»; порядок файлов задан в web/index.html. */
"use strict";

/* ================== карточка записи ================== */
function opts(list, empty){
  return '<option value="">'+esc(empty)+'</option>' +
    list.map(function(o){ return '<option value="'+esc(o.id)+'">'+esc(o.name)+'</option>'; }).join("");
}
function refreshFilters(){
  var keep = {c:$("fCat").value, g:$("fSub").value, t:$("fType").value, s:$("fStatus").value,
              d:$("fDiv").value, p:$("fDep").value, m:$("fModel").value};
  $("fModel").innerHTML = opts(regModels(), "Все модели"); $("fModel").value = keep.m;
  $("fModel").hidden = !regModels().length;
  $("fCat").innerHTML = opts(regCats(), "Все категории"); $("fCat").value = keep.c;
  $("fSub").innerHTML = opts(subsOf(keep.c), "Все подкатегории"); $("fSub").value = keep.g;
  $("fType").innerHTML = opts(typesOf(keep.c, $("fSub").value), "Все наименования"); $("fType").value = keep.t;
  $("fDiv").innerHTML = opts(cfg.divisions, "Все подразделения"); $("fDiv").value = keep.d;
  $("fDep").innerHTML = depOptions(keep.d, "Все отделы"); $("fDep").value = keep.p;
  $("fStatus").innerHTML = '<option value="">Все статусы</option>' +
    statusesOf().map(function(s){ return '<option>'+esc(s)+'</option>'; }).join("");
  $("fStatus").value = keep.s;
  markFilters();
}
/* подписей у фильтров нет — активные подсвечиваем, чтобы было видно, что список сужен */
function markFilters(){
  var ids = ["fCat","fSub","fType","fModel","fStatus","fDiv","fDep","fAttach"], active = 0;
  ids.forEach(function(id){
    var el = $(id), on = !!el.value;
    el.classList.toggle("act", on);
    if(on) active++;
  });
  if(xferOnly) active++;
  /* отбор по клику по сотруднику и номенклатуре — кнопкой с именем, крестик снимает */
  var chips = [];
  if(fltOwner) chips.push(["owner", "Сотрудник: " + (ownerName(fltOwner) || fltOwner)]);
  if(fltNom) chips.push(["nom", "Номенклатурный: " + fltNom]);
  active += chips.length;
  var box = $("fltChips");
  if(box) box.innerHTML = chips.map(function(c){
    return '<span class="chip">'+esc(c[1])+'<button class="x js-unflt" data-f="'+c[0]+'" title="Снять отбор">✕</button></span>';
  }).join("");
  $("btnReset").hidden = !active;
  $("btnReset").textContent = active>1 ? ("Сбросить · "+active) : "Сбросить";
}
function refreshSubSelect(catId, keep){
  var list = subsOf(catId);
  $("f_sub").innerHTML = list.length ? opts(list, "— не указана —") : '<option value="">— подкатегорий нет —</option>';
  if(keep && list.some(function(g){ return g.id===keep; })) $("f_sub").value = keep;
}
function refreshTypeSelect(catId, subId, keep){
  var list = typesOf(catId, subId);
  $("f_type").innerHTML = list.length ? opts(list, "— не указан —") : '<option value="">— здесь типов нет —</option>';
  if(keep && list.some(function(t){ return t.id===keep; })) $("f_type").value = keep;
}
function refreshOwnerSelect(cur){
  var html = opts(cfg.users, "— не указан —");
  if(cur && !byId("users", cur)) html += '<option value="'+esc(cur)+'" selected>'+esc(cur)+' (текстом)</option>';
  $("f_owner").innerHTML = html;
  if(cur) $("f_owner").value = cur;
}
/* Характеристика, которой может быть несколько, живёт слотами. Первый слот —
   это сам id характеристики, дальше к нему приписывается номер: «s1», «s1#2»,
   «s1#3». Так всё, что читает specs[id], продолжает видеть основное значение,
   а лишние строки не мешаются. */
function slotKey(id, n){ return n > 1 ? id + "#" + n : id; }
function slotNum(key){
  var i = String(key).indexOf("#");
  return i === -1 ? 1 : (parseInt(key.slice(i + 1), 10) || 1);
}
function slotLabel(sp, n){ return sp.name + (n > 1 ? " " + n : ""); }
/* какие слоты заведены у характеристики: первый всегда, дальше — по значениям
   и по служебным сведениям (слот могли добавить и ещё не заполнить) */
function slotsOf(sp, values){
  var out = [1];
  for(var n = 2; n <= 40; n++){
    var k = slotKey(sp.id, n);
    if((values && values[k] !== undefined) || curSlots[k]) out.push(n);
  }
  return out;
}
var curSlots = {};      /* {ключ: {src, off}} — откуда строка и когда сняли */

/* Характеристики записи, у которых разрешено несколько значений. */
function multiSpecsOf(it){
  if(!it) return [];
  return specsOf(it.type).filter(function(sp){ return sp.multi; });
}
/* Первый свободный слот характеристики у записи: занятыми считаем и те,
   что «сняты» — место держится за прежней деталью, пока её не уберут. */
function freeSlot(it, specId){
  var vals = (it && it.specs) || {}, meta = (it && it.specSlots) || {};
  for(var n = 1; n <= 40; n++){
    var k = slotKey(specId, n);
    if(!vals[k] && !meta[k]) return n;
  }
  return 0;
}
/* Кладёт значение в свободную строку характеристики. Возвращает подпись
   строки («HDD 2») или пусто, если места не нашлось. */
function fillSlot(it, specId, value, src){
  var sp = cfg.specs.find(function(x){ return x.id === specId; });
  if(!it || !sp || !value) return "";
  var n = freeSlot(it, specId);
  if(!n) return "";
  var key = slotKey(specId, n);
  it.specs = it.specs || {};
  it.specSlots = it.specSlots || {};
  it.specs[key] = String(value);
  it.specSlots[key] = {src: src || ""};
  return slotLabel(sp, n);
}

function specField(s, values, noneMap, status, addHtml){
  var none = !!(noneMap && noneMap[s.id]);
  var v = (!none && values && values[s.id]) ? values[s.id] : "";
  var must = specReq(s, status, cardNoOwner(status));
  var lbl = esc(s.name) + (s.unit ? ', '+esc(s.unit) : '') +
    (must ? ' <span class="req" title="обязательное поле">*</span>' : '') +
    (s.subcategoryId ? ' <span class="chip">станд.</span>' : '') +
    (s.uniq ? ' <span class="chip">не повторяется</span>' : ''), inp;
  var pools = poolsForSpec(s);
  if(s.kind==="list"){
    inp = '<select data-spec="'+esc(s.id)+'"'+(none?' disabled':'')+'><option value=""></option>'+
      /* значение, которого больше нет в вариантах (убрали в «Характеристиках»), остаётся выбранным — не стираем молча */
      (v && (s.options||[]).indexOf(v)===-1
        ? '<option value="'+esc(v)+'" selected>'+esc(v)+' (нет в списке)</option>' : '')+
      (s.options||[]).map(function(o){ return '<option'+(o===v?' selected':'')+'>'+esc(o)+'</option>'; }).join("")+'</select>';
  } else if(pools.length){
    /* адрес вводится последним октетом; если диапазонов несколько — их выбирают тут же */
    var act = pools[0];
    if(v){
      var hit = pools.find(function(x){ return v.indexOf(x.prefix)===0; });
      if(hit) act = hit;
    }
    var host = v ? (v.indexOf(act.prefix)===0 ? v.slice(act.prefix.length) : v) : "";
    var headHtml = pools.length > 1
      ? '<select data-poolsel="'+esc(s.id)+'"'+(none?' disabled':'')+' title="диапазон">'+
          pools.map(function(x){
            return '<option value="'+esc(x.id)+'"'+(x.id===act.id?' selected':'')+
              ' title="'+esc(x.name)+'">'+esc(x.prefix)+'</option>'; }).join("")+
        '</select>'
      : '<span>'+esc(act.prefix)+'</span>';
    inp = '<div class="pre">'+headHtml+
      '<input type="text" inputmode="numeric" data-spec="'+esc(s.id)+'" data-prefix="'+esc(act.prefix)+'"'+
      (none?' disabled':'')+' placeholder="'+act.from+'–'+act.to+'" value="'+esc(host)+'"></div>';
  } else {
    var t = s.kind==="number" ? "number" : s.kind==="date" ? "date" : "text";
    inp = '<input type="'+t+'" data-spec="'+esc(s.id)+'"'+(none?' disabled':'')+
      (PLACE[s.kind] ? ' placeholder="'+PLACE[s.kind]+'"' : '')+' value="'+esc(v)+'">';
  }
  var chk = s.opt ? '<label class="chk"><input type="checkbox" data-none="'+esc(s.id)+'"'+(none?' checked':'')+
    '> нет значения (не используется)</label>' : '';
  /* «из AD» — взять заново у ответственного сотрудника (adFill); под полем — что нашлось в AD */
  var adHtml = '';
  if(AD_KIND[s.kind]){
    addHtml = (addHtml || '') + '<button type="button" class="spec-add js-adfill" data-s="'+esc(s.id)+'" '+
      'title="Взять из AD у ответственного сотрудника">↻ из AD</button>';
    adHtml = '<div class="ad-hint" data-adhint="'+esc(s.id)+'"></div>';
  }
  /* IP «из сети» — адрес по имени ПК из DNS (netLookup); под полем — что нашлось */
  if(s.kind === "ip" && !s.multi && cardHasPc){
    addHtml = (addHtml || '') + '<button type="button" class="spec-add js-netfill" data-s="'+esc(s.id)+'" '+
      'title="Взять адрес по имени ПК из DNS">↻ из сети</button>';
    adHtml = '<div class="ad-hint" data-nethint="'+esc(s.id)+'"></div>';
  }
  /* «+ ещё» — в заголовке поля справа, а не отдельной ячейкой сетки: так поля стоят ровными рядами */
  var head = addHtml ? '<div class="spec-head"><label>'+lbl+'</label>'+addHtml+'</div>' : '<label>'+lbl+'</label>';
  return '<div class="field">'+head+inp+chk+adHtml+'<div class="err" data-err="'+esc(s.id)+'"></div></div>';
}
function renderSpecFields(typeId, values, noneMap){
  var list = specsOf(typeId), box = $("specFields"), status = $("f_status").value;
  cardHasPc = list.some(function(sp){ return sp.kind === "adpc"; });
  if(!list.length){
    box.innerHTML = '<div class="note">Характеристики не заданы.</div>'; return;
  }
  /* поля идут группами: без группы, затем по наборам, из которых они пришли */
  var groups = [], map = {};
  list.forEach(function(sp){
    var g = sp.group || "";
    if(!map[g]){ map[g] = {name:g, items:[]}; groups.push(map[g]); }
    map[g].items.push(sp);
  });
  box.innerHTML = groups.map(function(g){
    var head = "";
    if(g.name){
      var later = g.items.some(function(sp){ return sp.req && !specReq(sp, status); });
      var adFree = g.items.some(function(sp){ return specReq(sp, status) && !specReq(sp, status, cardNoOwner(status)); });
      head = '<div class="grphead">'+esc(g.name)+
        (later ? '<span class="chip">при статусе «'+esc(status)+'» можно заполнить позже</span>' : '')+
        (adFree ? '<span class="chip">без сотрудника поля из AD — по желанию</span>' : '')+'</div>';
    }
    return head + '<div class="grid3" style="margin-top:8px">' +
      g.items.map(function(sp){
        if(!sp.multi) return specField(sp, values, noneMap, status);
        var slots = slotsOf(sp, values);
        return slots.map(function(n, i){
          return specSlotField(sp, n, values, noneMap, status, i === slots.length - 1 ? specAddBtn(sp) : "");
        }).join("");
      }).join("") + '</div>';
  }).join("");
  adHints();
  netHints();
}

/* ================== характеристики «из AD» ================== */
/* Вид значения «Учётная запись AD» / «Имя ПК в AD» (core.js AD_KIND): выбрали ответственного — подставляем его
   логин и компьютер, у которого в «Описании» AD его Ф.И.О. или имя по схеме из логина: II.Ivanov →
   IVANOV-II (сервер: /api/persons/<id>/ad). Поле остаётся обычным текстом: поправить руками можно,
   «↻ из AD» берёт заново. Старые записи разом — «Изменить… → Из AD» (bulkAdFill). */
var adLast = null, adSeq = 0;   /* последний ответ AD {pid, login, pcs, message} — для подсказок под полями */
var cardHasPc = false;          /* у типа есть «Имя ПК в AD» — у полей IP кнопка «↻ из сети» (netLookup) */
function adSpecs(){
  return specsOf($("f_type").value).filter(function(sp){ return AD_KIND[sp.kind]; });
}
/* поле, которое можно заполнить: есть, не заблокировано, не отмечено «нет значения» */
function adField(sp){
  var el = document.querySelector('#specFields [data-spec="'+sp.id+'"]');
  var none = document.querySelector('#specFields [data-none="'+sp.id+'"]');
  return el && !el.disabled && !(none && none.checked) ? el : null;
}
function adOwner(){ return $("wrapOwner").hidden ? "" : $("f_owner").value; }
/* за записью нет сотрудника: склад и списание, закреплено за местом или за другим оборудованием (core.js specReq) */
function cardNoOwner(status){ return ownerless(status) || ($("f_holder").value || "person") !== "person"; }
/* mode: "owner" — сменили сотрудника: учётная запись — всегда его (нет в AD — поле пустеет);
         "button" — «↻ из AD»: то же, но найденное только добавляет, а не стирает;
         "open"  — открыли карточку или сменили тип: заполняем только пустые поля */
function adFill(mode){
  var list = adSpecs(); if(!list.length) return;
  var pid = adOwner(), seq = ++adSeq;
  if(!pid){
    adLast = null;
    if(mode === "owner") list.forEach(function(sp){ var el = adField(sp); if(el && sp.kind === "adlogin") el.value = ""; });
    if(mode === "button") toast(!$("wrapOwner").hidden ? "Сначала выберите ответственного сотрудника"
      : $("f_holder").value === "place" && !ownerless($("f_status").value)
        ? "ПК закреплён за местом — сотрудника нет, впишите вручную"
        : "За записью не числится сотрудник — брать из AD не у кого");
    adHints(); netLookup("open"); return;
  }
  var free = list.filter(function(sp){ var el = adField(sp); return el && (mode !== "open" || !el.value.trim()); });
  if(!free.length){ netLookup("open"); return; }
  adLast = {pid: pid, wait: true};
  adHints();
  api("/api/persons/" + encodeURIComponent(pid) + "/ad").then(function(d){
    if(seq !== adSeq || adOwner() !== pid) return;
    adLast = {pid: pid, login: d.login || "", pcs: d.pcs || [], guess: d.guess || [], message: d.message || ""};
    var pcs = adLast.pcs.filter(function(p){ return !p.disabled; });
    if(!pcs.length) pcs = adLast.pcs;
    list.forEach(function(sp){
      var el = adField(sp); if(!el) return;
      var cur = el.value.trim();
      if(mode === "open" && cur) return;
      if(sp.kind === "adlogin"){
        if(adLast.login) el.value = adLast.login;
        else if(mode === "owner") el.value = "";
      } else if(pcs.length && !pcs.some(function(p){ return p.name.toLowerCase() === cur.toLowerCase(); })){
        /* компьютер не нашёлся — имя остаётся: тот же ПК мог перейти к человеку, у которого в AD ещё не поправили */
        el.value = pcs[0].name;
      }
    });
    if(document.querySelector("#specFields .err:not(:empty)")) validateSpecs();
    adHints();
    netLookup("open");   /* имя ПК могло появиться только что — его адрес */
  }).catch(function(e){
    if(seq !== adSeq || (e && e.auth)) return;
    adLast = {pid: pid, login: "", pcs: [], message: "AD: не удалось" + apiWhy(e)};
    adHints();
    netLookup("open");
  });
}
function adHints(){
  adSpecs().forEach(function(sp){
    var box = document.querySelector('#specFields [data-adhint="'+sp.id+'"]'); if(!box) return;
    var a = adLast, el = adField(sp), html = "";
    if(a && a.pid === adOwner() && el){
      if(a.wait) html = 'ищу в AD…';
      else if(sp.kind === "adlogin"){
        if(!a.login) html = 'в AD учётной записи сотрудника не нашлось';
      } else if(a.message && !a.pcs.length) html = esc(a.message);
      else if(!a.pcs.length) html = 'в AD нет компьютера ни с Ф.И.О. сотрудника в «Описании»' +
        (a.guess && a.guess.length ? ', ни с именем ' + esc(a.guess[0]) + ' по его логину' : '');
      else {
        var cur = el.value.trim().toLowerCase();
        if(a.pcs.length > 1 || a.pcs[0].name.toLowerCase() !== cur)
          html = (a.pcs.length > 1 ? 'компьютеры сотрудника в AD: ' : 'в AD: ') + a.pcs.map(function(p){
            var tip = [p.by === "login" ? "найден по имени из логина " + a.login : "", p.os,
                       p.lastLogon ? "последний вход " + fmtWhen(p.lastLogon) : "", p.disabled ? "отключён в AD" : ""]
              .filter(Boolean).join(" · ");
            return '<button type="button" class="chip js-adpick'+(p.name.toLowerCase() === cur ? ' on' : '')+'" '+
              'data-s="'+esc(sp.id)+'" data-v="'+esc(p.name)+'" title="'+esc(tip)+'">'+esc(p.name)+
              (p.disabled ? ' (откл.)' : '')+'</button>';
          }).join(" ");
      }
    }
    box.innerHTML = html;
    box.hidden = !html;
  });
}

/* ================== IP «из сети» ==================
   Адрес ПК знает DNS по его имени из «Имя ПК в AD» (netscan-ad.js; сервер: /api/netscan/pcs — спрашивает сразу,
   не дожидаясь обхода). Пустое поле IP заполняем сами, если адрес ему годится (пул, не занят, не в резерве: ipFit).
   Вписанный другой — не трогаем, а подсказываем «по сети сейчас …»: адрес мог дать DHCP. «↻ из сети» ставит
   найденное и поверх вписанного. */
var netLast = null, netSeq = 0;   /* {pc, ips, wait, message} — что DNS ответил про имя ПК в карточке */
function cardPc(){
  var sp = specsOf($("f_type").value).find(function(s){ return s.kind === "adpc"; });
  var el = sp && adField(sp);
  return el ? pcKey(el.value) : "";
}
function cardIpSpecs(){
  return cardHasPc ? specsOf($("f_type").value).filter(function(s){ return s.kind === "ip" && !s.multi; }) : [];
}
/* адрес в поле: у поля с пулами — выбрать пул и вписать последний октет */
function setIpField(sp, el, ip){
  if(el.dataset.prefix === undefined){ el.value = ip; return true; }
  var pl = poolsForSpec(sp).find(function(x){ return ip.indexOf(x.prefix) === 0 && /^\d{1,3}$/.test(ip.slice(x.prefix.length)); });
  if(!pl) return false;
  var sel = document.querySelector('#specFields [data-poolsel="'+sp.id+'"]');
  if(sel) sel.value = pl.id;
  el.dataset.prefix = pl.prefix; el.placeholder = pl.from + "–" + pl.to;
  el.value = ip.slice(pl.prefix.length);
  return true;
}
/* mode: "open" — открыли карточку или появилось имя ПК: только пустое поле и только годный адрес;
         "button" — «↻ из сети»: ставим найденное, что бы ни было вписано */
function netLookup(mode){
  if(!cardIpSpecs().length) return;
  var pc = cardPc(), seq = ++netSeq;
  if(!pc){
    netLast = null; netHints();
    if(mode === "button") toast("Сначала нужно имя ПК: заполните «" +
      ((specsOf($("f_type").value).find(function(s){ return s.kind === "adpc"; }) || {}).name || "Имя ПК") + "»");
    return;
  }
  if(netLast && netLast.pc === pc && !netLast.wait){ netApply(mode); return; }
  netLast = {pc: pc, wait: true}; netHints();
  api("/api/netscan/pcs", {names: [pc]}).then(function(d){
    if(seq !== netSeq || cardPc() !== pc) return;
    netLast = {pc: pc, ips: (d.ips || {})[pc] || []};
    netApply(mode);
  }).catch(function(e){
    if(seq !== netSeq || (e && e.auth)) return;
    var ip = netIpOfPc(pc);   /* сервер не ответил — что знает последний обход */
    netLast = {pc: pc, ips: ip ? [ip] : [], message: ip ? "" : "DNS: не удалось" + apiWhy(e)};
    netApply(mode);
  });
}
function netApply(mode){
  var ip = pickIp(netLast && netLast.ips), changed = false;
  if(ip) cardIpSpecs().forEach(function(sp){
    var el = adField(sp); if(!el) return;
    var cur = fieldValue(el);
    if(cur === ip || (cur && mode !== "button")) return;
    if(mode !== "button" && ipFit(sp, ip, poolsForSpec(sp), editingId)) return;
    if(setIpField(sp, el, ip)) changed = true;
    else if(mode === "button") toast("Адрес " + ip + " вне диапазонов поля «" + sp.name + "»");
  });
  else if(mode === "button" && netLast && !netLast.message)
    toast("ПК " + netLast.pc + " в DNS не найден — давно не включался или имя с ошибкой");
  if(changed || document.querySelector("#specFields .err:not(:empty)")) validateSpecs();
  netHints();
}
function netHints(){
  cardIpSpecs().forEach(function(sp){
    var box = document.querySelector('#specFields [data-nethint="'+sp.id+'"]'); if(!box) return;
    var a = netLast, el = adField(sp), html = "";
    if(a && el && a.pc === cardPc()){
      var ip = pickIp(a.ips), cur = fieldValue(el);
      if(a.wait) html = "ищу " + esc(a.pc) + " в DNS…";
      else if(!ip) html = esc(a.message || ("ПК " + a.pc + " в DNS не найден"));
      else if(cur !== ip){
        var ns = netOf(ip), bad = ipFit(sp, ip, poolsForSpec(sp), editingId);
        html = "по сети " + esc(a.pc) + (cur ? " сейчас на " : ": ") +
          '<button type="button" class="chip js-netpick" data-s="'+esc(sp.id)+'" data-v="'+esc(ip)+'" '+
          'title="подставить этот адрес">'+esc(ip)+'</button>' +
          (ns && ns.lastCheck ? (ns.alive ? " · в сети" : " · не отвечает") : "") + (bad ? " · " + esc(bad) : "");
      }
    }
    box.innerHTML = html;
    box.hidden = !html;
  });
}

$("specFields").addEventListener("click", function(e){
  var btn = e.target.closest(".js-adfill"), pick = e.target.closest(".js-adpick");
  var nbtn = e.target.closest(".js-netfill"), npick = e.target.closest(".js-netpick");
  if(!btn && !pick && !nbtn && !npick) return;
  e.preventDefault();
  if(nbtn){ if(cardEditable) netLookup("button"); return; }
  if(npick){
    var sp = byId("specs", npick.dataset.s), f = sp && adField(sp);
    if(!f || !cardEditable) return;
    if(setIpField(sp, f, npick.dataset.v)){ validateSpecs(); netHints(); }
    else toast("Адрес " + npick.dataset.v + " вне диапазонов поля «" + sp.name + "»");
    return;
  }
  if(btn){ if(cardEditable) adFill("button"); return; }
  var el = document.querySelector('#specFields [data-spec="'+pick.dataset.s+'"]');
  if(el && !el.disabled){ el.value = pick.dataset.v; adHints(); netLookup("open"); }
});
$("specFields").addEventListener("input", function(e){
  if(e.target.dataset && e.target.dataset.spec && adLast) adHints();
  if(netLast) netHints();
});
/* имя ПК вписали руками — ищем его адрес, когда ввод закончен */
$("specFields").addEventListener("change", function(e){
  var sp = e.target.dataset && e.target.dataset.spec && byId("specs", e.target.dataset.spec);
  if(sp && sp.kind === "adpc") netLookup("open");
});
/* Добавленная строка: та же разметка, что и у основной, но с другим ключом,
   своей подписью и кнопками «снять» / «вернуть» / «убрать». */
function specSlotField(sp, n, values, noneMap, status, addHtml){
  if(n === 1) return specField(sp, values, noneMap, status, addHtml);
  var key = slotKey(sp.id, n), meta = curSlots[key] || {};
  var fake = {};
  for(var k in sp) if(Object.prototype.hasOwnProperty.call(sp, k)) fake[k] = sp[k];
  fake.id = key;
  fake.name = slotLabel(sp, n);
  fake.req = false;               /* обязательной бывает только первая строка */
  fake.uniq = false;
  fake.subcategoryId = "";        /* значок «станд.» у добавленной строки ни к чему */
  var html = specField(fake, values, noneMap, status, addHtml);
  var marks = meta.src ? '<span class="chip" title="строка появилась от установленной запчасти">⚙</span>' : "";
  if(meta.off){
    marks += '<span class="chip">снято ' + esc(fmtDate(meta.off)) + '</span>' +
             '<button class="btn-sm js-slotback" data-k="' + esc(key) + '">Вернуть</button>';
  } else {
    marks += '<button class="btn-sm js-slotoff" data-k="' + esc(key) + '">Снять</button>';
  }
  marks += '<button class="ic btn-danger js-slotdel" data-k="' + esc(key) + '" title="Убрать строку">✕</button>';
  return html.replace('<div class="err"', '<div class="row" style="margin-top:6px">' + marks + '</div><div class="err"');
}
function specAddBtn(sp){
  return '<button type="button" class="spec-add js-slotadd" data-s="' + esc(sp.id) + '" title="Добавить ещё ' +
    esc(sp.name) + ' (ещё одна планка, диск, видеокарта…)">+ ещё</button>';
}
/* Кнопки добавленных строк. Значения перечитываем до перерисовки, иначе
   набранное в соседних полях пропадёт. */
function slotValues(){
  var cur = {};
  document.querySelectorAll("#specFields [data-spec]").forEach(function(el){
    cur[el.dataset.spec] = fieldValue(el); });
  return cur;
}
$("specFields").addEventListener("click", function(e){
  var add = e.target.closest(".js-slotadd");
  var off = e.target.closest(".js-slotoff");
  var back = e.target.closest(".js-slotback");
  var del = e.target.closest(".js-slotdel");
  if(!add && !off && !back && !del) return;
  e.preventDefault();
  var cur = slotValues(), none = currentNone();
  if(add){
    var sp = cfg.specs.find(function(x){ return x.id === add.dataset.s; });
    if(sp){
      var n = 2;
      while(cur[slotKey(sp.id, n)] !== undefined || curSlots[slotKey(sp.id, n)]) n++;
      curSlots[slotKey(sp.id, n)] = {};
      cur[slotKey(sp.id, n)] = "";
    }
  } else if(off){
    /* «снято» — значение остаётся видимым, пока на это место не поставят новое */
    curSlots[off.dataset.k] = curSlots[off.dataset.k] || {};
    curSlots[off.dataset.k].off = today();
  } else if(back){
    if(curSlots[back.dataset.k]) delete curSlots[back.dataset.k].off;
  } else if(del){
    delete curSlots[del.dataset.k];
    delete cur[del.dataset.k];
  }
  renderSpecFields($("f_type").value, cur, none);
});

/* перерисовать поля, сохранив введённое (нужно при смене статуса) */
function refreshSpecFields(){
  var cur = {}, none = currentNone();
  document.querySelectorAll("#specFields [data-spec]").forEach(function(el){ cur[el.dataset.spec]=fieldValue(el); });
  renderSpecFields($("f_type").value, cur, none);
  if($("attLockNote")) lockAttached();
}
function fieldValue(el){
  if(!el) return "";
  var v = String(el.value||"").trim();
  var pre = (el.dataset && el.dataset.prefix) || "";
  return v ? pre + v : "";
}
function currentNone(){
  var m = {};
  document.querySelectorAll("#specFields [data-none]").forEach(function(el){ if(el.checked) m[el.dataset.none]=true; });
  return m;
}
function validateSpecs(){
  var list = specsOf($("f_type").value), bad = [], none = currentNone();
  document.querySelectorAll("#specFields .err").forEach(function(d){ d.textContent=""; });
  document.querySelectorAll("#specFields [data-spec]").forEach(function(el){ el.classList.remove("bad"); });
  list.forEach(function(sp){
    var el = document.querySelector('#specFields [data-spec="'+sp.id+'"]');
    var val = !none[sp.id] ? fieldValue(el) : "";
    var msg = "";
    if(none[sp.id]) msg = "";
    else if(!val){ if(specReq(sp, $("f_status").value, cardNoOwner($("f_status").value))) msg = "Заполните поле" + (sp.opt ? " или отметьте «нет значения»" : ""); }
    else {
      msg = formatError(sp, val);
      if(!msg && sp.kind==="ip") msg = ipPoolProblem(val, poolsForSpec(sp));
      if(!msg && sp.uniq){
        var d = findDuplicate(sp, val, editingId);
        if(d) msg = "Уже занято: " + (d.inv || typeName(d.type) || "другая позиция") +
          (d.owner ? " — "+ownerName(d.owner) : "");
        if(!msg && sp.kind==="ip"){
          var res = cfg.ipReserved.find(function(r){ return r.ip===val; });
          if(res) msg = "адрес в резерве" + (resLabel(res) ? ": "+resLabel(res) : "");
        }
      }
    }
    if(msg){
      bad.push(sp.name + ": " + msg);
      var box = document.querySelector('#specFields [data-err="'+sp.id+'"]');
      if(box) box.textContent = msg;
      if(el) el.classList.add("bad");
    }
  });
  return bad;
}
$("specFields").addEventListener("change", function(e){
  var ps = e.target.dataset && e.target.dataset.poolsel;
  if(ps){
    var pl = poolById(e.target.value);
    var f = document.querySelector('#specFields [data-spec="'+ps+'"]');
    if(pl && f){
      f.dataset.prefix = pl.prefix;
      f.placeholder = pl.from+"–"+pl.to;
    }
    validateSpecs();
    return;
  }
  var id = e.target.dataset && e.target.dataset.none;
  if(id){
    var f = document.querySelector('#specFields [data-spec="'+id+'"]');
    if(f){ f.disabled = e.target.checked; if(e.target.checked) f.value = ""; }
  }
  validateSpecs();
});
$("specFields").addEventListener("input", function(){ validateSpecs(); });

/* набор полей под выбранный статус: приём на склад — количество,
   ремонт — мастер, списание — дата и причина */
/* на складе и в списании техника ничья — поля сотрудника прячем */
/* Статусы, при которых техника ни за кем не числится. «На списание» тоже:
   из подразделения её уже забрали, а решения комиссии ждут месяцами.
   Кто был ответственным — остаётся в истории записи. */
function ownerless(st){ return st===ST_STOCK || st===ST_OFF || st===ST_TOOFF; }
function whCode(id){
  var w = (cfg.warehouses || []).find(function(x){ return x.id === id; });
  return w ? (w.code || w.name || "") : "";
}
function whName(id){
  var w = (cfg.warehouses || []).find(function(x){ return x.id === id; });
  return w ? ((w.code ? w.code + " · " : "") + (w.name || "")) : "";
}
function fillWarehouses(sel){
  $("f_wh").innerHTML = '<option value="">— не указан —</option>' +
    (cfg.warehouses || []).map(function(w){
      return '<option value="'+esc(w.id)+'"'+(sel===w.id?" selected":"")+'>'+
             esc((w.code ? w.code + " · " : "") + (w.name || ""))+'</option>'; }).join("");
  /* у расходных материалов склада нет — они лежат общей кучей */
  $("wrapWh").hidden = isSupplyReg(curReg);
  /* обязателен, только когда есть из чего выбрать (та же проверка — в btnSave) */
  document.querySelector('label[for="f_wh"]').innerHTML = "Склад" +
    ((cfg.warehouses || []).length ? ' <span class="req" title="обязательное поле">*</span>' : '');
}
function syncStatusFields(){
  var st = $("f_status").value, isNew = !editingId;
  var prevIt = editingId ? items.find(function(x){ return x.id===editingId; }) : null;
  var back = !!(prevIt && prevIt.status===ST_REPAIR && st!==ST_REPAIR);   /* вернули из ремонта */
  var noOwner = ownerless(st), holder = $("f_holder").value || "person";
  $("wrapHolder").hidden = noOwner;
  $("wrapOwner").hidden = noOwner || holder !== "person";
  $("wrapDiv").hidden   = noOwner || holder !== "person";
  $("wrapDep").hidden   = noOwner || holder !== "person";
  /* за сотрудником место необязательно: «где стоит», если не в его кабинете */
  $("wrapPlace").hidden = noOwner || holder === "item";
  var blank = $("f_place").querySelector('option[value=""]');
  if(blank && cfg.places.length) blank.textContent = holder === "person" ? "— в кабинете сотрудника —" : "— выберите место —";
  $("wrapParent").hidden = noOwner || holder !== "item";
  $("wrapHide").hidden   = noOwner || holder !== "item";
  var wantQty = (st===ST_STOCK && isNew), wantRep = (st===ST_REPAIR);
  var wantOff = (st===ST_OFF), wantReady = (st===ST_READY);
  var wantToOff = (st===ST_TOOFF);   /* передали комиссии, ждём решения */
  $("wrapQty").hidden    = !wantQty;
  $("wrapMaster").hidden = !wantRep;
  $("wrapSDate").hidden  = !(wantRep || wantOff || wantReady || wantToOff || back);
  $("wrapSNote").hidden  = !(wantRep || wantOff || wantReady || wantToOff || back);
  $("statusExtra").hidden = !(wantQty || wantRep || wantOff || wantReady || wantToOff || back);
  $("seTitle").textContent = wantReady ? "Отремонтировано, ждёт установки"
    : back ? "Возврат из ремонта"
    : wantQty ? "Приём на склад"
    : wantRep ? "Передача в ремонт" : wantOff ? "Списание"
    : wantToOff ? "Передача на списание — ждём решения комиссии" : "";
  var useMark = (st===ST_USE) ? ' <span class="req" title="обязательное поле">*</span>' : '';
  document.querySelector('label[for="f_owner"]').innerHTML = "Ответственный сотрудник" + useMark;
  document.querySelector('label[for="f_div"]').innerHTML   = "Подразделение" + useMark;
  document.querySelector('label[for="f_dep"]').innerHTML   = "Отдел" + useMark;
  document.querySelector('label[for="f_place"]').innerHTML = holder === "person" ? "Где стоит" : "Место" + useMark;
  document.querySelector('label[for="f_parent"]').innerHTML = "Прикрепить к оборудованию" + useMark;
  document.querySelector('label[for="f_sdate"]').textContent =
    (back || wantReady) ? "Дата возврата" : wantToOff ? "Дата передачи" : "Дата";
  document.querySelector('label[for="f_snote"]').textContent =
    (back || wantReady) ? "Что сделали" : "Примечание к статусу";
  if(back){
    /* поля из ремонта заменяем на пустые — сюда пишут результат, а не причину */
    if($("f_snote").value === (prevIt.statusNote||"")) $("f_snote").value = "";
    if(!$("f_sdate").value || $("f_sdate").value === (prevIt.statusDate||"")) $("f_sdate").value = today();
  }
  if(wantRep){
    $("f_master").disabled = !cardEditable;
    var keep = $("f_master").value, ms = masters();
    $("f_master").innerHTML = ms.length
      ? '<option value="">— не назначен —</option>' + ms.map(function(m){
          return '<option value="'+esc(m.id)+'">'+esc(m.name)+(m.position?" — "+esc(m.position):"")+'</option>'; }).join("")
      : '<option value="">— мастера не отмечены: роль «Мастер» в карточке пользователя портала —</option>';
    if(keep && ms.some(function(m){ return m.id===keep; })) $("f_master").value = keep;
  }
  if((wantRep || wantOff) && !$("f_sdate").value) $("f_sdate").value = today();
}
$("f_status").onchange = function(){ syncStatusFields(); refreshSpecFields(); validateSpecs(); adFill("open"); };
/* Прикреплённое повторяет основное: статус, склад, ремонт и характеристики у
   него не правятся — они приходят от оборудования, к которому оно прикреплено.
   Чтобы что-то менять, сначала открепляют (выбирают «За сотрудником»). */
var cardEditable = true;
function lockAttached(){
  var it = editingId ? items.find(function(x){ return x.id===editingId; }) : null;
  var parent = ($("f_holder").value === "item" && $("f_parent").value)
    ? items.find(function(x){ return x.id===$("f_parent").value; }) : null;
  var lock = !!(it && parent);
  if(lock){
    $("f_status").value = parent.status || $("f_status").value;
    $("f_wh").value = parent.warehouse || "";
  }
  ["f_status","f_wh","f_master","f_sdate","f_snote","f_qty"].forEach(function(id){
    $(id).disabled = !cardEditable || lock;
  });
  document.querySelectorAll("#specFields input, #specFields select, #specFields textarea").forEach(function(el){
    el.disabled = !cardEditable || lock;
  });
  $("attLockNote").hidden = !lock;
  $("attLockNote").textContent = lock
    ? "Прикреплено к инв. " + (parent.inv || "—") + ": статус, склад, ремонт и характеристики берутся " +
      "от него и здесь не меняются. Чтобы править — сначала открепите (выберите «За сотрудником»)."
    : "";
}
$("f_holder").onchange = function(){ syncStatusFields(); refreshSpecFields(); adFill("open"); };
$("f_parent").onchange = function(){ lockAttached(); };
$("f_xfer").onchange = function(){
  var on = this.checked;
  $("xferBox").hidden = !on;
  /* пока передаём — склад-отправитель не трогаем, его меняет сама передача */
  $("f_wh").disabled = on;
  if(on){
    /* склады всех учреждений: передача на чужой склад увозит технику в то учреждение */
    var cur = $("f_wh").value;
    var fill = function(list){
      var byOrg = {};
      list.filter(function(w){ return w.id !== cur; }).forEach(function(w){
        (byOrg[w.orgName || ""] = byOrg[w.orgName || ""] || []).push(w); });
      var html = '<option value="">— выберите склад —</option>';
      Object.keys(byOrg).forEach(function(on){
        html += '<optgroup label="'+esc(on || "Учреждение")+'">' + byOrg[on].map(function(w){
          return '<option value="'+esc(w.id)+'">'+esc((w.code ? w.code + " · " : "") + (w.name || ""))+'</option>';
        }).join("") + '</optgroup>';
      });
      $("f_xwh").innerHTML = html;
    };
    fill((cfg.warehouses || []).map(function(w){ return {id:w.id, code:w.code, name:w.name, orgName:""}; }));
    api("/api/warehouses/all").then(function(d){ fill(d.warehouses || []); }).catch(function(){});
  }
};

function openDlg(it){
  if(!regTypes().length && !it){
    if(confirm("В разделе «"+reg().name+"» ещё нет типов. Перейти к настройке категорий?")) goTab("categories");
    return;
  }
  /* копия карточки приходит без id: она открывается как новая запись с заполненными полями */
  editingId = it && it.id ? it.id : null;
  copyFrom = null;
  /* у новой записи печатать нечего: ни номера, ни склада ещё нет */
  $("btnNom").hidden = !editingId;
  $("f_cat").innerHTML = opts(regCats(), "— все категории —");
  $("f_cat").value = it ? catOfType(it.type) : "";
  $("f_model").innerHTML = cardModels().length ? opts(cardModels(), "— не указана —")
                                              : '<option value="">— моделей ещё нет —</option>';
  $("f_model").value = it ? (it.model||"") : "";
  $("f_holder").value = it ? (it.holder||"person") : "person";
  $("f_place").innerHTML = cfg.places.length ? placeOptions("— выберите место —")
                                             : '<option value="">— места ещё не заведены —</option>';
  $("f_place").value = it ? (it.place||"") : "";
  /* прикрепить можно к любой записи этого раздела, кроме самой себя и тех,
     что прикреплены к ней (иначе цепочка замкнётся) */
  var selfId = editingId || "", below = {};
  if(selfId){
    var stack = [selfId];
    while(stack.length){ var cur = stack.pop(); attachedTo(cur).forEach(function(c){ if(!below[c.id]){ below[c.id] = true; stack.push(c.id); } }); }
  }
  $("f_parent").innerHTML = '<option value="">— выберите оборудование —</option>' +
    regItems().filter(function(x){ return x.id !== selfId && !below[x.id]; })
      .sort(function(a,b){ return (a.inv||"").localeCompare(b.inv||""); })
      .map(function(x){
        var who = ownerName(x.owner);
        return '<option value="'+esc(x.id)+'">'+esc((x.inv||"—") + " · " + (typeName(x.type)||"") + (who ? " · " + who : ""))+'</option>';
      }).join("");
  $("f_parent").value = it ? (it.parent||"") : "";
  $("f_hide").checked = !!(it && it.hideAttached);
  var mats = editingId ? issuesOfItem(editingId) : [];
  $("matBox").hidden = !mats.length;
  $("matList").innerHTML = miniTable(["Дата","Материал","Кол-во","Примечание"],
    mats.map(function(x){ var m = supplyById(x.supplyId)||{};
      return [fmtDate(x.date), m.name||"—", String(x.qty||1), x.note||""]; }), "",
    null, ["18%","36%","13%","33%"]);
  var att = editingId ? attachedTo(editingId) : [];
  $("attBox").hidden = !att.length;
  $("attList").innerHTML = miniTable(["Инв. номер","Модель","Наименование","Статус","В списке"],
    att.map(function(x){ return [x.inv||"", modelName(x.model)||"", typeName(x.type)||"", x.status||"",
                                  x.hideAttached ? "скрыто" : "видно"]; }),
    "", att.map(function(x){ return x.id; }), ["21%","20%","28%","19%","12%"]);
  refreshSubSelect($("f_cat").value, it ? subOfType(it.type) : "");
  refreshTypeSelect($("f_cat").value, $("f_sub").value, it ? it.type : "");
  refreshOwnerSelect(it ? (it.owner||"") : "");
  $("f_div").innerHTML = opts(cfg.divisions, "— не указано —");
  $("f_dep").innerHTML = depOptions("", "— не указан —");
  /* «В ремонте» ставит и снимает только «TO DO» (ремонт из заявки): здесь его нет в выборе, а у записи
     в ремонте статус не меняется */
  var inRepair = !!(it && it.status===ST_REPAIR);
  var sts = statusesOf().filter(function(s){ return s !== ST_REPAIR || inRepair; });
  $("f_status").innerHTML = sts.map(function(s){
    return '<option>'+esc(s)+'</option>';
  }).join("");
  $("f_status").disabled = inRepair;
  $("f_statusHint").hidden = !inRepair;
  $("f_div").value = it ? (it.division||"") : "";
  fillDeps("f_div", "f_dep", it ? (it.department||"") : "");
  $("dlgTitle").textContent = (editingId ? "Карточка: " + (it.inv || typeName(it.type) || "") : "Новая запись") + " · " + reg().name;
  $("f_inv").value = it ? (it.inv||"") : "";
  $("f_cost").value = it && it.cost != null ? money(it.cost) : "";
  $("f_recv").value = it ? (it.receivedAt||"") : "";
  $("f_warr").value = it ? (it.warrantyUntil||"") : "";
  showInvHint();
  $("f_status").value = it && it.status ? it.status : sts[0];
  $("f_qty").value = "1";
  $("f_sdate").value = it ? (it.statusDate||"") : "";
  $("f_snote").value = it ? (it.statusNote||"") : "";
  $("f_master").value = "";
  syncStatusFields();
  if(it && it.masterId) $("f_master").value = it.masterId;
  $("f_notes").value = it ? (it.notes||"") : "";
  fillWarehouses(it ? (it.warehouse||"") : "");
  /* передача — только у уже заведённой единицы оборудования: новой сразу
     ставят нужный склад, а у материалов складов нет */
  /* передача — отдельная строка роли: «Накладные по передаче» на правку */
  $("xferWrap").hidden = !editingId || isSupplyReg(curReg) || !can("transfers.edit");
  $("f_xfer").checked = false; $("xferBox").hidden = true;
  $("f_xnote").value = ""; $("f_xfile").value = "";
  $("f_wh").disabled = false;
  $("btnDel").hidden = !editingId;
  if($("f_pspec")) $("f_pspec").value = "";
  curSlots = {};
  adLast = null; adSeq++; netLast = null; netSeq++;
  if(it && it.specSlots){
    for(var sk in it.specSlots)
      if(Object.prototype.hasOwnProperty.call(it.specSlots, sk))
        curSlots[sk] = {src: it.specSlots[sk].src || "", off: it.specSlots[sk].off || ""};
  }
  resetTypeDefs();
  renderSpecFields($("f_type").value, it ? it.specs : null, it ? it.specsNone : null);
  var reps = editingId ? cfg.repairs.filter(function(r){ return r.itemId===editingId; })
    .sort(function(a,b){ return (b.from||"").localeCompare(a.from||""); }) : [];
  $("repBox").hidden = !reps.length;
  if(reps.length){
    $("repList").innerHTML = miniTable(["Отправлен","Возвращён","Дней","Мастер","Итог","Примечание"],
      reps.map(function(r){
        return [fmtDate(r.from)||"—", r.to ? fmtDate(r.to) : "в ремонте",
                daysBetween(r.from, r.to), repairMasterName(r), r.result||"",
                [r.note, r.doneNote].filter(Boolean).join(" → ")];
      }), "");
  }
  var h = (it && it.history) || [];
  $("histBox").hidden = !h.length;
  $("hist").innerHTML = h.slice().reverse().map(function(e){
    /* ссылка приходит только у той передачи, к которой прикладывали файл */
    var link = e.transferId
      ? ' <a href="'+APP_BASE+'/api/transfers/'+encodeURIComponent(e.transferId)+'/file" target="_blank">открыть накладную</a>' : "";
    var lines = String(e.t || "").split("\n"), head = lines.shift();
    var body = lines.length
      ? '<details class="hist-more"><summary>'+esc(head)+' <span class="muted">· подробно ('+lines.length+')</span></summary><ul>'+
          lines.map(function(l){ return "<li>"+esc(l)+"</li>"; }).join("")+'</ul></details>'
      : esc(head);
    return "<li>"+esc(histWhen(e))+(e.who ? ", <b>"+esc(e.who)+"</b>" : "")+" — "+body+link+"</li>";
  }).join("");
  $("lastEdit").textContent = it && it.updatedBy
    ? ("последнее изменение: " + it.updatedBy + (it.updatedAt ? ", " + fmtWhen(it.updatedAt) : ""))
    : "";
  var editable = canEdit(it ? rid(it) : curReg);
  cardEditable = editable;
  $("dlg").querySelectorAll("input,select,textarea").forEach(function(el){
    if(el.closest("#specFields") || el.id.indexOf("f_")===0) el.disabled = !editable;
  });
  if(editable) syncStatusFields();
  lockAttached();
  /* пустые поля «из AD» у записи с сотрудником — сразу из AD (сохранится вместе с карточкой) */
  if(editable) adFill("open");
  typeDefsUi(0);
  $("btnSave").hidden = !editable;
  $("btnDel").hidden = !editingId || !editable;
  $("btnRegMove").hidden = !editingId || !editable || !regMoveTargets(it).length;
  $("btnCopy").hidden = !editingId || !editable || rid(it) !== curReg;
  $("btnToRepair").hidden = !editingId || !editable || !(me && me.canTasks) || isSupplyReg(rid(it)) ||
                            it.status === ST_REPAIR || it.status === ST_OFF;
  if(!editable) $("dlgTitle").textContent += " · только просмотр";
  $("dlg").showModal();
  setTimeout(function(){ if(editable) $("f_inv").focus(); }, 30);
}
$("f_cat").onchange = function(){
  refreshSubSelect(this.value, "");
  refreshTypeSelect(this.value, $("f_sub").value, "");
  resetTypeDefs();
  renderSpecFields($("f_type").value, null, null);
  adFill("open");
};
$("f_sub").onchange = function(){
  refreshTypeSelect($("f_cat").value, this.value, "");
  resetTypeDefs();
  renderSpecFields($("f_type").value, null, null);
  adFill("open");
};
$("f_type").onchange = function(){
  var cur = {}, none = currentNone();
  document.querySelectorAll("#specFields [data-spec]").forEach(function(el){ cur[el.dataset.spec]=fieldValue(el); });
  applyTypeDefs(this.value, cur, none);   /* новая запись: типовые значения наименования (type-defaults.js) */
  renderSpecFields(this.value, cur, none);
  adFill("open");
};
/* выбрали сотрудника — подставляем его подразделение и отдел, если поля пусты */
$("f_owner").onchange = function(){
  var u = byId("users", this.value); if(!u) return;
  if(!$("f_div").value && u.divisionId){ $("f_div").value = u.divisionId; fillDeps("f_div", "f_dep", $("f_dep").value); }
  if(!$("f_dep").value && u.departmentId) fillDeps("f_div", "f_dep", u.departmentId);
};
/* и его учётную запись и компьютер — в характеристики «из AD»; сняли сотрудника — учётная запись пустеет */
$("f_owner").addEventListener("change", function(){ adFill("owner"); });
$("f_div").onchange = function(){ fillDeps("f_div", "f_dep", $("f_dep").value); };
$("f_dep").onchange = function(){ depPicksDiv("f_div", "f_dep"); };

/* Новые события уходят в historyAdd — автора и время проставляет сервер.
   В history дублируем, чтобы карточка показала запись сразу, не дожидаясь ответа. */
function addHistory(o, text){
  var d = new Date().toLocaleDateString("ru-RU");
  o.history = o.history || [];
  o.historyAdd = o.historyAdd || [];
  o.history.push({d:d, t:text, who: me ? me.name : "", at:new Date().toISOString()});
  o.historyAdd.push({d:d, t:text});
}
/* дата и время события; у старых строк времени нет — только дата */
function histWhen(e){ return e.at ? fmtWhen(e.at) : (e.d || ""); }

/* Номер в учёте бывает двух видов: номенклатурный — 7 цифр, он общий для
   одинаковых единиц (сервер сам допишет /2, /3…), и инвентарный — 10 цифр,
   свой у каждой единицы. Всё остальное — опечатка, и о ней говорим сразу,
   разными словами для разных промахов: так человеку понятнее, что поправить. */
var RE_INV_SUFFIX = new RegExp("/[0-9]+$");
function invKind(v){
  var base = String(v||"").trim().replace(RE_INV_SUFFIX, "");
  if(!base) return "";
  if(!/^[0-9]+$/.test(base)) return "bad";
  return base.length === 7 ? "nom" : base.length === 10 ? "inv" : "bad";
}
function invProblem(v){
  var base = String(v||"").trim().replace(RE_INV_SUFFIX, "");
  if(!base) return "";
  if(!/^[0-9]+$/.test(base)) return "Номер состоит только из цифр: 7 — номенклатурный, 10 — инвентарный";
  var n = base.length;
  if(n < 7)  return "Неправильный номенклатурный номер: в нём 7 цифр, а здесь " + n;
  if(n === 8 || n === 9) return "Что вы хотели написать: номенклатурный (7 цифр) или инвентарный (10 цифр)?";
  if(n > 10) return "Извините, такого инвентарного номера в вашей конторе нет: их 10 цифр, а здесь " + n;
  return "";
}
function showInvHint(){
  var v = $("f_inv").value, h = $("f_invHint"), bad = invProblem(v), k = invKind(v);
  h.style.color = bad ? "var(--danger)" : "";
  h.textContent = bad ? bad
    : k === "nom" ? (/\/[0-9]+$/.test(v.trim())
        ? "номенклатурный номер со своей «/цифрой» — сохранится, если такой ещё не занят"
        : "номенклатурный номер — сервер допишет следующий свободный «/цифру»: /1, /2… (можно вписать свой)")
    : k === "inv" ? "инвентарный номер — свой у каждой единицы" : "";
}
$("f_inv").addEventListener("input", showInvHint);

/* В базу кладём сведения только о тех строках, которые остались: убрали
   строку — ушла и её пометка. */
function slotsToSave(specs){
  var out = {};
  for(var k in curSlots){
    if(!Object.prototype.hasOwnProperty.call(curSlots, k)) continue;
    if(specs[k] === undefined && !curSlots[k].off && !curSlots[k].src) continue;
    var m = {};
    if(curSlots[k].src) m.src = curSlots[k].src;
    if(curSlots[k].off) m.off = curSlots[k].off;
    if(m.src || m.off) out[k] = m;
  }
  return out;
}
/* Подробности для истории (и журнала портала): первая строка события — заголовок, дальше по строке на поле.
   В карточке и журнале подробности свёрнуты — раскрываются щелчком. */
function specKeyName(k){
  var p = String(k).split("#"), sp = byId("specs", p[0]);
  return (sp ? sp.name : p[0]) + (p[1] ? " (" + p[1] + ")" : "");
}
function specShow(k, v){
  var sp = byId("specs", String(k).split("#")[0]), u = sp && sp.unit ? sp.unit : "";
  v = String(v);
  return u && v.toLowerCase().slice(-u.length) !== u.toLowerCase() ? v + " " + u : v;
}
function holderShow(o){
  var k = o.holder || "person";
  if(k === "place") return "за местом " + (placeLabel(o.place) || "—");
  if(k === "item"){ var pp = items.find(function(y){ return y.id === o.parent; }); return "за оборудованием инв. " + (pp ? pp.inv : "—"); }
  return "за сотрудником";
}
function specLines(o, prev){
  var keys = {}, out = [];
  [o.specs, o.specsNone, prev && prev.specs, prev && prev.specsNone].forEach(function(m){ for(var k in (m || {})) keys[k] = true; });
  var show = function(x, k){ return x && x.specsNone && x.specsNone[k] ? "нет" : (x && x.specs && x.specs[k] !== undefined && x.specs[k] !== "" ? specShow(k, x.specs[k]) : ""); };
  Object.keys(keys).sort().forEach(function(k){
    var b = show(o, k);
    if(!prev){ if(b) out.push(specKeyName(k) + ": " + b); return; }
    var a = show(prev, k);
    if(a !== b) out.push(specKeyName(k) + ": " + (a || "—") + " → " + (b || "—"));
  });
  return out;
}
function cardFacts(o){
  var L = [], add = function(label, v){ if(v !== undefined && v !== null && String(v) !== "") L.push(label + ": " + v); };
  add("Номер", o.inv);
  add("Категория", nameById("categories", catOfType(o.type)));
  add("Подкатегория", nameById("subcategories", subOfType(o.type)));
  add("Наименование", typeName(o.type));
  add("Модель", modelName(o.model));
  add("Стоимость", money(o.cost));
  add("Дата прихода", fmtDate(o.receivedAt));
  add("Гарантия до", fmtDate(o.warrantyUntil));
  add("Статус", o.status);
  if(o.status === ST_REPAIR) add("Мастер", staffName(o.masterId));
  if(!ownerless(o.status)){
    add("Закреплено", holderShow(o));
    if((o.holder || "person") === "person"){
      add("Ответственный", ownerName(o.owner));
      add("Подразделение", nameById("divisions", o.division));
      add("Отдел", nameById("departments", o.department));
      add("Где стоит", placeLabel(o.place));
    }
  }
  add("Склад", whName(o.warehouse));
  add("Примечание", o.notes);
  return L.concat(specLines(o, null));
}
function changedFacts(prev, o){
  var L = [], ch = function(label, a, b){ a = a == null ? "" : String(a); b = b == null ? "" : String(b);
    if(a !== b) L.push(label + ": " + (a || "—") + " → " + (b || "—")); };
  ch("Номер", prev.inv, o.inv);
  ch("Стоимость", money(prev.cost), money(o.cost));
  ch("Дата прихода", fmtDate(prev.receivedAt), fmtDate(o.receivedAt));
  ch("Гарантия до", fmtDate(prev.warrantyUntil), fmtDate(o.warrantyUntil));
  if(!$("f_xfer").checked) ch("Склад", whName(prev.warehouse), whName(o.warehouse));  /* передачу пишет накладная */
  ch("Примечание", prev.notes, o.notes);
  return L.concat(specLines(o, prev));
}

function collect(){
  var prev = editingId ? items.find(function(x){ return x.id===editingId; }) : null;
  var specs = {}, none = currentNone();
  document.querySelectorAll("#specFields [data-spec]").forEach(function(el){
    var val = fieldValue(el);
    if(!none[el.dataset.spec] && val!=="") specs[el.dataset.spec] = val;
  });
  var attached = !!(prev && $("f_holder").value === "item" && $("f_parent").value &&
                    items.some(function(x){ return x.id===$("f_parent").value; }));
  var parentWh = function(){ var pp = items.find(function(x){ return x.id===$("f_parent").value; }); return pp ? (pp.warehouse||"") : ""; };
  var o = {
    id: editingId || undefined,
    registryId: prev ? rid(prev) : curReg,
    inv: $("f_inv").value.trim(),
    cost: numVal($("f_cost").value),
    receivedAt: $("f_recv").value || "",
    warrantyUntil: $("f_warr").value || "",
    type: $("f_type").value,
    status: attached ? (prev.status || $("f_status").value) : $("f_status").value,
    owner:      ownerless($("f_status").value) || $("f_holder").value !== "person" ? "" : $("f_owner").value,
    division:   ownerless($("f_status").value) || $("f_holder").value !== "person" ? "" : $("f_div").value,
    department: ownerless($("f_status").value) || $("f_holder").value !== "person" ? "" : $("f_dep").value,
    model:      $("f_model").value,
    holder:     ownerless($("f_status").value) ? "person" : $("f_holder").value,
    place:      ownerless($("f_status").value) || $("f_holder").value === "item" ? "" : $("f_place").value,
    parent:     $("f_holder").value === "item" ? $("f_parent").value : "",
    hideAttached: $("f_holder").value === "item" && $("f_hide").checked,
    notes: $("f_notes").value.trim(),
    warehouse: isSupplyReg(curReg) ? "" : (attached ? (parentWh() || prev.warehouse || "") : $("f_wh").value),
    masterId:   $("f_status").value===ST_REPAIR ? $("f_master").value : "",
    statusDate: $("wrapSDate").hidden ? "" : $("f_sdate").value,
    statusNote: $("wrapSNote").hidden ? "" : $("f_snote").value.trim(),
    specs: attached ? (prev.specs || {}) : specs,
    specsNone: attached ? (prev.specsNone || {}) : none,
    specSlots: attached ? ((prev && prev.specSlots) || {}) : slotsToSave(specs),
    history: (prev && prev.history) ? prev.history.slice() : []
  };
  var now = new Date().toLocaleDateString("ru-RU");
  if(!prev) addHistory(o, [copyFrom ? "Добавлено в учёт копированием карточки " + copyFrom : "Добавлено в учёт"]
                            .concat(cardFacts(o)).join("\n"));
  else {
    var more = changedFacts(prev, o);
    if(more.length) addHistory(o, ["Изменены данные карточки"].concat(more).join("\n"));
    var stripped = ownerless(o.status) && !ownerless(prev.status||"") &&
                   (prev.owner || prev.division || prev.department);
    if(stripped){
      addHistory(o, (o.status===ST_TOOFF ? "Передано на списание, снято с сотрудника: "
                                         : "Снято с сотрудника: ")+(ownerName(prev.owner)||"—")+
        (nameById("divisions", prev.division) ? ", "+nameById("divisions", prev.division) : "")+
        (nameById("departments", prev.department) ? ", "+nameById("departments", prev.department) : ""));
    }
    if(prev.status !== o.status){
      var extra = "";
      if(o.status===ST_REPAIR && o.masterId) extra = " (мастер: "+staffName(o.masterId)+")";
      else if(o.status===ST_OFF && o.statusDate) extra = " ("+fmtDate(o.statusDate)+")";
      if(o.statusNote) extra += " — "+o.statusNote;
      addHistory(o, "Статус: "+(prev.status||"—")+" → "+o.status+extra);
    } else if(o.status===ST_REPAIR && (prev.masterId||"") !== o.masterId){
      addHistory(o, "Мастер: "+(staffName(prev.masterId)||"—")+" → "+(staffName(o.masterId)||"—"));
    }
    if(!stripped){
      if((prev.owner||"") !== o.owner) addHistory(o, "Ответственный: "+(ownerName(prev.owner)||"—")+" → "+(ownerName(o.owner)||"—"));
      if((prev.division||"") !== o.division) addHistory(o, "Подразделение: "+(nameById("divisions",prev.division)||"—")+" → "+(nameById("divisions",o.division)||"—"));
      if((prev.department||"") !== o.department) addHistory(o, "Отдел: "+(nameById("departments",prev.department)||"—")+" → "+(nameById("departments",o.department)||"—"));
    }
    if((prev.type||"") !== o.type) addHistory(o, "Наименование: "+(typeName(prev.type)||"—")+" → "+(typeName(o.type)||"—"));
    if((prev.model||"") !== o.model) addHistory(o, "Модель: "+(modelName(prev.model)||"—")+" → "+(modelName(o.model)||"—"));
    var hk = function(x){
      var k = x.holder||"person";
      if(k==="place") return "за местом " + (placeLabel(x.place)||"—");
      if(k==="item"){ var pp = items.find(function(y){ return y.id===x.parent; }); return "за оборудованием инв. " + (pp ? pp.inv : "—"); }
      return "за сотрудником";
    };
    if(hk(prev) !== hk(o) && !(ownerless(o.status) && ownerless(prev.status||""))) addHistory(o, "Закреплено: " + hk(prev) + " → " + hk(o));
    /* за сотрудником: где стоит, если не в его кабинете */
    else if((o.holder||"person") === "person" && (prev.place||"") !== (o.place||"") && !ownerless(o.status))
      addHistory(o, "Где стоит: " + (placeLabel(prev.place) || "в кабинете сотрудника") + " → " + (placeLabel(o.place) || "в кабинете сотрудника"));
  }
  return o;
}

$("btnAdd").onclick = function(){ openDlg(null); };
$("btnCancel").onclick = function(){ $("dlg").close(); };
$("btnSave").onclick = function(){
  var o = collect();
  /* прикрепили деталь и указали, какую характеристику она занимает —
     вписываем её в свободную строку основного оборудования */
  var extra = [];
  if($("f_pspec") && $("f_pspec").value && o.holder === "item" && o.parent){
    var parent = items.find(function(x){ return x.id === o.parent; });
    if(parent){
      var sp = cfg.specs.find(function(x){ return x.id === $("f_pspec").value; });
      var val = partValue(o, sp ? sp.name : "");
      var label = fillSlot(parent, $("f_pspec").value, val, "item:" + o.id);
      if(label){
        addHistory(parent, "Установлено: " + label + " — " + val +
                           (o.inv ? " (инв. " + o.inv + ")" : ""));
        extra.push(parent);
      }
    }
  }
  var prevIt = editingId ? items.find(function(x){ return x.id===editingId; }) : null;
  /* Старые записи с номерами другого вида не трогаем: проверяем только то,
     что человек ввёл или поменял сейчас. */
  if(o.inv && (!prevIt || (prevIt.inv||"") !== o.inv)){
    var invErr = invProblem(o.inv);
    if(invErr){ showInvHint(); toast(invErr); $("f_inv").focus(); return; }
  }
  if(!o.inv && !o.type){ toast("Укажите номенклатуру или тип"); return; }
  /* Без категории, типа и склада запись потом не найти и не посчитать —
     поэтому они обязательны. Подкатегорию спрашиваем лишь
     там, где она у категории есть. */
  var need = [];
  if(regCats().length && !$("f_cat").value) need.push(["f_cat", "категорию"]);
  else if(regLayout(curReg).subs && subsOf($("f_cat").value).length && !$("f_sub").value) need.push(["f_sub", "подкатегорию"]);
  if(!o.type) need.push(["f_type", "тип"]);
  /* у прикреплённого склад — от основного, его не спрашиваем; пока ни одного
     склада не заведено, выбрать нечего — тогда и не требуем */
  if(!isSupplyReg(curReg) && (cfg.warehouses || []).length && !o.warehouse &&
     !(o.holder === "item" && o.parent)) need.push(["f_wh", "склад"]);
  if(need.length){
    toast("Укажите: " + need.map(function(x){ return x[1]; }).join(", "));
    $(need[0][0]).focus();
    return;
  }
  if(o.status===ST_REPAIR && masters().length && !o.masterId){
    toast("Выберите мастера"); return; }
  if(o.status===ST_USE){
    var miss = [];
    if(o.holder === "place"){
      if(!o.place){ toast("Для статуса «В эксплуатации» укажите место"); $("f_place").focus(); return; }
    } else if(o.holder === "item"){
      if(!o.parent){ toast("Укажите оборудование, к которому прикрепляете"); $("f_parent").focus(); return; }
    } else {
      if(!o.owner)      miss.push("ответственного сотрудника");
      if(!o.division)   miss.push("подразделение");
      if(!o.department) miss.push("отдел");
      if(miss.length){
        toast("Для статуса «В эксплуатации» укажите: " + miss.join(", "));
        $(!o.owner ? "f_owner" : !o.division ? "f_div" : "f_dep").focus();
        return;
      }
    }
  }
  if(o.holder === "item" && !o.parent && !ownerless(o.status)){ toast("Укажите оборудование, к которому прикрепляете"); $("f_parent").focus(); return; }
  if(o.holder === "place" && !o.place && !ownerless(o.status)){ toast("Выберите место"); $("f_place").focus(); return; }
  var bad = validateSpecs();
  if(bad.length){
    toast(bad.length===1 ? bad[0] : "Проверьте характеристики — проблем: "+bad.length);
    var first = document.querySelector("#specFields .bad"); if(first) first.focus();
    return;
  }
  var xfer = null;
  if(editingId && !$("xferWrap").hidden && $("f_xfer").checked){
    if(!$("f_xwh").value){ toast("Выберите склад-получатель"); $("f_xwh").focus(); return; }
    if(!$("f_xnote").value.trim()){ toast("Напишите, почему передаёте"); $("f_xnote").focus(); return; }
    xfer = {toWh:$("f_xwh").value, note:$("f_xnote").value.trim(),
            file:($("f_xfile").files && $("f_xfile").files[0]) || null};
  }
  if(!o.id) o.id = uid();
  var prevItem = editingId ? items.find(function(x){ return x.id===editingId; }) : null;
  if(syncRepairLog(prevItem, o)) saveCfg();
  if(xfer){
    var xid = o.id;
    putLocal(o); renderAll();
    api("/api/items", {items:[o]}).then(function(){
      var fd = new FormData();
      fd.append("itemId", xid); fd.append("toWh", xfer.toWh); fd.append("note", xfer.note);
      if(xfer.file) fd.append("file", xfer.file);
      return fetch(APP_BASE+"/api/transfer", {method:"POST", body:fd, credentials:"same-origin"})
        .then(function(r){ return r.json().catch(function(){ return {}; })
          .then(function(j){ if(!r.ok){ j.status = r.status; throw j; } return j; }); });
    }).then(function(j){
      /* Прикреплённая техника с основным не уезжает — сервер её открепил.
         На каждую пишем уведомление: иначе смена статуса пройдёт незаметно. */
      var d = (j && j.detached) || [], inv = o.inv ? "инв. " + o.inv : "основное";
      d.forEach(function(x){
        var loc = items.find(function(y){ return y.id === x.id; });
        notify("detach", loc || {id:x.id, inv:x.inv},
               "Откреплено: " + inv + " передано на другой склад, осталось на складе");
      });
      toast(d.length
        ? "Передано на другой склад. Откреплено и осталось на складе: " + d.length
        : "Передано на другой склад");
      return d.length ? saveCfg() : null;
    })
      .catch(function(e){ toast("Передача не выполнена" + (e && e.message ? " — " + e.message : apiWhy(e))); })
      .then(function(){ return loadState().then(loadTransfers); });
    $("dlg").close(); return;
  }
  var qty = (!editingId && o.status===ST_STOCK) ? Math.max(1, parseInt($("f_qty").value,10)||1) : 1;
  if(qty > 1){
    var uf = specsOf(o.type).filter(function(sp){ return sp.uniq && o.specs[sp.id]; });
    if(uf.length){
      toast("Нельзя принять партией: уникальные характеристики заполнены — "+
        uf.map(function(sp){ return sp.name; }).join(", "));
      return;
    }
    var batch = [];
    for(var k=0; k<qty; k++){ var copy = JSON.parse(JSON.stringify(o)); delete copy.id; batch.push(copy); }
    saveItems(batch).then(function(){ toast("Принято на склад: "+qty); });
    $("dlg").close(); return;
  }
  /* основное оборудование, которому досталась строка характеристики,
     сохраняем тем же запросом — иначе правка потеряется */
  if(extra.length) saveItems([o].concat(extra));
  else saveItem(o);
  $("dlg").close();
};
$("attList").addEventListener("click", function(e){
  var tr = e.target.closest("tr[data-open]"); if(!tr) return;
  var it = items.find(function(x){ return x.id===tr.dataset.open; });
  if(it){ $("dlg").close(); openDlg(it); }
});
$("btnDel").onclick = function(){
  if(!editingId) return;
  var it = items.find(function(x){ return x.id===editingId; }) || {};
  var what = (it.inv ? "инв. " + it.inv : "без инвентарного номера") +
             (typeName(it.type) ? " · " + typeName(it.type) : "");
  var id = editingId;
  askDeleteReason(what, function(reason){
    var open = openRepairOf(id);
    if(open){ open.to = today(); open.result = "запись удалена"; saveCfg(); }
    deleteItem(id, reason); $("dlg").close();
  });
};
/* клик по номенклатуре, категории, подкатегории, типу или ФИО — отбор списка по этому значению */
function listFilterClick(f, v){
  var it = null;
  if(f === "cat"){ $("fCat").value = v; $("fSub").value = ""; $("fType").value = ""; }
  else if(f === "sub" || f === "type"){
    it = decorated().find(function(x){ return f === "sub" ? x.subId === v : x.type === v; });
    $("fCat").value = it ? (it.catId || "") : $("fCat").value;
    refreshFilters();
    $("fSub").value = it ? (it.subId || "") : "";
    if(f === "sub") $("fType").value = "";
  }
  else if(f === "owner") fltOwner = v;
  else if(f === "nom") fltNom = v;
  refreshFilters();
  if(f === "type"){ $("fType").value = v; markFilters(); }
  renderItems();
}
$("tbody").addEventListener("click", function(e){
  var fl = e.target.closest(".flt");
  if(fl){ e.preventDefault(); listFilterClick(fl.dataset.f, fl.dataset.v); return; }
  var tr = e.target.closest("tr"); if(!tr) return;
  var it = items.find(function(x){ return x.id===tr.dataset.id; }); if(it) openDlg(it);
});
document.querySelectorAll("#tbl th[data-s]").forEach(function(th){
  th.onclick = function(){
    var k = th.dataset.s;
    if(k===sortKey) sortDir=-sortDir; else { sortKey=k; sortDir=1; }
    renderItems();
  };
});

/* «В другой раздел»: запись из «ПК» — в «Оргтехнику», «Сетевое» или «Серверное» (и обратно) со всеми данными.
   Тип, модель и характеристики сервер подбирает в разделе-получателе по названиям, а чего там нет — заводит
   (asset_app.py api_item_registry_move). Только разделы оборудования своего учреждения, где можно править. */
/* «Копировать»: новая запись с теми же полями, что у сохранённой карточки. Инвентарный номер (10 цифр)
   свой у каждой единицы — его стираем; номенклатурный (7 цифр) оставляем без «/цифры» — при сохранении
   сервер выдаст следующую. Уникальные характеристики (серийный номер, MAC…) и строки, занятые
   прикреплённым к оригиналу оборудованием, не копируем; история, ремонты и вложения остаются у оригинала. */
var copyFrom = null;
function nextNomGuess(base){
  var top = 0;
  items.forEach(function(x){
    var v = String(x.inv||"").trim();
    if(v === base) top = Math.max(top, 1);
    else if(v.indexOf(base + "/") === 0){ var t = parseInt(v.slice(base.length + 1), 10); if(t > top) top = t; }
  });
  return base + "/" + (top + 1);
}
$("btnCopy").onclick = function(){
  var src = items.find(function(x){ return x.id===editingId; }); if(!src) return;
  var c = JSON.parse(JSON.stringify(src));
  ["id", "history", "historyAdd", "updatedBy", "updatedAt", "statusDate", "statusNote", "masterId"].forEach(function(k){ delete c[k]; });
  if(c.status === ST_REPAIR) c.status = "";      /* в ремонт ставит только «TO DO» */
  var kind = invKind(src.inv), base = String(src.inv||"").trim().replace(RE_INV_SUFFIX, "");
  c.inv = kind === "nom" ? base : "";
  c.specs = c.specs || {}; c.specsNone = c.specsNone || {}; c.specSlots = c.specSlots || {};
  var dropped = [];
  specsOf(c.type).forEach(function(sp){
    if(!sp.uniq) return;
    var had = false;
    Object.keys(c.specs).forEach(function(k){
      if(k.split("#")[0] === sp.id){ delete c.specs[k]; had = true; }
    });
    if(had) dropped.push(sp.name);
  });
  Object.keys(c.specSlots).forEach(function(k){
    if(c.specSlots[k] && c.specSlots[k].src){ delete c.specs[k]; delete c.specSlots[k]; }
  });
  var what = src.inv ? "инв. " + src.inv : (typeName(src.type) || "без номера");
  $("dlg").close();
  openDlg(c);
  copyFrom = what;
  $("dlgTitle").textContent = "Новая запись — копия: " + what + " · " + reg().name;
  if(kind === "nom"){
    var h = $("f_invHint"); h.style.color = "";
    h.textContent = "номенклатурный номер — при сохранении получит следующий: " + nextNomGuess(base);
  }
  toast("Копия карточки" + (kind === "inv" ? ": инвентарный номер стёрт — впишите новый" : "") +
        (dropped.length ? ". Не скопированы уникальные: " + dropped.join(", ") : ""));
};
function regMoveTargets(it){
  return cfg.registries.filter(function(r){
    return r.kind !== "supplies" && r.id !== rid(it) && canEdit(r.id);
  });
}
$("btnRegMove").onclick = function(){
  var it = items.find(function(x){ return x.id===editingId; }); if(!it) return;
  var regs = regMoveTargets(it);
  $("rm_what").textContent = (it.inv ? "инв. " + it.inv : "без инвентарного номера") +
    (typeName(it.type) ? " · " + typeName(it.type) : "") + " — сейчас в «" + reg(rid(it)).name + "»";
  $("rm_reg").innerHTML = regs.map(function(r){
    return '<option value="'+esc(r.id)+'">'+esc((r.icon ? r.icon + " " : "") + r.name)+'</option>'; }).join("");
  $("rm_err").textContent = ""; $("btnRmOk").disabled = false;
  $("dlgRegMove").showModal();
};
$("btnRmCancel").onclick = function(){ $("dlgRegMove").close(); };
$("btnRmOk").onclick = function(){
  var id = editingId, to = $("rm_reg").value; if(!id || !to) return;
  $("btnRmOk").disabled = true;
  api("/api/items/registry-move", {itemId:id, registryId:to}).then(function(j){
    $("dlgRegMove").close(); $("dlg").close();
    toast("Перенесено в «" + reg(to).name + "»" +
      (j.made && j.made.length ? ". Заведены характеристики: " + j.made.join(", ") : ""));
    return loadState().then(function(){
      var it = items.find(function(x){ return x.id===id; });
      if(it){ openReg(to, "items"); openDlg(it); }
    });
  }).catch(function(e){
    $("btnRmOk").disabled = false;
    $("rm_err").textContent = (e && e.message) || ("Не удалось перенести" + apiWhy(e));
  });
};

/* «В ремонт» прямо из карточки: ремонт заводится в «TO DO» (/tasks/api/repairs, без заявки), запись получает
   «В ремонте» с мастером. Вернуть из ремонта — в «TO DO» → Ремонты. Кнопка — у тех, кому открыт «TO DO». */
function todoApi(path, body){
  return fetch("/tasks/api" + path, body ? {method:"POST", credentials:"same-origin",
      headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)} : {credentials:"same-origin"})
    .then(function(r){
      return r.text().then(function(t){
        var j = {}; try{ j = JSON.parse(t); }catch(e){}
        if(!r.ok) throw {message: j.error || (r.status === 403 ? "«TO DO» вам не открыт" : "Сервер недоступен")};
        return j;
      });
    });
}
$("btnToRepair").onclick = function(){
  var it = items.find(function(x){ return x.id===editingId; }); if(!it) return;
  $("tr_what").textContent = (it.inv ? "инв. " + it.inv : "без инвентарного номера") +
    (typeName(it.type) ? " · " + typeName(it.type) : "");
  var d = new Date(); d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
  $("tr_date").value = d.toISOString().slice(0, 10); $("tr_date").max = $("tr_date").value;
  $("tr_note").value = ""; $("tr_err").textContent = ""; $("btnTrOk").disabled = true;
  $("tr_master").innerHTML = '<option value="">загрузка…</option>';
  $("dlgToRepair").showModal();
  todoApi("/repairs/masters").then(function(j){
    var ms = j.masters || [];
    $("tr_master").innerHTML = '<option value="">— выберите мастера —</option>' + ms.map(function(m){
      return '<option value="'+m.id+'">'+esc(m.name)+(m.position ? " · " + esc(m.position) : "")+'</option>'; }).join("");
    if(ms.some(function(m){ return m.id === j.me; })) $("tr_master").value = String(j.me);
    $("btnTrOk").disabled = false;
    setTimeout(function(){ $("tr_note").focus(); }, 30);
  }).catch(function(e){ $("tr_err").textContent = e.message; });
};
$("btnTrCancel").onclick = function(){ $("dlgToRepair").close(); };
$("btnTrOk").onclick = function(){
  var id = editingId; if(!id) return;
  if(!$("tr_master").value){ $("tr_err").textContent = "Выберите мастера"; return; }
  if(!$("tr_note").value.trim()){ $("tr_err").textContent = "Напишите причину"; $("tr_note").focus(); return; }
  $("btnTrOk").disabled = true; $("tr_err").textContent = "";
  todoApi("/repairs", {item_id:id, master_id:parseInt($("tr_master").value, 10),
                       from_date:$("tr_date").value, note:$("tr_note").value.trim()}).then(function(){
    $("dlgToRepair").close(); $("dlg").close();
    toast("Отправлено в ремонт — журнал в «TO DO» → Ремонты");
    return loadState();
  }).catch(function(e){
    $("btnTrOk").disabled = false;
    $("tr_err").textContent = "Не отправлено — " + e.message;
  });
};

/* Печать «Номенк.» — наклейка на эту единицу оборудования: инвентарный номер,
   название типа и склад. Открывается PDF-ом в новой вкладке: оттуда печатают
   и закрывают, на диск ничего не сохраняется. Данные сервер берёт из базы, а
   не с экрана. Адрес открываем прямо по нажатию — так браузер не примет
   вкладку за всплывающее окно и не заблокирует её. */
$("btnNom").onclick = function(){
  if(!editingId){ toast("Сначала сохраните запись"); return; }
  window.open(APP_BASE+"/api/items/nomenclature.pdf?ids=" + encodeURIComponent(editingId), "_blank");
};

/* фильтры и поиск списка записей */
$("q").oninput = renderItems;
$("qField").onchange = renderItems;
$("fCat").onchange = function(){ $("fSub").value=""; $("fType").value=""; refreshFilters(); renderItems(); };
$("fSub").onchange = function(){ $("fType").value=""; refreshFilters(); renderItems(); };
$("fType").onchange = renderItems;
/* без своего обработчика выбор модели не действовал, пока не тронешь другой фильтр */
$("fModel").onchange = function(){ markFilters(); renderItems(); };
$("fStatus").onchange = renderItems;
/* фильтр отделов сужается по подразделению: одноимённые отделы разных подразделений не путаются */
$("fDiv").onchange = function(){
  var keep = $("fDep").value;
  $("fDep").innerHTML = depOptions($("fDiv").value, "Все отделы");
  $("fDep").value = keep && $("fDep").querySelector('option[value="'+keep+'"]') ? keep : "";
  renderItems();
};
$("fDep").onchange = renderItems;
$("btnReset").onclick = function(){
  $("fCat").value=""; $("fSub").value=""; $("fType").value=""; $("fStatus").value="";
  $("fDiv").value=""; $("fDep").value=""; $("fModel").value=""; $("fAttach").value="";
  xferOnly = false; fltOwner = ""; fltNom = ""; refreshFilters(); renderItems();
};
$("fltChips").addEventListener("click", function(e){
  var b = e.target.closest(".js-unflt"); if(!b) return;
  if(b.dataset.f === "owner") fltOwner = ""; else fltNom = "";
  markFilters(); renderItems();
});
$("btnXferOnly").onclick = function(){ xferOnly = !xferOnly; markFilters(); renderItems(); };
$("fAttach").onchange = renderItems;

/* ---------- массовые действия над записями ----------
   Те же правила, что у карточки: история, снятие с сотрудника при уходе на склад,
   журнал ремонтов. Чего карточка не дала бы сохранить, пропускаем и говорим, сколько. */
function itemsByIds(ids){
  return ids.map(function(id){ return items.find(function(x){ return x.id===id; }); }).filter(Boolean);
}
function isAttached(it){ return (it.holder||"person")==="item" && !!it.parent; }
/* fn(o, prev): false — пропустить, null — менять нечего, иначе — сохранить o */
function bulkItemsEdit(ids, why, fn){
  var out = [], skip = 0, rp = false;
  itemsByIds(ids).forEach(function(prev){
    var o = JSON.parse(JSON.stringify(prev)); delete o.historyAdd;
    var r = fn(o, prev);
    if(r === false){ skip++; return; }
    if(r === null) return;
    if(syncRepairLog(prev, o)) rp = true;
    out.push(o);
  });
  if(rp) saveCfg();
  if(out.length) saveItems(out);
  return bulkDone(out.length, skip, why);
}
/* ответственный, подразделение, отдел — меняются только у техники за сотрудником в работе */
function bulkPersonEdit(ids, fn){
  return bulkItemsEdit(ids, "не за сотрудником, прикреплено или на складе", function(o, prev){
    if((o.holder||"person") !== "person" || ownerless(o.status||"")) return false;
    fn(o);
    if((prev.owner||"") !== (o.owner||"")) addHistory(o, "Ответственный: "+(ownerName(prev.owner)||"—")+" → "+(ownerName(o.owner)||"—"));
    if((prev.division||"") !== (o.division||"")) addHistory(o, "Подразделение: "+(nameById("divisions",prev.division)||"—")+" → "+(nameById("divisions",o.division)||"—"));
    if((prev.department||"") !== (o.department||"")) addHistory(o, "Отдел: "+(nameById("departments",prev.department)||"—")+" → "+(nameById("departments",o.department)||"—"));
    return o.historyAdd && o.historyAdd.length ? o : null;
  });
}
/* Характеристики «из AD» и IP «из сети» у многих записей разом — для старых, где их не вписывали
   (карточка: adFill, netLookup). mode: "empty" — только пустые; "all" — сверить AD-поля с AD;
   "owner" — после смены ответственного: как "all", но логина нет в AD — поле пустеет (прежний был чужой),
   и говорим только если что-то поменялось. Компьютер, который у сотрудника нашёлся среди нескольких, не
   трогаем; не нашлось ничего — оставляем как есть. IP только вписываем в пустое поле и только годный
   (ipFit): вписанный другой не трогаем, а считаем — его покажет «IP-адреса → Сверка с сетью». */
function adSpecsOf(it){ return specsOf(it.type).filter(function(sp){ return AD_KIND[sp.kind]; }); }
function adPerson(it){ return (it.holder||"person") === "person" && !ownerless(it.status||"") && !!it.owner; }
/* одна запись: o меняется на месте; ips — {ИМЯ ПК: [адреса]} из DNS, null — IP не трогать; st — счётчики */
function adApply(o, ppl, ips, mode, st){
  o.specs = o.specs || {};
  var none = o.specsNone || {}, a = adPerson(o) ? ppl[o.owner] : null;
  if(a){
    var pcs = (a.pcs || []).filter(function(p){ return !p.disabled; });
    if(!pcs.length) pcs = a.pcs || [];
    if(!a.login && !pcs.length) st.miss[o.owner] = 1;
    adSpecsOf(o).forEach(function(sp){
      if(none[sp.id]) return;
      var cur = String(o.specs[sp.id] || "").trim(), v = null;
      if(cur && mode === "empty") return;
      if(sp.kind === "adlogin") v = a.login || (mode === "owner" ? "" : null);
      else if(pcs.length && !pcs.some(function(p){ return p.name.toLowerCase() === cur.toLowerCase(); })) v = pcs[0].name;
      if(v === null || v === cur) return;
      var key = sp.id + "\n" + v.toLowerCase();
      if(v && sp.uniq && (findDuplicate(sp, v, o.id) || st.taken[key])){ st.dup++; return; }
      if(v) st.taken[key] = 1;
      if(v) o.specs[sp.id] = v; else delete o.specs[sp.id];
    });
  }
  var pc = ips ? pcOfItem(o) : "";
  if(!pc) return;
  var ip = pickIp(ips[pc]) || netIpOfPc(pc);
  if(!ip){ st.noIp[pc] = 1; return; }
  ipSpecsOf(o).forEach(function(sp){
    if(none[sp.id]) return;
    var cur = String(o.specs[sp.id] || "").trim();
    if(cur){ if(cur !== ip) st.ipDiff++; return; }
    if(st.ipTaken[ip] || ipFit(sp, ip, poolsForSpec(sp, catOfType(o.type), rid(o)), o.id)){ st.ipBad++; return; }
    st.ipTaken[ip] = 1;
    o.specs[sp.id] = ip;
  });
}
function adState(){ return {taken:{}, miss:{}, dup:0, noIp:{}, ipTaken:{}, ipDiff:0, ipBad:0}; }
function bulkAdFill(ids, mode){
  var list = itemsByIds(ids).filter(function(it){ return adSpecsOf(it).length; }), pids = {};
  list.forEach(function(it){ if(adPerson(it)) pids[it.owner] = 1; });
  if(!list.length){
    if(mode !== "owner") toast("У выбранных записей нет характеристик «… — из сотрудника»");
    return;
  }
  var adMsg = "";
  (Object.keys(pids).length ? api("/api/persons/ad", {ids: Object.keys(pids)}) : Promise.resolve({people:{}}))
  .then(function(d){
    adMsg = d.message || "";
    var ppl = d.people || {}, names = {};
    /* какие имена ПК получатся после AD — их адреса спрашиваем у DNS сразу, не дожидаясь обхода */
    list.forEach(function(it){
      var o = JSON.parse(JSON.stringify(it));
      adApply(o, ppl, null, mode, adState());
      var pc = pcOfItem(o);
      if(pc && ipSpecsOf(o).length) names[pc] = 1;
    });
    var ask = Object.keys(names).length
      ? api("/api/netscan/pcs", {names: Object.keys(names)}).catch(function(){ return {ips:{}}; })
      : Promise.resolve({ips:{}});
    return ask.then(function(n){ return {ppl: ppl, ips: n.ips || {}}; });
  }).then(function(r){
    var st = adState(), changed = 0;
    var msg = bulkItemsEdit(ids, "нет сотрудника и имени ПК или характеристик «… — из сотрудника»", function(o, prev){
      if(!adSpecsOf(o).length) return mode === "owner" ? null : false;
      adApply(o, r.ppl, r.ips, mode, st);
      var lines = specLines(o, prev);
      if(!lines.length) return (mode === "owner" || adPerson(o) || pcOfItem(o)) ? null : false;
      addHistory(o, ["Заполнено из AD и сети"].concat(lines).join("\n"));
      changed++;
      return o;
    });
    var nMiss = Object.keys(st.miss).length, nNoIp = Object.keys(st.noIp).length;
    if(mode === "owner" && !changed) return;
    toast((mode === "owner" ? "Из AD: " : "") + msg +
      (nMiss ? "; в AD ничего не нашлось у сотрудников: " + nMiss : "") +
      (st.dup ? "; уже заняты другими записями: " + st.dup : "") +
      (nNoIp ? "; ПК не найдены в DNS: " + nNoIp : "") +
      (st.ipBad ? "; IP из сети не подошёл полю (пул, занят, резерв): " + st.ipBad : "") +
      (st.ipDiff ? "; IP вписан не тот, что в сети: " + st.ipDiff + " — «IP-адреса → Сверка с сетью»" : "") +
      (adMsg ? " — " + adMsg : ""));
  }).catch(function(e){ if(!(e && e.auth)) toast("AD: не удалось" + apiWhy(e)); });
}
function depLabel(d){ return d.name + (nameById("divisions", d.divisionId) ? " — " + nameById("divisions", d.divisionId) : ""); }
bulkList("tbody", {
  attr:"id", noun:["запись", "записи", "записей"],
  can:function(){ return canEdit(curReg); },
  del:function(ids, done){
    var list = itemsByIds(ids);
    askDeleteReason(bulkNoun(BULK.tbody, list.length), function(reason){
      var rp = false;
      list.forEach(function(it){
        var open = openRepairOf(it.id);
        if(open){ open.to = today(); open.result = "запись удалена"; rp = true; }
      });
      if(rp) saveCfg();
      deleteItems(list, reason).then(function(){ toast("Удалено: " + list.length); });
      done();
    });
  },
  fields:[
    {label:"Статус",
     note:"«В ремонте» ставится в карточке — там выбирают мастера. У прикреплённого статус как у основного. " +
          "«В эксплуатации» — только если указан ответственный с подразделением и отделом или место.",
     options:function(){
       return statusesOf(curReg).filter(function(s){ return s !== ST_REPAIR; }).map(function(s){ return [s, s]; });
     },
     apply:function(ids, v){
       return bulkItemsEdit(ids, "прикреплено или не хватает данных для этого статуса", function(o, prev){
         if(prev.status === v) return null;
         if(isAttached(prev)) return false;
         if(prev.status === ST_REPAIR) return false;   /* из ремонта возвращает «TO DO» */
         o.status = v; o.masterId = ""; o.statusNote = "";
         o.statusDate = (v===ST_OFF || v===ST_READY || v===ST_TOOFF) ? today() : "";
         if(ownerless(v)){ o.owner = ""; o.division = ""; o.department = ""; o.holder = "person"; o.place = ""; }
         if(v === ST_USE && !((o.holder||"person") === "place" ? o.place : (o.owner && o.division && o.department))) return false;
         if(ownerless(v) && !ownerless(prev.status||"") && (prev.owner || prev.division || prev.department))
           addHistory(o, (v===ST_TOOFF ? "Передано на списание, снято с сотрудника: " : "Снято с сотрудника: ")+(ownerName(prev.owner)||"—")+
             (nameById("divisions", prev.division) ? ", "+nameById("divisions", prev.division) : "")+
             (nameById("departments", prev.department) ? ", "+nameById("departments", prev.department) : ""));
         addHistory(o, "Статус: "+(prev.status||"—")+" → "+v+(v===ST_OFF ? " ("+fmtDate(o.statusDate)+")" : ""));
         return o;
       });
     }},
    {label:"Склад",
     options:function(){
       if(isSupplyReg(curReg)) return [];
       return (cfg.warehouses || []).map(function(w){
         return [w.id, (w.code || "") + (w.code && w.name ? " · " : "") + (w.name || "")]; });
     },
     empty:"Склады не заведены.",
     note:"У прикреплённого склад как у основного — его не трогаем.",
     apply:function(ids, v){
       return bulkItemsEdit(ids, "прикреплено к другому оборудованию", function(o, prev){
         if(isAttached(prev)) return false;
         if((prev.warehouse||"") === v) return null;
         o.warehouse = v; return o;
       });
     }},
    {label:"Ответственный",
     note:"Подразделение и отдел берутся у сотрудника. Только для техники за сотрудником, не на складе и не списанной.",
     options:function(){
       return cfg.users.slice().sort(byName).map(function(u){ return [u.id, u.name + (u.position ? " — " + u.position : "")]; });
     },
     apply:function(ids, v){
       var u = byId("users", v);
       var moved = itemsByIds(ids).filter(function(it){ return (it.owner||"") !== v; }).map(function(it){ return it.id; });
       var msg = bulkPersonEdit(ids, function(o){
         o.owner = v;
         if(u && u.divisionId) o.division = u.divisionId;
         if(u && u.departmentId) o.department = u.departmentId;
       });
       bulkAdFill(moved, "owner");   /* логин и ПК — уже нового сотрудника, как в карточке */
       return msg;
     }},
    {label:"Подразделение",
     note:"Отдел из другого подразделения очистится.",
     options:function(){ return cfg.divisions.slice().sort(byName).map(function(d){ return [d.id, d.name]; }); },
     apply:function(ids, v){
       return bulkPersonEdit(ids, function(o){
         o.division = v;
         var d = byId("departments", o.department);
         if(d && d.divisionId && d.divisionId !== v) o.department = "";
       });
     }},
    {label:"Отдел",
     note:"Подразделение ставится то, к которому относится отдел.",
     options:function(){ return cfg.departments.slice().sort(byName).map(function(d){ return [d.id, depLabel(d)]; }); },
     apply:function(ids, v){
       var d = byId("departments", v);
       return bulkPersonEdit(ids, function(o){
         o.department = v;
         if(d && d.divisionId) o.division = d.divisionId;
       });
     }},
    {label:"Модель",
     empty:"Нет модели, которая подходит всем выбранным записям сразу.",
     options:function(ids){
       var list = itemsByIds(ids);
       return cfg.models.filter(function(m){
         return list.every(function(it){ return modelFits(m, rid(it), catOfType(it.type), subOfType(it.type)); });
       }).sort(byName).map(function(m){ return [m.id, m.name]; });
     },
     apply:function(ids, v){
       return bulkItemsEdit(ids, "", function(o, prev){
         if((prev.model||"") === v) return null;
         o.model = v;
         addHistory(o, "Модель: "+(modelName(prev.model)||"—")+" → "+(modelName(v)||"—"));
         return o;
       });
     }},
    {label:"Из AD и сети: учётная запись, имя ПК, IP",
     note:"Логин и компьютер — у ответственного сотрудника: с его Ф.И.О. в «Описании» AD или с именем по логину " +
          "(II.Ivanov → IVANOV-II); у записей на складе, за местом и прикреплённых сотрудника нет. " +
          "IP — по имени ПК из DNS, только в пустое поле: вписанный другой адрес покажет «IP-адреса → Сверка с сетью».",
     empty:"У выбранных записей нет характеристик с видом значения «… — из сотрудника». Заведите их в «Характеристиках».",
     options:function(ids){
       return itemsByIds(ids).some(function(it){ return adSpecsOf(it).length; })
         ? [["empty", "Заполнить только пустые"], ["all", "Сверить все с AD — поправить неверные"]] : [];
     },
     apply:function(ids, v){ bulkAdFill(ids, v); return "Ищу в AD…"; }}
  ]
});
