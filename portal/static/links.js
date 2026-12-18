/* «Ссылки» (/links/): меню разделов, карточки, окна ссылки и раздела. Данные — #lkState (views/links.py);
   каждое изменение уходит на сервер, а он отвечает новым состоянием — страница перерисовывается по нему.
   Разделы — деревом: у раздела p — родитель (null — верхний уровень), глубина — до MAX_DEPTH (portal/links.py). */
(() => {
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const host = u => u.replace(/^https?:\/\//i, '').replace(/\/$/, '');
const auto = t => (t.match(/[A-Za-zА-Яа-яЁё0-9]+/g) || ['?']).slice(0, 2).map(w => w[0]).join('').toUpperCase();
const origin = u => { try { return new URL(u).origin; } catch (e) { return ''; } };
const word = (n, a, b, c) => { const m = n % 10, h = n % 100; return m === 1 && h !== 11 ? a : m >= 2 && m <= 4 && (h < 12 || h > 14) ? b : c; };
const nLinks = n => `${n} ${word(n, 'ссылка', 'ссылки', 'ссылок')}`;
const ICON = {
  pen: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13.5 6.5l4 4"/></svg>',
  plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M12 5v14M5 12h14"/></svg>',
  chev: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg>',
  key: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="8" cy="15" r="4"/><path d="M10.8 12.2L20 3M16 7l3 3M14 9l2 2"/></svg>',
  eye: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
  eyeOff: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 3l18 18M10.6 5.1A10.4 10.4 0 0 1 12 5c6.5 0 10 7 10 7a17 17 0 0 1-3.2 4.1M6.6 6.6A17 17 0 0 0 2 12s3.5 7 10 7a9.8 9.8 0 0 0 5.4-1.6M9.9 9.9a3 3 0 0 0 4.2 4.2"/></svg>',
  copy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/></svg>',
  del: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
  lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>',
};
const COLORS = 8, MAX_DEPTH = 5;

let S = JSON.parse($('lkState').textContent);
let sel = 'all', q = '';
let editing = null, editingSec = null;   // id ссылки / раздела в открытом окне

const secById = id => S.sections.find(s => s.id === id);
/* дерево разделов */
const par = s => s?.p ?? null;
const kids = pid => S.sections.filter(s => par(s) === pid);                       // S.sections уже по порядку
const chain = id => { const out = []; for (let s = secById(id); s && out.length <= MAX_DEPTH; s = secById(par(s))) out.unshift(s); return out; };
const path = id => chain(id).map(s => s.n).join(' › ');
const below = id => kids(id).flatMap(k => [k, ...below(k.id)]);                   // все подразделы, сверху вниз
const flat = (pid = null, d = 0) => kids(pid).flatMap(s => [{ s, d }, ...flat(s.id, d + 1)]);   // всё дерево с глубиной
const height = id => 1 + Math.max(0, ...kids(id).map(k => height(k.id)));       // уровней в разделе вместе с ним
const inTree = id => new Set([id, ...below(id).map(s => s.id)]);
const cntTree = id => { const ids = inTree(id); return S.links.filter(l => ids.has(l.s)).length; };
const indent = d => '\u00a0\u00a0\u00a0\u00a0'.repeat(d) + (d ? '└ ' : '');
/* раскрытые в меню разделы — помнит этот браузер */
const OPEN_KEY = 'links.open';
let opened = new Set();
try { opened = new Set(JSON.parse(localStorage.getItem(OPEN_KEY) || '[]')); } catch (e) { /* без памяти */ }
const saveOpen = () => { try { localStorage.setItem(OPEN_KEY, JSON.stringify([...opened])); } catch (e) { /* только до перезагрузки */ } };
const reveal = id => { chain(id).forEach(s => { if (kids(s.id).length) opened.add(s.id); }); saveOpen(); };
const scOf = id => 'sc-' + (secById(id)?.c ?? 7);
const letters = l => l.i || auto(l.t || '?');
const dnd = () => S.admin && !q;
const ACC = () => S.acc || {};   // права на учётные записи: v — смотреть, a — добавлять, e — изменять, d — удалять
const nAcc = n => `${n} ${word(n, 'учётная запись', 'учётные записи', 'учётных записей')}`;   // перетаскивать — администратору и без поиска (иначе видна только часть ссылок)

/* значок: сохранённый на сервере; «с сайта» без сохранённого — прямо с сайта (localhost и т. п.); иначе буквы */
function avatar(l) {
  const o = origin(l.u);
  const src = l.icon || (l.m === 'site' && o ? o + '/favicon.ico' : '') || (l.m === 'file' ? l.f || '' : '');
  if (!src || l.m === 'letters') return `<span class="lk-av">${esc(letters(l))}</span>`;
  return `<span class="lk-av img"><img src="${esc(src)}" alt="" data-l="${esc(letters(l))}"></span>`;
}
// значок не загрузился — буквы
document.addEventListener('error', e => {
  const im = e.target;
  if (im.tagName === 'IMG' && im.dataset.l != null && im.parentNode) { const s = im.parentNode; s.classList.remove('img'); s.textContent = im.dataset.l; }
}, true);

/* ---------- отрисовка ---------- */
function renderSide() {
  const side = $('lkSide'), brand = side.querySelector('.ps-brand').outerHTML;
  const orphan = S.links.filter(l => l.s == null).length;
  const tw = S.sections.some(s => par(s) != null);   // есть подразделы — у пунктов меню место под стрелку
  const node = (s, d) => {
    const ks = kids(s.id), open = ks.length && opened.has(s.id), what = `${open ? 'Свернуть' : 'Показать'} подразделы`;
    return `<div class="lk-node"${S.admin ? ` draggable="true" data-drag="sec" data-id="${s.id}" data-parent="${par(s) ?? ''}"` : ''}>` +
      `<div class="lk-ni sc-${s.c}${tw ? ' tw' : ''}" style="--d:${d}"${S.admin ? ` data-drop="${s.id}"` : ''}>` +
      (ks.length ? `<button type="button" class="lk-tw${open ? ' open' : ''}" data-tw="${s.id}" aria-expanded="${open ? 'true' : 'false'}" aria-label="${what} «${esc(s.n)}»" title="${what}">${ICON.chev}</button>` : '') +
      `<a href="#" class="ps-ni${sel === s.id ? ' on' : ''}" data-sel="${s.id}" draggable="false" title="${esc(path(s.id))}"><span class="ps-sw"></span><span class="ps-nm">${esc(s.n)}</span><span class="ps-c">${cntTree(s.id)}</span></a>` +
      (S.admin ? `<button type="button" class="lk-pen" data-editsec="${s.id}" aria-label="Изменить раздел «${esc(s.n)}»" title="Изменить раздел">${ICON.pen}</button>` : '') + '</div>' +
      (open ? `<div class="lk-kids" style="--d:${d}">${ks.map(k => node(k, d + 1)).join('')}</div>` : '') + '</div>';
  };
  side.innerHTML = brand +
    `<a href="#" class="ps-ni${sel === 'all' ? ' on' : ''}" data-sel="all"><span class="ps-nm">Все ссылки</span><span class="ps-c">${S.links.length}</span></a>` +
    `<div class="ps-grp">Разделы${S.admin ? `<button type="button" class="lk-add-sec" data-newsec aria-label="Новый раздел" title="Новый раздел">${ICON.plus}</button>` : ''}</div>` +
    kids(null).map(s => node(s, 0)).join('') +
    (orphan ? `<div class="lk-ni sc-7${tw ? ' tw' : ''}" style="--d:0"${S.admin ? ' data-drop="none"' : ''}><a href="#" class="ps-ni${sel === null ? ' on' : ''}" data-sel="none" draggable="false"><span class="ps-sw"></span><span class="ps-nm">Без раздела</span><span class="ps-c">${orphan}</span></a></div>` : '') +
    (S.admin ? `<button type="button" class="lk-newsec" data-newsec>${ICON.plus.replace('<svg', '<svg width="15" height="15"')}Новый раздел</button>` +
      '<div class="lk-hint">Разделы и ссылки можно перетаскивать мышью — так меняется порядок. Чтобы перенести ссылку в другой раздел, бросьте её на раздел в этом меню или на плитку подраздела; свёрнутый раздел раскроется, если подержать над ним ссылку. Подраздел создаётся кнопкой «Подраздел» в открытом разделе.</div>' : '');
}

function card(l) {
  // кнопки — полосой внизу карточки: ключ (учётные записи), замок (скрытая заметка), карандаш. Название и адрес
  // их не делят — показываются целиком (переносятся на вторую строку)
  const key = ACC().v && (l.a || ACC().a);
  const tools = S.admin || key;
  const keyBtn = key ? `<button class="lk-key${l.a ? '' : ' empty'}" type="button" data-acc="${l.id}" aria-label="Учётные записи «${esc(l.t)}»: ${l.a || 'нет'}" title="${l.a ? nAcc(l.a) : 'Добавить учётную запись'}">${ICON.key}${l.a ? `<b>${l.a}</b>` : ''}</button>` : '';
  return `<div class="lk-w ${scOf(l.s)}${tools ? ' has-tools' : ''}"${dnd() ? ` draggable="true" data-drag="link" data-id="${l.id}"` : ''}>
    <a class="lk-card" href="${esc(l.u)}"${l.nw ? ' target="_blank" rel="noopener"' : ''}${dnd() ? ' draggable="false"' : ''}>
      <span class="lk-top">${avatar(l)}<span class="lk-t"><b>${esc(l.t)}</b><span class="lk-url">${esc(host(l.u))}</span></span></span>
      ${l.d ? `<p>${esc(l.d)}</p>` : ''}
    </a>
    ${tools ? `<div class="lk-tools">${keyBtn}${S.admin && l.x ? `<button class="lk-lock" type="button" data-secret="${l.id}" aria-label="Скрытая заметка «${esc(l.t)}»" title="Скрытая заметка (логины, пароли)">${ICON.lock}</button>` : ''}` +
      (S.admin ? `<button class="lk-edit" type="button" data-edit="${l.id}" aria-label="Изменить «${esc(l.t)}»" title="Изменить">${ICON.pen}</button>` : '') + '</div>' : ''}
  </div>`;
}

function renderMain() {
  if (sel !== 'all' && sel !== null && !secById(sel)) sel = 'all';
  const match = l => !q || (l.t + ' ' + l.u + ' ' + l.d + ' ' + (l.al || '')).toLowerCase().includes(q);   // al — логины учётных записей
  const sec = sel === 'all' ? null : sel === null ? { id: null, n: 'Без раздела', c: 7 } : secById(sel);
  const ids = sec?.id ? inTree(sec.id) : null;
  const mine = sec ? S.links.filter(l => sec.id ? ids.has(l.s) : l.s == null) : S.links;
  const found = mine.filter(match);
  const addBtn = S.admin ? `<button class="btn primary lk-i" type="button" data-add>${ICON.plus}Добавить ссылку</button>` : '';
  const up = sec?.id ? chain(sec.id).slice(0, -1) : [];
  // ещё можно положить подраздел; нет поля «Внутри раздела» — страница от сервера без подразделов (до перезапуска портала)
  const deep = sec?.id && $('sParent') && chain(sec.id).length < MAX_DEPTH;
  const drop = id => S.admin ? ` data-drop="${id ?? 'none'}"` : '';   // сюда можно бросить ссылку
  const head = (up.length ? `<nav class="lk-crumbs" aria-label="Путь к разделу"><a href="#" data-sel="all">Все ссылки</a>` +
      up.map(s => `<span aria-hidden="true">›</span><a href="#" data-sel="${s.id}"${drop(s.id)}>${esc(s.n)}</a>`).join('') + '</nav>' : '') +
    `<div class="lk-head">
      <div class="lk-title ${sec ? 'sc-' + sec.c : ''}"${sec ? drop(sec.id) : ''}>${sec ? '<span class="lk-sw"></span>' : ''}<h1>${sec ? esc(sec.n) : 'Все ссылки'}</h1><small>${nLinks(mine.length)}</small>
        ${S.admin && sec && sec.id ? `<button type="button" class="btn ghost sm lk-i" data-editsec="${sec.id}">${ICON.pen}Раздел</button>` +
          (deep ? `<button type="button" class="btn ghost sm lk-i" data-newsub="${sec.id}">${ICON.plus}Подраздел</button>` : '') : ''}</div>
      <input type="search" id="q" placeholder="${ACC().v ? 'Найти по названию, адресу или логину' : 'Найти по названию или адресу'}" aria-label="Поиск" value="${esc(q)}">
      ${addBtn}
    </div>`;
  // подразделы открытого раздела — плитками для перехода
  const subs = sec?.id ? kids(sec.id) : [];
  const subsHtml = subs.length ? `<div class="lk-subs">${subs.map(k => {
    const n = kids(k.id).length;
    return `<a href="#" class="lk-sub sc-${k.c}" data-sel="${k.id}"${drop(k.id)}><span class="lk-sw"></span><span><b>${esc(k.n)}</b>` +
      `<small>${nLinks(cntTree(k.id))}${n ? ` · ${n} ${word(n, 'подраздел', 'подраздела', 'подразделов')}` : ''}</small></span></a>`;
  }).join('')}</div>` : '';
  const grid = (sid, items) => `<div class="lk-grid" data-sec="${sid ?? 'none'}">${items.map(card).join('')}</div>`;
  const group = (s, title, items) => `<section class="sc-${s.c}"><h2 class="lk-sec-h"${drop(s.id)}><span class="lk-sw"></span>${esc(title)}` +
    `${s.id ? ` <a href="#" data-sel="${s.id}">открыть</a>` : ''}</h2>${grid(s.id, items)}</section>`;
  let body;
  if (!found.length) {
    const why = q ? 'Ничего не найдено' : sec ? `В разделе «${esc(sec.n)}» пока нет ссылок` :
      S.admin ? 'Ссылок пока нет. Создайте раздел, например «КИПиА», и добавьте в него ссылки.' : 'Ссылок пока нет';
    body = `<div class="lk-empty">${why}${!q && S.admin ? addBtn : ''}</div>`;
  } else if (sec && !sec.id) {
    body = grid(null, found);
  } else if (sec) {
    // ссылки самого раздела, ниже — ссылки подразделов, каждый своей группой («Документация › Схемы»)
    const own = found.filter(l => l.s === sec.id), cut = chain(sec.id).length;
    const groups = below(sec.id).map(s => ({ s, items: found.filter(l => l.s === s.id) })).filter(g => g.items.length);
    body = `<div class="lk-groups">${own.length ? grid(sec.id, own) : ''}` +
      groups.map(g => group(g.s, chain(g.s.id).slice(cut).map(x => x.n).join(' › '), g.items)).join('') + '</div>';
  } else {
    const groups = [...flat().map(x => x.s), { id: null, n: 'Без раздела', c: 7 }]
      .map(s => ({ s, items: found.filter(l => (l.s ?? null) === s.id) })).filter(g => g.items.length);
    body = `<div class="lk-groups">${groups.map(g => group(g.s, g.s.id ? path(g.s.id) : g.s.n, g.items)).join('')}</div>`;
  }
  const hadFocus = document.activeElement?.id === 'q';
  $('lkMain').innerHTML = head + subsHtml + body;
  if (hadFocus) { const el = $('q'); el.focus(); el.setSelectionRange(el.value.length, el.value.length); }
}
const render = () => { renderSide(); renderMain(); };

function toast(msg) {
  $('toast').textContent = msg; $('toast').hidden = false;
  clearTimeout(toast.t); toast.t = setTimeout(() => { $('toast').hidden = true; }, 2600);
}

/* ---------- сервер ---------- */
async function api(url, body, json = true) {
  const opt = { method: 'POST', headers: {} };
  if (body instanceof FormData || body instanceof Blob) opt.body = body;
  else if (body !== undefined) { opt.body = JSON.stringify(body); opt.headers['Content-Type'] = 'application/json'; }
  let r, data = {};
  try {
    r = await fetch(url, opt);
    data = await r.json().catch(() => ({}));
  } catch (e) { throw new Error('Нет связи с сервером — проверьте сеть и повторите'); }
  if (r.status === 401) { location.reload(); throw new Error('Нужно войти'); }
  if (!r.ok) throw new Error(data.error || `Ошибка сервера (${r.status})`);
  if (data.state) S = data.state;
  return data;
}

/* Значок сайта из интернета: у сервера интернета нет, поэтому значок берёт браузер — у сервиса значков Яндекса
   (он разрешает такие запросы) — и отправляет на сервер. Пустой ответ сервиса (картинка 1×1) — значка нет. */
async function iconFromBrowser(id, hostName) {
  try {
    const r = await fetch(`https://favicon.yandex.net/favicon/v2/${encodeURIComponent(hostName)}?size=32`);
    if (!r.ok) return false;
    const blob = await r.blob();
    const bmp = await createImageBitmap(blob);
    if (bmp.width <= 1 || bmp.height <= 1) return false;
    await api(`/links/api/links/${id}/icon`, blob);
    return true;
  } catch (e) { return false; }
}
async function afterSave(res) {
  if (res.ask_browser && res.id) {
    if (await iconFromBrowser(res.id, res.host)) render();
  }
}

/* ---------- окно ссылки ---------- */
if (S.admin) {
  const imode = () => document.querySelector('#ipick input:checked').value;
  let fileData = '';           // выбранный файл значка — для предпросмотра
  let curIcon = '';            // значок ссылки на сервере (при правке)
  const showErr = (el, msg) => { el.textContent = msg || ''; el.hidden = !msg; };

  function fillSecSelect(cur) {
    $('fSec').innerHTML = flat().map(({ s, d }) => `<option value="${s.id}">${indent(d)}${esc(s.n)}</option>`).join('') +
      '<option value="">Без раздела</option><option value="new">+ Новый раздел…</option>';
    $('fSec').value = cur == null ? (S.sections.length ? '' : 'new') : String(cur);
  }
  function syncMode() {
    const m = imode();
    $('fIcon').hidden = m !== 'letters'; $('fFile').hidden = m !== 'file';
    $('iHint').textContent = m === 'site' ? 'Значок возьмётся с сайта сам. Если у сайта его нет — первые буквы названия.'
      : m === 'letters' ? '1–3 буквы.' : 'PNG, SVG или ICO до 256 КБ, лучше квадратный.';
  }
  function formLink() {
    let u = $('fUrl').value.trim(); if (u && !/^[a-z][a-z0-9+.-]*:\/\//i.test(u)) u = 'http://' + u;
    const t = $('fTitle').value.trim(), m = imode();
    const same = editing && S.links.find(l => l.id === editing);
    const keep = same && same.m === m && (m === 'file' || same.u === u) ? curIcon : '';
    return { t, u, m, i: $('fIcon').value.trim().toUpperCase(), icon: m === 'file' ? (fileData || keep) : keep, f: fileData };
  }
  function preview() {
    const l = formLink(), s = $('fSec').value;
    $('fNewSec').hidden = s !== 'new';
    $('prev').className = 'lk-prev ' + (s === 'new' ? 'sc-' + (S.sections.length % COLORS) : s ? scOf(+s) : 'sc-7');
    $('prev').innerHTML = `${avatar(l)}<span class="lk-t"><b>${esc(l.t || 'Название')}</b><span class="lk-url">${esc(host(l.u) || 'адрес')}</span></span>`;
  }
  function openLink(id, preset) {
    editing = id;
    const l = id ? S.links.find(x => x.id === id) : { t: '', u: '', d: '', i: '', m: 'site', nw: true, s: preset };
    $('dlgTitle').textContent = id ? 'Изменить ссылку' : 'Новая ссылка';
    $('saveBtn').textContent = id ? 'Сохранить' : 'Добавить';
    $('fTitle').value = l.t; $('fUrl').value = l.u; $('fDescr').value = l.d || ''; $('fNewSec').value = '';
    $('fIcon').value = l.i || ''; $('fNew').checked = l.nw !== false; $('fFile').value = '';
    fileData = ''; curIcon = id ? l.icon : '';
    document.querySelector(`#ipick input[value="${l.m || 'site'}"]`).checked = true;
    fillSecSelect(l.s); syncMode();
    $('delBtn').hidden = !id; $('refreshBtn').hidden = !id; $('confirm').hidden = true;
    showErr($('err'));
    const fs = $('fSecret');
    fs.value = ''; fs.disabled = !S.secret || !!(id && l.x);   // скрытая заметка — только администратору и руководителю fs.placeholder = fs.disabled ? 'Загружаю…' : 'Логин, пароль, порт, где лежит код…';
    if (id && l.x) {
      getSecret(id).then(text => { if (editing === id) { fs.value = text; fs.disabled = false; fs.placeholder = 'Логин, пароль, порт, где лежит код…'; } })
        .catch(err => { if (editing === id) { fs.placeholder = 'Заметку не удалось загрузить — она не изменится'; showErr($('err'), err.message); } });
    }
    preview(); $('dlg').showModal(); $('fTitle').focus();
  }
  async function getSecret(id) {
    let r, data = {};
    try { r = await fetch(`/links/api/links/${id}/secret`, { cache: 'no-store' }); data = await r.json().catch(() => ({})); }
    catch (e) { throw new Error('Нет связи с сервером — проверьте сеть и повторите'); }
    if (!r.ok) throw new Error(data.error || `Ошибка сервера (${r.status})`);
    return data.secret || '';
  }
  /* копирование: на http-адресе (не https) браузер не даёт clipboard API — тогда через выделение */
  async function copyText(el) {
    try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(el.value); return true; } } catch (e) { /* ниже */ }
    el.focus(); el.select();
    let ok = false;
    try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    el.setSelectionRange(0, 0);
    return ok;
  }
  let viewing = null;
  async function openSecret(id) {
    const l = S.links.find(x => x.id === id); if (!l) return;
    viewing = id;
    $('xTitle').textContent = l.t; $('xText').value = ''; showErr($('xErr')); $('xCopy').disabled = true;
    $('xdlg').showModal();
    try { $('xText').value = await getSecret(id); $('xCopy').disabled = false; }
    catch (err) { showErr($('xErr'), err.message); }
  }
  $('xCopy').addEventListener('click', async () => toast(await copyText($('xText')) ? 'Скопировано' : 'Не удалось скопировать — выделите текст и нажмите Ctrl+C'));
  $('xEdit').addEventListener('click', () => { const id = viewing; $('xdlg').close(); openLink(id); });
  // пароли не оставляем на странице после закрытия окна
  $('xdlg').addEventListener('close', () => { $('xText').value = ''; viewing = null; });
  $('dlg').addEventListener('close', () => { $('fSecret').value = ''; editing = null; });
  window.lkOpenSecret = openSecret;
  async function busy(btn, fn) {
    btn.disabled = true;
    try { await fn(); } finally { btn.disabled = false; }
  }

  $('form').addEventListener('submit', e => {
    e.preventDefault();
    busy($('saveBtn'), async () => {
      const fd = new FormData();
      fd.append('title', $('fTitle').value); fd.append('url', $('fUrl').value); fd.append('descr', $('fDescr').value);
      fd.append('section', $('fSec').value); fd.append('new_section', $('fNewSec').value);
      fd.append('new_color', String(S.sections.length % COLORS));
      fd.append('icon_mode', imode()); fd.append('letters', $('fIcon').value);
      if ($('fNew').checked) fd.append('new_tab', '1');
      if (imode() === 'file' && $('fFile').files[0]) fd.append('file', $('fFile').files[0]);
      if (!$('fSecret').disabled) fd.append('secret', $('fSecret').value);   // не загрузилась — не трогаем
      try {
        const res = await api(editing ? `/links/api/links/${editing}` : '/links/api/links', fd);
        const t = $('fTitle').value.trim(), was = editing;
        $('dlg').close(); render(); toast((was ? 'Сохранено: ' : 'Добавлено: ') + t);
        afterSave(res);
      } catch (err) { showErr($('err'), err.message); }
    });
  });
  ['fTitle', 'fUrl', 'fIcon'].forEach(id => $(id).addEventListener('input', preview));
  $('fSec').addEventListener('change', () => { preview(); if ($('fSec').value === 'new') $('fNewSec').focus(); });
  $('ipick').addEventListener('change', () => { syncMode(); preview(); });
  $('fFile').addEventListener('change', e => {
    const file = e.target.files[0]; fileData = '';
    if (!file) return preview();
    const r = new FileReader(); r.onload = () => { fileData = r.result; preview(); }; r.readAsDataURL(file);
  });
  $('delBtn').addEventListener('click', () => {
    const n = S.links.find(l => l.id === editing)?.a || 0;
    $('confirmTxt').textContent = n ? `Удалить ссылку? Вместе с ней удалятся ${nAcc(n)}.` : 'Удалить ссылку?';
    $('delBtn').hidden = true; $('refreshBtn').hidden = true; $('confirm').hidden = false; $('delNo').focus(); });
  $('delNo').addEventListener('click', () => { $('confirm').hidden = true; $('delBtn').hidden = false; $('refreshBtn').hidden = false; });
  $('delYes').addEventListener('click', () => busy($('delYes'), async () => {
    const t = $('fTitle').value.trim();
    try { await api(`/links/api/links/${editing}/delete`); $('dlg').close(); render(); toast('Удалено: ' + t); }
    catch (err) { showErr($('err'), err.message); }
  }));
  $('refreshBtn').addEventListener('click', () => busy($('refreshBtn'), async () => {
    try {
      const res = await api(`/links/api/links/${editing}/refresh-icon`);
      let ok = !res.ask_browser && S.links.find(l => l.id === editing)?.icon;
      if (res.ask_browser) ok = await iconFromBrowser(editing, res.host);
      $('dlg').close(); render(); toast(ok ? 'Значок обновлён' : 'Значок на сайте не найден — показаны буквы');
    } catch (err) { showErr($('err'), err.message); }
  }));

  /* ---------- окно раздела ---------- */
  $('sColors').innerHTML = [...Array(COLORS).keys()].map(c =>
    `<label class="sc-${c}"><input type="radio" name="sc" value="${c}" aria-label="Цвет ${c + 1}"><span>Аа</span></label>`).join('');
  // «Внутри раздела»: верхний уровень или любой раздел, кроме самого себя и своих подразделов; слишком глубокие — недоступны
  function fillParent(id, cur) {
    const box = $('sParent'); if (!box) return;   // страница открыта до обновления портала
    const skip = id ? inTree(id) : new Set(), h = id ? height(id) : 1;
    box.innerHTML = '<option value="">— Верхний уровень —</option>' + flat().filter(({ s }) => !skip.has(s.id)).map(({ s, d }) =>
      `<option value="${s.id}"${d + 1 + h > MAX_DEPTH ? ' disabled' : ''}>${indent(d)}${esc(s.n)}</option>`).join('');
    box.value = cur == null ? '' : String(cur);
  }
  function openSec(id, parent = null) {
    editingSec = id;
    const ps = secById(parent);
    const s = id ? secById(id) : { n: '', c: ps ? ps.c : kids(null).length % COLORS, p: parent };
    $('sTitle').textContent = id ? 'Изменить раздел' : ps ? 'Новый подраздел' : 'Новый раздел';
    $('sSave').textContent = id ? 'Сохранить' : 'Создать';
    $('sName').value = s.n;
    fillParent(id, par(s));
    document.querySelector(`#sColors input[value="${s.c}"]`).checked = true;
    $('sDel').hidden = !id; $('sConfirm').hidden = true; showErr($('sErr'));
    $('sdlg').showModal(); $('sName').focus();
  }
  $('sform').addEventListener('submit', e => {
    e.preventDefault();
    busy($('sSave'), async () => {
      const name = $('sName').value.trim(), c = +document.querySelector('#sColors input:checked').value;
      const body = { name, color: c };
      if ($('sParent')) body.parent = $('sParent').value || null;
      try {
        const res = await api(editingSec ? `/links/api/sections/${editingSec}` : '/links/api/sections', body);
        if (!editingSec) sel = res.id;
        reveal(editingSec || res.id);
        $('sdlg').close(); render(); toast((editingSec ? 'Раздел сохранён: ' : 'Раздел создан: ') + name);
      } catch (err) { showErr($('sErr'), err.message); }
    });
  });
  $('sDel').addEventListener('click', () => {
    // ссылки и подразделы удаляемого раздела поднимаются на уровень выше
    const k = S.links.filter(l => l.s === editingSec).length, m = kids(editingSec).length, up = secById(par(secById(editingSec)));
    const parts = [k ? `${nLinks(k)} — ${up ? `в «${up.n}»` : 'в «Без раздела»'}` : '',
      m ? `${m} ${word(m, 'подраздел', 'подраздела', 'подразделов')} — ${up ? `в «${up.n}»` : 'на верхний уровень'}` : ''].filter(Boolean);
    $('sConfirmTxt').textContent = parts.length ? `Удалить раздел? Перейдут: ${parts.join(', ')}.` : 'Удалить раздел?';
    $('sDel').hidden = true; $('sConfirm').hidden = false; $('sDelNo').focus();
  });
  $('sDelNo').addEventListener('click', () => { $('sConfirm').hidden = true; $('sDel').hidden = false; });
  $('sDelYes').addEventListener('click', () => busy($('sDelYes'), async () => {
    const n = secById(editingSec)?.n || '';
    try {
      const up = par(secById(editingSec));
      await api(`/links/api/sections/${editingSec}/delete`);
      if (sel === editingSec) sel = up ?? 'all';
      $('sdlg').close(); render(); toast('Раздел удалён: ' + n);
    } catch (err) { showErr($('sErr'), err.message); }
  }));

  /* щелчок по затемнению вокруг окна закрывает его — но только если кнопку и нажали, и отпустили на затемнении.
     Иначе выделение текста в поле, начатое в окне и законченное снаружи, закрывало бы окно */
  document.querySelectorAll('.lk-dlg').forEach(d => {
    let downOutside = false;
    d.addEventListener('pointerdown', e => { downOutside = e.target === d; });
    d.addEventListener('click', e => { if (e.target === d && downOutside) d.close(); downOutside = false; });
  });
  window.lkOpenLink = openLink; window.lkOpenSec = openSec;
}

/* ---------- копирование ----------
   На http-адресе (не https) браузер не даёт clipboard API — тогда через скрытое поле. Поле кладём в открытое окно:
   всё, что вне модального окна, браузер делает неактивным и выделить там нельзя. */
async function copyStr(text) {
  try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; } } catch (e) { /* ниже */ }
  const ta = document.createElement('textarea');
  ta.value = text; ta.setAttribute('readonly', ''); ta.style.cssText = 'position:fixed;top:0;left:0;width:1px;height:1px;opacity:0';
  (document.querySelector('dialog[open]') || document.body).appendChild(ta);
  ta.focus(); ta.select();
  let ok = false;
  try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
  ta.remove();
  return ok;
}

