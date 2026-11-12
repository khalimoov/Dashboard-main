/* «Ссылки» (/links/): меню разделов, карточки, окна ссылки и раздела. Данные — #lkState (views/links.py);
   каждое изменение уходит на сервер, а он отвечает новым состоянием — страница перерисовывается по нему. */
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
  lock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="5" y="11" width="14" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/></svg>',
};
const COLORS = 8;

let S = JSON.parse($('lkState').textContent);
let sel = 'all', q = '';
let editing = null, editingSec = null;   // id ссылки / раздела в открытом окне

const secById = id => S.sections.find(s => s.id === id);
const scOf = id => 'sc-' + (secById(id)?.c ?? 7);
const letters = l => l.i || auto(l.t || '?');
const dnd = () => S.admin && !q;   // перетаскивать — администратору и без поиска (иначе видна только часть ссылок)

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
  const cnt = id => S.links.filter(l => l.s === id).length;
  const orphan = cnt(null);
  side.innerHTML = brand +
    `<a href="#" class="ps-ni${sel === 'all' ? ' on' : ''}" data-sel="all"><span class="ps-nm">Все ссылки</span><span class="ps-c">${S.links.length}</span></a>` +
    `<div class="ps-grp">Разделы${S.admin ? `<button type="button" class="lk-add-sec" data-newsec aria-label="Новый раздел" title="Новый раздел">${ICON.plus}</button>` : ''}</div>` +
    S.sections.map(s => `<div class="lk-ni sc-${s.c}"${S.admin ? ` draggable="true" data-drag="sec" data-id="${s.id}" data-drop="${s.id}"` : ''}><a href="#" class="ps-ni${sel === s.id ? ' on' : ''}" data-sel="${s.id}" draggable="false"><span class="ps-sw"></span><span class="ps-nm">${esc(s.n)}</span><span class="ps-c">${cnt(s.id)}</span></a>` +
      (S.admin ? `<button type="button" class="lk-pen" data-editsec="${s.id}" aria-label="Изменить раздел «${esc(s.n)}»" title="Изменить раздел">${ICON.pen}</button>` : '') + '</div>').join('') +
    (orphan ? `<div class="lk-ni sc-7"${S.admin ? ' data-drop="none"' : ''}><a href="#" class="ps-ni${sel === null ? ' on' : ''}" data-sel="none" draggable="false"><span class="ps-sw"></span><span class="ps-nm">Без раздела</span><span class="ps-c">${orphan}</span></a></div>` : '') +
    (S.admin ? `<button type="button" class="lk-newsec" data-newsec>${ICON.plus.replace('<svg', '<svg width="15" height="15"')}Новый раздел</button>` +
      '<div class="lk-hint">Разделы и ссылки можно перетаскивать мышью — так меняется порядок. Ссылку можно бросить на раздел в этом меню.</div>' : '');
}

function card(l) {
  return `<div class="lk-w ${scOf(l.s)}${l.x ? ' has-x' : ''}"${dnd() ? ` draggable="true" data-drag="link" data-id="${l.id}"` : ''}>
    <a class="lk-card" href="${esc(l.u)}"${l.nw ? ' target="_blank" rel="noopener"' : ''}${dnd() ? ' draggable="false"' : ''}>
      <span class="lk-top">${avatar(l)}<span class="lk-t"><b>${esc(l.t)}</b><span class="lk-url">${esc(host(l.u))}</span></span></span>
      ${l.d ? `<p>${esc(l.d)}</p>` : ''}
    </a>
    ${S.admin ? `<div class="lk-tools">${l.x ? `<button class="lk-lock" type="button" data-secret="${l.id}" aria-label="Скрытая заметка «${esc(l.t)}»" title="Скрытая заметка (логины, пароли)">${ICON.lock}</button>` : ''}` +
      `<button class="lk-edit" type="button" data-edit="${l.id}" aria-label="Изменить «${esc(l.t)}»" title="Изменить">${ICON.pen}</button></div>` : ''}
  </div>`;
}

