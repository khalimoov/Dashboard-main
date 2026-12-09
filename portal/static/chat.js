/* Чат (/chat/): список переписок, переписка «облачками», файлы, ответы, исправление, поиск, группы.
   Группу создаёт любой; в ней владелец (создатель) и администраторы, которых он назначает (store.rights).
   Данные — #chState (views/chat.py). Новое приходит так: доставка (portal/chat/events.py, Server-Sent Events)
   говорит «есть новое» -> окно спрашивает /chat/api/sync?rev=N и получает только изменившееся.
   Доставка недоступна — окно само спрашивает раз в 5 секунд (в фоне — раз в 30). */
(() => {
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const word = (n, a, b, c) => { const m = n % 10, h = n % 100; return m === 1 && h !== 11 ? a : m >= 2 && m <= 4 && (h < 12 || h > 14) ? b : c; };
const ICON = {
  reply: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 0 1 6 6v5"/></svg>',
  pen: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 20h4L19 9l-4-4L4 16z"/></svg>',
  copy: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V5a1 1 0 0 1 1-1h9"/></svg>',
  del: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>',
  gear: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/></svg>',
  people: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.6-3.6 3.2-5.5 6.5-5.5s5.9 1.9 6.5 5.5M16 4.5a3.5 3.5 0 0 1 0 7M18 14.8c2 .7 3.2 2.4 3.5 5.2"/></svg>',
  bellOn: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8a6 6 0 1 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/></svg>',
  bellOff: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M8.7 3A6 6 0 0 1 18 8c0 3 .5 5.2 1.2 6.7M17 17H3s3-2 3-9c0-.8.1-1.5.4-2.2"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0M2 2l20 20"/></svg>',
  wall: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="16" rx="2.5"/><circle cx="9" cy="10" r="1.8"/><path d="M21 16l-5-5-9 9"/></svg>',
  file: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round"><path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6"/></svg>',
};
const EXT = { pdf: 'pdf', doc: 'doc', docx: 'doc', rtf: 'doc', odt: 'doc', xls: 'xls', xlsx: 'xls', csv: 'xls', ods: 'xls', zip: 'zip', rar: 'zip', '7z': 'zip',
  gz: 'zip', ppt: 'ppt', pptx: 'ppt', txt: 'txt', log: 'txt', exe: 'exe', msi: 'exe', iso: 'zip', jpg: 'img', jpeg: 'img', png: 'img', gif: 'img', bmp: 'img', dwg: 'dwg', vsd: 'doc', vsdx: 'doc' };

const S = JSON.parse($('chState').textContent);
const me = S.me;
let users = new Map(S.users.map(u => [u.id, u]));
let convs = new Map(S.convs.map(c => [c.id, c]));
let rev = S.rev, online = new Set(), cur = null, filter = 'all', query = '';
const drafts = new Map();
let atts = [], reply = null, editing = null, sending = false;
let found = [], foundQ = '';

/* ---------------------------------------------------------------- мелочи */
const user = id => users.get(id) || { id, n: 'Удалённый пользователь', i: '?', a: 0, p: '', e: '', s: '', off: true };
const short = n => { const p = String(n || '').trim().split(/\s+/); return p.length > 1 ? `${p[0]} ${p.slice(1).map(w => w[0] + '.').join('')}` : p[0] || ''; };
function avatar(id, cls = '') {
  const u = user(id), dot = online.has(id) ? '<i class="ch-dot on"></i>' : '';
  return u.a ? `<span class="ch-av ${cls}"><img src="/avatar/${u.id}?v=${u.a}" alt="">${dot}</span>`
    : `<span class="ch-av ${cls} ps-c${u.id % 8}">${esc(u.i)}${dot}</span>`;
}
const chanAv = (c, cls = '') => c.ph ? `<span class="ch-av ch-chan ${cls}"><img src="/chat/photo/${c.id}?v=${c.ph}" alt=""></span>`
  : `<span class="ch-av ch-chan ${cls} ps-c${c.c % 8}">#</span>`;
const peerOf = c => c.k === 'dm' ? c.peer : null;
// права в группе — как на сервере (store.rights): владелец и администраторы группы; администратор портала — только
// в группах «для всех» и без владельца
const canManage = c => !!c && c.k === 'channel' && (c.r === 'owner' || c.r === 'admin' || (S.admin && (c.ev || !c.ow)));
const isOwner = c => !!c && c.k === 'channel' && (c.r === 'owner' || (S.admin && (c.ev || !c.ow)));
const title = c => c.k === 'dm' ? user(c.peer).n : c.t;
const size = b => b >= 1048576 ? (b / 1048576).toFixed(1).replace('.', ',') + ' МБ' : b >= 1024 ? Math.round(b / 1024) + ' КБ' : b + ' Б';
const ext = n => (String(n).match(/\.([a-z0-9]{1,5})$/i) || [, ''])[1].toLowerCase();
const day = d => d.toDateString();
function dayLabel(d) {
  const now = new Date(), y = new Date(now); y.setDate(now.getDate() - 1);
  if (day(d) === day(now)) return 'Сегодня';
  if (day(d) === day(y)) return 'Вчера';
  return d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long', year: d.getFullYear() === now.getFullYear() ? undefined : 'numeric' });
}
const hm = d => d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
function listTime(iso) {
  if (!iso) return '';
  const d = new Date(iso), now = new Date(), diff = (now - d) / 86400000;
  if (day(d) === day(now)) return hm(d);
  if (diff < 6) return d.toLocaleDateString('ru-RU', { weekday: 'short' });
  return d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' });
}
// текст сообщения: экранирование, ссылки, переносы строк (white-space: pre-wrap)
function richText(t) {
  return esc(t).replace(/\bhttps?:\/\/[^\s<>"']+[^\s<>"'.,;:!?)\]]/g, u => `<a href="${u}" target="_blank" rel="noopener">${u}</a>`);
}
function toast(text, bad) {
  const t = $('toast'); t.textContent = text; t.classList.toggle('bad', !!bad); t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => { t.hidden = true; }, bad ? 5000 : 2500);
}

async function api(url, body, method = 'POST') {
  const opt = { method, credentials: 'same-origin', cache: 'no-store' };
  if (method === 'POST' && body instanceof FormData) opt.body = body;
  else if (method === 'POST') { opt.headers = { 'Content-Type': 'application/json' }; opt.body = JSON.stringify(body || {}); }
  let r, data;
  try { r = await fetch(url, opt); data = await r.json().catch(() => ({})); }
  catch (e) { throw new Error('Нет связи с сервером — проверьте сеть'); }
  if (r.status === 401) { location.href = '/login?next=/chat/'; throw new Error('Нужно войти'); }
  if (!r.ok) throw new Error(data.error || `Ошибка сервера (${r.status})`);
  return data;
}
const get = url => api(url, null, 'GET');

/* ---------------------------------------------------------------- список переписок */
function preview(c) {
  const l = c.last;
  if (!l) return c.k === 'channel' ? (c.d || 'Пока нет сообщений') : 'Пока нет сообщений';
  const who = l.u === me ? 'Вы: ' : c.k === 'channel' && l.u ? short(user(l.u).n) + ': ' : '';
  if (l.d) return who + 'сообщение удалено';
  return who + (l.b ? l.b.replace(/\s+/g, ' ') : l.f ? '📎 ' + l.f : '');
}
function sortedConvs() {
  return [...convs.values()].sort((a, b) => (b.at || '').localeCompare(a.at || ''));
}
function matches(c, q) {
  if (!q) return true;
  const t = title(c).toLowerCase();
  if (t.includes(q)) return true;
  if (c.k === 'dm') { const u = user(c.peer); return (u.p || '').toLowerCase().includes(q); }
  return (c.d || '').toLowerCase().includes(q);
}
function renderList() {
  const q = query.toLowerCase();
  let items = sortedConvs().filter(c => (filter === 'all' || (filter === 'new' ? c.un > 0 : c.k === filter)) && matches(c, q));
  let html = items.map(c => {
    const p = peerOf(c), u = p ? user(p) : null;
    return `<button type="button" class="ch-ci${cur && cur.id === c.id ? ' on' : ''}${c.un ? ' un' : ''}" data-c="${c.id}" role="listitem">` +
      (p ? avatar(p, 'l') : chanAv(c, 'l')) +
      `<span class="ch-ci-b"><span class="ch-r1"><b>${esc(title(c))}${u && u.e ? ` <span class="ps-emo" title="${esc(u.s)}">${esc(u.e)}</span>` : ''}</b><small>${listTime(c.at)}</small></span>` +
      `<span class="ch-r2"><span>${esc(preview(c))}</span>${c.un ? `<b class="ch-badge">${c.un > 99 ? '99+' : c.un}</b>` : ''}</span></span></button>`;
  }).join('');
  if (q) {  // люди, с которыми переписки ещё нет
    const have = new Set([...convs.values()].filter(c => c.k === 'dm').map(c => c.peer));
    const ppl = [...users.values()].filter(u => u.id !== me && !u.off && !have.has(u.id) && (u.n.toLowerCase().includes(q) || (u.p || '').toLowerCase().includes(q))).slice(0, 8);
    if (ppl.length) html += '<div class="ch-lh">Люди</div>' + ppl.map(u => `<button type="button" class="ch-ci" data-u="${u.id}">${avatar(u.id, 'l')}<span class="ch-ci-b"><span class="ch-r1"><b>${esc(u.n)}</b></span><span class="ch-r2"><span>${esc(u.p || 'Написать')}</span></span></span></button>`).join('');
    if (q.length >= 2) {
      html += '<div class="ch-lh">Сообщения</div>' + (foundQ !== q ? '<div class="ch-li-empty">Ищу…</div>' : found.length ? found.map(f => {
        const c = convs.get(f.c);
        return `<button type="button" class="ch-ci ch-found" data-c="${f.c}" data-m="${f.id}">${avatar(f.u, 'l')}<span class="ch-ci-b"><span class="ch-r1"><b>${esc(short(user(f.u).n))}${c ? ` <span class="muted">· ${esc(title(c))}</span>` : ''}</b><small>${listTime(f.at)}</small></span>` +
          `<span class="ch-r2"><span>${mark(f.b, q)}</span></span></span></button>`;
      }).join('') : '<div class="ch-li-empty">Не найдено</div>');
    }
  }
  if (!items.length && !q) html = `<div class="ch-li-empty">${filter === 'new' ? 'Непрочитанного нет' : filter === 'channel' ? 'Групп пока нет — нажмите «Новая группа»' : 'Переписок пока нет — нажмите «Написать»'}</div>`;
  $('list').innerHTML = html;
  const total = [...convs.values()].reduce((s, c) => s + (c.un || 0), 0);
  if (window.psChatCount) window.psChatCount(total);
  document.title = (total ? `(${total}) ` : '') + 'Чат · IT-Portal';
}
function mark(text, q) {
  const t = String(text || ''), i = t.toLowerCase().indexOf(q);
  if (i < 0) return esc(t.slice(0, 120));
  const from = Math.max(0, i - 30);
  return (from ? '…' : '') + esc(t.slice(from, i)) + '<mark>' + esc(t.slice(i, i + q.length)) + '</mark>' + esc(t.slice(i + q.length, i + q.length + 80));
}

$('list').addEventListener('click', async e => {
  const b = e.target.closest('.ch-ci'); if (!b) return;
  if (b.dataset.u) { openDm(+b.dataset.u); return; }
  openConv(+b.dataset.c, b.dataset.m ? +b.dataset.m : null);
});
document.querySelectorAll('.ch-filt button').forEach(b => b.addEventListener('click', () => {
  filter = b.dataset.f; document.querySelectorAll('.ch-filt button').forEach(x => x.classList.toggle('on', x === b)); renderList();
}));
let qTimer;
$('q').addEventListener('input', () => {
  query = $('q').value.trim(); renderList();
  clearTimeout(qTimer);
  const q = query.toLowerCase();
  if (q.length >= 2) qTimer = setTimeout(async () => {
    try { const r = await get('/chat/api/search?q=' + encodeURIComponent(query)); if (query.toLowerCase() === q) { found = r.found; foundQ = q; renderList(); } }
    catch (err) { toast(err.message, true); }
  }, 300);
});
$('q').addEventListener('keydown', e => { if (e.key === 'Escape') { $('q').value = ''; query = ''; renderList(); } });

/* ---------------------------------------------------------------- открытая переписка */
async function openConv(id, around = null) {
  const c = convs.get(id); if (!c) return;
  if (cur) drafts.set(cur.id, $('text').value);
  cur = { id, msgs: new Map(), older: false, newer: false, loading: true, firstUnread: c.un ? c.lr : null, highlight: around };
  reply = null; editing = null; atts = [];
  $('empty').hidden = true; $('conv').hidden = false;
  $('text').value = drafts.get(id) || ''; autosize();
  renderHead(); renderBar(); renderAtts(); renderList();
  $('msgs').innerHTML = '<div class="ch-loading">Загрузка…</div>';
  try {
    const r = await get(`/chat/api/conv/${id}/history` + (around ? `?around=${around}` : ''));
    if (!cur || cur.id !== id) return;
    r.msgs.forEach(m => cur.msgs.set(m.id, m));
    cur.older = r.older; cur.newer = r.newer; cur.loading = false;
    renderMsgs(around ? 'highlight' : 'open');
    markRead();
  } catch (err) { $('msgs').innerHTML = `<div class="ch-loading">${esc(err.message)}</div>`; }
  if (!around) $('text').focus();
  try { history.replaceState(null, '', '#c' + id); } catch (e) { /* без адреса */ }
}
async function openDm(uid) {
  try { const r = await api('/chat/api/dm', { user: uid }); await sync(true); closeDlg($('peopleDlg')); closeDlg($('cardDlg')); $('q').value = ''; query = ''; openConv(r.id); }
  catch (err) { toast(err.message, true); }
}

function renderHead() {
  const c = convs.get(cur.id), p = peerOf(c);
  let sub;
  if (p) {
    const u = user(p);
    sub = [online.has(p) ? '<span class="ch-online">в сети</span>' : '', esc(u.p), u.s ? `${esc(u.e)} ${esc(u.s)}` : ''].filter(Boolean).join(' · ') || 'личная переписка';
  } else sub = (c.ev ? 'все сотрудники' : `${c.nm} ${word(c.nm, 'участник', 'участника', 'участников')}`) + (c.d ? ' · ' + esc(c.d) : '');
  $('head').innerHTML = `<button type="button" class="ch-who" data-act="${p ? 'card' : 'info'}" title="${p ? 'О человеке' : 'О группе'}">${p ? avatar(p) : chanAv(c)}<span><b>${esc(title(c))}${p && user(p).e ? ` <span class="ps-emo">${esc(user(p).e)}</span>` : ''}</b><small>${sub}</small></span></button>` +
    `<span class="ch-sp"></span><button type="button" class="ch-ib" data-act="bg" title="Фон чата" aria-label="Фон чата">${ICON.wall}</button>` + (c.k === 'channel' ? `<button type="button" class="ch-ib" data-act="members" title="Участники" aria-label="Участники">${ICON.people}</button>` : '') +
    (canManage(c) ? `<button type="button" class="ch-ib" data-act="edit" title="Настройки группы" aria-label="Настройки группы">${ICON.gear}</button>` : '');
}
$('head').addEventListener('click', e => {
  const b = e.target.closest('[data-act]'); if (!b) return;
  const c = convs.get(cur.id);
  if (b.dataset.act === 'card') showCard(c.peer);
  else if (b.dataset.act === 'info') showInfo(c.id);
  else if (b.dataset.act === 'members') openChannel(c.id, 'members');
  else if (b.dataset.act === 'edit') openChannel(c.id, 'settings');
  else if (b.dataset.act === 'bg') openBg();
});

function sortedMsgs() { return [...cur.msgs.values()].sort((a, b) => a.id - b.id); }

function fileHtml(f, mine) {
  if (f.x) return `<div class="ch-file gone">${ICON.file}<span><b>${esc(f.n)}</b><small>Файл удалён по сроку хранения (${S.days} дней)</small></span></div>`;
  if (f.im) {
    const w = Math.min(320, f.w || 320), h = f.w ? Math.round(w * f.h / f.w) : 200;
    return `<button type="button" class="ch-img" data-view="${f.id}" data-name="${esc(f.n)}" style="aspect-ratio:${f.w || 4}/${f.h || 3};width:${w}px;max-height:${Math.min(h, 360)}px"><img src="/chat/f/${f.id}/thumb" alt="${esc(f.n)}" loading="lazy"></button>`;
  }
  const e = ext(f.n);
  return `<a class="ch-file" href="/chat/f/${f.id}" download><span class="ch-ext x-${EXT[e] || 'any'}">${esc((e || 'файл').slice(0, 4).toUpperCase())}</span><span><b>${esc(f.n)}</b><small>${size(f.s)} · Скачать</small></span></a>`;
}

function msgHtml(m, prev, c) {
  const mine = m.u === me, d = new Date(m.at), grouped = prev && prev.u === m.u && !prev.d && (d - new Date(prev.at)) < 300000 && day(new Date(prev.at)) === day(d);
  const showName = c.k === 'channel' && !mine && !grouped;
  let tick = '';
  if (mine && !m.d) tick = c.k === 'dm' ? (c.pr >= m.id ? '<i class="ch-tick read" title="Прочитано">✓✓</i>' : '<i class="ch-tick" title="Доставлено">✓</i>') : '';
  const q = m.r ? `<button type="button" class="ch-quote" data-goto="${m.r.id}"><b>${esc(short(user(m.r.u).n))}</b><span>${m.r.d ? 'сообщение удалено' : esc(m.r.b || (m.r.f ? '📎 ' + m.r.f : ''))}</span></button>` : '';
  // одни смайлики без ответа и файлов — крупно и без «пузыря», как в Телеграме: 1 — самый крупный, 2–3 поменьше, до 12 — чуть крупнее текста
  const n = !m.d && !m.r && !m.f.length && window.Emoji?.count ? Emoji.count(m.b) : 0, big = n > 12 ? 0 : n;
  const body = m.d ? '<span class="ch-deleted">Сообщение удалено</span>' : (q + (m.b ? `<div class="ch-text">${richText(m.b)}</div>` : '') + (m.f.length ? `<div class="ch-files">${m.f.map(f => fileHtml(f, mine)).join('')}</div>` : ''));
  const acts = m.d ? '' : `<span class="ch-acts"><button type="button" data-a="reply" title="Ответить">${ICON.reply}</button>` +
    (m.b ? `<button type="button" data-a="copy" title="Копировать текст">${ICON.copy}</button>` : '') +
    (mine ? `<button type="button" data-a="edit" title="Исправить">${ICON.pen}</button>` : '') +
    (mine || canManage(c) ? `<button type="button" data-a="del" title="Удалить">${ICON.del}</button>` : '') + '</span>';
  return `<div class="ch-m${mine ? ' mine' : ''}${grouped ? ' grp' : ''}${cur.highlight === m.id ? ' hl' : ''}" data-id="${m.id}">` +
    (!mine && c.k === 'channel' ? (grouped ? '<span class="ch-av-sp"></span>' : `<button type="button" class="ch-av-btn" data-card="${m.u}">${avatar(m.u)}</button>`) : '') +
    `<div class="ch-bub${m.d ? ' dead' : big ? ` jumbo j${Math.min(big, 4)}` : ''}">${showName ? `<button type="button" class="ch-name ps-t${(m.u || 0) % 8}" data-card="${m.u}">${esc(user(m.u).n)}</button>` : ''}${body}` +
    `<span class="ch-meta">${m.ed && !m.d ? 'изменено · ' : ''}${hm(d)}${tick}</span></div>${acts}</div>`;
}

let pendingRender = false;
function renderMsgs(mode = 'keep') {
  if (!cur) return;
  const box = $('msgs');
  const sel = getSelection();
  if (mode === 'keep' && sel && !sel.isCollapsed && box.contains(sel.anchorNode)) { pendingRender = true; return; }  // не сбивать выделение текста
  pendingRender = false;
  const c = convs.get(cur.id), list = sortedMsgs();
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  const anchor = mode === 'older' ? box.scrollHeight - box.scrollTop : 0;
  let html = cur.older ? '<div class="ch-more">Прокрутите вверх — загрузятся старые сообщения</div>' : (list.length ? '<div class="ch-start">Начало переписки</div>' : '');
  let prev = null, lastDay = '';
  for (const m of list) {
    const d = new Date(m.at);
    if (day(d) !== lastDay) { html += `<div class="ch-day"><span>${dayLabel(d)}</span></div>`; lastDay = day(d); prev = null; }
    if (cur.firstUnread != null && m.id > cur.firstUnread && m.u !== me && !cur.unreadShown) { html += '<div class="ch-new" id="newLine"><span>Новые сообщения</span></div>'; cur.unreadShown = true; }
    html += msgHtml(m, prev, c); prev = m;
  }
  cur.unreadShown = false;
  if (!list.length) html = '<div class="ch-nomsg">Сообщений пока нет</div>';
  if (cur.newer) html += '<div class="ch-more">Есть сообщения новее — прокрутите вниз</div>';
  box.innerHTML = html;
  if (mode === 'open') {
    const nl = $('newLine');
    if (nl) nl.scrollIntoView({ block: 'center' }); else box.scrollTop = box.scrollHeight;
  } else if (mode === 'highlight') {
    const el = box.querySelector('.ch-m.hl'); if (el) el.scrollIntoView({ block: 'center' });
  } else if (mode === 'older') box.scrollTop = box.scrollHeight - anchor;
  else if (mode === 'bottom' || atBottom) box.scrollTop = box.scrollHeight;
  updateDown();
}
document.addEventListener('selectionchange', () => { if (pendingRender && getSelection().isCollapsed) renderMsgs(); });

let newBelow = 0;
function updateDown() {
  const box = $('msgs'), far = box.scrollHeight - box.scrollTop - box.clientHeight > 200;
  if (!far) newBelow = 0;
  $('down').hidden = !far && !cur?.newer;
  $('downN').textContent = newBelow ? String(newBelow) : '';
}
$('down').addEventListener('click', async () => {
  if (cur.newer) { const id = cur.id; cur.highlight = null; await openConv(id); return; }
  $('msgs').scrollTop = $('msgs').scrollHeight; newBelow = 0; updateDown();
});

let loadingMore = false;
$('msgs').addEventListener('scroll', async () => {
  updateDown(); markRead();
  const box = $('msgs');
  if (loadingMore || !cur || cur.loading) return;
  if (box.scrollTop < 80 && cur.older) {
    loadingMore = true;
    const first = sortedMsgs()[0], id = cur.id;
    try { const r = await get(`/chat/api/conv/${id}/history?before=${first.id}`); if (cur && cur.id === id) { r.msgs.forEach(m => cur.msgs.set(m.id, m)); cur.older = r.older; renderMsgs('older'); } }
    catch (err) { toast(err.message, true); }
    loadingMore = false;
  } else if (cur.newer && box.scrollHeight - box.scrollTop - box.clientHeight < 80) {
    loadingMore = true;
    const list = sortedMsgs(), id = cur.id;
    try { const r = await get(`/chat/api/conv/${id}/history?after=${list[list.length - 1].id}`); if (cur && cur.id === id) { r.msgs.forEach(m => cur.msgs.set(m.id, m)); cur.newer = r.newer; renderMsgs(); } }
    catch (err) { toast(err.message, true); }
    loadingMore = false;
  }
});

// прочитано: переписка на экране, окно видно, прокручено до конца
let readTimer;
function markRead() {
  clearTimeout(readTimer);
  readTimer = setTimeout(async () => {
    if (!cur || cur.loading || cur.newer || document.hidden || !document.hasFocus()) return;
    const box = $('msgs'); if (box.scrollHeight - box.scrollTop - box.clientHeight > 80) return;
    const c = convs.get(cur.id), list = sortedMsgs(); if (!list.length) return;
    const last = list[list.length - 1].id;
    if (c.lr >= last && !c.un) return;
    c.lr = last; c.un = 0; renderList();
    try { await api(`/chat/api/conv/${cur.id}/read`, { id: last }); } catch (e) { /* в следующий раз */ }
  }, 400);
}
addEventListener('focus', markRead);
document.addEventListener('visibilitychange', () => { if (!document.hidden) { markRead(); if (!live()) sync(); } });

/* действия над сообщением */
$('msgs').addEventListener('click', async e => {
  const card = e.target.closest('[data-card]'); if (card) { showCard(+card.dataset.card); return; }
  const v = e.target.closest('[data-view]'); if (v) { view(+v.dataset.view, v.dataset.name); return; }
  const g = e.target.closest('[data-goto]'); if (g) { gotoMsg(+g.dataset.goto); return; }
  const a = e.target.closest('[data-a]'); if (!a) return;
  const m = cur.msgs.get(+a.closest('.ch-m').dataset.id); if (!m) return;
  if (a.dataset.a === 'reply') { editing = null; reply = m; renderBar(); $('text').focus(); }
  else if (a.dataset.a === 'copy') copy(m.b);
  else if (a.dataset.a === 'edit') startEdit(m);
  else if (a.dataset.a === 'del') askDelete(m);
});
function gotoMsg(id) {
  const el = $('msgs').querySelector(`.ch-m[data-id="${id}"]`);
  if (el) { el.scrollIntoView({ block: 'center' }); el.classList.remove('hl'); void el.offsetWidth; el.classList.add('hl'); return; }
  openConv(cur.id, id);
}
async function copy(text) {
  try { await navigator.clipboard.writeText(text); toast('Скопировано'); }
  catch (e) {
    const t = document.createElement('textarea'); t.value = text; document.body.appendChild(t); t.select();
    try { document.execCommand('copy'); toast('Скопировано'); } catch (e2) { toast('Не удалось скопировать', true); }
    t.remove();
  }
}
function startEdit(m) {
  reply = null; editing = m; atts = []; renderAtts();
  $('text').value = m.b; autosize(); renderBar(); $('text').focus(); $('text').setSelectionRange(m.b.length, m.b.length);
}
let toDelete = null;
function askDelete(m) {
  toDelete = m;
  $('delText').textContent = m.u === me ? 'Сообщение и его файлы удалятся у всех участников переписки.' : `Сообщение ${short(user(m.u).n)} и его файлы удалятся у всех участников группы. Это попадёт в журнал портала.`;
  $('delDlg').showModal();
}
$('delOk').addEventListener('click', async () => {
  const m = toDelete; closeDlg($('delDlg'));
  try { await api(`/chat/api/msg/${m.id}/delete`); await sync(); } catch (err) { toast(err.message, true); }
});

/* ---------------------------------------------------------------- поле ввода */
function autosize() { const t = $('text'); t.style.height = 'auto'; t.style.height = Math.min(t.scrollHeight, 200) + 'px'; }
$('text').addEventListener('input', autosize);
$('text').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); submit(); }
  else if (e.key === 'Escape' && (reply || editing)) { cancelBar(); }
});
$('comp').addEventListener('submit', e => { e.preventDefault(); submit(); });
$('emoBtn').addEventListener('click', () => Emoji.pick($('emoBtn'), em => {
  const t = $('text'), a = t.selectionStart ?? t.value.length, b = t.selectionEnd ?? a;
  t.value = t.value.slice(0, a) + em + t.value.slice(b); t.focus(); t.setSelectionRange(a + em.length, a + em.length); autosize();
}, { multi: true }));  // в чате окошко не закрывается после выбора — можно набрать несколько

