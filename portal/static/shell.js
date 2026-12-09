/* Шапка портала (portal/templates/_shell_top.html) — во всех приложениях: меню человека и чат на любой странице:
   счётчик непрочитанного на вкладке «Чат», звук и уведомление Windows о новом сообщении. В самом чате всё это
   делает chat.js (счётчик — через window.psChatCount).

   Как узнаём о новом: /chat/api/unread отдаёт счётчик, самое новое непрочитанное и адрес доставки (events.py);
   по доставке приходит «есть новое» — сразу спрашиваем /chat/api/unread. Доставка недоступна или молчит
   (антивирус держит поток) — спрашиваем сами: раз в 8 с, в фоне — раз в 15 с.
   Звенит один раз на сообщение, сколько бы вкладок портала ни было открыто: номер последнего «прозвеневшего»
   сообщения — в localStorage 'chat.seen' (его же пишет chat.js). */
(() => {
  const btn = document.getElementById('psMe'), menu = document.getElementById('psMenu');
  if (btn && menu) {
    const open = on => { menu.hidden = !on; btn.setAttribute('aria-expanded', on ? 'true' : 'false'); };
    btn.addEventListener('click', e => { e.stopPropagation(); open(menu.hidden); });
    document.addEventListener('click', e => { if (!menu.hidden && !menu.contains(e.target)) open(false); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && !menu.hidden) { open(false); btn.focus(); } });
  }
  findBox();
  bell();
  const tabs = document.querySelector('.ps-tabs');
  if (tabs) {
    const over = () => tabs.scrollWidth > tabs.clientWidth + 2;
    const fit = () => {  // сначала — плотнее, не помогло — только значки
      tabs.classList.remove('snug', 'tight');
      if (over()) tabs.classList.add('snug');
      if (over()) tabs.classList.add('tight');
    };
    fit(); window.addEventListener('resize', fit);
  }
  const cnt = document.getElementById('psChatCnt');
  // счётчик — на вкладке «Чат» в шапке и на плитке «Чат» главного экрана
  window.psChatCount = n => {
    if (cnt) { cnt.hidden = !n; cnt.textContent = n > 99 ? '99+' : String(n || ''); }
    window.psTileCount('chat', n, psPlural(n, 'новое сообщение', 'новых сообщения', 'новых сообщений'));
  };
  tasksWatch();
  if (!cnt || document.getElementById('chatApp')) return;  // в самом чате — своя доставка

  // ---- звук и уведомление
  const store = { get: k => { try { return localStorage.getItem(k); } catch (e) { return null; } },
                  set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* без запоминания */ } } };
  const FRESH = 5 * 60000;  // старше — без звука: портал открыли после перерыва, о старом звенеть незачем
  let actx = null;
  function audio() {
    try { actx = actx || new (window.AudioContext || window.webkitAudioContext)(); if (actx.state === 'suspended') actx.resume().catch(() => {}); }
    catch (e) { actx = null; }
    return actx;
  }
  // браузер разрешает звук странице только после щелчка или клавиши в ней
  document.addEventListener('pointerdown', audio, { once: true, capture: true });
  document.addEventListener('keydown', audio, { once: true, capture: true });
  document.addEventListener('click', () => {  // разрешение на уведомления Windows — по первому щелчку (только https или по политике)
    if (window.Notification && window.isSecureContext && Notification.permission === 'default') Notification.requestPermission().catch(() => {});
  }, { once: true });
  function beep() {
    const a = audio();
    if (!a || a.state !== 'running') return false;
    [[880, 0], [1320, 0.12]].forEach(([f, t]) => {
      const o = a.createOscillator(), g = a.createGain(), at = a.currentTime + t;
      o.frequency.value = f; o.type = 'sine'; g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(0.18, at + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, at + 0.18);
      o.connect(g).connect(a.destination); o.start(at); o.stop(at + 0.2);
    });
    return true;
  }
  function ding(m, device) {
    if (m.id <= (+store.get('chat.seen') || 0)) return;  // уже прозвенело — в другой вкладке или в самом чате
    store.set('chat.seen', String(m.id));
    if (device || Date.now() - Date.parse(m.at) > FRESH) return;  // device: звенит программа уведомлений Windows
    const soundOn = store.get('chat.sound') !== 'off';
    const played = soundOn && beep();
    if (window.Notification && window.isSecureContext && Notification.permission === 'granted') {
      try {
        const text = m.b || (m.f ? '📎 ' + m.f : 'Новое сообщение');
        // свой сигнал не прозвучал (на странице ещё ничего не нажимали) — пусть звучит уведомление Windows
        const n = new Notification(m.k === 'dm' ? m.a : m.t, { body: m.k === 'dm' ? text : `${m.a}: ${text}`, tag: 'chat-' + m.c,
                                                             silent: played || !soundOn });
        n.onclick = () => { window.focus(); location.href = '/chat/#c' + m.c; n.close(); };
      } catch (e) { /* без уведомления */ }
    }
  }

  // ---- доставка
  let es = null, esOk = false, beatAt = 0, timer = null, nextAt = 0, retryAt = 0, soon = null;
  const live = () => esOk && Date.now() - beatAt < 40000;
  const beat = () => { beatAt = Date.now(); };
  async function check() {
    try {
      const r = await fetch('/chat/api/unread', { cache: 'no-store', credentials: 'same-origin' });
      if (!r.ok) return;
      const d = await r.json();
      window.psChatCount(d.n || 0);
      if (d.last) ding(d.last, d.device);
      if (d.events && !es && window.EventSource && Date.now() > retryAt) connect(d.events);
    } catch (e) { /* нет связи — в следующий раз */ }
  }
  function schedule() {
    clearTimeout(timer);
    const ms = live() ? 60000 : (document.hidden ? 15000 : 8000);
    nextAt = Date.now() + ms;
    timer = setTimeout(async () => { await check(); schedule(); }, ms);
  }
  function connect(url) {
    try { es = new EventSource(url, { withCredentials: true }); } catch (e) { es = null; retryAt = Date.now() + 60000; return; }
    es.addEventListener('hello', () => { esOk = true; beat(); schedule(); });
    es.addEventListener('ping', beat);
    es.addEventListener('presence', beat);
    es.addEventListener('chat', () => { beat(); clearTimeout(soon); soon = setTimeout(check, 300); });
    es.onerror = () => {
      esOk = false;
      if (es && es.readyState === EventSource.CLOSED) { es = null; retryAt = Date.now() + 60000; }  // отказ — через минуту снова
    };
  }
  // доставка замолчала — не ждать минуту до следующей проверки
  setInterval(() => { if (!live() && nextAt - Date.now() > 16000) schedule(); }, 5000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && !live()) check(); });
  // счётчик и звук — общие для вкладок: прочитали в чате — обновить и здесь
  window.addEventListener('storage', e => { if (e.key === 'chat.seen' && !document.hidden) check(); });
  check().then(schedule);
})();

