/* «TO DO» — общее для всех страниц модуля: запросы к API, значки, панели выбора (статус, исполнитель, метки…),
   окно новой задачи, боковая панель задачи, список задач с группировкой и фильтрами, входящие, опрос изменений.
   Без библиотек и сборщика: сервер без интернета. Справочники страницы — в #tkMeta (views/__init__.py meta()).
   Страница задачи — tasks-issue.js, клавиши и Ctrl+K — tasks-keys.js, доска — tasks-board.js, roadmap — tasks-roadmap.js. */
(() => {
  'use strict';
  const META = JSON.parse(document.getElementById('tkMeta').textContent);
  const BASE = META.base;
  const TK = window.TK = { meta: META, base: BASE };

  // ------------------------------------------------------------------ мелочи
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => Array.from(el.querySelectorAll(s));
  const store = {
    get: (k, d) => { try { const v = JSON.parse(localStorage.getItem(k) || 'null'); return v == null ? d : v; } catch (e) { return d; } },
    set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* без запоминания */ } },
  };
  Object.assign(TK, { esc, $, $$, store });

  const bus = {};
  TK.on = (ev, fn) => { (bus[ev] = bus[ev] || []).push(fn); };
  TK.emit = (ev, data) => (bus[ev] || []).forEach(fn => { try { fn(data); } catch (e) { console.error(e); } });

  TK.api = async (method, url, body) => {
    const opt = { method, credentials: 'same-origin', headers: {} };
    if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
    let r;
    try { r = await fetch(BASE + '/api' + url, opt); } catch (e) { throw new Error('Нет связи с сервером'); }
    let d = null;
    try { d = await r.json(); } catch (e) { /* не JSON */ }
    if (r.status === 401) { location.href = '/login?next=' + encodeURIComponent(location.pathname + location.search); }
    if (!r.ok) { const e = new Error((d && d.error) || ('Ошибка ' + r.status)); e.status = r.status; throw e; }
    return d;
  };

  // всплывающее сообщение внизу экрана
  let toastBox;
  TK.toast = (html, kind = 'ok', ms = 3500) => {
    if (!toastBox) { toastBox = document.createElement('div'); toastBox.className = 'tk-toasts'; toastBox.setAttribute('role', 'status'); document.body.appendChild(toastBox); }
    const t = document.createElement('div');
    t.className = 'tk-toast ' + kind; t.innerHTML = html;
    toastBox.appendChild(t);
    setTimeout(() => { t.classList.add('out'); setTimeout(() => t.remove(), 300); }, ms);
  };
  TK.fail = e => TK.toast(esc(e && e.message || e), 'err', 6000);

  // ------------------------------------------------------------------ справочники
  TK.team = id => META.teams.find(t => t.id === +id);
  TK.teamByKey = k => META.teams.find(t => t.key === k);
  TK.states = teamId => (TK.team(teamId) || { states: [] }).states;
  TK.label = id => META.labels.find(l => l.id === +id);
  TK.labelsFor = teamId => META.labels.filter(l => !l.team_id || l.team_id === +teamId);
  TK.person = id => META.staff.find(s => s.id === +id);
  TK.project = id => META.projects.find(p => p.id === +id);

  /* Участники проекта списком (_macros.html, members_picker): добавленные — с ✕ и скрытым полем members;
     люди отмеченных в той же форме групп — серые «из группы», убираются снятием группы. */
  TK.membersPicker = box => {
    const form = box.closest('form');
    const chosen = new Set(JSON.parse(box.dataset.selected || '[]'));
    const byTeam = JSON.parse(box.dataset.teamPeople || '{}');
    const chips = box.querySelector('.tk-mp-chips'), sel = box.querySelector('.tk-mp-add');
    const name = id => (TK.person(id) || {}).name || ('#' + id);
    const fromTeams = () => {
      const out = new Map();
      form.querySelectorAll('input[name="teams"]:checked').forEach(c => (byTeam[c.value] || []).forEach(id => {
        if (!out.has(id)) out.set(id, (TK.team(+c.value) || {}).name || 'группа');
      }));
      return out;
    };
    const draw = () => {
      const team = fromTeams();
      chips.innerHTML = [...chosen].map(id => `<span class="tk-mp-chip">${TK.avatar(TK.person(id), 'xs')}${esc(name(id))}
          <input type="hidden" name="members" value="${id}"><button type="button" data-rm="${id}" title="Убрать" aria-label="Убрать ${esc(name(id))}">✕</button></span>`).join('')
        + [...team].filter(([id]) => !chosen.has(id)).map(([id, t]) => `<span class="tk-mp-chip team" title="Подключён группой «${esc(t)}» — убрать: снять группу">${TK.avatar(TK.person(id), 'xs')}${esc(name(id))}<small>из группы</small></span>`).join('')
        || '<span class="muted tk-small">Пока никого</span>';
      sel.innerHTML = '<option value="">+ Добавить участника…</option>' + META.staff.filter(s => !chosen.has(s.id) && !team.has(s.id))
        .map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('');
    };
    sel.addEventListener('change', () => { if (sel.value) { chosen.add(+sel.value); draw(); sel.focus(); } });
    chips.addEventListener('click', e => { const b = e.target.closest('[data-rm]'); if (b) { chosen.delete(+b.dataset.rm); draw(); sel.focus(); } });
    form.addEventListener('change', e => { if (e.target.name === 'teams') draw(); });
    draw();
  };
  const mpInit = () => document.querySelectorAll('.tk-mp').forEach(TK.membersPicker);  // после загрузки: нужны TK.avatar и др.
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mpInit); else setTimeout(mpInit);
  TK.PRIO = ['Без приоритета', 'Срочно', 'Высокий', 'Средний', 'Низкий'];
  TK.PRIO_ORDER = [1, 2, 3, 4, 0];
  TK.TYPE_ORDER = ['started', 'unstarted', 'backlog', 'completed', 'canceled'];
  TK.TYPE_NAME = { backlog: 'Бэклог', unstarted: 'Не начаты', started: 'В работе', completed: 'Завершены', canceled: 'Отменены' };
  TK.url = issue => BASE + '/issue/' + (issue.ident || issue);

  // ------------------------------------------------------------------ значки
  const svg = (inner, cls = '', vb = '0 0 16 16') => `<svg class="${cls}" viewBox="${vb}" aria-hidden="true">${inner}</svg>`;
  TK.prioIcon = p => {
    p = +p || 0;
    if (p === 1) return svg('<rect x="1.5" y="1.5" width="13" height="13" rx="3"/><path d="M8 4.5v4.2M8 11.2v.3"/>', 'tk-pri p1');
    if (p === 0) return svg('<path d="M3 8h2M7 8h2M11 8h2"/>', 'tk-pri p0');
    const on = { 2: 3, 3: 2, 4: 1 }[p];
    return svg([0, 1, 2].map(i => `<rect x="${2 + i * 4.5}" y="${11 - i * 3.5}" width="3" height="${3 + i * 3.5}" rx="1" class="${i < on ? 'on' : ''}"/>`).join(''), 'tk-pri p' + p);
  };
  TK.stateIcon = st => {
    const t = st && st.type, c = 'tk-st st-' + t + ' tk-sc' + ((st && st.color) || 0);
    if (t === 'backlog') return svg('<circle cx="8" cy="8" r="6" stroke-dasharray="2.2 2"/>', c);
    if (t === 'unstarted') return svg('<circle cx="8" cy="8" r="6"/>', c);
    if (t === 'started') return svg('<circle cx="8" cy="8" r="6"/><path d="M8 4a4 4 0 0 1 0 8z" class="fill"/>', c);
    if (t === 'completed') return svg('<circle cx="8" cy="8" r="6.5" class="fill"/><path d="M5.2 8.2l1.9 1.9 3.7-3.9" class="mark"/>', c);
    return svg('<circle cx="8" cy="8" r="6.5" class="fill"/><path d="M5.8 5.8l4.4 4.4M10.2 5.8l-4.4 4.4" class="mark"/>', c);
  };
  TK.avatar = (p, size = 's') => p
    ? (p.av ? `<img class="ps-av tk-av ${size}" src="${esc(p.av)}" alt="" title="${esc(p.name)}">`
            : `<span class="ps-av tk-av ${size} ps-c${p.c}" title="${esc(p.name)}">${esc(p.i)}</span>`)
    : `<span class="tk-av-none ${size}" title="Не назначен"></span>`;
  TK.labelChip = l => l ? `<span class="tk-label tk-lc${l.color}"><i></i>${esc(l.name)}</span>` : '';
  TK.icon = {
    device: svg('<rect x="2" y="2.5" width="12" height="8" rx="1"/><path d="M5.5 13.5h5M8 10.5v3"/>', 'tk-ico'),
    wrench: svg('<path d="M10.2 2.2a3.2 3.2 0 0 0-3.9 4.3L2.4 10.4a1.3 1.3 0 0 0 1.8 1.8l3.9-3.9a3.2 3.2 0 0 0 4.3-3.9l-2 2-1.6-.6-.6-1.6z"/>', 'tk-ico'),
    archive: svg('<rect x="2" y="2.5" width="12" height="3" rx=".5"/><path d="M3 5.5v7.5h10V5.5M6.5 8.5h3"/>', 'tk-ico'),
    person: svg('<circle cx="8" cy="5.5" r="2.6"/><path d="M3 14c.5-2.7 2.5-4.2 5-4.2s4.5 1.5 5 4.2"/>', 'tk-ico'),
    project: svg('<path d="M2.5 4.5h11v8h-11zM6 4.5V3h4v1.5"/>', 'tk-ico'),
    comment: svg('<path d="M2.5 3.5h11v7H7l-3 2.5v-2.5H2.5z"/>', 'tk-ico'),
    due: svg('<rect x="2.5" y="3.5" width="11" height="10" rx="1.5"/><path d="M2.5 6.5h11M5.5 2v3M10.5 2v3"/>', 'tk-ico'),
    sub: svg('<path d="M4 3v7.5h8M9.5 8l2.5 2.5L9.5 13"/>', 'tk-ico'),
    label: svg('<path d="M2.5 8.5v-6h6l5 5-6 6z"/><circle cx="5.5" cy="5.5" r="1"/>', 'tk-ico'),
    team: svg('<rect x="2.5" y="2.5" width="11" height="11" rx="2.5"/>', 'tk-ico'),
    milestone: svg('<path d="M8 2l5 6-5 6-5-6z"/>', 'tk-ico'),
    est: svg('<path d="M3 13l3-8 2 5 2-3 3 6"/>', 'tk-ico'),
    x: svg('<path d="M4 4l8 8M12 4l-8 8"/>', 'tk-ico'),
    link: svg('<path d="M7 9a2.8 2.8 0 0 0 4 0l2-2a2.8 2.8 0 0 0-4-4l-.7.7M9 7a2.8 2.8 0 0 0-4 0l-2 2a2.8 2.8 0 0 0 4 4l.7-.7"/>', 'tk-ico'),
    open: svg('<path d="M9 2.5h4.5V7M13.5 2.5L7.5 8.5M12 9.5v4H2.5V4h4"/>', 'tk-ico'),
    bell: svg('<path d="M4 7a4 4 0 1 1 8 0c0 4.5 1.8 5.5 1.8 5.5H2.2S4 11.5 4 7zM6.8 14.2a1.4 1.4 0 0 0 2.4 0"/>', 'tk-ico'),
    trash: svg('<path d="M3 4.5h10M6.5 4.5V3h3v1.5M4.5 4.5l.7 9h5.6l.7-9"/>', 'tk-ico'),
    more: svg('<circle cx="3.5" cy="8" r="1.2"/><circle cx="8" cy="8" r="1.2"/><circle cx="12.5" cy="8" r="1.2"/>', 'tk-ico fill'),
    clip: svg('<path d="M13 7.5l-5.3 5.3a3.2 3.2 0 0 1-4.5-4.5l5.6-5.6a2.1 2.1 0 0 1 3 3L6.2 11.3a1 1 0 0 1-1.5-1.5L9.8 4.7"/>', 'tk-ico'),
    plus: svg('<path d="M8 3v10M3 8h10"/>', 'tk-ico'),
  };

  // ------------------------------------------------------------------ даты
  const MONTHS = ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
  const day = iso => { const [y, m, d] = String(iso).slice(0, 10).split('-').map(Number); return new Date(y, m - 1, d); };
  TK.day = day;
  TK.today = () => { const n = new Date(); return new Date(n.getFullYear(), n.getMonth(), n.getDate()); };
  TK.iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  TK.fmtDate = (iso, year) => {
    if (!iso) return '';
    const d = day(iso), y = d.getFullYear() !== new Date().getFullYear() || year;
    return `${d.getDate()} ${MONTHS[d.getMonth()]}${y ? ' ' + d.getFullYear() : ''}`;
  };
  TK.dueText = iso => {
    if (!iso) return '';
    const diff = Math.round((day(iso) - TK.today()) / 864e5);
    if (diff === 0) return 'сегодня';
    if (diff === 1) return 'завтра';
    if (diff === -1) return 'вчера';
    return TK.fmtDate(iso);
  };
  TK.dueClass = (iso, type) => {
    if (!iso || type === 'completed' || type === 'canceled') return '';
    const diff = Math.round((day(iso) - TK.today()) / 864e5);
    return diff < 0 ? 'over' : diff <= 1 ? 'soon' : '';
  };
  TK.ago = iso => {
    if (!iso) return '';
    const s = (Date.now() - new Date(iso).getTime()) / 1000;
    if (s < 60) return 'только что';
    if (s < 3600) return Math.floor(s / 60) + ' мин назад';
    if (s < 86400) return Math.floor(s / 3600) + ' ч назад';
    if (s < 86400 * 7) return Math.floor(s / 86400) + ' дн назад';
    const d = new Date(iso);
    return TK.fmtDate(TK.iso(d));
  };
  /* норма срока заявки (tasks/sla.py): {cls, text, title} или null. cls: ok — время есть, soon — на исходе (75 %),
     over — просрочена, esc — эскалация (две нормы), pause — время стоит, late — выполнена с просрочкой */
  TK.sla = it => {
    const s = it && it.sla;
    if (!s || !s.due) return null;
    const due = new Date(s.due).getTime(), now = Date.now();
    const at = iso => { const d = new Date(iso), t = new Date(); const hm = d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' });
      return d.toDateString() === t.toDateString() ? hm : `${d.toLocaleDateString('ru-RU', { day: '2-digit', month: '2-digit' })} ${hm}`; };
    const span = ms => { const m = Math.max(1, Math.round(Math.abs(ms) / 6e4)); return m < 60 ? m + ' мин' : m < 1440 ? Math.round(m / 60) + ' ч' : Math.round(m / 1440) + ' дн'; };
    const norm = s.minutes ? (s.minutes % 60 ? (s.minutes / 60).toFixed(1).replace('.', ',') : s.minutes / 60) + ' ч' : '';
    const title = `Норма группы${norm ? ': ' + norm : ''} · срок ${TK.when(s.due)}`;
    const type = it.state && it.state.type;
    if (type === 'completed' || type === 'canceled') {
      return type === 'completed' && it.completed && new Date(it.completed).getTime() > due
        ? { cls: 'late', text: 'с просрочкой', title: `${title} · выполнена на ${span(new Date(it.completed).getTime() - due)} позже` } : null;
    }
    if (s.paused) return { cls: 'pause', text: 'пауза', title: `${title} · время не идёт: статус-пауза с ${TK.when(s.paused)}` };
    if (now >= due) {
      const esc_ = s.esc && now >= new Date(s.esc).getTime();
      return { cls: esc_ ? 'over esc' : 'over', text: (esc_ ? 'эскалация · ' : 'просрочена ') + span(now - due), title: title + (esc_ ? ' · прошло две нормы — сообщено руководителям' : '') };
    }
    return { cls: s.warn && now >= new Date(s.warn).getTime() ? 'soon' : 'ok', text: 'до ' + at(s.due), title };
  };
  TK.slaBadge = (it, all) => {
    const v = TK.sla(it);
    return v && (all || v.cls !== 'ok' && v.cls !== 'pause') ? `<span class="tk-sla ${v.cls}" title="${esc(v.title)}">${TK.icon.due}${esc(v.text)}</span>` : '';
  };
  TK.when = iso => { const d = new Date(iso); return d.toLocaleString('ru-RU', { day: 'numeric', month: 'long', year: 'numeric', hour: '2-digit', minute: '2-digit' }); };

  // ------------------------------------------------------------------ панель выбора
  /* TK.pick({anchor, title, items: [{id, label, html, hint, keys}], value, multi, remote(q) -> items, placeholder,
             create: {label(q) -> текст пункта, make(q) -> Promise<item>}})
     -> Promise: выбранное значение (id; при multi — массив id) или undefined, если закрыли без выбора.
     create — набранного нет в списке: последним пунктом «＋ Создать …», выбор заводит новое и сразу его отмечает.
     ↑ ↓ — выбор, Enter — взять, Esc — закрыть, у multi — пробел/Enter отмечают, закрытие применяет. */
  let openPicker = null;
  TK.pick = opt => new Promise(resolve => {
    if (openPicker) openPicker.close();
    const multi = !!opt.multi;
    let chosen = multi ? new Set((opt.value || []).map(String)) : null;
    let items = opt.items || [], shown = [], cur = 0, done = false, seq = 0;
    const box = document.createElement('div');
    box.className = 'tk-pick' + (opt.wide ? ' wide' : '') + (opt.cls ? ' ' + opt.cls : ''); box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', opt.title || 'Выбор');
    box.innerHTML = `${opt.title ? `<div class="tk-pick-t">${esc(opt.title)}</div>` : ''}
      <input type="text" class="tk-pick-q" placeholder="${esc(opt.placeholder || 'Найти…')}" autocomplete="off" spellcheck="false" aria-label="Поиск">
      <div class="tk-pick-l" role="listbox"${multi ? ' aria-multiselectable="true"' : ''}></div>${multi ? '<div class="tk-pick-f">Пробел — отметить, Enter — готово</div>' : ''}`;
    document.body.appendChild(box);
    const q = $('.tk-pick-q', box), list = $('.tk-pick-l', box);
    const place = () => {
      const r = opt.anchor && opt.anchor.getBoundingClientRect && opt.anchor.isConnected ? opt.anchor.getBoundingClientRect() : null;
      const w = box.offsetWidth, h = box.offsetHeight;
      if (!r || (!r.width && !r.height)) { box.style.left = Math.max(8, (innerWidth - w) / 2) + 'px'; box.style.top = Math.max(8, innerHeight * 0.18) + 'px'; return; }
      let x = r.left, y = r.bottom + 4;
      if (x + w > innerWidth - 8) x = innerWidth - w - 8;
      if (y + h > innerHeight - 8) y = Math.max(8, r.top - h - 4);
      box.style.left = Math.max(8, x) + 'px'; box.style.top = y + 'px';
    };
    const norm = s => String(s || '').toLowerCase().replace(/ё/g, 'е');
    const render = () => {
      const t = norm(q.value.trim());
      shown = opt.remote ? items : items.filter(it => !t || norm(it.label + ' ' + (it.hint || '') + ' ' + (it.keys || '')).includes(t));
      if (opt.create && t && !items.some(it => norm(it.label) === t))
        shown = shown.concat([{ id: '__create', label: opt.create.label(q.value.trim()), html: TK.icon.plus, create: true }]);
      if (cur >= shown.length) cur = Math.max(0, shown.length - 1);
      list.innerHTML = shown.length ? shown.map((it, i) => {
        const on = multi ? chosen.has(String(it.id)) : String(it.id) === String(opt.value);
        return `<div class="tk-pick-i${i === cur ? ' cur' : ''}${on ? ' on' : ''}" role="option" aria-selected="${on}" data-i="${i}">
          ${multi && !it.create ? `<span class="tk-chk">${on ? '✓' : ''}</span>` : ''}${it.html || ''}${it.sub
            ? `<span class="tk-pick-n tk-pick-2"><span>${esc(it.label)}${it.tag ? ` <em class="tk-pick-tag">${esc(it.tag)}</em>` : ''}</span>${it.sub.filter(Boolean).map(s => `<small>${esc(s)}</small>`).join('')}</span>`
            : `<span class="tk-pick-n">${esc(it.label)}</span>`}
          ${it.hint && !it.sub ? `<small>${esc(it.hint)}</small>` : ''}${!multi && on ? '<span class="tk-pick-v">✓</span>' : ''}${it.kbd ? `<kbd>${esc(it.kbd)}</kbd>` : ''}</div>`;
      }).join('') : `<div class="tk-pick-none">${opt.remote && !q.value.trim() ? 'Начните вводить' : 'Ничего не найдено'}</div>`;
      const c = $('.cur', list); if (c) c.scrollIntoView({ block: 'nearest' });
      place();
    };
    const finish = v => {
      if (done) return; done = true;
      box.remove(); document.removeEventListener('mousedown', outside, true); openPicker = null;
      if (opt.restoreFocus !== false && opt.anchor && opt.anchor.focus && opt.anchor.isConnected) opt.anchor.focus({ preventScroll: true });
      resolve(v);
    };
    let making = false;
    const take = i => {
      const it = shown[i]; if (!it) return;
      if (it.create) {
        if (making) return;
        making = true;
        opt.create.make(q.value.trim()).then(n => {
          making = false;
          if (!n) return;
          if (!items.some(x => String(x.id) === String(n.id))) items = items.concat([n]);
          if (!multi) { finish(n.id); return; }
          chosen.add(String(n.id)); q.value = ''; cur = Math.max(0, items.findIndex(x => String(x.id) === String(n.id))); render(); q.focus();
        }, e => { making = false; TK.fail(e); });
        return;
      }
      if (multi) { const k = String(it.id); chosen.has(k) ? chosen.delete(k) : chosen.add(k); render(); return; }
      finish(it.id);
    };
    const close = () => finish(multi ? Array.from(chosen).map(x => isNaN(x) ? x : +x) : undefined);
    const outside = e => { if (!box.contains(e.target)) close(); };
    let timer;
    q.addEventListener('input', () => {
      cur = 0;
      if (!opt.remote) { render(); return; }
      clearTimeout(timer);
      const my = ++seq;
      timer = setTimeout(async () => {
        try { const res = await opt.remote(q.value.trim()); if (my === seq) { items = res; render(); } } catch (e) { TK.fail(e); }
      }, 180);
    });
    q.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { cur = Math.min(shown.length - 1, cur + 1); render(); e.preventDefault(); }
      else if (e.key === 'ArrowUp') { cur = Math.max(0, cur - 1); render(); e.preventDefault(); }
      else if (e.key === 'Enter') { e.preventDefault(); if (multi && !shown[cur]) close(); else if (multi) { if (e.ctrlKey || !q.value) close(); else take(cur); } else take(cur); }
      else if (e.key === ' ' && multi) { e.preventDefault(); take(cur); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
      else if (opt.digits && /^[0-9]$/.test(e.key) && !q.value) { const it = items.find(x => String(x.kbd) === e.key); if (it) { e.preventDefault(); finish(it.id); } }
      else if (e.key === 'Tab') { e.preventDefault(); }
    });
    list.addEventListener('mousedown', e => e.preventDefault());
    list.addEventListener('click', e => { const el = e.target.closest('[data-i]'); if (el) take(+el.dataset.i); });
    list.addEventListener('mousemove', e => { const el = e.target.closest('[data-i]'); if (el && +el.dataset.i !== cur) { cur = +el.dataset.i; $$('.tk-pick-i', list).forEach((x, i) => x.classList.toggle('cur', i === cur)); } });
    document.addEventListener('mousedown', outside, true);
    openPicker = { close };
    if (opt.remote && opt.items === undefined) { opt.remote('').then(res => { items = res; render(); }).catch(TK.fail); }
    render();
    q.focus();
  });

  // ------------------------------------------------------------------ выбор значений полей задачи
  const stateItems = teamId => TK.states(teamId).map((s, i) => ({ id: s.id, label: s.name, html: TK.stateIcon(s), kbd: i < 9 ? String(i + 1) : '' }));
  const prioItems = () => [1, 2, 3, 4, 0].map(p => ({ id: p, label: TK.PRIO[p], html: TK.prioIcon(p), kbd: String(p) }));
  const staffItems = (none = true) => (none ? [{ id: 'none', label: 'Не назначен', html: TK.avatar(null) }] : [])
    .concat([...META.staff].sort((a, b) => (b.id === META.me.id) - (a.id === META.me.id))
      .map(s => ({ id: s.id, label: s.name + (s.id === META.me.id ? ' (я)' : ''), html: TK.avatar(s), hint: s.position, keys: s.login })));
  const projectItems = () => [{ id: 'none', label: 'Без проекта', html: TK.icon.project }]
    .concat(META.projects.filter(p => p.status !== 'completed' && p.status !== 'canceled').map(p => ({ id: p.id, label: p.name, html: `<span class="tk-team-dot tk-c${p.color}"></span>` })));
  // сотрудники для «Для кого» — с сервера по мере ввода; имена запоминаем: выбор возвращает только id
  TK.peopleNames = {};
  TK.peopleInfo = {};
  const peopleRemote = async q => {
    const d = await TK.api('GET', '/people?limit=30&q=' + encodeURIComponent(q));
    d.people.forEach(p => { TK.peopleNames[p.id] = p.name; TK.peopleInfo[p.id] = p; });
    return [{ id: 'none', label: 'Не указан', html: TK.icon.person }].concat(d.people.map(p => ({ id: p.id, label: p.name, hint: [p.position, p.dept].filter(Boolean).join(' · '), html: TK.icon.person, keys: p.login })));
  };
  TK.peopleRemote = peopleRemote;
  const none = v => (v === 'none' ? null : v);

  /* Выбор значения поля. Возвращает объект изменений для API (или null — ничего не выбрали). */
  TK.choose = async (field, issue, anchor) => {
    const team = issue.team_id;
    if (field === 'state') {
      const v = await TK.pick({ anchor, title: 'Статус', items: stateItems(team), value: issue.state && issue.state.id, digits: true });
      return v === undefined ? null : { state_id: v };
    }
    if (field === 'priority') {
      const v = await TK.pick({ anchor, title: 'Приоритет', items: prioItems(), value: issue.priority, digits: true });
      return v === undefined ? null : { priority: v };
    }
    if (field === 'assignee') {
      // задача проекта — исполнитель из людей проекта (руководитель, участники, люди его групп)
      const pr = issue.project && TK.project(issue.project.id);
      const ppl = pr && pr.people && pr.people.length ? new Set(pr.people) : null;
      const items = staffItems().filter(x => !ppl || x.id === 'none' || ppl.has(x.id) || x.id === issue.assignee_id);
      const v = await TK.pick({ anchor, title: ppl ? 'Исполнитель — люди проекта' : 'Исполнитель', items, value: issue.assignee_id || 'none' });
      return v === undefined ? null : { assignee_id: none(v) };
    }
    if (field === 'labels') {
      const items = TK.labelsFor(team).map(l => ({ id: l.id, label: l.name, html: `<span class="tk-label-dot tk-lc${l.color}"></span>` }));
      /* новую метку заводим прямо здесь: набрали имя, которого нет, — «＋ Создать метку» (метка группы задачи) */
      const v = await TK.pick({ anchor, title: 'Метки', items, value: issue.labels || [], multi: true,
        placeholder: items.length ? 'Найти или создать метку…' : 'Название новой метки…', create: TK.labelMaker(team) });
      if (v === undefined) return null;
      const same = v.length === (issue.labels || []).length && v.every(x => (issue.labels || []).includes(x));
      return same ? null : { labels: v };
    }
    if (field === 'project') {
      const v = await TK.pick({ anchor, title: 'Проект', items: projectItems(), value: issue.project ? issue.project.id : 'none' });
      return v === undefined ? null : { project_id: none(v) };
    }
    if (field === 'milestone') {
      if (!issue.project) { TK.toast('Сначала выберите проект', 'err'); return null; }
      const d = await TK.api('GET', `/projects/${issue.project.id}/milestones`);
      const v = await TK.pick({ anchor, title: 'Этап проекта', items: [{ id: 'none', label: 'Без этапа' }].concat(d.milestones.map(m => ({ id: m.id, label: m.name, hint: m.target ? 'срок ' + TK.fmtDate(m.target) : '', html: TK.icon.milestone }))), value: issue.milestone ? issue.milestone.id : 'none' });
      return v === undefined ? null : { milestone_id: none(v) };
    }
    if (field === 'requester') {
      const v = await TK.pick({ anchor, title: 'Для кого', remote: peopleRemote, value: issue.requester ? issue.requester.id : 'none', placeholder: 'Ф.И.О., логин, подразделение' });
      return v === undefined ? null : { requester_id: none(v) };
    }
    if (field === 'team') {
      const v = await TK.pick({ anchor, title: 'Перенести в группу', items: META.teams.map(t => ({ id: t.id, label: t.name, hint: t.key, html: `<span class="tk-team-dot tk-c${t.color}"></span>` })), value: team });
      return v === undefined || v === team ? null : { team_id: v };
    }
    if (field === 'due') {
      const v = await TK.pickDate(anchor, issue.due);
      return v === undefined ? null : { due_date: v };
    }
    if (field === 'estimate') {
      const v = await TK.pick({ anchor, title: 'Оценка', items: [{ id: 'none', label: 'Без оценки' }].concat([1, 2, 3, 5, 8, 13].map(n => ({ id: n, label: n + ' ' + (n === 1 ? 'балл' : n < 5 ? 'балла' : 'баллов') }))), value: issue.estimate || 'none' });
      return v === undefined ? null : { estimate: none(v) };
    }
    return null;
  };

  // срок: быстрые варианты + своя дата
  TK.pickDate = async (anchor, value) => {
    const t = TK.today(), add = n => { const d = new Date(t); d.setDate(d.getDate() + n); return TK.iso(d); };
    const fri = (() => { const d = new Date(t); d.setDate(d.getDate() + ((5 - d.getDay() + 7) % 7 || 7)); return TK.iso(d); })();
    const items = [{ id: add(0), label: 'Сегодня' }, { id: add(1), label: 'Завтра' }, { id: fri, label: 'В пятницу', hint: TK.fmtDate(fri) },
      { id: add(7), label: 'Через неделю', hint: TK.fmtDate(add(7)) }, { id: add(14), label: 'Через 2 недели', hint: TK.fmtDate(add(14)) },
      { id: 'custom', label: 'Выбрать дату…' }];
    if (value) items.push({ id: 'none', label: 'Убрать срок' });
    const v = await TK.pick({ anchor, title: 'Срок', items, value });
    if (v === 'none') return null;
    if (v !== 'custom') return v;
    return new Promise(resolve => {
      const box = document.createElement('div');
      box.className = 'tk-pick tk-pick-date';
      box.innerHTML = `<div class="tk-pick-t">Срок</div><input type="date" value="${esc(value || '')}"><div class="btns"><button type="button" class="btn sm primary">Готово</button><button type="button" class="btn sm">Отмена</button></div>`;
      document.body.appendChild(box);
      const r = anchor && anchor.getBoundingClientRect ? anchor.getBoundingClientRect() : { left: innerWidth / 2 - 120, bottom: innerHeight / 4 };
      box.style.left = Math.min(innerWidth - 260, Math.max(8, r.left)) + 'px'; box.style.top = Math.min(innerHeight - 140, r.bottom + 4) + 'px';
      const inp = $('input', box), [ok, cancel] = $$('button', box);
      const end = v2 => { box.remove(); resolve(v2); };
      ok.onclick = () => end(inp.value || undefined); cancel.onclick = () => end(undefined);
      inp.addEventListener('keydown', e => { if (e.key === 'Enter') end(inp.value || undefined); if (e.key === 'Escape') { e.stopPropagation(); end(undefined); } });
      inp.focus(); try { inp.showPicker(); } catch (e) { /* не везде есть */ }
    });
  };

  /* Изменить задачу: PATCH и рассказать всем открытым видам (список, доска, панель). -> полная задача */
  TK.update = async (issue, changes) => {
    if (!changes) return null;
    try {
      const d = await TK.api('PATCH', '/issues/' + issue.id, changes);
      TK.emit('issue', d.issue);
      return d;
    } catch (e) { TK.fail(e); return null; }
  };
  // у заявок меток нет (только у задач) — клавиша L и команда «Метки…» на заявке ничего не делают
  TK.edit = async (field, issue, anchor) => {
    if (field === 'labels' && issue.kind === 'request') return;
    return TK.update(issue, await TK.choose(field, issue, anchor));
  };

  // несколько задач сразу
  TK.bulk = async (issues, changes) => {
    if (!issues.length || !changes) return;
    try {
      await TK.api('POST', '/issues/bulk', { ids: issues.map(i => i.id), changes });
      TK.toast(`Изменено задач: ${issues.length}`);
      TK.emit('reload');
    } catch (e) { TK.fail(e); }
  };
  TK.bulkEdit = async (field, issues, anchor) => {
    if (!issues.length) return;
    if (issues.length === 1) return TK.edit(field, issues[0], anchor);
    const teams = new Set(issues.map(i => i.team_id));
    if (field === 'state' && teams.size > 1) { TK.toast('Статус сразу для задач разных групп не меняется: у групп свои статусы', 'err'); return; }
    if (field === 'labels') {
      issues = issues.filter(i => i.kind !== 'request');
      if (!issues.length) return;
      const items = TK.labelsFor([...teams][0]).map(l => ({ id: l.id, label: l.name, html: `<span class="tk-label-dot tk-lc${l.color}"></span>` }));
      const v = await TK.pick({ anchor, title: 'Добавить метку', items });
      if (v !== undefined) TK.bulk(issues, { add_label: v });
      return;
    }
    const ch = await TK.choose(field, Object.assign({}, issues[0], { labels: [] }), anchor);
    if (ch) TK.bulk(issues, ch);
  };
  TK.remove = async issues => {
    if (!issues.length) return;
    if (!confirm(issues.length === 1 ? `Удалить задачу ${issues[0].ident}? Её можно будет вернуть из корзины группы 30 дней.` : `Удалить задач: ${issues.length}? Вернуть можно из корзины группы.`)) return;
    try {
      if (issues.length === 1) await TK.api('DELETE', '/issues/' + issues[0].id);
      else await TK.api('POST', '/issues/bulk', { ids: issues.map(i => i.id), delete: true });
      TK.toast(issues.length === 1 ? `${esc(issues[0].ident)} — в корзине` : `Удалено задач: ${issues.length}`);
      TK.emit('removed', issues.map(i => i.id));
      TK.emit('reload');
    } catch (e) { TK.fail(e); }
  };
  TK.archive = async (issues, on = true) => {
    if (!issues.length) return;
    try {
      await TK.api('POST', '/issues/bulk', { ids: issues.map(i => i.id), archive: on });
      TK.toast(on ? `В архиве: ${issues.length}` : `Возвращено из архива: ${issues.length}`);
      TK.emit('removed', issues.map(i => i.id)); TK.emit('reload');
    } catch (e) { TK.fail(e); }
  };
  TK.copyLink = issue => {
    const url = location.origin + TK.url(issue);
    const done = () => TK.toast(`Ссылка на ${esc(issue.ident)} скопирована`);
    if (navigator.clipboard && window.isSecureContext) navigator.clipboard.writeText(url).then(done, () => prompt('Ссылка на задачу', url));
    else prompt('Ссылка на задачу', url);
  };

  /* «＋ Создать метку «…»» в выборе меток: метка группы задачи (api /labels), сразу в справочнике страницы */
  TK.labelMaker = teamId => ({
    label: q => `Создать метку «${q}»`,
    make: async q => {
      const r = await TK.api('POST', '/labels', { team_id: +teamId, name: q });
      const l = r.label;
      if (!META.labels.some(x => x.id === l.id)) META.labels.push(l);
      TK.toast(`Метка «${esc(l.name)}» создана`);
      return { id: l.id, label: l.name, html: `<span class="tk-label-dot tk-lc${l.color}"></span>` };
    },
  });

  // ------------------------------------------------------------------ вложения (files.py)
  /* TK.upload(file, issueId) -> {id, name, size, img}: без issueId — в окно новой задачи (заберёт создание) */
  TK.upload = async (file, issueId) => {
    const fd = new FormData();
    fd.append('file', file, file.name || 'скриншот.png');
    if (issueId) fd.append('issue_id', issueId);
    let r;
    try { r = await fetch(BASE + '/api/files', { method: 'POST', body: fd, credentials: 'same-origin' }); } catch (e) { throw new Error('Нет связи с сервером'); }
    let d = null;
    try { d = await r.json(); } catch (e) { /* не JSON: например, файл больше, чем пропускает сервер */ }
    if (!r.ok) throw new Error((d && d.error) || (r.status === 413 ? 'Файл слишком большой' : 'Ошибка ' + r.status));
    return d.file;
  };
  TK.fileUrl = (f, dl) => `${BASE}/api/files/${f.id}${dl ? '?full=1&dl=1' : ''}`;
  TK.fileSize = n => n < 1024 ? n + ' Б' : n < 1048576 ? Math.round(n / 1024) + ' КБ' : (n / 1048576).toFixed(n < 10485760 ? 1 : 0).replace('.', ',') + ' МБ';
  /* одна строка вложения: картинка — миниатюрой, документ — значком; ✕ — если можно убрать */
  TK.fileChip = (f, canDel) => `<span class="tk-file${f.img ? ' img' : ''}" data-file="${f.id}">
      <a href="${TK.fileUrl(f)}" target="_blank" rel="noopener" title="${esc(f.name)} · ${esc(TK.fileSize(f.size))}${f.img ? '' : ' — скачать'}">${f.img
        ? `<img src="${TK.fileUrl(f)}" alt="" loading="lazy">` : TK.icon.clip}<span class="tk-file-n">${esc(f.name)}</span><small>${esc(TK.fileSize(f.size))}</small></a>${canDel
        ? `<button type="button" class="tk-file-x" data-file-del="${f.id}" title="Убрать" aria-label="Убрать ${esc(f.name)}">${TK.icon.x}</button>` : ''}</span>`;
  /* файлы из события: выбор в окне, перетаскивание, вставка скриншота Ctrl+V */
  TK.eventFiles = e => {
    const dt = e.dataTransfer || e.clipboardData;
    if (!dt) return [];
    return Array.from(dt.files || []).filter(f => f && f.size >= 0);
  };

  // ------------------------------------------------------------------ окно новой задачи
  /* TK.createIssue({team_id, state_id, project_id, requester_id, requester_name, parent_id, assignee_id}) */
  let createOpen = false;
  TK.createIssue = (defaults = {}) => {
    const t0 = defaults.team_id && TK.team(defaults.team_id);
    if (TK.createRequest && (defaults.kind === 'request' || (defaults.kind !== 'task' && t0 && t0.requests && !defaults.parent_id))) return TK.createRequest(defaults);
    if (createOpen) return;
    if (!META.teams.length) { TK.toast('Нет ни одной группы — заведите группу в настройках', 'err'); return; }
    createOpen = true;
    // группа по умолчанию — последняя, где создавали задачу; группа заявок для обычной задачи не подставляется
    const lastTeam = store.get('tk.lastTeam'), plain = META.teams.find(t => !t.requests) || META.teams[0];
    const d = Object.assign({ team_id: (TK.team(lastTeam) && !TK.team(lastTeam).requests ? lastTeam : plain.id), priority: 0, labels: [] }, defaults);
    const draft = { team_id: d.team_id, state_id: d.state_id || null, priority: d.priority, assignee_id: d.assignee_id || null,
      requester: d.requester_id ? { id: d.requester_id, name: d.requester_name || 'сотрудник' } : null,
      project: d.project_id ? (TK.project(d.project_id) || { id: d.project_id, name: 'проект' }) : null,
      labels: d.labels || [], due: null, parent_id: d.parent_id || null };
    const wrap = document.createElement('div');
    wrap.className = 'tk-modal';
    wrap.innerHTML = `<div class="tk-dialog" role="dialog" aria-modal="true" aria-label="Новая задача">
      <div class="tk-dialog-h"><button type="button" class="tk-chip" data-f="team"></button><span class="muted">›</span><b>Новая задача</b>${d.parent_id ? '<span class="muted tk-small">подзадача</span>' : ''}
        <button type="button" class="btn icon ghost sm tk-x" aria-label="Закрыть">${TK.icon.x}</button></div>
      <input type="text" class="tk-new-title" placeholder="Название задачи" maxlength="300" aria-label="Название">
      <textarea class="tk-new-descr" placeholder="Описание… (необязательно). Номера задач SET-42 станут ссылками, @логин — упоминанием" rows="4" aria-label="Описание"></textarea>
      <div class="tk-new-props">
        <button type="button" class="tk-chip" data-f="state"></button><button type="button" class="tk-chip" data-f="priority"></button>
        <button type="button" class="tk-chip" data-f="assignee"></button><button type="button" class="tk-chip" data-f="requester"></button>
        <button type="button" class="tk-chip" data-f="labels"></button><button type="button" class="tk-chip" data-f="project"></button>
        <button type="button" class="tk-chip" data-f="due"></button><button type="button" class="tk-chip" data-a="attach" title="Прикрепить документ или картинку — можно и перетащить файл в окно, и вставить скриншот Ctrl+V">${TK.icon.clip}Файл</button></div>
      <div class="tk-new-files" hidden></div><input type="file" class="tk-new-file" multiple hidden>
      <div class="tk-dialog-f"><label class="tk-small"><input type="checkbox" class="tk-more"> Создать ещё</label><span class="tk-fill"></span>
        <button type="button" class="btn sm tk-cancel">Отмена</button><button type="button" class="btn sm primary tk-save">Создать <kbd>Ctrl Enter</kbd></button></div></div>`;
    document.body.appendChild(wrap);
    document.documentElement.classList.add('tk-noscroll');
    const title = $('.tk-new-title', wrap), descr = $('.tk-new-descr', wrap);
    const chip = f => $(`[data-f="${f}"]`, wrap);
    /* вложения: грузятся сразу, задача заберёт их при создании (file_ids); закрыли окно — убираем загруженное */
    let files = [], uploading = 0;
    const fbox = $('.tk-new-files', wrap), finput = $('.tk-new-file', wrap);
    const drawFiles = () => {
      fbox.hidden = !files.length && !uploading;
      fbox.innerHTML = files.map(f => TK.fileChip(f, true)).join('') + (uploading ? `<span class="tk-file wait">Загружаю… ${uploading}</span>` : '');
    };
    const addFiles = async list => {
      for (const file of list) {
        uploading++; drawFiles();
        try { files.push(await TK.upload(file)); } catch (e) { TK.fail(e); }
        uploading--; drawFiles();
      }
    };
    const dropFiles = (keep = []) => files.filter(f => !keep.includes(f.id)).forEach(f => TK.api('DELETE', '/files/' + f.id).catch(() => {}));
    $('[data-a="attach"]', wrap).onclick = () => finput.click();
    finput.onchange = () => { addFiles(Array.from(finput.files)); finput.value = ''; };
    fbox.addEventListener('click', e => {
      const x = e.target.closest('[data-file-del]'); if (!x) return;
      e.preventDefault();
      const id = +x.dataset.fileDel;
      files = files.filter(f => f.id !== id); drawFiles();
      TK.api('DELETE', '/files/' + id).catch(() => {});
    });
    const dlg = $('.tk-dialog', wrap);
    dlg.addEventListener('dragover', e => { if (e.dataTransfer && [...e.dataTransfer.types].includes('Files')) { e.preventDefault(); dlg.classList.add('tk-drop'); } });
    dlg.addEventListener('dragleave', e => { if (!dlg.contains(e.relatedTarget)) dlg.classList.remove('tk-drop'); });
    dlg.addEventListener('drop', e => { const l = TK.eventFiles(e); dlg.classList.remove('tk-drop'); if (l.length) { e.preventDefault(); addFiles(l); } });
    dlg.addEventListener('paste', e => { const l = TK.eventFiles(e); if (l.length) { e.preventDefault(); addFiles(l); } });
    const fake = () => ({ team_id: draft.team_id, state: TK.states(draft.team_id).find(s => s.id === draft.state_id), priority: draft.priority,
      assignee_id: draft.assignee_id, requester: draft.requester, project: draft.project, labels: draft.labels, due: draft.due });
    const draw = () => {
      const t = TK.team(draft.team_id), sts = TK.states(draft.team_id);
      if (!sts.find(s => s.id === draft.state_id)) draft.state_id = (sts.find(s => s.default) || sts[0] || {}).id;
      const st = sts.find(s => s.id === draft.state_id), asg = TK.person(draft.assignee_id);
      chip('team').innerHTML = `<span class="tk-team-dot tk-c${t.color}"></span>${esc(t.key)}`;
      chip('state').innerHTML = TK.stateIcon(st) + esc(st ? st.name : 'Статус');
      chip('priority').innerHTML = TK.prioIcon(draft.priority) + (draft.priority ? esc(TK.PRIO[draft.priority]) : 'Приоритет');
      chip('assignee').innerHTML = TK.avatar(asg, 'xs') + esc(asg ? asg.name : 'Исполнитель');
      chip('requester').innerHTML = TK.icon.person + esc(draft.requester ? draft.requester.name : 'Для кого');
      chip('requester').hidden = !!draft.project && !draft.requester;  // задача проекта — не для конкретного сотрудника
      chip('labels').innerHTML = draft.labels.length ? draft.labels.map(id => TK.labelChip(TK.label(id))).join('') : TK.icon.label + 'Метки';
      chip('project').innerHTML = TK.icon.project + esc(draft.project ? draft.project.name : 'Проект');
      chip('due').innerHTML = TK.icon.due + (draft.due ? esc(TK.fmtDate(draft.due)) : 'Срок');
      $$('.tk-chip', wrap).forEach(c => c.classList.toggle('set', !/Статус|Приоритет|Исполнитель|Для кого|Метки|Проект|Срок/.test(c.textContent.trim()) || c.dataset.f === 'team' || c.dataset.f === 'state'));
    };
    draw();
    wrap.addEventListener('click', async e => {
      const b = e.target.closest('[data-f]');
      if (!b || !wrap.contains(b) || b.closest('.tk-new-files')) return;
      const f = b.dataset.f;
      const ch = await TK.choose(f, fake(), b);
      if (!ch) return;
      if ('team_id' in ch) { draft.team_id = ch.team_id; draft.state_id = null; draft.labels = draft.labels.filter(id => { const l = TK.label(id); return l && (!l.team_id || l.team_id === ch.team_id); }); }
      if ('state_id' in ch) draft.state_id = ch.state_id;
      if ('priority' in ch) draft.priority = ch.priority;
      if ('assignee_id' in ch) draft.assignee_id = ch.assignee_id;
      if ('labels' in ch) draft.labels = ch.labels;
      if ('project_id' in ch) draft.project = ch.project_id ? TK.project(ch.project_id) : null;
      if ('due_date' in ch) draft.due = ch.due_date;
      if ('requester_id' in ch) draft.requester = ch.requester_id ? { id: ch.requester_id, name: TK.peopleNames[ch.requester_id] || 'сотрудник' } : null;
      draw();
      title.focus();
    });
    const close = (saved) => { if (saved !== true) dropFiles(); wrap.remove(); createOpen = false; document.documentElement.classList.remove('tk-noscroll'); document.removeEventListener('keydown', keys, true); };
    const save = async () => {
      const t = title.value.trim();
      if (!t) { title.focus(); title.classList.add('err'); return; }
      if (uploading) { TK.toast('Дождитесь, пока загрузятся файлы', 'err'); return; }
      const btn = $('.tk-save', wrap); btn.disabled = true;
      try {
        const r = await TK.api('POST', '/issues', { team_id: draft.team_id, title: t, descr: descr.value, state_id: draft.state_id, priority: draft.priority,
          assignee_id: draft.assignee_id, requester_id: draft.requester && draft.requester.id, project_id: draft.project && draft.project.id,
          labels: draft.labels, due_date: draft.due, parent_id: draft.parent_id, file_ids: files.map(f => f.id) });
        files = []; drawFiles();
        store.set('tk.lastTeam', draft.team_id);
        TK.toast(`Создана <a href="${TK.url(r.issue)}">${esc(r.issue.ident)}</a> — ${esc(r.issue.title)}`);
        TK.emit('created', r.issue); TK.emit('reload');
        if ($('.tk-more', wrap).checked) { title.value = ''; descr.value = ''; title.focus(); btn.disabled = false; }
        else close(true);
      } catch (e) { TK.fail(e); btn.disabled = false; }
    };
    const keys = e => {
      if (e.key === 'Escape' && !openPicker) { e.preventDefault(); e.stopPropagation(); if (!title.value.trim() || confirm('Закрыть без сохранения?')) close(); }
      else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); }
      else if (e.key === 'Enter' && e.target === title) { e.preventDefault(); descr.focus(); }
    };
    document.addEventListener('keydown', keys, true);
    $('.tk-x', wrap).onclick = close; $('.tk-cancel', wrap).onclick = close; $('.tk-save', wrap).onclick = save;
    wrap.addEventListener('mousedown', e => { if (e.target === wrap && !title.value.trim()) close(); });
    title.addEventListener('input', () => title.classList.remove('err'));
    title.focus();
  };

  // ------------------------------------------------------------------ боковая панель задачи
  let peekBox = null;
  TK.peek = ref => {
    if (!TK.issueView) { location.href = TK.url(ref); return; }
    if (!peekBox) {
      peekBox = document.createElement('aside');
      peekBox.className = 'tk-peek'; peekBox.setAttribute('aria-label', 'Задача');
      document.body.appendChild(peekBox);
    }
    peekBox.hidden = false;
    document.body.classList.add('tk-peeking');
    TK.peekRef = ref;
    TK.issueView(peekBox, ref, { mode: 'panel', onClose: TK.closePeek });
    TK.emit('peek', ref);
  };
  TK.closePeek = () => {
    if (!peekBox || peekBox.hidden) return false;
    peekBox.hidden = true; peekBox.innerHTML = ''; TK.peekRef = null;
    document.body.classList.remove('tk-peeking');
    TK.emit('peek', null);
    return true;
  };
  TK.peekOpen = () => !!(peekBox && !peekBox.hidden);
  /* щелчок в шапке портала (свой логин, учреждение, разделы, уведомления…) — панель задачи закрывается: меню шапки
     лежат ниже панели и иначе открылись бы под ней */
  document.addEventListener('click', e => { if (TK.peekOpen() && e.target.closest('.ps-top')) TK.closePeek(); }, true);

  // ------------------------------------------------------------------ опрос изменений
  /* TK.watch(fn): раз в 15 с (вкладка видна) — /changes?since=rev; что-то изменилось — fn(). */
  let rev = null;
  const watchers = [];
  TK.watch = fn => watchers.push(fn);
  TK.setRev = r => { if (r != null && (rev == null || r > rev)) rev = r; };
  async function poll() {
    if (document.hidden || !watchers.length) return;
    try {
      const d = await TK.api('GET', '/changes' + (rev != null ? '?since=' + rev : ''));
      if (rev != null && d.changed) watchers.forEach(fn => fn());
      rev = d.rev;
    } catch (e) { /* сервер недоступен — спросим позже */ }
  }
  setInterval(poll, 15000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) { poll(); counter(); } });

  // счётчик входящих — в меню слева и на вкладке «TO DO» в шапке
  async function counter() {
    try {
      const d = await TK.api('GET', '/count');
      ['tkSideCnt', 'tkInboxCnt'].forEach(id => { const b = document.getElementById(id); if (b) { b.hidden = !d.inbox; b.textContent = d.inbox > 99 ? '99+' : d.inbox; } });
      const r = document.getElementById('tkReqCnt');
      if (r) { r.hidden = !d.requests; r.textContent = d.requests > 99 ? '99+' : d.requests; r.title = 'Новые заявки без исполнителя'; }
      const top = document.getElementById('psTasksCnt');  // вкладка «TO DO» в шапке портала (shell.js)
      if (top) { top.hidden = !d.inbox; top.textContent = d.inbox > 99 ? '99+' : d.inbox; }
    } catch (e) { /* без счётчика */ }
  }
  TK.counter = counter;
  counter();
  setInterval(counter, 60000);

  // кнопки «Новая задача», «Поиск» и т.п. в любом месте страницы
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const a = b.dataset.act;
    if (a === 'new') { e.preventDefault(); TK.createIssue(Object.assign(TK.newDefaults ? TK.newDefaults() : {}, b.dataset.requester ? { requester_id: +b.dataset.requester, requester_name: b.dataset.requesterName } : {})); }
    else if (a === 'new-request') { e.preventDefault(); TK.createIssue({ kind: 'request', assignee_id: b.dataset.assignee ? +b.dataset.assignee : (TK.newDefaults ? TK.newDefaults().assignee_id : undefined) }); }
    else if (a === 'palette' && TK.palette) { e.preventDefault(); TK.palette(); }
    else if (a === 'help' && TK.help) { e.preventDefault(); TK.help(); }
  });

  // тема (в портале её переключает portal.js/shell.js — здесь только если ещё никто не повесил обработчик)
  const themeBtn = document.getElementById('themeBtn');
  if (themeBtn && !themeBtn.dataset.bound) {
    themeBtn.dataset.bound = '1';
    themeBtn.addEventListener('click', () => {
      const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.dataset.theme = t; store.set('theme', t);
      try { localStorage.setItem('theme', t); } catch (e) { /* */ }
    });
  }

  // ------------------------------------------------------------------ строка задачи (список, проект, сотрудник)
  TK.row = (it, opt = {}) => {
    const labels = (it.labels || []).map(id => TK.label(id)).filter(Boolean);
    const due = it.due ? `<button type="button" class="tk-due ${TK.dueClass(it.due, it.state.type)}" data-f="due" title="Срок">${TK.icon.due}${esc(TK.dueText(it.due))}</button>` : '';
    return `<div class="tk-row${opt.sel ? ' sel' : ''}${opt.cur ? ' cur' : ''}${it.state.type === 'completed' || it.state.type === 'canceled' ? ' closed' : ''}" data-id="${it.id}" role="row" tabindex="-1">
      <span class="tk-selbox" aria-hidden="true"></span>
      <button type="button" class="tk-cell-p" data-f="priority" title="Приоритет: ${esc(TK.PRIO[it.priority])}">${TK.prioIcon(it.priority)}</button>
      <span class="tk-ident">${esc(it.ident)}</span>
      <button type="button" class="tk-cell-s" data-f="state" title="${esc(it.state.name)}">${TK.stateIcon(it.state)}</button>
      <a class="tk-row-t" href="${TK.url(it)}" tabindex="-1">${esc(it.title)}</a>
      ${it.kind !== 'request' && it.assignee_id && !it.accepted && it.state.type !== 'completed' && it.state.type !== 'canceled' ? '<span class="tk-noacc" title="Исполнитель ещё не принял задачу">не принята</span>' : ''}
      ${it.kind !== 'request' && it.percent && it.state.type !== 'completed' ? `<span class="tk-rowpct" title="Выполнено ${it.percent}%">${it.percent}%</span>` : ''}
      ${it.children ? `<span class="tk-subcnt" title="Подзадачи: готово ${it.children_done} из ${it.children}">${TK.icon.sub}${it.children_done}/${it.children}</span>` : ''}
      <span class="tk-fill"></span>
      <span class="tk-row-labels">${labels.map(TK.labelChip).join('')}</span>
      ${it.kind === 'request' ? TK.reqCells(it) : ''}
      ${it.requester ? `<span class="tk-req" title="${it.kind === 'request' ? 'Учётная запись' : 'Для кого'}: ${esc(it.requester.name)}${it.requester.dept ? ', ' + esc(it.requester.dept) : ''}">${TK.icon.person}${esc(shortName(it.requester.name))}${it.kind === 'request' && it.requester.dept && opt.dept !== false ? `<small>${esc(it.requester.dept)}</small>` : ''}</span>` : ''}
      ${it.project && !opt.noProject ? `<span class="tk-prj" title="Проект">${TK.icon.project}${esc(it.project.name)}</span>` : ''}
      ${due}${it.kind === 'request' ? TK.slaBadge(it) : ''}
      ${it.comments ? `<span class="tk-cc" title="Комментарии">${TK.icon.comment}${it.comments}</span>` : ''}
      <span class="tk-date" title="Создана">${esc(TK.fmtDate(it.created))}</span>
      <button type="button" class="tk-cell-a" data-f="assignee" title="${esc(it.assignee ? it.assignee.name : 'Не назначен')}">${TK.avatar(it.assignee)}</button>
    </div>`;
  };
  const shortName = n => { const p = String(n || '').split(/\s+/); return p.length > 1 ? `${p[0]} ${p[1][0]}.` : n; };
  TK.shortName = shortName;
  // ячейки заявки в строке: оборудование (инв. номер), программа, «в ремонте»
  TK.reqCells = it => {
    const inv = it.item ? String(it.item.name).split(' · ')[0] : '';
    return `<span class="tk-rq-eq" title="Оборудование${it.item ? ': ' + esc(it.item.name) : ''}">${TK.icon.device}${esc(it.equipment ? it.equipment.name : '')}${inv ? `<small>${esc(inv)}</small>` : ''}</span>`
      + (it.program ? `<span class="tk-rq-pg" title="Программа">${esc(it.program.name)}</span>` : '')
      + (it.repair ? `<span class="tk-rq-rep" title="Техника в ремонте">${TK.icon.wrench}ремонт</span>` : '');
  };

  // ------------------------------------------------------------------ фильтры и группировка
  const FILTERS = [
    { k: 'state', name: 'Статус', items: issues => uniq(issues.map(i => i.state), s => s.id).map(s => ({ id: s.id, label: s.name, html: TK.stateIcon(s) })), test: (i, v) => v.includes(i.state.id) },
    { k: 'assignee', name: 'Исполнитель', items: () => staffItems(), test: (i, v) => v.includes(i.assignee_id || 'none') },
    { k: 'priority', name: 'Приоритет', items: () => prioItems(), test: (i, v) => v.includes(i.priority) },
    { k: 'label', task: true, name: 'Метка', items: () => META.labels.map(l => ({ id: l.id, label: l.name, html: `<span class="tk-label-dot tk-lc${l.color}"></span>` })), test: (i, v) => v.some(x => (i.labels || []).includes(x)) },
    { k: 'project', name: 'Проект', items: () => projectItems(), test: (i, v) => v.includes(i.project ? i.project.id : 'none') },
    { k: 'requester', name: 'Для кого', items: issues => [{ id: 'none', label: 'Не указан' }].concat(uniq(issues.filter(i => i.requester).map(i => i.requester), r => r.id).map(r => ({ id: r.id, label: r.name, hint: r.dept, html: TK.icon.person }))), test: (i, v) => v.includes(i.requester ? i.requester.id : 'none') },
    { k: 'due', name: 'Срок', items: () => [{ id: 'over', label: 'Просрочены' }, { id: 'week', label: 'В ближайшую неделю' }, { id: 'none', label: 'Без срока' }],
      test: (i, v) => v.some(x => x === 'none' ? !i.due : x === 'over' ? TK.dueClass(i.due, i.state.type) === 'over' : i.due && (day(i.due) - TK.today()) / 864e5 <= 7 && i.state.type !== 'completed') },
  ];
  // фильтры заявок: показываются, если в списке есть заявки
  const dirItems = (issues, k) => uniq(issues.filter(i => i[k]).map(i => i[k]), x => x.id).map(x => ({ id: x.id, label: x.name }));
  FILTERS.push(
    { k: 'team', name: 'Группа', items: () => META.teams.map(t => ({ id: t.id, label: t.name, hint: t.key, html: `<span class="tk-team-dot tk-c${t.color}"></span>` })), test: (i, v) => v.includes(i.team_id) },
    { k: 'equipment', req: true, name: 'Оборудование', items: issues => dirItems(issues, 'equipment'), test: (i, v) => v.includes(i.equipment ? i.equipment.id : 'none') },
    { k: 'problem', req: true, name: 'Вид проблемы', items: issues => dirItems(issues, 'problem'), test: (i, v) => v.includes(i.problem ? i.problem.id : 'none') },
    { k: 'program', req: true, name: 'Программа', items: issues => [{ id: 'none', label: 'Без программы' }].concat(dirItems(issues, 'program')), test: (i, v) => v.includes(i.program ? i.program.id : 'none') },
    { k: 'dept', req: true, name: 'Подразделение', items: issues => uniq(issues.filter(i => i.requester && i.requester.dept).map(i => i.requester.dept), x => x).sort((a, b) => a.localeCompare(b, 'ru')).map(d => ({ id: d, label: d })), test: (i, v) => v.includes(i.requester && i.requester.dept) },
    { k: 'repair', req: true, name: 'Ремонт', items: () => [{ id: 'yes', label: 'Техника в ремонте' }, { id: 'no', label: 'Без ремонта' }], test: (i, v) => v.includes(i.repair ? 'yes' : 'no') });
  const uniq = (arr, key) => { const m = new Map(); arr.forEach(x => { if (x && !m.has(key(x))) m.set(key(x), x); }); return [...m.values()]; };
  const GROUPS = { state: 'Статус', assignee: 'Исполнитель', priority: 'Приоритет', project: 'Проект', requester: 'Для кого', none: 'Без группировки' };
  const REQ_GROUPS = { state: 'Статус', assignee: 'Исполнитель', team: 'Группа', equipment: 'Оборудование', problem: 'Вид проблемы', program: 'Программа', dept: 'Подразделение', requester: 'Учётная запись', day: 'Дата', none: 'Без группировки' };
  TK.FILTERS = FILTERS;

  /* Строка над списком/доской: фильтры-чипы, «+ Фильтр», группировка, поиск по названию, счётчик. */
  TK.filterBar = (el, state, onChange, opt = {}) => {
    const draw = issues => {
      state._issues = issues || state._issues || [];
      const chips = Object.entries(state.filters).filter(([, v]) => v && v.length).map(([k, v]) => {
        const f = FILTERS.find(x => x.k === k); if (!f) return '';
        const items = f.items(state._issues), names = v.map(id => { const it = items.find(x => String(x.id) === String(id)); return it ? it.label : '…'; });
        return `<span class="tk-fchip"><button type="button" data-fk="${k}"><b>${esc(f.name)}:</b> ${esc(names.slice(0, 2).join(', '))}${names.length > 2 ? ' +' + (names.length - 2) : ''}</button><button type="button" class="tk-fx" data-fx="${k}" aria-label="Убрать фильтр ${esc(f.name)}">${TK.icon.x}</button></span>`;
      }).join('');
      el.innerHTML = `<div class="tk-bar-l"><button type="button" class="btn sm ghost tk-fadd" title="Фильтр — F">${svg('<path d="M2 3.5h12l-4.6 5.5v4L6.6 14V9z"/>', 'tk-ico')}Фильтр</button>${chips}
          <input type="search" class="tk-fq" placeholder="${opt.requests ? 'Номер, текст, Ф.И.О., инв. номер…' : 'Название или номер…'}" value="${esc(state.q || '')}" aria-label="Поиск"></div>
        <div class="tk-bar-r"><span class="tk-count">${state._count != null ? state._count : ''}</span>
          ${opt.noGroup ? '' : `<label class="tk-small">Группировка <select class="tk-gsel">${Object.entries(opt.requests ? REQ_GROUPS : GROUPS).map(([k, v]) => `<option value="${k}"${state.group === k ? ' selected' : ''}>${v}</option>`).join('')}</select></label>`}
          ${opt.closedToggle ? `<label class="tk-small"><input type="checkbox" class="tk-closed"${state.showClosed ? ' checked' : ''}> завершённые</label>` : ''}</div>`;
    };
    el.addEventListener('click', async e => {
      const fx = e.target.closest('[data-fx]');
      if (fx) { delete state.filters[fx.dataset.fx]; draw(); onChange(); return; }
      const fk = e.target.closest('[data-fk]');
      const add = e.target.closest('.tk-fadd');
      if (!fk && !add) return;
      let f;
      if (fk) f = FILTERS.find(x => x.k === fk.dataset.fk);
      else {
        const req = opt.requests || (state._issues || []).some(i => i.kind === 'request');
        const k = await TK.pick({ anchor: add, title: 'Фильтр по…', items: FILTERS.filter(x => (req || !x.req) && !((x.k === 'project' || x.task) && opt.requests)).map(x => ({ id: x.k, label: x.name })) });
        f = FILTERS.find(x => x.k === k);
      }
      if (!f) return;
      const v = await TK.pick({ anchor: fk || add, title: f.name, items: f.items(state._issues), value: state.filters[f.k] || [], multi: true });
      if (v === undefined) return;
      if (v.length) state.filters[f.k] = v; else delete state.filters[f.k];
      draw(); onChange();
    });
    el.addEventListener('change', e => {
      if (e.target.classList.contains('tk-gsel')) { state.group = e.target.value; onChange(); }
      if (e.target.classList.contains('tk-closed')) { state.showClosed = e.target.checked; onChange(true); }
    });
    let t;
    el.addEventListener('input', e => { if (e.target.classList.contains('tk-fq')) { clearTimeout(t); t = setTimeout(() => { state.q = e.target.value.trim(); onChange(); }, 150); } });
    TK.focusFilter = () => $('.tk-fadd', el) && $('.tk-fadd', el).click();
    TK.focusSearch = () => { const q = $('.tk-fq', el); if (q) { q.focus(); q.select(); } };
    draw();
    const word = opt.requests ? ['заявка', 'заявки', 'заявок'] : ['задача', 'задачи', 'задач'];
    return { draw, count: n => { state._count = n; const c = $('.tk-count', el); if (c) c.textContent = `${n} ${TK.plural(n, word)}`; } };
  };

  TK.plural = (n, w) => w[n % 10 === 1 && n % 100 !== 11 ? 0 : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20) ? 1 : 2];
  // текст для поиска по заявке: учётная запись, подразделение, ПК, инв. номер, программа
  const hay = i => [i.ident, i.title, i.kind === 'request' && i.requester ? [i.requester.name, i.requester.dept, i.login] : '',
    i.pc ? i.pc.name : '', i.item ? i.item.name : '', i.program ? i.program.name : ''].flat().join(' ').toLowerCase().replace(/ё/g, 'е');
  TK.applyFilters = (issues, state) => {
    const q = (state.q || '').toLowerCase().replace(/ё/g, 'е');
    return issues.filter(i => Object.entries(state.filters).every(([k, v]) => { const f = FILTERS.find(x => x.k === k); return !v || !v.length || !f || f.test(i, v); })
      && (!q || hay(i).includes(q)));
  };

  // группы списка: [{key, title, html, items, closed}]
  TK.groupIssues = (issues, by, teamId) => {
    const out = new Map(), add = (key, title, html, order, closed) => { if (!out.has(key)) out.set(key, { key, title, html, order, items: [], closed }); return out.get(key); };
    if (by === 'state' && teamId && (!TK.team(teamId) || TK.team(teamId).states.length)) {
      TK.states(teamId).forEach((s, i) => add('s' + s.id, s.name, TK.stateIcon(s), i, s.type === 'completed' || s.type === 'canceled'));
      issues.forEach(i => (out.get('s' + i.state.id) || add('s' + i.state.id, i.state.name, TK.stateIcon(i.state), 99)).items.push(i));
    } else if (by === 'state') {
      TK.TYPE_ORDER.forEach((t, k) => add(t, TK.TYPE_NAME[t], TK.stateIcon({ type: t, color: 0 }), k, t === 'completed' || t === 'canceled'));
      issues.forEach(i => out.get(i.state.type).items.push(i));
    } else if (by === 'assignee') {
      issues.forEach(i => { const p = i.assignee; add(p ? 'a' + p.id : 'none', p ? p.name : 'Не назначен', TK.avatar(p, 'xs'), p ? (p.id === META.me.id ? -1 : 0) : 99).items.push(i); });
    } else if (by === 'priority') {
      TK.PRIO_ORDER.forEach((p, k) => add('p' + p, TK.PRIO[p], TK.prioIcon(p), k));
      issues.forEach(i => out.get('p' + i.priority).items.push(i));
    } else if (by === 'project') {
      issues.forEach(i => { const p = i.project; add(p ? 'p' + p.id : 'none', p ? p.name : 'Без проекта', TK.icon.project, p ? 0 : 99).items.push(i); });
    } else if (by === 'requester') {
      issues.forEach(i => { const p = i.requester; add(p ? 'r' + p.id : 'none', p ? p.name + (p.dept ? ' · ' + p.dept : '') : 'Не указан', TK.icon.person, p ? 0 : 99).items.push(i); });
    } else if (by === 'team') {
      issues.forEach(i => { const t = TK.team(i.team_id) || { name: i.team_key, color: 0 }; add('t' + i.team_id, t.name, `<span class="tk-team-dot tk-c${t.color}"></span>`, 0).items.push(i); });
    } else if (by === 'equipment' || by === 'problem' || by === 'program') {
      issues.forEach(i => { const x = i[by]; add(x ? by[0] + x.id : 'none', x ? x.name : (by === 'program' ? 'Без программы' : 'Не указано'), by === 'equipment' ? TK.icon.device : '', x ? 0 : 99).items.push(i); });
    } else if (by === 'dept') {
      issues.forEach(i => { const d = i.requester && i.requester.dept; add(d ? 'd' + d : 'none', d || 'Подразделение не указано', '', d ? 0 : 99).items.push(i); });
    } else if (by === 'day') {
      issues.forEach(i => { const d = String(i.created).slice(0, 10); add(d, TK.fmtDate(d, true), TK.icon.due, -Number(d.replace(/-/g, ''))).items.push(i); });
    } else add('all', 'Все', '', 0).items.push(...issues);
    return [...out.values()].filter(g => g.items.length).sort((a, b) => a.order - b.order || a.title.localeCompare(b.title, 'ru'));
  };

  // ------------------------------------------------------------------ список задач
  /* Страница-список: «Мои задачи», группа (все / в работе / бэклог), задачи проекта и сотрудника.
     Курсор (J/K, ↑/↓) и выделение (X) — для клавиш и массовых действий; щелчок — боковая панель, двойной — страница. */
  TK.listPage = el => {
    const ds = el.dataset;
    const key = 'tk.view.' + (ds.mode === 'team' ? 'team' + ds.team + '.' + (ds.view || 'all') : ds.mode + (ds.tab || ''));
    const isReq = ds.mode === 'requests';
    const saved = store.get(key, {});
    const state = { filters: saved.filters || {}, group: saved.group || ds.group || (ds.mode === 'my' ? 'state' : 'state'), q: '', showClosed: saved.showClosed !== false, collapsed: saved.collapsed || {} };
    let issues = [], flat = [], cur = -1;
    const sel = new Set();
    const bar = document.getElementById('tkBar');
    if (isReq && !saved.group) state.group = ds.tab === 'archive' ? 'day' : 'state';
    const fb = bar ? TK.filterBar(bar, state, (refetch) => { save(); refetch ? load() : render(); },
      { closedToggle: isReq ? ds.tab === 'mine' : ds.mode !== 'team' || ds.view === 'all', requests: isReq || (ds.mode === 'team' && (TK.team(ds.team) || {}).requests) }) : null;
    const save = () => store.set(key, { filters: state.filters, group: state.group, showClosed: state.showClosed, collapsed: state.collapsed });
    const params = () => {
      const p = new URLSearchParams();
      if (ds.mode === 'my') { p.set('mode', 'my'); p.set('tab', ds.tab || 'assigned'); if (!state.showClosed) p.set('view', 'open'); }
      if (ds.mode === 'team') { p.set('team', ds.team); p.set('view', ds.view || 'all'); }
      if (ds.mode === 'project') { p.set('project', ds.project); if (!state.showClosed) p.set('view', 'open'); }
      if (ds.mode === 'person') { p.set('requester', ds.requester); if (!state.showClosed) p.set('view', 'open'); }
      if (ds.mode === 'staff') { p.set('assignee', ds.staff); if (!state.showClosed) p.set('view', 'open'); }
      if (isReq) {
        p.set('kind', 'request'); p.set('order', 'created');
        const tab = ds.tab || 'open';
        if (tab === 'open' || tab === 'unassigned') p.set('view', 'open');
        if (tab === 'unassigned') p.set('assignee', 'none');
        if (tab === 'mine') { p.set('assignee', 'me'); if (!state.showClosed) p.set('view', 'open'); }
        if (tab === 'archive') p.set('archived', 'only');
      }
      if (ds.mode === 'team' && ds.view === 'all' && !state.showClosed) p.set('view', 'open');
      return p.toString();
    };
    TK.newDefaults = () => {
      const d = {};
      if (ds.mode === 'team') d.team_id = +ds.team;
      if (ds.mode === 'team' && ds.view === 'backlog') { const b = TK.states(ds.team).find(s => s.type === 'backlog'); if (b) d.state_id = b.id; }
      if (ds.mode === 'project') {
        // задача проекта — в группе проекта (не в группе заявок): номер и статусы берутся у неё
        d.project_id = +ds.project; d.kind = 'task';
        const own = (ds.teams || '').split(',').map(Number).map(id => TK.team(id)).filter(Boolean);
        const t = own.find(x => !x.requests) || own[0];
        if (t) d.team_id = t.id;
      }
      if (ds.mode === 'my' && (ds.tab || 'assigned') === 'assigned') d.assignee_id = META.me.id;
      if (ds.mode === 'person') { d.requester_id = +ds.requester; d.requester_name = (document.querySelector('h1') || {}).textContent; }
      if (ds.mode === 'staff') d.assignee_id = +ds.staff;
      if (isReq) { d.kind = 'request'; if (ds.tab === 'mine') d.assignee_id = META.me.id; }
      return d;
    };
    async function load() {
      try {
        const d = await TK.api('GET', '/issues?' + params());
        issues = d.issues; TK.setRev(d.rev);
        render();
      } catch (e) { el.innerHTML = `<div class="tk-empty-big">${esc(e.message)}</div>`; }
    }
    function render() {
      const keep = flat[cur] && flat[cur].id;
      const list = TK.applyFilters(issues, state);
      const teamId = ds.mode === 'team' ? +ds.team : (new Set(list.map(i => i.team_id)).size === 1 && list.length ? list[0].team_id : null);
      const groups = TK.groupIssues(list, state.group, teamId);
      flat = [];
      if (fb) { fb.draw(issues); fb.count(list.length); }
      if (!list.length) {
        const any = Object.keys(state.filters).length || state.q;
        el.innerHTML = `<div class="tk-empty-big">${any ? 'Под фильтр ничего не подошло' : isReq ? (ds.tab === 'archive' ? 'В архиве пусто' : 'Заявок нет') : ds.mode === 'my' ? 'Здесь пусто — задач нет' : 'Задач пока нет'}
          <br><button type="button" class="btn sm primary" data-act="new">${isReq ? 'Новая заявка' : 'Новая задача'} <kbd>C</kbd></button></div>`;
        return;
      }
      el.innerHTML = groups.map(g => {
        const closed = state.collapsed[g.key] != null ? state.collapsed[g.key] : g.closed && g.items.length > 5;
        const rows = closed ? '' : g.items.map(i => { flat.push(i); return TK.row(i, { sel: sel.has(i.id), noProject: ds.mode === 'project', dept: state.group !== 'dept' }); }).join('');
        return `<section class="tk-group${closed ? ' folded' : ''}" data-g="${esc(g.key)}"><h2 class="tk-group-h"><button type="button" class="tk-fold" aria-expanded="${!closed}">${g.html}<span>${esc(g.title)}</span><b>${g.items.length}</b></button>
          ${state.group === 'state' && g.key[0] === 's' && teamId ? `<button type="button" class="btn icon ghost sm tk-gadd" data-state="${g.key.slice(1)}" title="Новая задача в этом статусе" aria-label="Новая задача в статусе ${esc(g.title)}">+</button>` : ''}</h2>
          <div class="tk-rows" role="rowgroup">${rows}</div></section>`;
      }).join('') + (ds.mode === 'project'
        /* в проекте — ещё и строкой под списком: там, куда смотрят, дочитав задачи */
        ? `<button type="button" class="tk-list-add" data-act="new">${TK.icon.plus}Новая задача в проекте</button>` : '');
      cur = keep ? flat.findIndex(i => i.id === keep) : cur;
      if (cur >= flat.length) cur = flat.length - 1;
      mark();
      selBar();
    }
    function rowEl(i) { return flat[i] ? el.querySelector(`.tk-row[data-id="${flat[i].id}"]`) : null; }
    function mark(scroll) {
      $$('.tk-row.cur', el).forEach(r => r.classList.remove('cur'));
      const r = rowEl(cur);
      if (r) { r.classList.add('cur'); if (scroll) r.scrollIntoView({ block: 'nearest' }); }
    }
    function selBar() {
      let b = document.getElementById('tkSel');
      if (!sel.size) { if (b) b.remove(); return; }
      if (!b) { b = document.createElement('div'); b.id = 'tkSel'; b.className = 'tk-selbar'; document.body.appendChild(b); }
      b.innerHTML = `<b>Выбрано: ${sel.size}</b>
        <button type="button" data-b="state">Статус <kbd>S</kbd></button><button type="button" data-b="assignee">Исполнитель <kbd>A</kbd></button>
        <button type="button" data-b="priority">Приоритет <kbd>P</kbd></button>${isReq ? '' : '<button type="button" data-b="labels">Метка <kbd>L</kbd></button>'}
        ${isReq ? '' : '<button type="button" data-b="project">Проект</button>'}
        <button type="button" data-b="archive">${ds.tab === 'archive' ? 'Из архива' : 'В архив'}</button><button type="button" data-b="del" class="danger">Удалить</button>
        <button type="button" data-b="clear" title="Снять выделение — Esc" aria-label="Снять выделение">${TK.icon.x}</button>`;
      b.onclick = e => {
        const x = e.target.closest('[data-b]'); if (!x) return;
        const items = issues.filter(i => sel.has(i.id));
        if (x.dataset.b === 'clear') { sel.clear(); render(); }
        else if (x.dataset.b === 'del') TK.remove(items);
        else if (x.dataset.b === 'archive') TK.archive(items, ds.tab !== 'archive');
        else TK.bulkEdit(x.dataset.b, items, x);
      };
    }
    el.addEventListener('click', async e => {
      const fold = e.target.closest('.tk-fold');
      if (fold) { const g = fold.closest('.tk-group').dataset.g; state.collapsed[g] = !fold.closest('.tk-group').classList.contains('folded'); save(); render(); return; }
      const gadd = e.target.closest('.tk-gadd');
      if (gadd) { TK.createIssue(Object.assign(TK.newDefaults(), { state_id: +gadd.dataset.state })); return; }
      const row = e.target.closest('.tk-row');
      if (!row) return;
      const it = issues.find(i => i.id === +row.dataset.id);
      cur = flat.indexOf(it); mark();
      const f = e.target.closest('[data-f]');
      if (f) { e.preventDefault(); TK.edit(f.dataset.f, it, f); return; }
      if (e.target.closest('.tk-selbox') || e.shiftKey) { e.preventDefault(); toggleSel(it); return; }
      if (e.ctrlKey || e.metaKey) return;  // ссылка в новой вкладке
      e.preventDefault();
      TK.peek(it.ident);
    });
    el.addEventListener('dblclick', e => { const row = e.target.closest('.tk-row'); if (row && !e.target.closest('[data-f]')) location.href = TK.url(issues.find(i => i.id === +row.dataset.id)); });
    const toggleSel = it => { sel.has(it.id) ? sel.delete(it.id) : sel.add(it.id); render(); };
    TK.on('issue', upd => { const i = issues.findIndex(x => x.id === upd.id); if (i >= 0) { issues[i] = Object.assign({}, issues[i], upd); render(); } });
    TK.on('reload', load);
    TK.on('removed', ids => { ids.forEach(id => sel.delete(id)); });
    TK.watch(load);
    // для клавиш (tasks-keys.js)
    TK.list = {
      move: d => { if (!flat.length) return; cur = Math.max(0, Math.min(flat.length - 1, (cur < 0 ? (d > 0 ? -1 : flat.length) : cur) + d)); mark(true); if (TK.peekOpen()) TK.peek(flat[cur].ident); },
      current: () => flat[cur] || null,
      selected: () => sel.size ? issues.filter(i => sel.has(i.id)) : (flat[cur] ? [flat[cur]] : []),
      toggle: () => { if (flat[cur]) toggleSel(flat[cur]); },
      extend: d => { if (flat[cur]) { sel.add(flat[cur].id); TK.list.move(d); if (flat[cur]) sel.add(flat[cur].id); render(); } },
      clearSel: () => { if (!sel.size) return false; sel.clear(); render(); return true; },
      selectAll: () => { flat.forEach(i => sel.add(i.id)); render(); },
      open: () => { if (flat[cur]) location.href = TK.url(flat[cur]); },
      peek: () => { if (flat[cur]) TK.peekOpen() && TK.peekRef === flat[cur].ident ? TK.closePeek() : TK.peek(flat[cur].ident); },
    };
    load();
  };

  // ------------------------------------------------------------------ входящие
  TK.inboxPage = root => {
    const listEl = $('#tkInboxItems', root), view = $('#tkInboxView', root);
    let items = [], cur = -1;
    const draw = () => {
      if (!items.length) { listEl.innerHTML = '<div class="tk-empty-big">Входящих нет.<br><small>Сюда приходит: назначили задачу, упомянули, прокомментировали, сменили статус, подходит срок.</small></div>'; return; }
      listEl.innerHTML = items.map((n, i) => `<div class="tk-note${n.read ? ' read' : ''}${i === cur ? ' cur' : ''}" data-i="${i}" role="option" aria-selected="${i === cur}">
        ${n.actor ? TK.avatar(n.actor) : `<span class="tk-note-ico">${TK.icon.bell}</span>`}
        <div class="tk-note-b"><div class="tk-note-t">${n.ident ? `<span class="tk-ident">${esc(n.ident)}</span> ` : ''}${esc(n.title || '')}</div>
          <div class="tk-note-s">${n.actor ? `<b>${esc(TK.shortName(n.actor.name))}</b> ` : ''}${esc(n.text)}${n.comment ? ': ' + esc(n.comment) : ''}</div></div>
        <div class="tk-note-r">${n.state ? TK.stateIcon(n.state) : ''}<small>${esc(TK.ago(n.at))}</small></div></div>`).join('');
    };
    const load = async () => {
      try { const d = await TK.api('GET', '/inbox'); items = d.items; draw(); TK.counter(); } catch (e) { TK.fail(e); }
    };
    const open = async i => {
      cur = i; draw();
      const n = items[i]; if (!n) return;
      const el = $(`[data-i="${i}"]`, listEl); if (el) el.scrollIntoView({ block: 'nearest' });
      if (n.issue_id) TK.issueView(view, n.ident, { mode: 'inbox' });
      else if (n.project_id) {
        // обновление статуса проекта — само сообщение: кто, когда, как идёт проект и текст
        const u = n.update;
        view.innerHTML = `<div class="tk-iv tk-iv-inbox tk-pupd"><div class="tk-iv-top"><nav class="tk-crumbs"><span>Проект</span><span>›</span><b>${esc(n.title || '')}</b></nav>
            <div class="tk-iv-acts"><a class="btn sm" href="${BASE}/project/${n.project_id}?tab=updates">Открыть проект</a></div></div>
          <div class="tk-pupd-b">
            <div class="tk-pupd-h">${n.actor ? TK.avatar(n.actor) : ''}<div><b>${esc(n.actor ? n.actor.name : '—')}</b> <span class="muted">${esc(n.text)}</span>
              <div class="muted tk-small">${esc(TK.when(n.at))}</div></div>${u ? `<span class="tk-health h-${esc(u.health)}">${esc(u.health_name)}</span>` : ''}</div>
            ${u ? (u.html.trim() ? `<div class="tk-md tk-pupd-t">${u.html}</div>` : '<p class="muted">Без текста — только отметка, как идёт проект.</p>')
                : '<p class="muted">Текст обновления не найден — возможно, его уже удалили. Откройте проект.</p>'}
          </div></div>`;
      }
      if (!n.read) { n.read = true; draw(); TK.api('POST', '/inbox/read', { ids: [n.id] }).then(TK.counter).catch(() => {}); }
    };
    listEl.addEventListener('click', e => { const x = e.target.closest('[data-i]'); if (x) open(+x.dataset.i); });
    root.addEventListener('click', async e => {
      const b = e.target.closest('[data-inbox]'); if (!b) return;
      if (b.dataset.inbox === 'readall') await TK.api('POST', '/inbox/read', {});
      if (b.dataset.inbox === 'clear') await TK.api('POST', '/inbox/clear', {});
      load();
    });
    TK.inbox = {
      move: d => open(Math.max(0, Math.min(items.length - 1, cur + d))),
      read: async () => { const n = items[cur]; if (n) { await TK.api('POST', '/inbox/read', { ids: [n.id], unread: n.read }); n.read = !n.read; draw(); TK.counter(); } },
      snooze: async () => { const n = items[cur]; if (n) { await TK.api('POST', `/inbox/${n.id}/snooze`); TK.toast('Напомню завтра в 9:00'); items.splice(cur, 1); draw(); } },
      current: () => items[cur] || null,
    };
    TK.watch(load);
    load();
  };
})();