function renderBar() {
  const bar = $('bar');
  if (editing) bar.innerHTML = `${ICON.pen}<span><b>Исправление сообщения</b><small>${esc(editing.b.slice(0, 120))}</small></span><button type="button" class="ch-x" data-cancel aria-label="Отменить">×</button>`;
  else if (reply) bar.innerHTML = `${ICON.reply}<span><b>Ответ: ${esc(short(user(reply.u).n))}</b><small>${esc((reply.b || (reply.f[0] ? '📎 ' + reply.f[0].n : '')).slice(0, 120))}</small></span><button type="button" class="ch-x" data-cancel aria-label="Отменить ответ">×</button>`;
  bar.hidden = !editing && !reply;
}
function cancelBar() { if (editing) { $('text').value = ''; autosize(); } reply = null; editing = null; renderBar(); }
$('bar').addEventListener('click', e => { if (e.target.closest('[data-cancel]')) { cancelBar(); $('text').focus(); } });

// файлы: кнопка, перетаскивание, Ctrl+V
const maxBytes = S.max_mb * 1048576;
function addFiles(list) {
  if (editing) { toast('При исправлении файлы не добавить — отправьте их новым сообщением', true); return; }
  for (const f of list) {
    if (atts.length >= S.max_files) { toast(`Не больше ${S.max_files} файлов в одном сообщении`, true); break; }
    const total = atts.reduce((s, a) => s + a.size, 0) + f.size;
    if (total > maxBytes) { toast(`«${f.name}» не поместится: в одном сообщении — до ${S.max_mb} МБ`, true); continue; }
    atts.push(f);
  }
  renderAtts(); $('text').focus();
}
function renderAtts() {
  const box = $('atts');
  box.hidden = !atts.length;
  box.innerHTML = atts.map((f, i) => {
    const im = /^image\//.test(f.type);
    return `<span class="ch-att">${im ? `<img src="${URL.createObjectURL(f)}" alt="">` : `<span class="ch-ext x-${EXT[ext(f.name)] || 'any'}">${esc((ext(f.name) || 'файл').slice(0, 4).toUpperCase())}</span>`}` +
      `<span><b>${esc(f.name)}</b><small>${size(f.size)}</small></span><button type="button" class="ch-x" data-rm="${i}" aria-label="Убрать файл">×</button></span>`;
  }).join('') + (atts.length ? `<span class="ch-att-sum">${size(atts.reduce((s, a) => s + a.size, 0))} из ${S.max_mb} МБ</span>` : '');
}
$('atts').addEventListener('click', e => { const b = e.target.closest('[data-rm]'); if (b) { atts.splice(+b.dataset.rm, 1); renderAtts(); } });
$('attach').addEventListener('click', () => $('fileIn').click());
$('fileIn').addEventListener('change', () => { addFiles([...$('fileIn').files]); $('fileIn').value = ''; });
$('text').addEventListener('paste', e => {
  const files = [...(e.clipboardData?.files || [])];
  if (!files.length) return;
  e.preventDefault();
  const stamp = new Date().toLocaleString('ru-RU').replace(/[^\d]+/g, '-').replace(/-$/, '');
  addFiles(files.map(f => f.name && f.name !== 'image.png' ? f : new File([f], `Скриншот ${stamp}.png`, { type: f.type || 'image/png' })));
});
let dragDepth = 0;
const conv = $('conv');
conv.addEventListener('dragenter', e => { if ([...e.dataTransfer.types].includes('Files')) { dragDepth++; $('drop').hidden = false; e.preventDefault(); } });
conv.addEventListener('dragover', e => { if ([...e.dataTransfer.types].includes('Files')) e.preventDefault(); });
conv.addEventListener('dragleave', () => { if (--dragDepth <= 0) { dragDepth = 0; $('drop').hidden = true; } });
conv.addEventListener('drop', e => { e.preventDefault(); dragDepth = 0; $('drop').hidden = true; if (e.dataTransfer.files.length) addFiles([...e.dataTransfer.files]); });

