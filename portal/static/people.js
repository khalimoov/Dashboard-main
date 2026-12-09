/* Сотрудники учреждений — общий список и карточка сотрудника (portal/people.py, /people/api/*; оформление — staff-card.css).
   Подключается в портале (/people/), «TO DO», «Mercury», «Athena»; карточка выезжает справа, со страницы не уходим.
     PSPeople.mount(el, {tab})  — список с поиском в элементе el; щелчок — карточка (tab — вкладка по умолчанию)
     PSPeople.open(key, {tab})  — карточка сотрудника: техника («Athena»), заявки («TO DO»), полномочия («Mercury»),
                                  учётка AD; вкладки — только разделов, открытых человеку.
   Элемент с data-psp-mount="<вкладка>" подключается сам; ?open=<ключ> в адресе открывает карточку. */
(() => {
  'use strict';
  if (window.PSPeople) return;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  async function api(url) {
    const r = await fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json' } });
    let d = null; try { d = await r.json(); } catch (e) { /* не JSON */ }
    if (!r.ok || !d) throw new Error((d && d.error) || ('Ошибка ' + r.status));
    return d;
  }
  // телефон из AD (telephoneNumber) — всегда виден: нет номера — так и написано
  const phoneHtml = ph => ph ? `<span class="psp-ph">тел. ${esc(ph)}</span>` : '<span class="psp-ph none">телефон отсутствует</span>';
  const APPS = { a: 'Учёт', z: 'Заявки', t: 'TO DO' };
  /* увольнение (portal/offboard.py): заявка заведена — красная плашка со ссылкой; нет — кнопка «Уволить…» */
  /* перевод (portal/transfer.py): заявка заведена — плашка со ссылкой; нет — кнопка «Перевести…» (только в «TO DO») */
  const inTasks = () => location.pathname.startsWith('/tasks');
  const trBar = t => t && t.case
    ? `<a class="psp-ob psp-tr" href="${esc(t.case.url)}"><b>Перевод не оформлен</b> — заявка ${esc(t.case.ident)}: учётка AD, техника, полномочия ›</a>` : '';
  const obBar = (o, t) => !o || !o.eid ? '' : !o.case && !inTasks() ? '' : o.case
    ? `<a class="psp-ob" href="${esc(o.case.url)}"><b>Увольнение не оформлено</b> — заявка ${esc(o.case.ident)}: техника, полномочия, учётка AD ›</a>`
    : `<div class="psp-ob-start">${o.left ? `<span class="psp-ob-left">Уволен: ${esc(o.left)}</span>` : ''}
        ${!(t && t.case) && !o.left && window.TK && TK.createTransfer ? '<button type="button" class="psp-ob-btn psp-tr-btn" data-tr-start title="Завести заявку «Перевод» в «TO DO»: учётку AD — в папку нового отдела, технику — с ним или на склад, полномочия — пересмотреть">Перевести…</button>' : ''}
        <button type="button" class="psp-ob-btn" data-ob-start title="Завести заявку «Увольнение» в «TO DO»: переоформить технику, удалить полномочия, отключить учётку">Уволить…</button></div>`;
  /* история переводов «откуда → куда» (core.employee_moves): по заявке, в «AD»/домене или вручную */
  const SRC = { transfer: 'по заявке', ad: 'по данным AD', manual: 'вручную' };
  const place = x => [x.department || x.subdivision, x.position].filter(Boolean).join(' · ') || '—';
  const movesHtml = list => list.length ? `<ul class="psp-l psp-mv">${list.map(m => `<li>
      <span class="psp-mv-d">${esc(new Date(m.at).toLocaleDateString('ru-RU'))}</span>
      <span class="psp-mv-a">${esc(place(m.from))}</span> <span class="psp-mv-ar" aria-label="→">→</span> <b>${esc(place(m.to))}</b>
      <small>${esc(SRC[m.source] || '')}${m.case ? ` <a href="/tasks/issue/${esc(m.case)}">${esc(m.case)}</a>` : ''}${m.who ? ' · ' + esc(m.who) : ''}${m.from.subdivision !== m.to.subdivision && m.to.subdivision ? ' · подразделение: ' + esc(m.from.subdivision || '—') + ' → ' + esc(m.to.subdivision) : ''}</small></li>`).join('')}</ul>`
    : '<div class="psp-empty">Переводов не было</div>';
  async function obStart(o, p, btn) {
    const reason = prompt(`Уволить ${p.name}?\n\nБудет заведена заявка «Увольнение» в «TO DO»: технику переоформить или сдать на склад, полномочия — удалить, учётку AD — отключить.\n\nПричина (необязательно):`, 'Уволился');
    if (reason === null) return;
    btn.disabled = true;
    try {
      const r = await fetch('/tasks/api/offboard', { method: 'POST', credentials: 'same-origin',
        headers: { 'Content-Type': 'application/json', Accept: 'application/json' }, body: JSON.stringify({ employee_id: o.eid, reason }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || ('Ошибка ' + r.status));
      if (window.TK && TK.peek && location.pathname.startsWith('/tasks')) { close(); TK.peek(d.ident); }
      else location.href = '/tasks/issue/' + encodeURIComponent(d.ident);
    } catch (e) { alert(e.message); btn.disabled = false; }
  }
  const ICO = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">';

  // ------------------------------------------------------------------ список
  // Слева — учреждения пользователя (сколько в каждом; при поиске — сколько нашлось), справа — сотрудники выбранного
  // в своей панели с прокруткой. «Все учреждения» — списком с заголовком каждого. Выбор запоминается в браузере.
  const ORG_KEY = 'psp-org';
  const getOrg = () => { try { return localStorage.getItem(ORG_KEY); } catch (e) { return null; } };
  const putOrg = v => { try { localStorage.setItem(ORG_KEY, v); } catch (e) { /* без хранилища — не запоминаем */ } };
  function mount(el, opt = {}) {
    el.classList.add('psp');
    el.innerHTML = `<div class="psp-wrap">
        <nav class="psp-orgs" aria-label="Учреждения" hidden></nav>
        <div class="psp-pane">
          <div class="psp-bar">${ICO}<circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
            <input type="search" class="psp-q" placeholder="Ф.И.О., логин, отдел, телефон, инв. номер, IP…" aria-label="Найти сотрудника" autocomplete="off">
            <span class="psp-n" aria-live="polite"></span></div>
          <div class="psp-list" role="list"><div class="psp-empty">Загрузка…</div></div>
        </div></div>`;
    const q = el.querySelector('.psp-q'), list = el.querySelector('.psp-list'), n = el.querySelector('.psp-n');
    const nav = el.querySelector('.psp-orgs');
    let seq = 0, timer = 0, shown = 0, lastOrg = null, orgs = [];
    let org = getOrg();           // '' — все, '<id>' — одно, null — ещё не выбирали (сервер подставит своё)
    const PAGE = 80;
    const row = p => `<button type="button" class="psp-row" data-key="${esc(p.key)}" role="listitem">
            <span class="psp-av" aria-hidden="true">${esc(initials(p.name))}</span>
            <span class="psp-main"><b>${esc(p.name)}</b><small>${esc([p.position, p.department].filter(Boolean).join(' · ') || '—')}</small></span>
            <span class="psp-meta">${[p.place && 'каб. ' + esc(p.place), phoneHtml(p.phone)].filter(Boolean).join(' · ')}</span>
            <span class="psp-badges">${p.in_ad === false ? '<span class="psp-b" title="Нет учётной записи AD: заведён вручную или уже нет в папке AD учреждения">без AD</span>' : ''}${p.items ? `<span class="psp-b" title="Закреплённая техника">техника ${p.items}</span>` : ''}${p.login ? `<code>${esc(p.login)}</code>` : ''}</span>
          </button>`;
    // «Все учреждения» — перед первым сотрудником каждого учреждения его название
    const rows = people => people.map(p => {
      const head = org === '' && orgs.length > 1 && p.org_id !== lastOrg
        ? `<div class="psp-grp" role="presentation">${esc(p.org || 'Без учреждения')}<span>${(orgs.find(o => o.id === p.org_id) || {}).n || ''}</span></div>` : '';
      lastOrg = p.org_id;
      return head + row(p);
    }).join('');
    // «+ Добавить сотрудника» — только на странице портала (data-psp-add): окно — people.html
    const addBtn = el.dataset.pspAdd ? '<button type="button" class="psp-addbtn" data-psp-add-open title="Сотрудник без учётки AD (рация, телефон) — сразу во всех разделах">+ Добавить сотрудника</button>' : '';
    const drawOrgs = () => {
      nav.hidden = orgs.length < 2;
      el.classList.toggle('psp-one', orgs.length < 2);
      const barBtn = el.querySelector('.psp-bar .psp-addbtn');
      if (nav.hidden) { if (addBtn && !barBtn) el.querySelector('.psp-bar').insertAdjacentHTML('beforeend', addBtn); return; }
      if (barBtn) barBtn.remove();
      const all = orgs.reduce((s, o) => s + o.n, 0), searching = !!q.value.trim();
      const btn = (id, name, c) => `<button type="button" class="psp-org" data-org="${id}" aria-pressed="${String(id) === org}"${searching && !c ? ' data-zero' : ''}>
          <span>${esc(name)}</span><b>${c}</b></button>`;
      nav.innerHTML = `<div class="psp-orgs-h">Учреждения</div>${btn('', 'Все учреждения', all)}${orgs.map(o => btn(o.id, o.name, o.n)).join('')}${addBtn}`;
    };
    // панель списка — на высоту окна, прокручивается сама (на телефоне — вся страница)
    const fit = () => {
      if (innerWidth <= 760) { list.style.maxHeight = nav.style.maxHeight = ''; return; }
      const h = Math.max(320, innerHeight - list.getBoundingClientRect().top - 20);
      list.style.maxHeight = h + 'px';
      nav.style.maxHeight = (h + list.getBoundingClientRect().top - nav.getBoundingClientRect().top) + 'px';
    };
    // more — дописать следующую страницу к уже показанным («Показать ещё»), иначе — список заново
    const load = async (more = false) => {
      const my = ++seq;
      const btn = list.querySelector('.psp-more');
      if (more && btn) { btn.disabled = true; btn.textContent = 'Загрузка…'; }
      try {
        const d = await api('/people/api/search?q=' + encodeURIComponent(q.value.trim())
          + '&org=' + encodeURIComponent(org == null ? 'auto' : org) + '&offset=' + (more ? shown : 0) + '&limit=' + PAGE);
        if (my !== seq) return;
        if (org == null) org = d.org == null ? '' : String(d.org);
        orgs = d.orgs || [];
        if (org !== '' && !orgs.some(o => String(o.id) === org)) { org = ''; return load(); }  // учреждение закрыли
        drawOrgs();
        if (!more) { shown = 0; lastOrg = null; list.innerHTML = ''; list.scrollTop = 0; }
        if (btn) btn.remove();
        shown += d.people.length;
        const total = d.total == null ? shown : d.total;
        n.textContent = total ? (shown < total ? `показано ${shown} из ${total}` : total + ' чел.') : '';
        if (!total) {
          const found = orgs.reduce((s, o) => s + o.n, 0);
          list.innerHTML = `<div class="psp-empty">${!q.value.trim() ? (org === '' ? 'Сотрудников пока нет — их загружает «Active Directory» → «Загрузить сотрудников»' : 'В этом учреждении сотрудников пока нет')
            : found ? `В этом учреждении не нашлось — в других найдено ${found}: <button type="button" class="psp-link" data-org="">показать все</button>` : 'Никого не нашлось'}</div>`;
          fit();
          return;
        }
        list.insertAdjacentHTML('beforeend', rows(d.people));
        if (shown < total && d.people.length) {
          list.insertAdjacentHTML('beforeend', `<button type="button" class="btn psp-more">Показать ещё ${Math.min(PAGE, total - shown)} (осталось ${total - shown})</button>`);
        }
        fit();
      } catch (e) {
        if (more && btn) { btn.disabled = false; btn.textContent = 'Не загрузилось — ещё раз'; }
        else list.innerHTML = `<div class="psp-empty">${esc(e.message)}</div>`;
      }
    };
    const pick = v => { org = v; putOrg(v); load(); };
    q.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(() => load(), 220); });
    nav.addEventListener('click', e => { const b = e.target.closest('[data-org]'); if (b) pick(b.dataset.org); });
    list.addEventListener('click', e => {
      if (e.target.closest('.psp-more')) { load(true); return; }
      const o = e.target.closest('[data-org]'); if (o) { pick(o.dataset.org); return; }
      const b = e.target.closest('[data-key]'); if (b) open(b.dataset.key, { tab: opt.tab });
    });
    addEventListener('resize', fit);
    load();
    return { reload: load };
  }
  const initials = n => String(n || '?').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase();

  // ------------------------------------------------------------------ карточка
  let drawer = null;
  function close() {
    if (!drawer) return;
    drawer.remove(); drawer = null;
    document.removeEventListener('keydown', onKey, true);
    if (new URLSearchParams(location.search).get('open')) history.replaceState(null, '', location.pathname);
  }
  function onKey(e) { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } }

  async function open(key, opt = {}) {
    close();
    drawer = document.createElement('div');
    drawer.className = 'psp-drawer';
    drawer.innerHTML = `<div class="psp-back"></div><aside class="psp-card" role="dialog" aria-modal="true" aria-label="Сотрудник">
      <div class="psp-loading">Загрузка…</div></aside>`;
    document.body.appendChild(drawer);
    document.addEventListener('keydown', onKey, true);
    drawer.querySelector('.psp-back').onclick = close;
    const card = drawer.querySelector('.psp-card');
    let d;
    try { d = await api('/people/api/card?key=' + encodeURIComponent(key)); }
    catch (e) { card.innerHTML = `<div class="psp-h"><b>Сотрудник</b><button type="button" class="psp-x" aria-label="Закрыть">✕</button></div><div class="psp-empty">${esc(e.message)}</div>`; card.querySelector('.psp-x').onclick = close; return; }
    const p = d.person, r = d.rights, t = d.tabs;
    const tabs = [];
    if (r.asset) tabs.push(['items', 'Техника', (t.items || []).length]);
    if (r.tasks) tabs.push(['tasks', 'Заявки', (t.tasks || []).filter(x => !x.closed).length || '']);
    if (r.zayavki) tabs.push(['rights', 'Полномочия', ((t.rights || {}).rights || []).length || '']);
    if (r.adm) tabs.push(['ad', 'Учётка AD', '']);
    if ((d.moves || []).length) tabs.push(['moves', 'Переводы', d.moves.length]);
    let cur = tabs.some(x => x[0] === opt.tab) ? opt.tab : (tabs[0] || [''])[0];
    card.innerHTML = `<div class="psp-h"><span class="psp-av lg" aria-hidden="true">${esc(initials(p.name))}</span>
        <div class="psp-who"><b>${esc(p.name)}</b>${p.in_ad === false ? ' <span class="psp-b" title="Нет учётной записи AD: заведён вручную или уже нет в папке AD учреждения">без AD</span>' : ''}<small>${esc([p.position, p.department, p.org].filter(Boolean).join(' · '))}</small>
          <small class="psp-line">${[p.login && `<code>${esc(p.login)}</code>`, p.place && 'каб. ' + esc(p.place), phoneHtml(p.phone),
            p.email && `<a href="mailto:${esc(p.email)}">${esc(p.email)}</a>`].filter(Boolean).join(' · ')}</small></div>
        <button type="button" class="psp-x" aria-label="Закрыть — Esc">✕</button></div>
      ${trBar(d.transfer)}${obBar(d.offboard, d.transfer)}
      <nav class="psp-tabs" role="tablist">${tabs.map(([k, label, c]) => `<button type="button" role="tab" data-tab="${k}">${label}${c !== '' ? ` <span>${c}</span>` : ''}</button>`).join('')}</nav>
      <div class="psp-body"></div>`;
    card.querySelector('.psp-x').onclick = close;
    const obBtn = card.querySelector('[data-ob-start]');
    if (obBtn) obBtn.onclick = () => obStart(d.offboard, p, obBtn);
    const trBtn = card.querySelector('[data-tr-start]');
    if (trBtn) trBtn.onclick = () => { const eid = d.offboard.eid; close(); TK.createTransfer({ employee_id: eid, name: p.name }); };
    const body = card.querySelector('.psp-body');
    const show = k => {
      cur = k;
      card.querySelectorAll('[data-tab]').forEach(b => b.setAttribute('aria-selected', b.dataset.tab === k));
      body.innerHTML = k === 'items' ? items(t.items || []) : k === 'tasks' ? tasks(t.tasks || []) : k === 'rights' ? rights(t.rights || {})
        : k === 'moves' ? movesHtml(d.moves || [])
        : k === 'ad' ? '<div class="psp-empty">Проверяю в AD…</div>' : '<div class="psp-empty">Разделы с данными о сотрудниках вам не открыты</div>';
      if (k === 'ad') ad(body, p);
    };
    card.querySelector('.psp-tabs').addEventListener('click', e => { const b = e.target.closest('[data-tab]'); if (b) show(b.dataset.tab); });
    show(cur);
    card.querySelector('.psp-x').focus();
  }

  const items = list => list.length ? `<table class="psp-t"><thead><tr><th>Инв. номер</th><th>Что</th><th>Где</th></tr></thead><tbody>${list.map(x => `<tr>
      <td><a href="${esc(x.url)}"><b>${esc(x.inv || 'без номера')}</b></a><small>${esc(x.registry)}</small></td>
      <td>${esc(x.category || x.type)}<small>${esc([x.model, x.category && x.type !== x.category ? x.type : ''].filter(Boolean).join(' · '))}</small></td>
      <td>${esc(x.place || '—')}<small>${esc([x.ip && 'IP ' + x.ip, x.status !== 'В эксплуатации' ? x.status : ''].filter(Boolean).join(' · '))}</small></td></tr>`).join('')}</tbody></table>`
    : '<div class="psp-empty">За сотрудником в «Athena» ничего не закреплено</div>';

  const tasks = list => list.length ? `<ul class="psp-l">${list.map(x => `<li class="${x.closed ? 'closed' : ''}">
      <a href="${esc(x.url)}"><code>${esc(x.ident)}</code> ${esc(x.title)}</a><small>${esc(x.kind === 'request' ? 'заявка' : 'задача')} · ${esc(x.state)} · ${esc(x.date.split('-').reverse().join('.'))}</small></li>`).join('')}</ul>`
    : '<div class="psp-empty">В «TO DO» заявок на сотрудника нет</div>';

  function rights(d) {
    if (d.error) return `<div class="psp-empty">«Mercury»: ${esc(d.error)}</div>`;
    if (!d.found) return '<div class="psp-empty">В «Mercury» сотрудник не найден</div>';
    const rs = d.rights || [], rq = d.requests || [];
    return `${d.url ? `<p class="psp-go"><a href="${esc(d.url)}">Открыть в «Mercury» ↗</a></p>` : ''}
      <h4>Действующие полномочия</h4>${rs.length ? `<ul class="psp-l">${rs.map(x => `<li><b>${esc([x.system, x.resource].filter(Boolean).join(' → '))}</b>${x.permission ? ` <span class="psp-b">${esc(x.permission)}</span>` : ''}<small>${esc(x.stateName)}${x.requestDate ? ' · по заявке от ' + esc(x.requestDate.split('-').reverse().join('.')) : ''}</small></li>`).join('')}</ul>` : '<div class="psp-empty">нет</div>'}
      <h4>Заявки</h4>${rq.length ? `<ul class="psp-l">${rq.map(x => `<li><a href="${esc(x.url)}">${esc(x.date.split('-').reverse().join('.'))}${x.number ? ' № ' + esc(x.number) : ''} — ${esc(x.kindName)}${x.action === 'revoke' ? ' · ' + esc(x.actionName) : ''}</a><small>${esc(x.label || x.resources.map(y => [y.system, y.name].filter(Boolean).join(': ')).join('; '))} · ${esc(x.statusName)}</small></li>`).join('')}</ul>` : '<div class="psp-empty">нет</div>'}`;
  }

  async function ad(box, p) {
    if (!p.guid) { box.innerHTML = '<div class="psp-empty">У сотрудника нет учётной записи AD (заведён вручную)</div>'; return; }
    try {
      const u = (await api('/adm/api/user/' + encodeURIComponent(p.guid))).user;
      const tags = [u.disabled ? '<span class="psp-tag bad">отключена</span>' : '<span class="psp-tag ok">включена</span>'];
      if (u.locked) tags.push('<span class="psp-tag warn">заблокирована</span>');
      if (u.must_change) tags.push('<span class="psp-tag">сменить пароль при входе</span>');
      else if (u.pw_expires) {
        const days = Math.floor((new Date(u.pw_expires) - new Date()) / 864e5);
        tags.push(days < 0 ? '<span class="psp-tag warn">пароль истёк</span>' : `<span class="psp-tag${days <= 5 ? ' warn' : ''}">пароль ещё ${days} дн.</span>`);
      }
      box.innerHTML = `<p><code>${esc(u.login)}</code> <small class="psp-muted">${esc(u.path || '')}</small></p><p>${tags.join(' ')}</p>
        <p class="psp-go"><a href="/adm/#user/${esc(p.guid)}">Открыть в «AD» ↗</a> — сброс пароля, разблокировка, перевод</p>`;
    } catch (e) { box.innerHTML = `<div class="psp-empty">AD: ${esc(e.message)}</div>`; }
  }

  window.PSPeople = { mount, open, close };
  const boot = () => {
    document.querySelectorAll('[data-psp-mount]').forEach(el => mount(el, { tab: el.dataset.pspMount || undefined }));
    const k = new URLSearchParams(location.search).get('open');
    if (k && document.querySelector('[data-psp-mount]')) open(k, {});
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot); else boot();
})();