/* ---------------------------------------------------------------- непрочитанное на плитках главного экрана
   Плитка, где есть новое (чат, «TO DO»), выделяется целиком: цветная рамка и плашка «3 новых сообщения» на углу
   — маленький кружок на большой плитке не замечали. Любая раскладка: .k-<ключ>. */
// psPlural, не plural: функция глобальная, а shell.js грузится последним — одноимённая у приложения (план Athena)
// подменялась этой, с числом внутри («1 1 единица»)
function psPlural(n, one, few, many) {
  const a = Math.abs(n) % 100, b = a % 10;
  return n + ' ' + (a > 10 && a < 20 ? many : b === 1 ? one : b >= 2 && b <= 4 ? few : many);
}
window.psTileCount = (key, n, text) => {
  document.querySelectorAll(`.launch-sec a.k-${key}`).forEach(a => {
    // «Значки»: кружок с числом в углу значка (полный текст — подсказкой), чтобы не закрывать названия соседних
    const icon = a.classList.contains('app-icon') && a.querySelector('.gico');
    let t = a.querySelector('.tile-new');
    a.classList.toggle('has-new', !!n);
    if (!n) { if (t) t.remove(); a.removeAttribute('title'); return; }
    if (!t) {
      t = document.createElement('span'); t.className = 'tile-new';
      if (icon) icon.appendChild(t); else a.insertBefore(t, a.querySelector(':scope > .go'));
    }
    // значки, широкие карточки и строки списка — только число (текст теснил бы название); плитки — текстом внизу
    const short = icon || a.classList.contains('wide-card') || a.classList.contains('list-row');
    t.textContent = short ? (n > 99 ? '99+' : String(n)) : text;
    a.title = text;
  });
};