async function submit() {
  if (!cur || sending) return;
  const text = $('text').value.trim();
  if (editing) {
    const m = editing;
    if (text === m.b) { cancelBar(); return; }
    if (!text && !m.f.length) { askDelete(m); return; }
    try { await api(`/chat/api/msg/${m.id}/edit`, { body: text }); cancelBar(); $('text').value = ''; autosize(); await sync(); }
    catch (err) { toast(err.message, true); }
    return;
  }
  if (!text && !atts.length) return;
  const fd = new FormData();
  fd.append('body', text);
  if (reply) fd.append('reply_to', String(reply.id));
  atts.forEach(f => fd.append('files', f, f.name));
  sending = true; $('send').disabled = true;
  const prog = $('prog'), bar = prog.querySelector('i');
  if (atts.length) { prog.hidden = false; bar.style.width = '0'; }
  const id = cur.id;
  try {
    await new Promise((resolve, reject) => {
      const x = new XMLHttpRequest();
      x.open('POST', `/chat/api/conv/${id}/send`);
      x.upload.onprogress = ev => { if (ev.lengthComputable) bar.style.width = (ev.loaded / ev.total * 100).toFixed(1) + '%'; };
      x.onload = () => { let d = {}; try { d = JSON.parse(x.responseText); } catch (e) { /* не JSON */ } x.status < 300 ? resolve(d) : reject(new Error(d.error || `Не отправлено (ошибка ${x.status})`)); };
      x.onerror = () => reject(new Error('Нет связи с сервером — сообщение не отправлено'));
      x.send(fd);
    });
    $('text').value = ''; autosize(); drafts.delete(id); atts = []; reply = null; renderAtts(); renderBar();
    await sync(); if (cur && cur.id === id) renderMsgs('bottom');
  } catch (err) { toast(err.message, true); }
  finally { sending = false; $('send').disabled = false; prog.hidden = true; }
}