/* ---------- учётные записи ссылки (логин + пароль) ----------
   Список приходит без паролей; пароль — по одному, когда нажали «показать» или «копировать» (сервер пишет это в журнал).
   Показанный пароль снова прячется через PW_SHOW мс и при закрытии окна. */
if (ACC().v) {
  const PW_SHOW = 30000;
  let accLink = null, accList = [], accEdit = null, shown = new Map();   // shown: id → {pw, timer}
  const errA = msg => { $('aErr').textContent = msg || ''; $('aErr').hidden = !msg; };
  const accApi = async (url, body) => {
    if (body !== undefined) return api(url, body);
    let r, data = {};
    try { r = await fetch(url, { cache: 'no-store' }); data = await r.json().catch(() => ({})); }
    catch (e) { throw new Error('Нет связи с сервером — проверьте сеть и повторите'); }
    if (r.status === 401) { location.reload(); throw new Error('Нужно войти'); }
    if (!r.ok) throw new Error(data.error || `Ошибка сервера (${r.status})`);
    return data;
  };
  const hideAll = () => { shown.forEach(x => clearTimeout(x.timer)); shown.clear(); };

  function renderAcc() {
    const A = ACC();
    $('aList').innerHTML = accList.length ? accList.map(a => {
      const pw = shown.get(a.id);
      return `<div class="lk-acc" data-aid="${a.id}">
        <div class="lk-acc-m">
          <div class="lk-acc-l"><span>Логин</span><code>${esc(a.login)}</code>
            <button type="button" class="lk-ib" data-acopy="login" title="Копировать логин" aria-label="Копировать логин ${esc(a.login)}">${ICON.copy}</button></div>
          <div class="lk-acc-l"><span>Пароль</span>${a.pw ? `<code class="${pw ? '' : 'pw'}">${pw ? esc(pw.pw) : '••••••••'}</code>
            <button type="button" class="lk-ib" data-ashow title="${pw ? 'Спрятать пароль' : 'Показать пароль'}" aria-label="${pw ? 'Спрятать' : 'Показать'} пароль ${esc(a.login)}">${pw ? ICON.eyeOff : ICON.eye}</button>
            <button type="button" class="lk-ib" data-acopy="pw" title="Копировать пароль" aria-label="Копировать пароль ${esc(a.login)}">${ICON.copy}</button>` : '<i class="lk-acc-no">не задан</i>'}</div>
          ${a.note ? `<div class="lk-acc-n">${esc(a.note)}</div>` : ''}
        </div>
        <div class="lk-acc-a">${A.e ? `<button type="button" class="lk-ib" data-aedit title="Изменить" aria-label="Изменить учётную запись ${esc(a.login)}">${ICON.pen}</button>` : ''}` +
          `${A.d ? `<button type="button" class="lk-ib danger" data-adel title="Удалить" aria-label="Удалить учётную запись ${esc(a.login)}">${ICON.del}</button>` : ''}</div>
        <div class="lk-acc-c" hidden>Удалить учётную запись «${esc(a.login)}»? <button type="button" class="btn danger solid sm" data-adelyes>Удалить</button> <button type="button" class="btn sm" data-adelno>Нет</button></div>
      </div>`;
    }).join('') : `<div class="lk-acc-empty">Учётных записей пока нет${A.a ? ' — добавьте первую' : ''}</div>`;
  }
  function showForm(a) {
    if (!$('aForm')) return;
    accEdit = a ? a.id : null;
    $('aFormTitle').textContent = a ? 'Изменить учётную запись' : 'Новая учётная запись';
    $('aSave').textContent = a ? 'Сохранить' : 'Добавить';
    $('aLogin').value = a ? a.login : ''; $('aNote').value = a ? a.note : ''; $('aPw').value = '';
    $('aPw').type = 'password'; $('aPwEye').innerHTML = ICON.eye;
    $('aPwHint').textContent = a ? (a.pw ? 'Пусто — пароль не меняется. Введите новый, чтобы заменить.' : 'Пароля пока нет — можно задать.') : '';
    $('aForm').hidden = false; if ($('aAdd')) $('aAdd').hidden = true;
    $('aLogin').focus();
  }
  function hideForm() {
    if (!$('aForm')) return;
    $('aForm').hidden = true; accEdit = null; $('aPw').value = '';
    if ($('aAdd')) $('aAdd').hidden = false;
  }
  async function openAcc(id) {
    const l = S.links.find(x => x.id === id); if (!l) return;
    accLink = id; accList = []; hideAll(); hideForm(); errA();
    $('aTitle').textContent = 'Учётные записи';
    $('aSub').className = 'lk-prev ' + scOf(l.s);
    $('aSub').innerHTML = `${avatar(l)}<span class="lk-t"><b>${esc(l.t)}</b><span class="lk-url">${esc(host(l.u))}</span></span>`;
    $('aList').innerHTML = '<div class="lk-acc-empty">Загрузка…</div>';
    $('adlg').showModal();
    try { accList = (await accApi(`/links/api/links/${id}/accounts`)).accounts; renderAcc(); if (!accList.length && ACC().a) showForm(null); }
    catch (err) { $('aList').innerHTML = ''; errA(err.message); }
  }
  window.lkOpenAcc = openAcc;
  const getPw = async (aid, copy) => (await accApi(`/links/api/accounts/${aid}/password${copy ? '?copy=1' : ''}`)).password;

  $('aList').addEventListener('click', async e => {
    const b = e.target.closest('button'); if (!b) return;
    const row = b.closest('[data-aid]'), aid = +row.dataset.aid, a = accList.find(x => x.id === aid);
    if (!a) return;
    errA();
    try {
      if (b.dataset.acopy === 'login') { toast(await copyStr(a.login) ? 'Логин скопирован' : 'Не удалось скопировать — выделите и нажмите Ctrl+C'); return; }
      if (b.dataset.acopy === 'pw') {
        const pw = shown.get(aid)?.pw ?? await getPw(aid, true);
        toast(await copyStr(pw) ? 'Пароль скопирован' : 'Не удалось скопировать — покажите пароль и скопируйте вручную');
        return;
      }
      if (b.dataset.ashow !== undefined) {
        if (shown.has(aid)) { clearTimeout(shown.get(aid).timer); shown.delete(aid); }
        else shown.set(aid, { pw: await getPw(aid, false), timer: setTimeout(() => { shown.delete(aid); if (accLink) renderAcc(); }, PW_SHOW) });
        renderAcc(); return;
      }
      if (b.dataset.aedit !== undefined) { showForm(a); return; }
      if (b.dataset.adel !== undefined) { row.querySelector('.lk-acc-c').hidden = false; row.querySelector('[data-adelno]').focus(); return; }
      if (b.dataset.adelno !== undefined) { row.querySelector('.lk-acc-c').hidden = true; return; }
      if (b.dataset.adelyes !== undefined) {
        b.disabled = true;
        accList = (await accApi(`/links/api/accounts/${aid}/delete`, {})).accounts;
        if (accEdit === aid) hideForm();
        shown.delete(aid); renderAcc(); render(); toast('Удалено: ' + a.login);
      }
    } catch (err) { errA(err.message); b.disabled = false; }
  });
  if ($('aForm')) {
    $('aPwEye').addEventListener('click', () => {
      const on = $('aPw').type === 'password';
      $('aPw').type = on ? 'text' : 'password'; $('aPwEye').innerHTML = on ? ICON.eyeOff : ICON.eye;
      $('aPwEye').title = on ? 'Спрятать пароль' : 'Показать пароль';
    });
    $('aCancel').addEventListener('click', () => { hideForm(); errA(); });
    $('aForm').addEventListener('submit', async e => {
      e.preventDefault();
      const body = { login: $('aLogin').value, note: $('aNote').value };
      if (!accEdit || $('aPw').value) body.password = $('aPw').value;   // при изменении пустое поле — пароль прежний
      $('aSave').disabled = true; errA();
      try {
        const res = await accApi(accEdit ? `/links/api/accounts/${accEdit}` : `/links/api/links/${accLink}/accounts`, body);
        const was = accEdit;
        accList = res.accounts; if (was) shown.delete(was);
        hideForm(); renderAcc(); render(); toast((was ? 'Сохранено: ' : 'Добавлено: ') + body.login.trim());
      } catch (err) { errA(err.message); }
      finally { $('aSave').disabled = false; }
    });
  }
  if ($('aAdd')) $('aAdd').addEventListener('click', () => { errA(); showForm(null); });
  // пароли не оставляем на странице после закрытия окна
  $('adlg').addEventListener('close', () => { hideAll(); hideForm(); accLink = null; accList = []; $('aList').innerHTML = ''; });
  let downOut = false;
  $('adlg').addEventListener('pointerdown', e => { downOut = e.target === $('adlg'); });
  $('adlg').addEventListener('click', e => { if (e.target === $('adlg') && downOut) $('adlg').close(); downOut = false; });
}