/* ---------------------------------------------------------------- «TO DO»: «Входящие» как у чата
   Счётчик на вкладке «TO DO» и на плитке, звук и уведомление Windows о новом (назначили, упомянули, комментарий…).
   Опрос /tasks/api/count раз в 30 с (в фоне — раз в минуту). Звенит один раз на уведомление для всех вкладок:
   номер последнего — в localStorage 'tasks.seen'. Звук — тот же переключатель, что у чата ('chat.sound'). */
function tasksWatch() {
  const tab = document.querySelector('.ps-tab[href^="/tasks"]');
  if (!tab) return;
  const cnt = document.getElementById('psTasksCnt');
  const store = { get: k => { try { return localStorage.getItem(k); } catch (e) { return null; } },
                  set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* без запоминания */ } } };
  let actx = null;
  const wake = () => { try { actx = actx || new (window.AudioContext || window.webkitAudioContext)(); if (actx.state === 'suspended') actx.resume().catch(() => {}); } catch (e) { actx = null; } };
  document.addEventListener('pointerdown', wake, { once: true, capture: true });
  document.addEventListener('keydown', wake, { once: true, capture: true });
  function beep() {
    if (!actx || actx.state !== 'running' || store.get('chat.sound') === 'off') return false;
    [[660, 0], [990, 0.14]].forEach(([f, t]) => {
      const o = actx.createOscillator(), g = actx.createGain(), at = actx.currentTime + t;
      o.frequency.value = f; o.type = 'triangle'; g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(0.16, at + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, at + 0.22);
      o.connect(g).connect(actx.destination); o.start(at); o.stop(at + 0.25);
    });
    return true;
  }
  function ding(m) {
    const seen = +store.get('tasks.seen') || 0;
    if (m.id <= seen) return;
    store.set('tasks.seen', String(m.id));
    if (!seen || Date.now() - Date.parse(m.at) > 5 * 60000) return;  // первый раз или старое — без звука
    const played = beep();
    if (window.Notification && window.isSecureContext && Notification.permission === 'granted') {
      try {
        const n = new Notification('TO DO: ' + m.title, { body: m.body, tag: 'tasks-' + m.id, silent: played });
        n.onclick = () => { window.focus(); location.href = m.url; n.close(); };
      } catch (e) { /* без уведомления */ }
    }
  }
  async function check() {
    try {
      const r = await fetch('/tasks/api/count', { cache: 'no-store', credentials: 'same-origin', headers: { Accept: 'application/json' } });
      if (!r.ok) return;
      const d = await r.json(), n = d.inbox || 0;
      if (cnt) { cnt.hidden = !n; cnt.textContent = n > 99 ? '99+' : String(n); cnt.title = 'Непрочитанное во «Входящих»'; }
      window.psTileCount('tasks', n, psPlural(n, 'новое во «Входящих»', 'новых во «Входящих»', 'новых во «Входящих»'));
      if (d.last) ding(d.last);
    } catch (e) { /* нет связи — в следующий раз */ }
  }
  check();
  setInterval(() => { if (!document.hidden) check(); }, 30000);
  setInterval(() => { if (document.hidden) check(); }, 60000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
  window.psTasksCheck = check;  // «TO DO» отметил прочитанным — обновить сразу
}