/* ---------------------------------------------------------------- синхронизация и доставка */
let syncing = null, again = false, again_full = false;
async function sync(full = false) {
  if (syncing) { again = true; again_full = again_full || full; return syncing; }
  syncing = (async () => {
    try {
      const r = await get(`/chat/api/sync?rev=${rev}` + (cur ? `&open=${cur.id}` : '') + (full ? '&full=1' : ''));
      apply(r);
    } catch (e) { setConn(false, e.message); }
  })();
  await syncing; syncing = null;
  if (again) { const f = again_full; again = false; again_full = false; await sync(f); }
}
function apply(r) {
  if ('device' in r) S.device = r.device;
  const before = new Map([...convs].map(([k, c]) => [k, c.lid]));
  if (r.full) { const ids = new Set(r.convs.map(c => c.id)); for (const k of [...convs.keys()]) if (!ids.has(k)) convs.delete(k); }
  for (const c of r.convs) convs.set(c.id, c);
  rev = Math.max(rev, r.rev);
  // новое от других — звук/уведомление
  for (const c of r.convs) {
    if (c.last && c.last.u !== me && !c.last.d && (before.get(c.id) || 0) < c.lid) {
      const looking = cur && cur.id === c.id && !document.hidden && document.hasFocus();
      if (!looking && c.un) ding(c); else markSeen(c.lid);
    }
  }
  if (cur && !convs.has(cur.id)) { cur = null; $('conv').hidden = true; $('empty').hidden = false; toast('Переписка удалена или вас из неё убрали'); }
  if (cur && r.msgs) {
    let added = 0;
    const list = sortedMsgs(), maxId = list.length ? list[list.length - 1].id : 0;
    for (const m of r.msgs) {
      if (cur.msgs.has(m.id) || !cur.newer || m.id <= maxId) {
        if (!cur.msgs.has(m.id) && m.id > maxId && m.u !== me) added++;
        cur.msgs.set(m.id, m);
      }
    }
    const box = $('msgs'), far = box.scrollHeight - box.scrollTop - box.clientHeight > 200;
    if (added && far) newBelow += added;
    renderHead(); renderMsgs(); markRead();
  } else if (cur) renderHead();
  renderList();
}