/* ---------- перетаскивание (только администратор) ----------
   Пока тянем, карточка или раздел сразу встаёт на новое место; отпустили — порядок уходит на сервер.
   Ссылку можно бросить на раздел или подраздел в меню слева, на плитку подраздела, на заголовок группы или на путь
   над заголовком — она переедет в конец этого раздела. Задержали ссылку над свёрнутым разделом в меню — он раскроется.
   Отпустили мимо — всё возвращается как было. */
let drag = null;   // {kind: 'link' | 'sec', id, el, fromGrid}
let hover = { id: null, t: 0 };   // свёрнутый раздел в меню, над которым держат ссылку
const clearOver = () => document.querySelectorAll('.lk-over').forEach(x => x.classList.remove('lk-over'));
const stopHover = () => { clearTimeout(hover.t); hover = { id: null, t: 0 }; };
function endDrag() { stopHover(); clearOver(); document.body.classList.remove('lk-linkdrag'); }
const secOf = v => v === 'none' ? null : +v;

document.addEventListener('dragstart', e => {
  const w = e.target.closest && e.target.closest('[data-drag]');
  if (!w || !S.admin) return;
  drag = { kind: w.dataset.drag, id: +w.dataset.id, el: w, fromGrid: w.closest('.lk-grid') };
  e.dataTransfer.effectAllowed = 'move';
  try { e.dataTransfer.setData('text/plain', ''); } catch (er) { /* старые браузеры */ }
  requestAnimationFrame(() => {
    w.classList.add('lk-dragging');
    if (drag?.kind === 'link') { document.body.classList.add('lk-linkdrag'); toast('Бросьте ссылку на раздел — в меню слева или на плитку подраздела'); }
  });
});
document.addEventListener('dragover', e => {
  if (!drag) return;
  clearOver();
  if (drag.kind === 'link') {
    const target = e.target.closest('[data-drop]');
    if (target) {
      e.preventDefault(); target.classList.add('lk-over');
      // свёрнутый раздел в меню раскрывается, если подержать над ним ссылку
      const tw = target.querySelector(':scope > .lk-tw:not(.open)'), id = tw ? +tw.dataset.tw : null;
      if (id !== hover.id) {
        stopHover();
        if (id) hover = { id, t: setTimeout(() => { opened.add(id); saveOpen(); renderSide(); hover = { id: null, t: 0 }; }, 700) };
      }
      return;
    }
    stopHover();
    const grid = e.target.closest('.lk-grid');
    if (!grid) return;
    e.preventDefault();
    const card = e.target.closest('.lk-grid > .lk-w');
    if (card && card !== drag.el) {
      const r = card.getBoundingClientRect();
      const after = e.clientX > r.left + r.width / 2;
      if ((after ? card.nextElementSibling : card) !== drag.el) grid.insertBefore(drag.el, after ? card.nextSibling : card);
    }
  } else {
    if (!e.target.closest('#lkSide')) return;
    e.preventDefault();
    // раздел двигается только среди соседей того же уровня: ищем ближайший такой пункт под курсором
    let it = e.target.closest('[data-drag="sec"]');
    while (it && it.dataset.parent !== drag.el.dataset.parent) it = it.parentElement.closest('[data-drag="sec"]');
    if (it && it !== drag.el) {
      const r = it.getBoundingClientRect();
      const after = e.clientY > r.top + r.height / 2;
      if ((after ? it.nextElementSibling : it) !== drag.el) it.parentNode.insertBefore(drag.el, after ? it.nextSibling : it);
    }
  }
});
document.addEventListener('drop', async e => {
  if (!drag) return;
  e.preventDefault();
  const d = drag; drag = null;
  endDrag(); d.el.classList.remove('lk-dragging');
  try {
    if (d.kind === 'sec') {
      const ids = [...d.el.parentNode.children].filter(x => x.dataset.drag === 'sec').map(x => +x.dataset.id);
      const pid = d.el.dataset.parent ? +d.el.dataset.parent : null;
      if (ids.join() !== kids(pid).map(x => x.id).join()) await api('/links/api/sections/order', { ids });
      render();
      return;
    }
    const before = S.links.find(l => l.id === d.id)?.s ?? null;
    const target = e.target.closest('[data-drop]');
    let groups;
    if (target) {
      const sec = secOf(target.dataset.drop);
      if (sec === before) { render(); return; }   // бросили в тот же раздел — ничего не меняем
      groups = [{ section: sec, ids: S.links.filter(l => l.s === sec && l.id !== d.id).map(l => l.id).concat(d.id) }];
    } else {
      const grids = [...new Set([d.el.closest('.lk-grid'), d.fromGrid])].filter(Boolean);
      groups = grids.map(g => ({ section: secOf(g.dataset.sec), ids: [...g.querySelectorAll(':scope > .lk-w')].map(x => +x.dataset.id) }));
    }
    await api('/links/api/links/order', { groups });
    render();
    const now = S.links.find(l => l.id === d.id)?.s ?? null;
    if (now !== before) toast(`Перенесено в «${now == null ? 'Без раздела' : path(now)}»`);
  } catch (err) { render(); toast(err.message); }
});
document.addEventListener('dragend', () => {
  if (!drag) return;   // уже обработано в drop
  drag.el.classList.remove('lk-dragging');
  drag = null; endDrag(); render();   // отпустили мимо — вернуть как было
});