/* ---------------------------------------------------------------- колокольчик: системные уведомления
   (portal/notices.py, /notices/api): резервные копии, сбои загрузки из AD — только тем, кому они нужны.
   Счётчик — непросмотренные: открыл колокольчик или нажал уведомление — счётчик гаснет, а само уведомление
   остаётся в списке серым, пока не решено (просмотренное помнит браузер по id; новое состояние — новый id). */
function bell() {
  const box = document.getElementById('psBell');
  if (!box) return;
  const btn = document.getElementById('psBellBtn'), menu = document.getElementById('psBellMenu'),
        list = document.getElementById('psBellList'), cnt = document.getElementById('psBellCnt');
  const KEY = 'notices.seen';
  const seen = () => { try { return JSON.parse(localStorage.getItem(KEY) || '[]'); } catch (e) { return []; } };
  const save = ids => { try { localStorage.setItem(KEY, JSON.stringify(ids)); } catch (e) { /* без запоминания */ } };
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  let items = [];
  function draw() {
    const s = seen(), fresh = items.filter(it => !s.includes(it.id)).length;
    box.hidden = !items.length;
    cnt.hidden = !fresh; cnt.textContent = String(fresh);
    list.innerHTML = items.length ? items.map(it => `<a role="menuitem" href="${esc(it.url)}" data-id="${esc(it.id)}"${s.includes(it.id) ? ' class="seen"' : ''}><i></i><span>${esc(it.text)}</span></a>`).join('')
                                  : '<div class="ps-empty">Новых уведомлений нет</div>';
  }
  function markAll() { save(items.map(it => it.id)); draw(); }  // только текущие: старые id не копятся
  const open = on => { menu.hidden = !on; btn.setAttribute('aria-expanded', on ? 'true' : 'false'); if (on) setTimeout(markAll, 1500); };
  btn.addEventListener('click', e => { e.stopPropagation(); open(menu.hidden); });
  document.addEventListener('click', e => { if (!menu.hidden && !box.contains(e.target)) open(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !menu.hidden) { open(false); btn.focus(); } });
  list.addEventListener('click', e => { const a = e.target.closest('a[data-id]'); if (a) save([...new Set([...seen(), a.dataset.id])]); });
  async function load() {
    try {
      const r = await fetch('/notices/api', { cache: 'no-store', credentials: 'same-origin' });
      if (!r.ok) return;
      items = (await r.json()).items || [];
      draw();
    } catch (e) { /* нет связи — в следующий раз */ }
  }
  load();
  setInterval(() => { if (!document.hidden) load(); }, 5 * 60000);
}

/* ---------------------------------------------------------------- общий поиск: Ctrl+K (или кнопка в шапке)
   Спрашивает одновременно портал (/search/api: разделы, сотрудники, база знаний, новости, ссылки) и приложения,
   открытые человеку (вкладки в шапке): «Athena» — технику (/asset/api/search), «Заявки» — заявки и сотрудников
   (/zayavki/api/search). Что пришло раньше — показывается сразу. ↑ ↓ — выбор, Enter — открыть,
   Ctrl+Enter — в новой вкладке, Esc — закрыть. Без запроса — недавно открытое из поиска (в этом браузере). */