// звук: короткий двойной сигнал (без файлов — синтезом)
let soundOn = true;
try { soundOn = localStorage.getItem('chat.sound') !== 'off'; } catch (e) { /* по умолчанию со звуком */ }
function renderBell() { $('soundBtn').innerHTML = soundOn ? ICON.bellOn : ICON.bellOff; $('soundBtn').title = soundOn ? 'Звук новых сообщений включён — нажмите, чтобы выключить' : 'Звук выключен — нажмите, чтобы включить'; }
$('soundBtn').addEventListener('click', () => { soundOn = !soundOn; try { localStorage.setItem('chat.sound', soundOn ? 'on' : 'off'); } catch (e) { /* только сейчас */ } renderBell(); if (soundOn) beep(); });
let actx = null;
function beep() {
  try {
    actx = actx || new (window.AudioContext || window.webkitAudioContext)();
    if (actx.state === 'suspended') actx.resume().catch(() => {});
    [[880, 0], [1320, 0.12]].forEach(([f, t]) => {
      const o = actx.createOscillator(), g = actx.createGain(), at = actx.currentTime + t;
      o.frequency.value = f; o.type = 'sine'; g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(0.18, at + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, at + 0.18);
      o.connect(g).connect(actx.destination); o.start(at); o.stop(at + 0.2);
    });
  } catch (e) { /* без звука */ }
}
// звенит один раз на сообщение на все вкладки портала: номер последнего — в localStorage (его же смотрит shell.js)
const seenId = () => { try { return +localStorage.getItem('chat.seen') || 0; } catch (e) { return 0; } };
function markSeen(id) { if (id > seenId()) { try { localStorage.setItem('chat.seen', String(id)); } catch (e) { /* только здесь */ } } }
let lastDing = 0;
function ding(c) {
  if (c.lid && c.lid <= seenId()) return;  // уже прозвенело в другой вкладке портала
  markSeen(c.lid);
  if (S.device) return;  // на компьютере работает программа уведомлений — звенит она
  if (Date.now() - lastDing < 1500) return;
  lastDing = Date.now();
  if (soundOn) beep();
  // уведомления Windows — только на https:// (или localhost) и если человек разрешил
  if (document.hidden && window.Notification && window.isSecureContext && Notification.permission === 'granted') {
    try {
      const n = new Notification(c.k === 'dm' ? user(c.peer).n : '# ' + c.t, { body: preview(c), tag: 'chat-' + c.id, silent: true });
      n.onclick = () => { focus(); openConv(c.id); n.close(); };
    } catch (e) { /* без уведомления */ }
  }
}
// браузер не даёт звучать странице, пока человек в ней ничего не нажал: включаем звук по первому щелчку или клавише
// (иначе на компьютерах, где чат открывают редко, сигнал новых сообщений молчит)
function unlockAudio() {
  try { actx = actx || new (window.AudioContext || window.webkitAudioContext)(); if (actx.state === 'suspended') actx.resume().catch(() => {}); } catch (e) { /* без звука */ }
}
document.addEventListener('pointerdown', unlockAudio, { once: true, capture: true });
document.addEventListener('keydown', unlockAudio, { once: true, capture: true });
document.addEventListener('click', () => {  // разрешение на уведомления — по первому щелчку человека
  if (window.Notification && window.isSecureContext && Notification.permission === 'default') Notification.requestPermission().catch(() => {});
}, { once: true });

// доставка. Сервер шлёт «ping» раз в 15 с. Антивирус (Kaspersky) или прокси может держать поток у себя: соединение
// как будто открыто, но ничего не приходит. Поэтому доставка считается живой, только пока что-то приходит (live()),
// а иначе окно само спрашивает сервер каждые 4 секунды — сообщения приходят, просто с небольшой задержкой.
const BEAT = 40000;
let es = null, esOk = false, lastBeat = 0, pollTimer = null, pollAt = 0, retryTimer = null;
const live = () => esOk && Date.now() - lastBeat < BEAT;
const beat = () => { lastBeat = Date.now(); };
function setConn(ok, why) {
  const el = $('conn');
  el.hidden = ok;
  if (!ok) el.textContent = why || 'Нет связи с сервером — новые сообщения могут приходить с задержкой';
}
function poll() {
  clearTimeout(pollTimer);
  const ms = live() ? 60000 : (document.hidden ? 15000 : 4000);
  pollAt = Date.now() + ms;
  pollTimer = setTimeout(async () => { await sync(); poll(); }, ms);
}
// сторож: доставка замолчала — не ждать минуту до следующего опроса
setInterval(() => { if (!live() && pollAt - Date.now() > 16000) poll(); }, 5000);
function connect() {
  if (!S.events || !window.EventSource) { poll(); return; }
  try { es = new EventSource(S.events, { withCredentials: true }); } catch (e) { poll(); return; }
  lastBeat = 0; poll();  // пока не пришёл «hello» — опрос (поток может так и не дойти)
  es.addEventListener('ping', beat);
  es.addEventListener('hello', e => {
    esOk = true; beat(); setConn(true);
    try { online = new Set(JSON.parse(e.data).online); } catch (err) { /* пусто */ }
    sync(); renderList(); if (cur) renderHead(); poll();
  });
  es.addEventListener('presence', e => {
    beat();
    try { const p = JSON.parse(e.data); if (p.on) online.add(p.u); else online.delete(p.u); } catch (err) { return; }
    renderList(); if (cur) { renderHead(); }
  });
  let t;
  es.addEventListener('chat', e => {
    beat();
    let d = {}; try { d = JSON.parse(e.data); } catch (err) { /* пусто */ }
    if (d.k === 'users') { reloadUsers(); return; }
    clearTimeout(t); t = setTimeout(() => sync(!d.c), 120);
  });
  es.onerror = () => {
    if (esOk) { esOk = false; setConn(false, 'Переподключаюсь к серверу…'); }
    if (es.readyState === EventSource.CLOSED) {  // доставка отказала (выключена, нет входа) — опрос, и через минуту — снова
      es = null; poll(); clearTimeout(retryTimer); retryTimer = setTimeout(connect, 60000);
      setConn(true);
    }
    poll();
  };
}
async function reloadUsers() {
  try { const r = await get('/chat/api/users'); users = new Map(r.users.map(u => [u.id, u])); renderList(); if (cur) { renderHead(); renderMsgs(); } }
  catch (e) { /* в следующий раз */ }
}
setInterval(reloadUsers, 5 * 60000);  // статусы «до конца дня» истекают сами

/* ---------------------------------------------------------------- окна */
function closeDlg(d) { if (d.open) d.close(); }
document.querySelectorAll('.ch-dlg').forEach(d => {
  let down = null;
  d.addEventListener('pointerdown', e => { down = e.target; });
  d.addEventListener('click', e => { if (e.target === d && down === d) closeDlg(d); if (e.target.closest('[data-close]')) closeDlg(d); });
});