/* ---------- общие обработчики ---------- */
document.addEventListener('click', e => {
  const t = e.target.closest('[data-acc],[data-sel],[data-tw],[data-newsec],[data-newsub],[data-editsec],[data-add],[data-edit],[data-secret],[data-close]');
  if (!t) return;
  if (t.dataset.close !== undefined) { t.closest('dialog').close(); return; }
  if (t.dataset.acc) { if (window.lkOpenAcc) window.lkOpenAcc(+t.dataset.acc); return; }
  if (t.dataset.sel) {
    e.preventDefault();
    const v = t.dataset.sel; sel = v === 'all' ? 'all' : v === 'none' ? null : +v;
    if (typeof sel === 'number') reveal(sel);   // в меню видно, где открытый раздел, и его подразделы
    try { history.replaceState(null, '', v === 'all' ? '#' : '#s' + v); } catch (er) { /* без адреса */ }
    render(); scrollTo(0, 0); return;
  }
  if (t.dataset.tw) {
    const id = +t.dataset.tw;
    if (opened.has(id)) opened.delete(id); else opened.add(id);
    saveOpen(); renderSide(); return;
  }
  if (!S.admin) return;
  if (t.dataset.newsec !== undefined) return window.lkOpenSec(null);
  if (t.dataset.newsub) return window.lkOpenSec(null, +t.dataset.newsub);
  if (t.dataset.editsec) return window.lkOpenSec(+t.dataset.editsec);
  if (t.dataset.add !== undefined) return window.lkOpenLink(null, sel === 'all' ? (S.sections[0]?.id ?? null) : sel);
  if (t.dataset.edit) return window.lkOpenLink(+t.dataset.edit);
  if (t.dataset.secret) return window.lkOpenSecret(+t.dataset.secret);
});
$('lkMain').addEventListener('input', e => { if (e.target.id === 'q') { q = e.target.value.trim().toLowerCase(); renderMain(); } });

// открытый раздел — в адресе (#s3), чтобы ссылку на раздел можно было сохранить
const h = location.hash.match(/^#s(\d+|none)$/);
if (h) sel = h[1] === 'none' ? null : +h[1];
if (typeof sel === 'number') reveal(sel);
render();
})();