function findBox() {
  const btn = document.getElementById('psFind');
  if (!btn || window.psFindReady) return;
  window.psFindReady = true;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const store = { get: k => { try { return JSON.parse(localStorage.getItem(k) || 'null'); } catch (e) { return null; } },
                  set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* без запоминания */ } } };
  const has = p => !!document.querySelector(`.ps-tab[href^="${p}"]`);
  const SOURCES = [{ url: '/search/api', order: ['go', 'people', 'kb', 'news', 'links'] }];
  if (has('/asset')) SOURCES.push({ url: '/asset/api/search', group: { key: 'asset', title: 'Техника — «Athena»' } });
  if (has('/zayavki')) SOURCES.push({ url: '/zayavki/api/search' });
  // «TO DO»: задачи и проекты (сотрудников ищет сам портал); группы — с приставкой tk_, чтобы не совпасть с портальными
  if (has('/tasks')) SOURCES.push({ url: '/tasks/api/search', prefix: 'tk', only: { tasks: 'Задачи — «TO DO»', projects: 'Проекты — «TO DO»' } });
  const ORDER = ['go', 'cmd', 'staff', 'tk_tasks', 'people', 'asset', 'zreq', 'tk_projects', 'kb', 'zper', 'news', 'links'];
  const ICON = {
    go: '<path d="M9 6l6 6-6 6"/>',
    kb: '<path d="M12 6.5C10 4.8 7.3 4.3 4 4.5v13c3.3-.2 6 .3 8 2 2-1.7 4.7-2.2 8-2v-13c-3.3-.2-6 .3-8 2z"/><path d="M12 6.5v13"/>',
    news: '<path d="M4 5h13v14H6a2 2 0 0 1-2-2z"/><path d="M17 9h3v8a2 2 0 0 1-2 2M8 9h5M8 13h5M8 16h3"/>',
    links: '<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1 1"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1-1"/>',
    asset: '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8.5 20h7M12 16v4"/>',
    zreq: '<rect x="5" y="4" width="14" height="17" rx="2.5"/><path d="M9 2.8h6v3H9zM8.8 12.6l2.2 2.2 4.3-4.4"/>',
    zper: '<circle cx="12" cy="8" r="4"/><path d="M4 21c.8-4 4-6 8-6s7.2 2 8 6"/>',
    staff: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20c.6-3.5 3.2-5.5 6.5-5.5s5.9 2 6.5 5.5M16 4.5a3.5 3.5 0 0 1 0 7M21.5 20c-.3-2.2-1.4-3.9-3-4.9"/>',
    tk_tasks: '<rect x="3.5" y="3.5" width="17" height="17" rx="3"/><path d="M7.5 12l3 3 6-6"/>',
    tk_projects: '<path d="M4 7h16v12H4zM9 7V5h6v2"/>',
    cmd: '<path d="M4 17l6-5-6-5M12 19h8"/>',
    recent: '<circle cx="12" cy="12" r="8.6"/><path d="M12 7.5V12l3 2"/>',
  };
  const svg = k => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON[k] || ICON.go}</svg>`;

  const box = document.createElement('div');
  box.className = 'ps-find'; box.hidden = true;
  box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true'); box.setAttribute('aria-label', 'Поиск по порталу');
  box.innerHTML = `<div class="ps-find-in">
      <div class="ps-find-q">${svg('go').replace(ICON.go, '<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/>')}
        <input type="search" id="psFindQ" placeholder="Сотрудник, инв. номер, IP, статья, заявка, раздел…" autocomplete="off" spellcheck="false"
               role="combobox" aria-expanded="true" aria-controls="psFindList" aria-autocomplete="list">
        <span class="ps-find-wait" id="psFindWait" hidden></span><kbd>Esc</kbd></div>
      <div class="ps-find-list" id="psFindList" role="listbox"></div>
      <div class="ps-find-foot"><span><kbd>↑</kbd><kbd>↓</kbd> выбор</span><span><kbd>Enter</kbd> открыть</span><span><kbd>Ctrl</kbd>+<kbd>Enter</kbd> в новой вкладке</span><span class="ps-find-fill"></span><span><kbd>Ctrl</kbd>+<kbd>K</kbd> — открыть поиск с любой страницы</span></div>
    </div>`;
  document.body.appendChild(box);
  const input = box.querySelector('#psFindQ'), list = box.querySelector('#psFindList'), wait = box.querySelector('#psFindWait');
  let groups = {}, flat = [], sel = 0, timer = null, seq = 0, back = null, ctrls = [];

  function recent() { return (store.get('ps.find.recent') || []).slice(0, 8); }
  function remember(it) {
    const r = recent().filter(x => x.u !== it.u);
    r.unshift({ t: it.t, s: it.s, u: it.u, x: it.x, k: it.k });
    store.set('ps.find.recent', r.slice(0, 8));
  }
  function avatar(a) {
    return a.v ? `<img class="ps-av" src="/avatar/${+a.id}?v=${+a.v}" alt="">` : `<span class="ps-av ps-c${+a.id % 8}" aria-hidden="true">${esc(a.i)}</span>`;
  }
  function render(q) {
    const keys = Object.keys(groups).sort((a, b) => (ORDER.indexOf(a) + 99) % 99 - (ORDER.indexOf(b) + 99) % 99);
    flat = [];
    let html = '';
    if (!q) {
      const r = recent();
      if (r.length) {
        html += `<div class="ps-find-g">Недавно открывали</div>`;
        r.forEach(it => { flat.push(it); html += row(it, flat.length - 1, it.k || 'recent'); });
      } else html = '<div class="ps-find-none">Начните печатать: фамилию сотрудника, инвентарный номер или IP компьютера, слово из инструкции, номер заявки, название раздела.</div>';
    } else {
      keys.forEach(k => {
        const g = groups[k];
        if (!g.items.length) return;
        html += `<div class="ps-find-g">${esc(g.title)}</div>`;
        g.items.forEach(it => { it.k = k; flat.push(it); html += row(it, flat.length - 1, k); });
      });
      if (!flat.length) html = timer || wait.hidden === false ? '<div class="ps-find-none">Ищу…</div>' : `<div class="ps-find-none">Ничего не нашлось по «${esc(q)}»</div>`;
    }
    list.innerHTML = html;
    sel = Math.min(sel, Math.max(0, flat.length - 1));
    mark();
  }
  function row(it, i, k) {
    const ico = it.av ? avatar(it.av) : `<span class="ps-find-ico k-${esc(k)}">${svg(k)}</span>`;
    return `<a class="ps-find-it" role="option" id="psFi${i}" data-i="${i}" href="${esc(it.u)}"${it.x ? ' target="_blank" rel="noopener noreferrer"' : ''}>${ico}` +
      `<span class="ps-find-t"><b>${esc(it.t)}</b>${it.s ? `<small>${esc(it.s)}</small>` : ''}${it.snip ? `<small class="ps-find-snip">${it.snip}</small>` : ''}</span>` +
      `${it.hint ? `<em>${esc(it.hint)}</em>` : ''}${it.x ? '<em>↗</em>' : ''}</a>`;
  }
  function mark() {
    list.querySelectorAll('.ps-find-it').forEach(a => a.classList.toggle('on', +a.dataset.i === sel));
    const on = list.querySelector('.ps-find-it.on');
    input.setAttribute('aria-activedescendant', on ? on.id : '');
    if (on) on.scrollIntoView({ block: 'nearest' });
  }
  function go(i, newTab) {
    const it = flat[i];
    if (!it) return;
    if (!it.run) remember(it);
    if (it.run) { close(); it.run(); return; }  // команда страницы («TO DO»: window.psCommands)
    if (newTab || it.x) window.open(it.u, '_blank', 'noopener');
    else { close(); location.href = it.u; }
  }
  async function ask(src, q, my, signal) {
    try {
      const r = await fetch(src.url + '?q=' + encodeURIComponent(q), { credentials: 'same-origin', cache: 'no-store', signal, headers: { Accept: 'application/json' } });
      if (!r.ok || my !== seq) return;
      const d = await r.json();
      if (my !== seq) return;
      if (src.group) groups[src.group.key] = { title: src.group.title, items: d.items || [] };
      else if (src.prefix) (d.groups || []).forEach(g => { if (src.only[g.key]) groups[src.prefix + '_' + g.key] = { title: src.only[g.key], items: g.items || [] }; });
      else (d.groups || []).forEach(g => { groups[g.key] = g; });
    } catch (e) { /* приложение недоступно или запрос отменён — остальные работают */ }
    if (my === seq) render(q);
  }
  function search() {
    const q = input.value.trim();
    ctrls.forEach(c => c.abort()); ctrls = [];
    const my = ++seq;
    groups = {}; sel = 0;
    if (!q) { wait.hidden = true; render(''); return; }
    if (typeof window.psCommands === 'function') {  // команды открытой страницы — сразу, без запроса
      const low = q.toLowerCase();
      try {
        const items = window.psCommands().filter(c => (c.t + ' ' + (c.s || '')).toLowerCase().includes(low)).slice(0, 8)
          .map(c => ({ t: c.t, s: c.s || '', hint: c.k || '', run: c.run, u: '#' }));
        if (items.length) groups.cmd = { title: 'Команды', items };
      } catch (e) { /* команды страницы не обязательны */ }
    }
    wait.hidden = false;
    const jobs = SOURCES.filter(s => q.length >= 2 || !s.group && s.url === '/search/api').map(s => {
      const c = new AbortController(); ctrls.push(c);
      return ask(s, q, my, c.signal);
    });
    Promise.allSettled(jobs).then(() => { if (my === seq) { wait.hidden = true; render(q); } });
  }
  function open() {
    if (!box.hidden) { input.select(); return; }
    back = document.activeElement;
    box.hidden = false; document.documentElement.classList.add('ps-find-open');
    input.value = ''; groups = {}; sel = 0; render('');
    setTimeout(() => input.focus(), 0);
  }
  function close() {
    box.hidden = true; document.documentElement.classList.remove('ps-find-open');
    ctrls.forEach(c => c.abort()); ctrls = [];
    if (back && back.focus) back.focus();
  }
  input.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => { timer = null; search(); }, 180); });
  input.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); if (flat.length) { sel = (sel + 1) % flat.length; mark(); } }
    else if (e.key === 'ArrowUp') { e.preventDefault(); if (flat.length) { sel = (sel - 1 + flat.length) % flat.length; mark(); } }
    else if (e.key === 'Enter') {
      e.preventDefault();
      if (timer) { clearTimeout(timer); timer = null; search(); return; }  // не дождались — сначала искать
      go(sel, e.ctrlKey || e.metaKey);
    }
  });
  list.addEventListener('mousemove', e => { const a = e.target.closest('.ps-find-it'); if (a && +a.dataset.i !== sel) { sel = +a.dataset.i; mark(); } });
  list.addEventListener('click', e => {
    const a = e.target.closest('.ps-find-it'); if (!a) return;
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) { remember(flat[+a.dataset.i]); return; }
    e.preventDefault(); go(+a.dataset.i, false);
  });
  box.addEventListener('mousedown', e => { if (e.target === box) close(); });
  box.addEventListener('keydown', e => {
    if (e.key === 'Escape') { e.preventDefault(); close(); }
    else if (e.key === 'Tab') { e.preventDefault(); input.focus(); }  // фокус не уходит из окна
  });
  btn.addEventListener('click', open);
  // Ctrl+K (и Ctrl+Л — та же клавиша в русской раскладке) — с любой страницы, даже из поля ввода
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && (e.code === 'KeyK' || e.key === 'k' || e.key === 'K' || e.key === 'л' || e.key === 'Л')) {
      e.preventDefault(); e.stopPropagation(); open();
    }
  }, true);
}