// кому написать
function peopleList(box, q, opts = {}) {
  q = q.toLowerCase();
  const list = [...users.values()].filter(u => !u.off && (opts.withMe || u.id !== me) && (!q || u.n.toLowerCase().includes(q) || (u.p || '').toLowerCase().includes(q)))
    .sort((a, b) => (online.has(b.id) - online.has(a.id)) || a.n.localeCompare(b.n, 'ru'));
  box.innerHTML = list.map(u => {
    const chk = opts.picked ? `<input type="checkbox" data-pick="${u.id}"${opts.picked.has(u.id) ? ' checked' : ''}${opts.lock?.has(u.id) ? ' disabled' : ''} aria-label="${esc(u.n)}">` : '';
    const extra = opts.extra ? opts.extra(u) : '';
    return `<label class="ch-pp"${opts.picked ? '' : ` data-u="${u.id}" tabindex="0"`}>${chk}${avatar(u.id)}<span><b>${esc(u.n)}${u.e ? ` <span class="ps-emo">${esc(u.e)}</span>` : ''}</b><small>${esc([u.p, u.s].filter(Boolean).join(' · ') || (online.has(u.id) ? 'в сети' : ''))}</small></span>${!extra && online.has(u.id) ? '<i class="ch-on-txt">в сети</i>' : ''}${extra}</label>`;
  }).join('') || '<div class="ch-li-empty">Никого не нашлось</div>';
}
$('newDm').addEventListener('click', () => { $('pq').value = ''; peopleList($('people'), ''); $('peopleDlg').showModal(); $('pq').focus(); });
$('pq').addEventListener('input', () => peopleList($('people'), $('pq').value.trim()));
$('people').addEventListener('click', e => { const p = e.target.closest('[data-u]'); if (p) openDm(+p.dataset.u); });
$('people').addEventListener('keydown', e => { if (e.key === 'Enter') { const p = e.target.closest('[data-u]'); if (p) openDm(+p.dataset.u); } });

// карточка человека
function showCard(uid) {
  const u = user(uid);
  $('card').innerHTML = `<div class="ch-card">${avatar(uid, 'xl')}<b>${esc(u.n)}</b><small>${esc(u.p || '')}</small>` +
    (u.s || u.e ? `<span class="ch-stat"><span class="ps-emo">${esc(u.e)}</span>${esc(u.s)}</span>` : '') +
    `<span class="ch-card-on">${online.has(uid) ? '<i class="ch-dot on"></i>в сети' : u.off ? 'учётная запись отключена' : 'не в сети'}</span>` +
    `<div class="ch-card-f">${uid !== me && !u.off ? `<button type="button" class="btn primary" id="cardDm">Написать</button>` : ''}<button type="button" class="btn" data-close>Закрыть</button></div></div>`;
  $('cardDlg').showModal();
  const b = $('cardDm'); if (b) b.addEventListener('click', () => openDm(uid));
}

// группа: окно в трёх видах. 'new' — новая группа (всё сразу, создаёт любой); 'settings' (шестерёнка, владелец и
// администраторы группы) — фото, название, описание, цвет, удаление (только владелец); 'members' (человечек) — участники:
// владелец и администраторы добавляют и убирают, владелец назначает администраторов, остальные смотрят
let chEdit = null, chMode = 'new', chData = null, picked = new Set(), readOnly = false, photoBlob = null, photoDrop = false, photoUrl = '';
const chColors = $('chColors');
chColors.innerHTML = Array.from({ length: 8 }, (_, i) => `<label class="ch-color ps-c${i}"><input type="radio" name="chc" value="${i}" aria-label="Цвет ${i + 1}"><span></span></label>`).join('');
const chColor = () => +(chColors.querySelector('input:checked')?.value || 0);
async function openChannel(id, mode) {
  let data = { title: '', descr: '', color: Math.floor(Math.random() * 8), everyone: false, ph: 0, people: [me], owner: me, admins: [],
    can: { manage: true, owner: true, leave: false } };
  if (id) { try { data = await get(`/chat/api/channels/${id}`); } catch (err) { toast(err.message, true); return; } }
  chMode = mode; readOnly = mode === 'members' && !data.can.manage; chEdit = id; chData = data; $('chErr').hidden = true;
  $('chTitle').textContent = mode === 'new' ? 'Новая группа' : mode === 'settings' ? `Настройки: ${data.title}` : `Участники: ${data.title}`;
  $('chName').value = data.title; $('chDescr').value = data.descr;
  (chColors.querySelector(`input[value="${data.color}"]`) || chColors.querySelector('input')).checked = true;
  $('chAll').checked = data.everyone;
  picked = new Set(data.people);
  $('chSet').hidden = mode === 'members'; $('chMem').hidden = mode === 'settings'; $('chAllBox').hidden = readOnly || !S.admin;
  $('chSave').hidden = readOnly; $('chDel').hidden = mode !== 'settings' || !data.can.owner;
  $('chDlg').classList.toggle('wide', mode !== 'settings');
  $('chPq').value = '';
  photoBlob = null; photoDrop = false; renderPhoto();
  renderPicked();
  $('chDlg').showModal();
  if (mode === 'members') $('chPq').focus(); else $('chName').focus();
}
function renderPhoto() {
  if (photoUrl) { URL.revokeObjectURL(photoUrl); photoUrl = ''; }
  let html;
  if (photoBlob) { photoUrl = URL.createObjectURL(photoBlob); html = `<span class="ch-av ch-chan xl"><img src="${photoUrl}" alt=""></span>`; }
  else html = chanAv({ id: chEdit, c: chColor(), ph: photoDrop || !chEdit || !chData ? 0 : chData.ph }, 'xl');
  $('chPhotoAv').innerHTML = html;
  $('chPhotoDel').hidden = !(photoBlob || (!photoDrop && chEdit && chData && chData.ph));
}
chColors.addEventListener('change', renderPhoto);
$('chPhotoIn').addEventListener('change', () => {
  const f = $('chPhotoIn').files[0]; $('chPhotoIn').value = '';
  $('chErr').hidden = true;
  Crop.open(f, { title: 'Фото группы', square: true, tip: false, save: async blob => { photoBlob = blob; photoDrop = false; renderPhoto(); } })
    .catch(err => { $('chErr').textContent = err.message; $('chErr').hidden = false; });
});
$('chPhotoDel').addEventListener('click', () => { photoBlob = null; photoDrop = true; renderPhoto(); });
$('chDlg').addEventListener('close', () => { photoBlob = null; if (photoUrl) { URL.revokeObjectURL(photoUrl); photoUrl = ''; } });
function renderPicked() {
  const all = $('chAll').checked && !readOnly;
  $('chPeopleH').textContent = readOnly ? `${picked.size} ${word(picked.size, 'участник', 'участника', 'участников')}` : all ? 'Участники — все пользователи портала' : `Участники — выбрано ${picked.size}`;
  $('chPq').hidden = all; $('chPeople').hidden = all;
  if (all) return;
  if (readOnly) {
    const q = $('chPq').value.trim().toLowerCase();
    const list = [...picked].map(user).filter(u => !q || u.n.toLowerCase().includes(q)).sort((a, b) => roleOrder(a.id) - roleOrder(b.id) || a.n.localeCompare(b.n, 'ru'));
    $('chPeople').innerHTML = list.map(u => `<div class="ch-pp" data-u="${u.id}" tabindex="0">${avatar(u.id)}<span><b>${esc(u.n)}${u.e ? ` <span class="ps-emo">${esc(u.e)}</span>` : ''}</b><small>${esc(u.p || '')}</small></span>${roleTag(u.id) || (online.has(u.id) ? '<i class="ch-on-txt">в сети</i>' : '')}</div>`).join('');
    return;
  }
  // владельца не убрать никому; администраторов группы — только владельцу
  const lock = new Set([me, chData.owner, ...(chData.can.owner ? [] : chData.admins)].filter(Boolean));
  peopleList($('chPeople'), $('chPq').value.trim(), { picked, lock, withMe: true, extra: u => roleCtl(u.id) });
}
const roleOrder = uid => uid === chData.owner ? 0 : chData.admins.includes(uid) ? 1 : 2;
function roleTag(uid) {
  return uid === chData.owner ? '<i class="ch-role own">владелец</i>' : chData.admins.includes(uid) ? '<i class="ch-role">администратор</i>' : '';
}
// владелец в участниках сохранённой группы назначает администраторов кнопкой справа
function roleCtl(uid) {
  if (uid === chData.owner || !chEdit || !chData.can.owner || !chData.people.includes(uid)) return roleTag(uid);
  const on = chData.admins.includes(uid);
  return `<button type="button" class="ch-role${on ? ' on' : ''}" data-role="${uid}" title="${on ? 'Снять права администратора группы' : 'Сделать администратором группы: настройки, участники, чужие сообщения'}">${on ? 'администратор ✓' : 'сделать админом'}</button>`;
}
$('chPeople').addEventListener('click', async e => {
  const b = e.target.closest('[data-role]'); if (!b) return;
  e.preventDefault(); e.stopPropagation();
  const uid = +b.dataset.role, admin = !chData.admins.includes(uid);
  b.disabled = true;
  try {
    const r = await api(`/chat/api/channels/${chEdit}/role`, { user: uid, admin });
    chData.owner = r.owner; chData.admins = r.admins; renderPicked();
    toast(admin ? `${short(user(uid).n)} — администратор группы` : `${short(user(uid).n)} больше не администратор`);
  } catch (err) { b.disabled = false; $('chErr').textContent = err.message; $('chErr').hidden = false; }
}, true);
$('chAll').addEventListener('change', renderPicked);
$('chPq').addEventListener('input', renderPicked);
$('chPeople').addEventListener('change', e => { const c = e.target.closest('[data-pick]'); if (!c) return; c.checked ? picked.add(+c.dataset.pick) : picked.delete(+c.dataset.pick); $('chPeopleH').textContent = `Участники — выбрано ${picked.size}`; });
$('chPeople').addEventListener('click', e => { if (!readOnly) return; const p = e.target.closest('[data-u]'); if (p && +p.dataset.u !== me) { closeDlg($('chDlg')); showCard(+p.dataset.u); } });
if ($('newCh')) $('newCh').addEventListener('click', () => openChannel(null, 'new'));
$('chForm').addEventListener('submit', async e => {
  e.preventDefault();
  if (readOnly) return;
  const set = chMode !== 'members', mem = chMode !== 'settings';
  const body = { title: set ? $('chName').value : chData.title, descr: set ? $('chDescr').value : chData.descr, color: set ? chColor() : chData.color,
    everyone: mem ? $('chAll').checked : chData.everyone, people: mem ? [...picked] : chData.people };
  const btn = $('chSave'); btn.disabled = true;
  try {
    const r = await api(chEdit ? `/chat/api/channels/${chEdit}` : '/chat/api/channels', body);
    let photoErr = '';
    if (set && (photoBlob || photoDrop)) {  // фото — отдельным запросом, когда канал уже есть
      try {
        if (photoBlob) { const fd = new FormData(); fd.append('photo', photoBlob, 'channel.jpg'); await api(`/chat/api/channels/${r.id}/photo`, fd); }
        else await api(`/chat/api/channels/${r.id}/photo/delete`);
      } catch (err) { photoErr = err.message; }
    }
    const was = chEdit, mode = chMode;
    closeDlg($('chDlg')); await sync(true); openConv(r.id);
    if (photoErr) toast('Фото не сохранено: ' + photoErr, true);
    else toast(!was ? 'Группа создана' : mode === 'members' ? 'Участники сохранены' : 'Настройки сохранены');
  } catch (err) { $('chErr').textContent = err.message; $('chErr').hidden = false; }
  finally { btn.disabled = false; }
});
let delArmed = false;
$('chDel').addEventListener('click', async () => {
  if (!delArmed) { delArmed = true; $('chDel').textContent = 'Точно удалить? Вся переписка и файлы пропадут'; setTimeout(() => { delArmed = false; $('chDel').textContent = 'Удалить группу'; }, 4000); return; }
  delArmed = false; $('chDel').textContent = 'Удалить группу';
  try { await api(`/chat/api/channels/${chEdit}/delete`); closeDlg($('chDlg')); leaveConv(); await sync(true); toast('Группа удалена'); }
  catch (err) { $('chErr').textContent = err.message; $('chErr').hidden = false; }
});