function renderMain() {
  if (sel !== 'all' && sel !== null && !secById(sel)) sel = 'all';
  const match = l => !q || (l.t + ' ' + l.u + ' ' + l.d).toLowerCase().includes(q);
  const sec = sel === 'all' ? null : sel === null ? { id: null, n: 'Без раздела', c: 7 } : secById(sel);
  const mine = sec ? S.links.filter(l => l.s === sec.id) : S.links;
  const found = mine.filter(match);
  const addBtn = S.admin ? `<button class="btn primary lk-i" type="button" data-add>${ICON.plus}Добавить ссылку</button>` : '';
  const head = `<div class="lk-head">
      <div class="lk-title ${sec ? 'sc-' + sec.c : ''}">${sec ? '<span class="lk-sw"></span>' : ''}<h1>${sec ? esc(sec.n) : 'Все ссылки'}</h1><small>${nLinks(mine.length)}</small>
        ${S.admin && sec && sec.id ? `<button type="button" class="btn ghost sm lk-i" data-editsec="${sec.id}">${ICON.pen}Раздел</button>` : ''}</div>
      <input type="search" id="q" placeholder="Найти по названию или адресу" aria-label="Поиск" value="${esc(q)}">
      ${addBtn}
    </div>`;
  let body;
  if (!found.length) {
    const why = q ? 'Ничего не найдено' : sec ? `В разделе «${esc(sec.n)}» пока нет ссылок` :
      S.admin ? 'Ссылок пока нет. Создайте раздел, например «КИПиА», и добавьте в него ссылки.' : 'Ссылок пока нет';
    body = `<div class="lk-empty">${why}${!q && S.admin ? addBtn : ''}</div>`;
  } else if (sec) {
    body = `<div class="lk-grid" data-sec="${sec.id ?? 'none'}">${found.map(card).join('')}</div>`;
  } else {
    const groups = [...S.sections, { id: null, n: 'Без раздела', c: 7 }]
      .map(s => ({ s, items: found.filter(l => l.s === s.id) })).filter(g => g.items.length);
    body = `<div class="lk-groups">${groups.map(g => `<section class="sc-${g.s.c}"><h2 class="lk-sec-h"><span class="lk-sw"></span>${esc(g.s.n)}` +
      `${g.s.id ? ` <a href="#" data-sel="${g.s.id}">открыть</a>` : ''}</h2><div class="lk-grid" data-sec="${g.s.id ?? 'none'}">${g.items.map(card).join('')}</div></section>`).join('')}</div>`;
  }
  const hadFocus = document.activeElement?.id === 'q';
  $('lkMain').innerHTML = head + body;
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
    $('fSec').innerHTML = S.sections.map(s => `<option value="${s.id}">${esc(s.n)}</option>`).join('') +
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
    fs.value = ''; fs.disabled = !!(id && l.x); fs.placeholder = fs.disabled ? 'Загружаю…' : 'Логин, пароль, порт, где лежит код…';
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
  $('delBtn').addEventListener('click', () => { $('delBtn').hidden = true; $('refreshBtn').hidden = true; $('confirm').hidden = false; $('delNo').focus(); });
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
  function openSec(id) {
    editingSec = id;
    const s = id ? secById(id) : { n: '', c: S.sections.length % COLORS };
    $('sTitle').textContent = id ? 'Изменить раздел' : 'Новый раздел';
    $('sSave').textContent = id ? 'Сохранить' : 'Создать';
    $('sName').value = s.n;
    document.querySelector(`#sColors input[value="${s.c}"]`).checked = true;
    $('sDel').hidden = !id; $('sConfirm').hidden = true; showErr($('sErr'));
    $('sdlg').showModal(); $('sName').focus();
  }
  $('sform').addEventListener('submit', e => {
    e.preventDefault();
    busy($('sSave'), async () => {
      const name = $('sName').value.trim(), c = +document.querySelector('#sColors input:checked').value;
      try {
        const res = await api(editingSec ? `/links/api/sections/${editingSec}` : '/links/api/sections', { name, color: c });
        if (!editingSec) sel = res.id;
        $('sdlg').close(); render(); toast((editingSec ? 'Раздел сохранён: ' : 'Раздел создан: ') + name);
      } catch (err) { showErr($('sErr'), err.message); }
    });
  });
  $('sDel').addEventListener('click', () => {
    const k = S.links.filter(l => l.s === editingSec).length;
    $('sConfirmTxt').textContent = k ? `В разделе ${nLinks(k)} — они перейдут в «Без раздела».` : 'Удалить раздел?';
    $('sDel').hidden = true; $('sConfirm').hidden = false; $('sDelNo').focus();
  });
  $('sDelNo').addEventListener('click', () => { $('sConfirm').hidden = true; $('sDel').hidden = false; });
  $('sDelYes').addEventListener('click', () => busy($('sDelYes'), async () => {
    const n = secById(editingSec)?.n || '';
    try {
      await api(`/links/api/sections/${editingSec}/delete`);
      if (sel === editingSec) sel = 'all';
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

/* ---------- перетаскивание (только администратор) ----------
   Пока тянем, карточка или раздел сразу встаёт на новое место; отпустили — порядок уходит на сервер.
   Ссылку можно бросить на раздел в меню слева — она переедет в конец этого раздела.
   Отпустили мимо — всё возвращается как было. */
let drag = null;   // {kind: 'link' | 'sec', id, el, fromGrid}
const clearOver = () => document.querySelectorAll('.lk-over').forEach(x => x.classList.remove('lk-over'));
const secOf = v => v === 'none' ? null : +v;

document.addEventListener('dragstart', e => {
  const w = e.target.closest && e.target.closest('[data-drag]');
  if (!w || !S.admin) return;
  drag = { kind: w.dataset.drag, id: +w.dataset.id, el: w, fromGrid: w.closest('.lk-grid') };
  e.dataTransfer.effectAllowed = 'move';
  try { e.dataTransfer.setData('text/plain', ''); } catch (er) { /* старые браузеры */ }
  requestAnimationFrame(() => w.classList.add('lk-dragging'));
});
document.addEventListener('dragover', e => {
  if (!drag) return;
  clearOver();
  if (drag.kind === 'link') {
    const target = e.target.closest('[data-drop]');
    if (target) { e.preventDefault(); target.classList.add('lk-over'); return; }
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
    const it = e.target.closest('[data-drag="sec"]');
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
  clearOver(); d.el.classList.remove('lk-dragging');
  try {
    if (d.kind === 'sec') {
      const ids = [...$('lkSide').querySelectorAll('[data-drag="sec"]')].map(x => +x.dataset.id);
      if (ids.join() !== S.sections.map(x => x.id).join()) await api('/links/api/sections/order', { ids });
      render();
      return;
    }
    const before = S.links.find(l => l.id === d.id)?.s;
    const target = e.target.closest('[data-drop]');
    let groups;
    if (target) {
      const sec = secOf(target.dataset.drop);
      groups = [{ section: sec, ids: S.links.filter(l => l.s === sec && l.id !== d.id).map(l => l.id).concat(d.id) }];
    } else {
      const grids = [...new Set([d.el.closest('.lk-grid'), d.fromGrid])].filter(Boolean);
      groups = grids.map(g => ({ section: secOf(g.dataset.sec), ids: [...g.querySelectorAll(':scope > .lk-w')].map(x => +x.dataset.id) }));
    }
    await api('/links/api/links/order', { groups });
    render();
    const now = S.links.find(l => l.id === d.id)?.s;
    if (now !== before) toast(`Перенесено в «${now == null ? 'Без раздела' : secById(now)?.n || ''}»`);
  } catch (err) { render(); toast(err.message); }
});
document.addEventListener('dragend', () => {
  if (!drag) return;   // уже обработано в drop
  drag.el.classList.remove('lk-dragging');
  drag = null; clearOver(); render();   // отпустили мимо — вернуть как было
});

/* ---------- общие обработчики ---------- */
document.addEventListener('click', e => {
  const t = e.target.closest('[data-sel],[data-newsec],[data-editsec],[data-add],[data-edit],[data-secret],[data-close]');
  if (!t) return;
  if (t.dataset.close !== undefined) { t.closest('dialog').close(); return; }
  if (t.dataset.sel) {
    e.preventDefault();
    const v = t.dataset.sel; sel = v === 'all' ? 'all' : v === 'none' ? null : +v;
    try { history.replaceState(null, '', v === 'all' ? '#' : '#s' + v); } catch (er) { /* без адреса */ }
    render(); scrollTo(0, 0); return;
  }
  if (!S.admin) return;
  if (t.dataset.newsec !== undefined) return window.lkOpenSec(null);
  if (t.dataset.editsec) return window.lkOpenSec(+t.dataset.editsec);
  if (t.dataset.add !== undefined) return window.lkOpenLink(null, sel === 'all' ? (S.sections[0]?.id ?? null) : sel);
  if (t.dataset.edit) return window.lkOpenLink(+t.dataset.edit);
  if (t.dataset.secret) return window.lkOpenSecret(+t.dataset.secret);
});
$('lkMain').addEventListener('input', e => { if (e.target.id === 'q') { q = e.target.value.trim().toLowerCase(); renderMain(); } });

// открытый раздел — в адресе (#s3), чтобы ссылку на раздел можно было сохранить
const h = location.hash.match(/^#s(\d+|none)$/);
if (h) sel = h[1] === 'none' ? null : +h[1];
render();
})();
