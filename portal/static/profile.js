/* «Мой профиль» (/profile): фото с выбором видимой части, ФИО и должность, статус (смайлик + надпись, на сколько),
   свои статусы в списке быстрого выбора. Сервер — views/profile.py: каждое сохранение возвращает профиль заново. */
(() => {
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
let me = JSON.parse($('pfState').textContent);

async function api(url, body) {
  const opt = { method: 'POST', credentials: 'same-origin' };
  if (body instanceof FormData) opt.body = body;
  else { opt.headers = { 'Content-Type': 'application/json' }; opt.body = JSON.stringify(body || {}); }
  let r, data;
  try { r = await fetch(url, opt); data = await r.json().catch(() => ({})); }
  catch (e) { throw new Error('Нет связи с сервером — проверьте сеть и повторите'); }
  if (!r.ok) throw new Error(data.error || `Ошибка сервера (${r.status})`);
  return data;
}

function say(el, text, bad) {
  el.textContent = text; el.classList.toggle('bad', !!bad);
  clearTimeout(el._t); if (!bad) el._t = setTimeout(() => { el.textContent = ''; }, 3000);
}

function avatarHtml(cls) {
  return me.avatar ? `<img class="${cls}" src="/avatar/${me.id}?v=${me.avatar}" alt="">`
    : `<span class="${cls} ps-c${me.id % 8}">${esc(me.initials)}</span>`;
}

/* ---------- отрисовка ---------- */
function render() {
  $('bigAv').outerHTML = avatarHtml('pf-av').replace('class="pf-av', 'id="bigAv" class="pf-av');
  $('sideAv').innerHTML = avatarHtml('pf-mini');
  $('photoDel').hidden = !me.avatar;
  $('fName').value = me.name; $('fPos').value = me.position;
  $('stEmoji').textContent = me.emoji || '🙂';
  $('stText').value = me.text;
  $('stNow').textContent = me.emoji || me.text ? (me.until ? 'до ' + until(me.until) : 'пока не уберёте') : 'не задан';
  $('stClear').hidden = !(me.emoji || me.text);
  renderPresets(); preview(); header();
}

function until(iso) {
  const d = new Date(iso), now = new Date();
  const t = d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
  return d.toDateString() === now.toDateString() ? t : d.toLocaleDateString('ru-RU', { day: 'numeric', month: 'long' }) + ' ' + t;
}

function renderPresets() {
  $('presets').innerHTML = me.presets.map((p, i) =>
    `<span class="pf-chip${p.id ? ' own' : ''}"><button type="button" data-i="${i}"><span class="ps-emo">${esc(p.e)}</span>${esc(p.t)}</button>` +
    (p.id ? `<button type="button" class="pf-chip-x" data-del="${p.id}" title="Убрать из списка" aria-label="Убрать «${esc(p.t)}» из списка">×</button>` : '') + '</span>').join('');
}

function preview() {
  const e = $('stEmoji').textContent, t = $('stText').value.trim();
  const shown = e === '🙂' && !t ? '' : e;
  $('preview').innerHTML = `${avatarHtml('pf-mid')}<div><b>${esc($('fName').value.trim() || me.name)}</b> <span class="ps-emo">${esc(shown)}</span>` +
    `<small>${esc([$('fPos').value.trim(), t].filter(Boolean).join(' · ') || 'без должности и статуса')}</small></div>`;
}

// шапка портала — сразу, без перезагрузки страницы
function header() {
  const btn = $('psMe'); if (!btn) return;
  const nm = btn.querySelector('.ps-user'); if (nm) nm.textContent = me.name;
  let em = btn.querySelector('.ps-emo');
  if (me.emoji) { if (!em) { em = document.createElement('span'); em.className = 'ps-emo'; btn.querySelector('.ps-chev').before(em); } em.textContent = me.emoji; em.title = me.text; }
  else if (em) em.remove();
  const av = btn.querySelector('.ps-av'); if (av) av.outerHTML = avatarHtml('ps-av s');
  const menu = $('psMenu');
  if (menu) {
    const mh = menu.querySelector('.ps-mh');
    if (mh) { mh.querySelector('.ps-av').outerHTML = avatarHtml('ps-av l'); mh.querySelector('b').textContent = me.name; mh.querySelector('small').textContent = me.position || ''; }
    const st = menu.querySelector('.ps-mst');
    if (st) st.innerHTML = `<span class="ps-emo">${esc(me.emoji || '🙂')}</span><span>${esc(me.text || 'Поставить статус')}</span>`;
  }
}

/* ---------- ФИО и должность ---------- */
$('infoForm').addEventListener('submit', async e => {
  e.preventDefault();
  const btn = $('infoSave'); btn.disabled = true;
  try { me = (await api('/profile/api/info', { name: $('fName').value, position: $('fPos').value })).me; render(); say($('infoMsg'), 'Сохранено'); }
  catch (err) { say($('infoMsg'), err.message, true); }
  finally { btn.disabled = false; }
});
['fName', 'fPos', 'stText'].forEach(id => $(id).addEventListener('input', preview));

/* ---------- статус ---------- */
$('stEmoji').addEventListener('click', () => Emoji.pick($('stEmoji'), em => { $('stEmoji').textContent = em; preview(); $('stText').focus(); }));
$('presets').addEventListener('click', async e => {
  const del = e.target.closest('[data-del]');
  if (del) {
    try { me.presets = (await api(`/profile/api/presets/${del.dataset.del}/delete`)).presets; renderPresets(); }
    catch (err) { say($('stMsg'), err.message, true); }
    return;
  }
  const b = e.target.closest('[data-i]'); if (!b) return;
  const p = me.presets[+b.dataset.i];
  $('stEmoji').textContent = p.e || '🙂'; $('stText').value = p.t; preview(); $('stText').focus();
});
$('stSaveOwn').addEventListener('click', async () => {
  const t = $('stText').value.trim();
  if (!t) { say($('stMsg'), 'Сначала напишите текст статуса', true); $('stText').focus(); return; }
  try { me.presets = (await api('/profile/api/presets', { emoji: $('stEmoji').textContent, text: t })).presets; renderPresets(); say($('stMsg'), 'Добавлено в список'); }
  catch (err) { say($('stMsg'), err.message, true); }
});
$('stForm').addEventListener('submit', async e => {
  e.preventDefault();
  const t = $('stText').value.trim(), em = $('stEmoji').textContent;
  if (!t && em === '🙂') { say($('stMsg'), 'Выберите смайлик или напишите текст', true); return; }
  try { me = (await api('/profile/api/status', { emoji: em, text: t, until: $('stUntil').value })).me; render(); say($('stMsg'), 'Статус поставлен'); }
  catch (err) { say($('stMsg'), err.message, true); }
});
$('stClear').addEventListener('click', async () => {
  try { me = (await api('/profile/api/status', { emoji: '', text: '' })).me; render(); say($('stMsg'), 'Статус убран'); }
  catch (err) { say($('stMsg'), err.message, true); }
});

/* ---------- фото: выбрать часть в круге (crop.js) ---------- */
$('photoFile').addEventListener('change', () => {
  const f = $('photoFile').files[0]; $('photoFile').value = '';
  Crop.open(f, { title: 'Фото профиля', save: async blob => {
    const fd = new FormData(); fd.append('photo', blob, 'avatar.jpg');
    me = (await api('/profile/api/avatar', fd)).me; render(); say($('infoMsg'), 'Фото сохранено');
  } }).catch(err => say($('infoMsg'), err.message, true));
});
$('photoDel').addEventListener('click', async () => {
  try { me = (await api('/profile/api/avatar/delete')).me; render(); say($('infoMsg'), 'Фото убрано'); }
  catch (err) { say($('infoMsg'), err.message, true); }
});

render();
if (location.hash === '#status') setTimeout(() => { $('stText').focus(); }, 50);
})();