// о группе: нажатие на название в шапке — только посмотреть (править — человечком и шестерёнкой)
function leaveConv() { cur = null; $('conv').hidden = true; $('empty').hidden = false; if (location.hash) history.replaceState(null, '', location.pathname); }
async function showInfo(id) {
  let d;
  try { d = await get(`/chat/api/channels/${id}`); } catch (err) { toast(err.message, true); return; }
  const order = uid => uid === d.owner ? 0 : d.admins.includes(uid) ? 1 : 2;
  const tag = uid => uid === d.owner ? '<i class="ch-role own">владелец</i>' : d.admins.includes(uid) ? '<i class="ch-role">администратор</i>' : '';
  const ppl = d.people.map(user).sort((a, b) => order(a.id) - order(b.id) || a.n.localeCompare(b.n, 'ru'));
  const n = d.people.length;
  $('info').innerHTML = `<div class="ch-card">${chanAv({ id, c: d.color, ph: d.ph }, 'xl')}<b>${esc(d.title)}</b>` +
    (d.descr ? `<small>${esc(d.descr)}</small>` : '') +
    `<span class="ch-card-on">${d.everyone ? 'все пользователи портала · ' : ''}${n} ${word(n, 'участник', 'участника', 'участников')}</span></div>` +
    `<div class="ch-people ch-info-list">${ppl.map(u => `<div class="ch-pp" data-u="${u.id}" tabindex="0">${avatar(u.id)}<span><b>${esc(u.n)}${u.e ? ` <span class="ps-emo">${esc(u.e)}</span>` : ''}</b><small>${esc(u.p || '')}</small></span>${tag(u.id) || (online.has(u.id) ? '<i class="ch-on-txt">в сети</i>' : '')}</div>`).join('')}</div>` +
    `<div class="ch-dlg-f">${d.can.leave ? '<button type="button" class="btn danger" id="infoLeave">Выйти из группы</button>' : ''}<span class="ch-sp"></span><button type="button" class="btn" data-close>Закрыть</button></div>`;
  $('infoDlg').showModal();
  const lb = $('infoLeave');
  if (lb) lb.addEventListener('click', async () => {
    if (!lb.dataset.armed) { lb.dataset.armed = '1'; lb.textContent = 'Точно выйти? Вернуть сможет владелец или администратор'; return; }
    try { await api(`/chat/api/channels/${id}/leave`); closeDlg($('infoDlg')); leaveConv(); await sync(true); toast('Вы вышли из группы'); }
    catch (err) { toast(err.message, true); }
  });
}
$('info').addEventListener('click', e => { const p = e.target.closest('[data-u]'); if (p && +p.dataset.u !== me) { closeDlg($('infoDlg')); showCard(+p.dataset.u); } });

// фон переписки — свой у каждого и только в этом браузере: выбор в localStorage ('chat.bg'),
// загруженная картинка (уменьшенная до 2560 px, JPEG) — в IndexedDB этого браузера. На сервер ничего не уходит.
// Общие фоны (S.walls, /chat/wall/<id>) добавляет главный администратор (S.owner); выбранный — 'w<id>' в chat.bg.
const WALLS = [['none', 'Без фона'], ['dots', 'Точки'], ['grid', 'Клетка'], ['doodle', 'Узор'], ['mint', 'Мята'], ['sky', 'Небо'], ['sand', 'Песок'], ['lilac', 'Сирень']];
const BG_KEY = 'chat.bg', BG_MAX = 30 * 1024 * 1024, BG_SIDE = 2560;
let bg = { k: 'none', c: '', d: 20, v: 0 }, bgImg = null;  // bgImg — blob: адрес картинки, пока страница открыта
let shared = S.walls || [];
const wallOf = k => /^w\d+$/.test(k) ? shared.find(w => 'w' + w.id === k) : null;
function readBg() {
  try {
    const o = JSON.parse(localStorage.getItem(BG_KEY) || '{}');
    return { k: WALLS.some(w => w[0] === o.k) || o.k === 'color' || o.k === 'img' || /^w\d+$/.test(o.k) ? o.k : 'none',
      c: /^#[0-9a-f]{6}$/i.test(o.c) ? o.c : '', d: o.d == null ? 20 : Math.min(70, Math.max(0, +o.d || 0)), v: +o.v || 0 };
  } catch (e) { return { k: 'none', c: '', d: 20, v: 0 }; }
}
function saveBg() { try { localStorage.setItem(BG_KEY, JSON.stringify(bg)); } catch (e) { /* только до перезагрузки */ } }
function applyBg() {
  const el = $('conv'), sw = wallOf(bg.k);
  let k = bg.k, img = bgImg;
  if (sw) { k = 'img'; img = `/chat/wall/${sw.id}`; }
  else if (/^w\d+$/.test(k) || (k === 'img' && !bgImg) || (k === 'color' && !bg.c)) k = 'none';  // общий фон убрали
  el.dataset.bg = k;
  el.style.setProperty('--ch-wall-c', bg.c || 'transparent');
  el.style.setProperty('--ch-wall-dim', bg.d / 100);
  if (k === 'img') el.style.setProperty('--ch-wall-img', `url("${img}")`); else el.style.removeProperty('--ch-wall-img');
}
function idb(mode, fn) {
  return new Promise((ok, bad) => {
    let r;
    try { r = indexedDB.open('chat', 1); } catch (e) { bad(e); return; }
    r.onupgradeneeded = () => r.result.createObjectStore('kv');
    r.onerror = () => bad(r.error);
    r.onsuccess = () => {
      const db = r.result, tx = db.transaction('kv', mode), q = fn(tx.objectStore('kv'));
      tx.oncomplete = () => { db.close(); ok(q.result); };
      tx.onerror = tx.onabort = () => { db.close(); bad(tx.error); };
    };
  });
}
async function loadBgImg() {
  let blob = null;
  try { blob = await idb('readonly', st => st.get('bgImg')); } catch (e) { /* хранилище браузера недоступно */ }
  if (bgImg) URL.revokeObjectURL(bgImg);
  bgImg = blob instanceof Blob ? URL.createObjectURL(blob) : null;
  applyBg(); if ($('bgDlg').open) renderBg();
}
async function shrinkImg(file) {
  const url = URL.createObjectURL(file);
  try {
    const img = await new Promise((ok, bad) => { const i = new Image(); i.onload = () => ok(i); i.onerror = () => bad(new Error('Не удалось открыть картинку — выберите JPG, PNG или WebP')); i.src = url; });
    const k = Math.min(1, BG_SIDE / Math.max(img.naturalWidth, img.naturalHeight));
    const cv = document.createElement('canvas');
    cv.width = Math.max(1, Math.round(img.naturalWidth * k)); cv.height = Math.max(1, Math.round(img.naturalHeight * k));
    const cx = cv.getContext('2d'); cx.fillStyle = '#fff'; cx.fillRect(0, 0, cv.width, cv.height); cx.drawImage(img, 0, 0, cv.width, cv.height);
    const out = await new Promise(ok => cv.toBlob(ok, 'image/jpeg', .85));
    if (!out) throw new Error('Не удалось обработать картинку');
    return out;
  } finally { URL.revokeObjectURL(url); }
}
function renderBg() {
  const tile = (k, n, st = '', look = k) => `<button type="button" class="ch-bgt${bg.k === k ? ' on' : ''}" data-wall="${k}" role="radio" aria-checked="${bg.k === k}"${n ? '' : ' aria-label="Общий фон"'}><i class="ch-wall" data-bg="${look}" style="${st}"></i>${n ? `<span>${n}</span>` : ''}</button>`;
  $('bgList').innerHTML = WALLS.map(([k, n]) => tile(k, n)).join('') +
    (bg.c ? tile('color', 'Свой цвет', `--ch-wall-c:${bg.c}`) : '') +
    (bgImg ? tile('img', 'Картинка', `--ch-wall-img:url(&quot;${bgImg}&quot;);--ch-wall-dim:${bg.d / 100}`) : '');
  $('bgSharedBox').hidden = !shared.length && !S.owner;
  $('bgAddBox').hidden = !S.owner;
  $('bgShared').innerHTML = shared.map(w => '<div class="ch-bgw">' +
    tile('w' + w.id, '', `--ch-wall-img:url(&quot;/chat/wall/${w.id}/thumb&quot;);--ch-wall-dim:${bg.d / 100}`, 'img') +
    (S.owner ? `<button type="button" class="ch-bgx" data-del="${w.id}" title="Убрать этот фон у всех" aria-label="Убрать этот фон у всех">${ICON.del}</button>` : '') +
    '</div>').join('') || '<small class="muted">Пока нет — добавьте картинки, и их смогут выбрать все.</small>';
  if (bg.c) $('bgColor').value = bg.c;
  $('bgDim').value = bg.d;
  $('bgDimBox').hidden = !(bg.k === 'img' && bgImg) && !wallOf(bg.k);
  $('bgImgDel').hidden = !bgImg;
}
async function loadWalls() {
  try { shared = (await get('/chat/api/walls')).walls; applyBg(); if ($('bgDlg').open) renderBg(); } catch (e) { /* остаётся прежний список */ }
}
function setBg(patch) { Object.assign(bg, patch); saveBg(); applyBg(); renderBg(); }
function openBg() { renderBg(); $('bgDlg').showModal(); ($('bgDlg').querySelector('.ch-bgt.on') || $('bgList').firstElementChild).focus(); loadWalls(); }
$('bgList').addEventListener('click', e => { const t = e.target.closest('[data-wall]'); if (t) setBg({ k: t.dataset.wall }); });
$('bgShared').addEventListener('click', async e => {
  const x = e.target.closest('[data-del]');
  if (x) {
    if (!confirm('Убрать этот фон у всех? У кого он выбран, станет «Без фона».')) return;
    try { shared = (await api(`/chat/api/walls/${x.dataset.del}/delete`)).walls; applyBg(); renderBg(); toast('Фон убран'); }
    catch (err) { toast(err.message, true); }
    return;
  }
  const t = e.target.closest('[data-wall]');
  if (t) setBg({ k: t.dataset.wall });
});
$('bgAdd').addEventListener('change', async () => {
  const files = [...$('bgAdd').files];
  $('bgAdd').value = '';
  if (!files.length) return;
  const fd = new FormData();
  files.slice(0, 20).forEach(f => fd.append('files', f));
  $('bgAddBox').classList.add('busy');
  try {
    const r = await api('/chat/api/walls', fd);
    shared = r.walls; renderBg();
    if (r.bad.length) toast(`Добавлено: ${r.added}. Не подошли: ${r.bad.join('; ')}`, true);
    else toast(`Добавлено фонов: ${r.added} — их уже могут выбрать все`);
  } catch (err) { toast(err.message, true); }
  finally { $('bgAddBox').classList.remove('busy'); }
});
$('bgColor').addEventListener('input', () => setBg({ k: 'color', c: $('bgColor').value }));
$('bgDim').addEventListener('input', () => { bg.d = +$('bgDim').value; applyBg(); renderBg(); });
$('bgDim').addEventListener('change', saveBg);
$('bgFile').addEventListener('change', async () => {
  const f = $('bgFile').files[0]; $('bgFile').value = '';
  if (!f) return;
  if (!f.type.startsWith('image/')) { toast('Это не картинка — выберите JPG, PNG или WebP', true); return; }
  if (f.size > BG_MAX) { toast('Картинка больше 30 МБ — выберите поменьше', true); return; }
  let blob;
  try { blob = await shrinkImg(f); } catch (err) { toast(err.message, true); return; }
  if (bgImg) URL.revokeObjectURL(bgImg);
  bgImg = URL.createObjectURL(blob);
  let kept = true;
  try { await idb('readwrite', st => st.put(blob, 'bgImg')); } catch (e) { kept = false; }
  setBg({ k: 'img', v: Date.now() });
  if (!kept) toast('Фон поставлен, но браузер не дал его запомнить — после перезагрузки страницы он пропадёт', true);
});
$('bgImgDel').addEventListener('click', async () => {
  try { await idb('readwrite', st => st.delete('bgImg')); } catch (e) { /* и так не сохранена */ }
  if (bgImg) URL.revokeObjectURL(bgImg);
  bgImg = null;
  setBg({ k: bg.k === 'img' ? 'none' : bg.k, v: Date.now() });
  $('bgList').querySelector('.on')?.focus();
});
// фон поменяли в другой вкладке — показываем и здесь
window.addEventListener('storage', e => {
  if (e.key !== BG_KEY) return;
  const v = bg.v; bg = readBg();
  if (bg.v !== v) loadBgImg(); else { applyBg(); if ($('bgDlg').open) renderBg(); }
});

// просмотр картинки
function view(id, name) {
  $('viewImg').src = `/chat/f/${id}/view`; $('viewName').textContent = name; $('viewDl').href = `/chat/f/${id}`;
  $('viewer').hidden = false;
}
const closeView = () => { $('viewer').hidden = true; $('viewImg').removeAttribute('src'); };
$('viewClose').addEventListener('click', closeView);
$('viewer').addEventListener('click', e => { if (e.target === $('viewer') || e.target === $('viewImg')) closeView(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('viewer').hidden) closeView(); });

/* ---------------------------------------------------------------- старт */
renderBell();
bg = readBg(); applyBg(); loadBgImg();
renderList();
connect();
const m = location.hash.match(/^#c(\d+)$/);
if (m && convs.has(+m[1])) openConv(+m[1]);
// #u<id> — «написать» человеку (из общего поиска портала): личная переписка, новая или уже начатая
const mu = location.hash.match(/^#u(\d+)$/);
if (mu) openDm(+mu[1]);
// поиск открыли прямо в чате — меняется только адрес после #
window.addEventListener('hashchange', () => {
  const u = location.hash.match(/^#u(\d+)$/), c = location.hash.match(/^#c(\d+)$/);
  if (u) openDm(+u[1]);
  else if (c && convs.has(+c[1]) && (!cur || cur.id !== +c[1])) openConv(+c[1]);
});
})();
