/* «AD» (/adm/): поиск по домену, карточка сотрудника или компьютера, окна действий.
   Сервер — portal/views/adm.py; права — S.rights: p — пароли, e — отключать/включать, m — переводить, s — настройки. */
(() => {
  'use strict';
  const S = JSON.parse(document.getElementById('adState').textContent);
  const R = S.rights;
  const $ = id => document.getElementById(id);
  const main = $('adMain'), dlg = $('dlg');
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const st = { flag: '', q: '', items: [], sel: null, view: 'search', ous: null, timer: 0, seq: 0,
    tree: { open: new Set(), items: {}, busy: new Set(), q: '' } };

  // ---------------------------------------------------------------- сервер
  async function get(url) {
    let r, data = {};
    try { r = await fetch(url, { cache: 'no-store' }); data = await r.json().catch(() => ({})); }
    catch (e) { throw new Error('Нет связи с сервером — проверьте сеть и повторите'); }
    if (r.status === 401) { location.reload(); throw new Error('Нужно войти'); }
    if (!r.ok) throw new Error(data.error || `Ошибка сервера (${r.status})`);
    return data;
  }
  async function post(url, body) {
    let r, data = {};
    try {
      r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
      data = await r.json().catch(() => ({}));
    } catch (e) { throw new Error('Нет связи с сервером — проверьте сеть и повторите'); }
    if (r.status === 401) { location.reload(); throw new Error('Нужно войти'); }
    if (!r.ok) throw new Error(data.error || `Ошибка сервера (${r.status})`);
    return data;
  }

  // ---------------------------------------------------------------- мелочи
  const fmt = (iso, time = true) => {
    if (!iso) return '';
    const d = new Date(iso);
    return d.toLocaleDateString('ru-RU') + (time ? ' ' + d.toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' }) : '');
  };
  const ago = iso => {
    if (!iso) return 'нет данных';
    const day = d => { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; };
    const days = Math.round((day(Date.now()) - day(iso)) / 864e5);
    return fmt(iso, false) + (days > 1 ? ` · ${days} дн. назад` : days === 1 ? ' · вчера' : ' · сегодня');
  };
  const initials = s => (s || '?').split(/\s+/).filter(Boolean).slice(0, 2).map(w => w[0]).join('').toUpperCase();
  function toast(text) {
    const t = $('toast'); t.textContent = text; t.hidden = false;
    clearTimeout(toast.t); toast.t = setTimeout(() => { t.hidden = true; }, 3500);
  }
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); return true; } catch (e) { /* не https — запасной путь */ }
    const ta = document.createElement('textarea'); ta.value = text; ta.style.cssText = 'position:fixed;opacity:0';
    (dlg.open ? dlg : document.body).appendChild(ta); ta.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    ta.remove(); return ok;
  }
  const ICON = {
    user: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="8" r="4"/><path d="M4 21c1-5 4.5-7 8-7s7 2 8 7"/></svg>',
    pc: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg>',
  };
  function chips(x) {
    const out = [];
    if (x.disabled) out.push('<span class="ad-chip off">Отключена</span>');
    else if (x.kind === 'user') out.push('<span class="ad-chip on">Включена</span>');
    else out.push('<span class="ad-chip on">Включён</span>');
    if (x.kind === 'pc' && x.disabled) out[0] = '<span class="ad-chip off">Отключён</span>';
    if (x.locked) out.push(`<span class="ad-chip warn" title="с ${esc(fmt(x.locked))}">Заблокирована</span>`);
    if (x.must_change) out.push('<span class="ad-chip info">Сменить пароль при входе</span>');
    return out.join('');
  }

  // признак «Athena»: слово в карточке AD -> учреждение (список — «Настройки»)
  const markLabel = v => { if (!v) return ''; const m = (S.marks || []).find(x => x.v.toLowerCase() === v.toLowerCase());
    return m ? `${m.v} · ${m.name}` : `${v} (нет в списке)`; };
  const markSelect = (id, cur = '') => `<select id="${id}"><option value="">— не отмечать —</option>${(S.marks || []).map(m =>
    `<option value="${esc(m.v)}" ${m.v.toLowerCase() === (cur || '').toLowerCase() ? 'selected' : ''}>${esc(m.v)} — ${esc(m.name || 'учреждение не указано')}</option>`).join('')}
    ${cur && !(S.marks || []).some(m => m.v.toLowerCase() === cur.toLowerCase()) ? `<option value="${esc(cur)}" selected disabled>${esc(cur)} (нет в списке)</option>` : ''}</select>`;

  // ---------------------------------------------------------------- поиск и список
  function renderSearch() {
    const label = { '': 'Логин, Ф.И.О. или имя компьютера', locked: 'Заблокированные — уточнить поиск', disabled: 'Отключённые — уточнить поиск',
      mustchange: 'Сменить пароль при входе — уточнить поиск', pcs: 'Имя компьютера или Ф.И.О. владельца',
      tree: 'Найти папку: «цех», «бухгалтер»…' }[st.flag];
    main.innerHTML = `
      <div class="ad-search"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="M20 20l-4-4"/></svg>
        <input type="search" id="q" placeholder="${esc(label)}" value="${esc(st.flag === 'tree' ? st.tree.q : st.q)}" autocomplete="off" spellcheck="false" aria-label="Поиск"></div>
      <div class="ad-two"><div class="ad-list" id="list" role="listbox" aria-label="Найдено"></div><section class="ad-card" id="card" aria-live="polite"></section></div>`;
    const q = $('q');
    q.addEventListener('input', () => {
      if (st.flag === 'tree') { st.tree.q = q.value; drawTree(); return; }
      st.q = q.value; clearTimeout(st.timer); st.timer = setTimeout(load, 300);
    });
    q.addEventListener('keydown', e => { if (e.key === 'Enter') { clearTimeout(st.timer); load(); } });
    q.focus();
    renderList();
    renderCard();
  }

  async function load() {
    const list = $('list'); if (!list) return;
    if (st.flag === 'tree') return drawTree();
    const q = st.q.trim();
    if (q.length < 2 && !st.flag) { st.items = []; renderList(); return; }
    const seq = ++st.seq;
    list.innerHTML = '<div class="ad-empty">Ищу в AD…</div>';
    try {
      const d = await get(`/adm/api/search?q=${encodeURIComponent(q)}&flag=${st.flag}`);
      if (seq !== st.seq) return;
      st.items = d.items; renderList();
    } catch (e) { if (seq === st.seq) list.innerHTML = `<div class="ad-empty err">${esc(e.message)}</div>`; }
  }

  function renderList() {
    const list = $('list'); if (!list) return;
    if (st.flag === 'tree') { drawTree(); return; }
    if (!st.items.length) {
      const q = st.q.trim();
      list.innerHTML = `<div class="ad-empty">${q.length < 2 && !st.flag ? 'Начните вводить логин, фамилию или имя компьютера' : 'Ничего не найдено'}</div>`;
      return;
    }
    list.innerHTML = st.items.map(x => objRow(x)).join('') + (st.items.length >= 60 ? '<div class="ad-empty">Показаны первые — уточните поиск</div>' : '');
  }
  function objRow(x, pad = 0) {
    return `
      <button type="button" class="ad-row${pad ? ' in-tree' : ''}${st.sel && st.sel.guid === x.guid ? ' sel' : ''}${x.disabled ? ' dis' : ''}" data-kind="${x.kind}" data-guid="${esc(x.guid)}" role="option"${pad ? ` style="margin-left:${pad}px;width:calc(100% - ${pad}px)"` : ''}>
        <span class="ad-ico ${x.kind}">${ICON[x.kind]}</span>
        <span class="ad-rt"><b>${esc(x.kind === 'user' ? (x.fio || x.login) : x.name)}</b>
          <small>${esc(x.kind === 'user' ? [x.login, x.title].filter(Boolean).join(' · ') : (x.fio || x.os || ''))}</small>
          ${pad ? '' : `<small class="ad-path">${esc(x.path)}</small>`}</span>
        <span class="ad-rs">${x.disabled ? '<i class="dot off" title="Отключена"></i>' : ''}${x.locked ? '<i class="dot warn" title="Заблокирована"></i>' : ''}${x.must_change ? '<i class="dot info" title="Сменить пароль при входе"></i>' : ''}</span>
      </button>`;
  }

  // ---------------------------------------------------------------- поиск по дереву AD
  // Папки раздела деревом, как при выборе папки в «+ Учётку»: щелчок по папке раскрывает её — вложенные папки,
  // а под ними учётки и компьютеры этой папки (с сервера, один раз). Строка поиска — найти папку по названию.
  const TREE_PAD = 18;
  async function drawTree() {
    const list = $('list'); if (!list) return;
    let ous;
    try { ous = await ousList(); } catch (e) { list.innerHTML = `<div class="ad-empty err">${esc(e.message)}</div>`; return; }
    if (st.flag !== 'tree' || !$('list')) return;
    const T = st.tree, low = x => (x || '').toLowerCase(), name = o => o.path.split(' › ').pop();
    const byDn = {}, kids = {}, roots = [];
    ous.forEach(o => { byDn[low(o.dn)] = o; });
    ous.forEach(o => { const p = low(parentDn(o.dn)); if (byDn[p]) (kids[p] = kids[p] || []).push(o); else roots.push(o); });
    const cmp = (a, b) => name(a).localeCompare(name(b), 'ru', { numeric: true });
    roots.sort(cmp); Object.values(kids).forEach(l => l.sort(cmp));
    T.byDn = byDn;
    if (!T.started) { T.started = true; roots.forEach(o => T.open.add(low(o.dn))); }   // верхние папки — сразу открыты
    const want = [];
    const folder = (o, depth, label) => {
      const k = low(o.dn), isOpen = T.open.has(k), n = (kids[k] || []).length, got = T.items[k];
      return `<button type="button" class="ad-tn${isOpen ? ' open' : ''}" data-dn="${esc(o.dn)}" style="padding-left:${6 + depth * TREE_PAD}px" aria-expanded="${isOpen}">
        <span class="ad-tw" aria-hidden="true">${isOpen ? '▾' : '▸'}</span><span class="ad-ouic">${isOpen ? FOLDER_OPEN : FOLDER}</span>
        <span class="ad-oun">${label || esc(name(o))}</span>
        ${n ? `<small class="ad-ouc" title="Папок внутри">${n}</small>` : ''}${got ? `<small class="ad-ouc obj" title="Учёток и компьютеров в папке">${got.length}</small>` : ''}</button>`;
    };
    const branch = (o, depth) => {
      const k = low(o.dn);
      let h = folder(o, depth);
      if (!T.open.has(k)) return h;
      h += (kids[k] || []).map(c => branch(c, depth + 1)).join('');
      const items = T.items[k], pad = 6 + (depth + 1) * TREE_PAD;
      const note = text => `<div class="ad-empty sm ad-tnote" style="margin-left:${pad}px">${text}</div>`;
      if (!items && !T.busy.has(k)) want.push(o.dn);    // открыта, а содержимого ещё нет — подгрузить
      if (T.busy.has(k) || !items) h += note('Загружаю…');
      else if (items) h += items.length ? items.map(x => objRow(x, pad)).join('') : ((kids[k] || []).length ? '' : note('Папка пустая'));
      return h;
    };
    const t = T.q.trim().toLowerCase();
    if (t) {
      const hit = ous.filter(o => o.path.toLowerCase().includes(t)).slice(0, 200);
      list.innerHTML = hit.map(o => folder(o, 0, o.path.split(' › ').map((x, i, a) => i < a.length - 1 ? `<span class="ad-oup">${esc(x)} ›</span> ` : esc(x)).join(''))).join('')
        || '<div class="ad-empty">Нет таких папок</div>';
    } else list.innerHTML = roots.map(o => branch(o, 0)).join('') || '<div class="ad-empty">Нет папок</div>';
    if (want.length) Promise.all(want.map(loadFolder)).then(drawTree);
  }
  async function loadFolder(dn) {
    const T = st.tree, k = dn.toLowerCase();
    if (T.busy.has(k)) return;
    T.busy.add(k);
    try { T.items[k] = (await get('/adm/api/search?ou=' + encodeURIComponent(dn))).items; }
    catch (e) { T.items[k] = []; toast(e.message); } finally { T.busy.delete(k); }   // ошибка — не повторять по кругу
  }
  async function toggleFolder(dn) {
    const T = st.tree, k = dn.toLowerCase();
    if (T.q.trim()) {                                      // из найденных — открыть в дереве путь к папке
      T.q = ''; const q = $('q'); if (q) q.value = '';
      for (let d = k; T.byDn && T.byDn[d]; d = parentDn(d).toLowerCase()) T.open.add(d);
    } else if (T.open.has(k)) { T.open.delete(k); drawTree(); return; } else T.open.add(k);
    await drawTree();                                     // открытую папку без содержимого drawTree подгрузит сам
    const r = $('list') && [...$('list').querySelectorAll('.ad-tn')].find(x => x.dataset.dn.toLowerCase() === k);
    if (r) r.scrollIntoView({ block: 'nearest' });
  }

  main.addEventListener('click', e => {
    const tn = e.target.closest('.ad-tn');
    if (tn) { toggleFolder(tn.dataset.dn); return; }
    const row = e.target.closest('.ad-row');
    if (row) { open(row.dataset.kind, row.dataset.guid); return; }
    const a = e.target.closest('[data-act]');
    if (a) act(a.dataset.act, a.dataset);
  });

  async function open(kind, guid) {
    st.sel = { kind, guid, data: null };
    renderList();
    const card = $('card'); card.innerHTML = '<div class="ad-empty">Загружаю…</div>';
    card.classList.add('open');
    try {
      const d = await get(`/adm/api/${kind}/${guid}`);
      if (!st.sel || st.sel.guid !== guid) return;
      st.sel.data = d.user || d.pc;
      renderCard();
    } catch (e) { card.innerHTML = `<div class="ad-empty err">${esc(e.message)}</div>`; }
  }
  const reload = () => st.sel && open(st.sel.kind, st.sel.guid).then(async () => {
    if (st.flag === 'tree') {
      const dns = Object.keys(st.tree.items).filter(k => st.tree.open.has(k)).map(k => (st.tree.byDn[k] || {}).dn).filter(Boolean);
      st.tree.items = {};
      await Promise.all(dns.map(loadFolder));
    }
    return load();
  });

  // ---------------------------------------------------------------- карточка
  function fact(label, value, cls = '') { return value ? `<div class="ad-f ${cls}"><span>${esc(label)}</span><b>${value}</b></div>` : ''; }

  function renderCard() {
    const card = $('card'); if (!card) return;
    const x = st.sel && st.sel.data;
    if (!x) { if (!st.sel) { card.classList.remove('open'); card.innerHTML = '<div class="ad-empty big">Выберите сотрудника или компьютер слева</div>'; } return; }
    card.innerHTML = x.kind === 'user' ? userCard(x) : pcCard(x);
  }

  function history(h) {
    if (!h || !h.length) return '';
    return `<details class="ad-sec"><summary>Что делали в портале <i>${h.length}</i></summary><ul class="ad-hist">${h.map(r =>
      `<li><time>${esc(fmt(r.at))}</time> <b>${esc(r.action)}</b> — ${esc(r.who)}${r.details ? `<small>${esc(r.details)}</small>` : ''}</li>`).join('')}</ul></details>`;
  }

  function userCard(u) {
    const ro = u.protected || u.service;
    const btn = (act, text, cls = '') => `<button type="button" class="btn ${cls}" data-act="${act}">${text}</button>`;
    const acts = ro ? `<div class="ad-note">${u.service ? 'Под этой учёткой портал подключается к AD — менять её отсюда нельзя.' : 'Служебная или административная учётка домена — меняйте её в оснастке AD.'}</div>` : [
      R.p ? btn('password', 'Сбросить пароль', 'primary') : '',
      R.p && u.locked ? btn('unlock', 'Разблокировать') : '',
      R.e ? (u.disabled ? btn('enable', 'Включить') : btn('disable', 'Отключить', 'danger')) : '',
      R.m ? btn('edit', 'Изменить данные') : '',
      R.m ? btn('move', 'Перевести в другой отдел') : '',
    ].join('');
    const saved = u.saved ? `<div class="ad-saved"><b>Отключена ${esc(fmt(u.saved.at))}</b> — ${esc(u.saved.by)}${u.saved.reason ? `: «${esc(u.saved.reason)}»` : ''}
      <small>При включении можно вернуть: ${[u.saved.path && `папку «${esc(u.saved.path)}»`, u.saved.groups.length && `группы (${u.saved.groups.length})`,
        u.saved.pcs && `компьютеры (${u.saved.pcs})`, u.saved.info && '«Заметки»'].filter(Boolean).join(', ') || 'ничего — только включить'}</small></div>` : '';
    const pcs = u.pcs.length ? u.pcs.map(p => `
      <button type="button" class="ad-pc${p.disabled ? ' dis' : ''}" data-act="openpc" data-guid="${esc(p.guid)}">
        <span class="ad-ico pc">${ICON.pc}</span><span class="ad-rt"><b>${esc(p.name)}</b><small>${esc([p.os, p.last_logon ? 'в сети ' + fmt(p.last_logon, false) : ''].filter(Boolean).join(' · '))}</small>
        <small class="ad-path">${esc(p.path)}${p.ou.toLowerCase() !== u.ou.toLowerCase() ? ' <em>· не в папке сотрудника</em>' : ''}</small></span>
        ${p.disabled ? '<span class="ad-chip off">Отключён</span>' : ''}</button>`).join('')
      : '<div class="ad-empty sm">Компьютеров с его Ф.И.О. в «Описании» не найдено</div>';
    const groups = u.groups.length ? `<details class="ad-sec"><summary>Группы <i>${u.groups.length}</i></summary><ul class="ad-groups">${u.groups.map(g =>
      `<li title="${esc(g.dn)}">${esc(g.name)}${g.mine ? '' : ' <small>вне управляемых папок</small>'}</li>`).join('')}</ul></details>` : '';
    return `
      <button type="button" class="ad-back" data-act="back">← К списку</button>
      <div class="ad-head"><span class="ad-av">${esc(initials(u.fio || u.login))}</span>
        <div><h2>${esc(u.fio || u.login)}</h2><div class="ad-sub"><code>${esc(u.login)}</code> <button type="button" class="ad-copy" data-act="copy" data-text="${esc(u.login)}" title="Скопировать логин">⧉</button>${u.title ? ' · ' + esc(u.title) : ''}</div>
          <div class="ad-chips">${chips(u)}</div></div></div>
      ${saved}
      <div class="ad-acts">${acts}</div>
      <div class="ad-facts">
        ${fact('Папка (OU)', esc(u.path), 'wide')}
        ${fact('Подразделение', esc(u.division))}${fact('Отдел', esc(u.department))}${fact('Athena', esc(markLabel(u.mark)))}
        ${fact('Руководитель', u.manager_info ? esc(u.manager_info.fio || u.manager_info.login) + ' <small class="ad-mute">' + esc([u.manager_info.login, u.manager_info.title].filter(Boolean).join(' · ')) + '</small>' : (u.manager ? 'не найден в AD' : ''), 'wide')}
        ${fact('Почта', esc(u.mail))}${fact('Телефон', esc(u.phone))}${fact('Кабинет', esc(u.office))}
        ${fact('Пароль сменён', u.must_change ? 'нужно сменить при входе' : esc(ago(u.pw_set)))}
        ${fact('Пароль истекает', u.pw_never ? 'никогда' : esc(fmt(u.pw_expires, false)))}
        ${fact('Последний вход', esc(u.last_logon ? ago(u.last_logon) : 'не входил'), '')}
        ${fact('Заблокирована', u.locked ? esc(fmt(u.locked)) + ' · AD снимет сам через несколько минут' : '')}
        ${fact('Срок действия до', esc(fmt(u.expires, false)))}
        ${fact('Создана', esc(fmt(u.created, false)))}
        ${fact('Заметки', esc(u.info).replace(/\n/g, '<br>'), 'wide')}
      </div>
      <div class="ad-sec open"><div class="ad-sh">Компьютеры сотрудника <small>по Ф.И.О. в «Описании» компьютера</small></div><div class="ad-pcs">${pcs}</div></div>
      ${groups}
      ${history(u.history)}`;
  }

  function pcCard(p) {
    const btn = (act, text, cls = '') => `<button type="button" class="btn ${cls}" data-act="${act}">${text}</button>`;
    const acts = [R.e ? (p.disabled ? btn('pcenable', 'Включить') : btn('pcdisable', 'Отключить', 'danger')) : '', R.m ? btn('pcmove', 'Перенести в другую папку') : '',
      p.fio ? btn('owner', 'Найти владельца', 'ghost') : ''].join('');
    return `
      <button type="button" class="ad-back" data-act="back">← К списку</button>
      <div class="ad-head"><span class="ad-av pc">${ICON.pc}</span>
        <div><h2>${esc(p.name)}</h2><div class="ad-sub">${esc(p.fio || 'без описания')}</div><div class="ad-chips">${chips(p)}</div></div></div>
      <div class="ad-acts">${acts}</div>
      <div class="ad-facts">
        ${fact('Папка (OU)', esc(p.path), 'wide')}
        ${fact('Система', esc(p.os))}${fact('Имя в сети', esc(p.dns))}
        ${fact('Последний раз в домене', esc(p.last_logon ? ago(p.last_logon) : 'нет данных'))}
        ${fact('Заведён', esc(fmt(p.created, false)))}
      </div>
      ${history(p.history)}`;
  }

  // ---------------------------------------------------------------- окна
  let onSubmit = null;
  function modal(title, body, foot, submit) {
    $('dlgTitle').textContent = title;
    $('dlgBody').innerHTML = body;
    $('dlgFoot').innerHTML = foot;
    $('dlgErr').hidden = true;
    onSubmit = submit;
    if (!dlg.open) dlg.showModal();
  }
  function fail(msg) { const e = $('dlgErr'); e.textContent = msg; e.hidden = false; }
  dlg.addEventListener('click', e => { if (e.target.closest('[data-close]')) dlg.close(); });
  dlg.addEventListener('close', () => { $('dlgBody').innerHTML = ''; onSubmit = null; });
  $('dlgForm').addEventListener('submit', async e => {
    e.preventDefault();
    if (!onSubmit) return;
    const b = $('dlgFoot').querySelector('[type=submit]');
    if (b) { b.disabled = true; b.dataset.t = b.textContent; b.textContent = 'Выполняю…'; }
    $('dlgErr').hidden = true;
    try { await onSubmit(); } catch (err) { fail(err.message); }
    if (b && b.isConnected) { b.disabled = false; b.textContent = b.dataset.t; }
  });
  const foot = (text, cls = 'primary') => `<span class="fill"></span><button class="btn" type="button" data-close>Отмена</button><button class="btn ${cls}" type="submit">${text}</button>`;
  const chk = (id, text, on = true, dis = false, hint = '') => `<label class="ad-chk"><input type="checkbox" id="${id}" ${on ? 'checked' : ''} ${dis ? 'disabled' : ''}><span>${text}${hint ? `<small>${hint}</small>` : ''}</span></label>`;

  function report(title, steps, extra = '') {
    const bad = steps.filter(s => !s.ok).length;
    modal(title, `${extra}<ul class="ad-steps">${steps.map(s => `<li class="${s.ok ? 'ok' : 'bad'}">${s.ok ? '✓' : '✕'} ${esc(s.text)}</li>`).join('')}</ul>
      ${bad ? '<div class="ad-note">Часть шагов не выполнена — остальное сделано. Причины — в строках выше.</div>' : ''}`,
      '<span class="fill"></span><button class="btn primary" type="button" data-close>Готово</button>', null);
    reload();
  }

  // пароль
  async function dlgPassword(u) {
    let pw = '';
    try { pw = (await get('/adm/api/password')).password; } catch (e) { /* впишут сами */ }
    modal('Сбросить пароль', `
      <div class="ad-who">${esc(u.fio)} · <code>${esc(u.login)}</code></div>
      <label class="f"><span>Новый пароль</span><div class="ad-pw"><input type="text" id="pw" class="mono" value="${esc(pw)}" spellcheck="false" autocomplete="off" required>
        <button class="btn" type="button" id="pwGen" title="Придумать другой">Другой</button></div>
        <small>Придуман порталом — можно вписать свой. Виден целиком, поэтому второй раз вводить не нужно. Политика домена: не короче 9 знаков, буквы разного регистра и цифры, не как прошлые.</small></label>
      ${chk('pwMust', 'Сменить пароль при следующем входе', true, false, 'человек войдёт с этим паролем и сразу придумает свой')}
      ${u.locked ? chk('pwUnlock', 'Снять блокировку', true) : ''}`, foot('Сбросить пароль'), async () => {
      const v = $('pw').value;
      if (!v) throw new Error('Впишите пароль');
      const d = await post(`/adm/api/user/${u.guid}/password`, { password: v, must_change: $('pwMust').checked, unlock: !$('pwUnlock') || $('pwUnlock').checked });
      report('Пароль сброшен', d.steps, `<div class="ad-pwshow"><span>Новый пароль для <b>${esc(u.login)}</b></span><code id="pwShown">${esc(v)}</code>
        <button class="btn sm" type="button" id="pwCopy">Скопировать</button><small>Передайте его сотруднику. Портал его не хранит и больше не покажет.</small></div>`);
      $('pwCopy').onclick = async () => { $('pwCopy').textContent = await copy(v) ? 'Скопировано ✓' : 'Не вышло — выделите вручную'; };
    });
    $('pwGen').onclick = async () => { try { $('pw').value = (await get('/adm/api/password')).password; } catch (e) { fail(e.message); } };
    $('pw').select();
  }

  // отключение
  function dlgDisable(u) {
    const gl = u.groups.map((g, i) => `<label class="ad-chk sm"><input type="checkbox" data-g="${i}" ${g.mine ? 'checked' : ''}><span>${esc(g.name)}${g.mine ? '' : ' <small>вне управляемых папок — AD может не дать</small>'}</span></label>`).join('');
    const pl = u.pcs.map((p, i) => `<label class="ad-chk sm"><input type="checkbox" data-p="${i}" ${p.disabled ? 'disabled' : ''}><span>${esc(p.name)}${p.disabled ? ' <small>уже отключён</small>' : ''}</span></label>`).join('');
    modal('Отключить учётку', `
      <div class="ad-who">${esc(u.fio)} · <code>${esc(u.login)}</code></div>
      <label class="f"><span>Причина</span><input type="text" id="dReason" maxlength="300" placeholder="Например: уволен, приказ № 123 от 19.11.2026"></label>
      ${chk('dNote', 'Записать причину в «Заметки» учётки', true, false, 'вкладка «Телефоны» в оснастке AD — видно, кто и когда отключил')}
      ${chk('dMove', 'Перенести в папку отключённых', !!S.disabled_ou, !S.disabled_ou, S.disabled_ou ? `«${esc(S.disabled_ou)}»` : 'папка не задана — «Настройки» раздела')}
      ${u.groups.length ? `<div class="f"><span>Убрать из групп <button type="button" class="ad-link" id="gAll">все / ни одной</button></span><div class="ad-checks">${gl}</div>
        <small>Список запомнится — при включении учётку можно вернуть в эти же группы</small></div>` : ''}
      ${u.pcs.length ? `<div class="f"><span>Отключить и его компьютеры</span><div class="ad-checks">${pl}</div><small>Обычно не нужно, если ПК отдадут другому сотруднику</small></div>` : ''}
      <div class="ad-note">Сотрудник сразу не сможет войти на компьютер и в сервисы домена. Включить обратно можно здесь же.</div>`,
    foot('Отключить', 'danger solid'), async () => {
      const groups = [...dlg.querySelectorAll('[data-g]:checked')].map(i => u.groups[i.dataset.g].dn);
      const pcs = [...dlg.querySelectorAll('[data-p]:checked')].map(i => u.pcs[i.dataset.p].guid);
      const d = await post(`/adm/api/user/${u.guid}/disable`, { reason: $('dReason').value, note: $('dNote').checked, move: $('dMove').checked, groups, pcs });
      report('Учётка отключена', d.steps);
    });
    const ga = $('gAll');
    if (ga) ga.onclick = () => { const all = [...dlg.querySelectorAll('[data-g]')]; const on = !all.every(i => i.checked); all.forEach(i => { i.checked = on; }); };
    $('dReason').focus();
  }

  // включение
  function dlgEnable(u) {
    const s = u.saved;
    modal('Включить учётку', `
      <div class="ad-who">${esc(u.fio)} · <code>${esc(u.login)}</code></div>
      ${s ? `<div class="ad-saved"><b>Отключена ${esc(fmt(s.at))}</b> — ${esc(s.by)}${s.reason ? `: «${esc(s.reason)}»` : ''}</div>
        ${s.groups.length ? chk('eGroups', `Вернуть в группы (${s.groups.length})`, true, false, s.groups.map(g => esc(g.name)).join(', ')) : ''}
        ${s.path && s.ou.toLowerCase() !== u.ou.toLowerCase() ? chk('eMove', `Вернуть в папку «${esc(s.path)}»`, true) : ''}
        ${s.pcs ? chk('ePcs', `Включить компьютеры, отключённые вместе с ней (${s.pcs})`, true) : ''}
        ${s.info ? chk('eInfo', 'Вернуть «Заметки», как были до отключения', true) : ''}`
        : '<div class="ad-note">Учётку отключали не из портала — будет только включена: группы и папку при необходимости поправьте вручную или переводом.</div>'}
      <div class="ad-note">Если сотрудник давно не входил, после включения стоит сбросить ему пароль.</div>`,
    foot('Включить'), async () => {
      const v = id => !$(id) || $(id).checked;
      const d = await post(`/adm/api/user/${u.guid}/enable`, { groups: v('eGroups'), move_back: v('eMove'), pcs: v('ePcs'), info: v('eInfo') });
      report('Учётка включена', d.steps);
    });
  }

  // выбор папки
  async function ousList() {
    if (!st.ous) st.ous = (await get('/adm/api/ous')).ous;
    return st.ous;
  }
  function ouPicker(cur, label = 'Новая папка (отдел)') {
    return `<div class="f"><span>${esc(label)}</span><input type="search" id="ouQ" placeholder="Найти папку: «цех», «бухгалтер»…" autocomplete="off">
      <div class="ad-ous" id="ous" role="radiogroup" aria-label="Папки"></div><small id="ouSel">Не выбрана</small></div>`;
  }
  // Папки деревом: линии ├─ └─ │ показывают, что внутри чего.
  // Галочка перед папкой — выбрать её (на любом уровне); щелчок по самой папке — раскрыть следующий уровень
  // (у папки без вложенных — тоже выбрать). Открыты верхние папки и путь к текущей; при поиске — плоский список.
  const parentDn = dn => dn.replace(/^(?:\\.|[^,])*,/, '');
  const FOLDER = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>';
  const FOLDER_OPEN = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linejoin="round" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h7a2 2 0 0 1 2 2v1"/><path d="M3 17l2.5-6.2A2 2 0 0 1 7.4 9.5H20a1 1 0 0 1 .9 1.4L18.4 17a2 2 0 0 1-1.9 1.3H5a2 2 0 0 1-2-1.3z"/></svg>';
  function bindOus(ous, cur, onPick) {
    const box = $('ous'), q = $('ouQ'); let sel = '';
    const low = x => (x || '').toLowerCase(), name = o => o.path.split(' › ').pop();
    const byDn = {}, kids = {}, roots = [];
    ous.forEach(o => { byDn[low(o.dn)] = o; });
    ous.forEach(o => { const p = low(parentDn(o.dn)); if (byDn[p]) (kids[p] = kids[p] || []).push(o); else roots.push(o); });
    const cmp = (a, b) => name(a).localeCompare(name(b), 'ru', { numeric: true });
    roots.sort(cmp); Object.values(kids).forEach(l => l.sort(cmp));
    const open = new Set(roots.map(o => low(o.dn)));
    for (let d = low(parentDn(cur || '')); byDn[d]; d = low(parentDn(d))) open.add(d);   // путь к текущей папке

    const tick = o => `<label class="ad-ck" title="Выбрать эту папку"><input type="radio" name="ou" value="${esc(o.dn)}" ${sel === o.dn ? 'checked' : ''} aria-label="Выбрать: ${esc(o.path)}"></label>`;
    const row = (o, guides, last, root) => {
      const k = low(o.dn), n = (kids[k] || []).length, here = k === low(cur), isOpen = open.has(k);
      return `<div class="ad-ou${here ? ' cur' : ''}${sel === o.dn ? ' on' : ''}${n ? ' has' : ''}" data-dn="${esc(o.dn)}"${n ? ` data-tw="1" aria-expanded="${isOpen}"` : ''}
          title="${n ? (isOpen ? 'Свернуть' : 'Показать, что внутри') : 'Выбрать эту папку'}">
        <span class="ad-tree" aria-hidden="true">${guides.map(g => `<i class="g${g ? ' v' : ''}"></i>`).join('')}${root ? '' : `<i class="j${last ? ' end' : ''}"></i>`}</span>
        ${tick(o)}
        <span class="ad-ouic">${n && isOpen ? FOLDER_OPEN : FOLDER}</span><span class="ad-oun">${esc(name(o))}</span>
        ${n ? `<small class="ad-ouc" title="Папок внутри">${n}</small><span class="ad-tw" aria-hidden="true">${isOpen ? '▾' : '▸'}</span>` : ''}
        ${here ? '<small class="ad-here">сейчас здесь</small>' : ''}</div>`;
    };
    const tree = (list, guides, root) => list.map((o, i) => {
      const last = i === list.length - 1, k = low(o.dn);
      return row(o, guides, last, root) +
        (open.has(k) && kids[k] ? tree(kids[k], root ? guides : guides.concat(!last), false) : '');
    }).join('');
    const draw = () => {
      const t = q.value.trim().toLowerCase();
      if (t) {
        const list = ous.filter(o => o.path.toLowerCase().includes(t));
        box.innerHTML = list.slice(0, 300).map(o => {
          const p = o.path.split(' › '), here = low(o.dn) === low(cur);
          return `<div class="ad-ou flat${sel === o.dn ? ' on' : ''}" data-dn="${esc(o.dn)}" title="Выбрать эту папку">${tick(o)}
            <span class="ad-ouic">${FOLDER}</span><span class="ad-oun">${p.slice(0, -1).map(x => `<span class="ad-oup">${esc(x)} ›</span> `).join('')}${esc(p[p.length - 1])}</span>${here ? ' <small class="ad-here">сейчас здесь</small>' : ''}</div>`;
        }).join('') || '<div class="ad-empty sm">Нет таких папок</div>';
      } else box.innerHTML = tree(roots, [], true);
    };
    const pickDn = dn => {
      sel = dn; const o = ous.find(x => x.dn === sel);
      box.querySelectorAll('.ad-ou').forEach(x => {
        const me = x.dataset.dn === dn; x.classList.toggle('on', me);
        const i = x.querySelector('input'); if (i) i.checked = me;
      });
      $('ouSel').textContent = o ? 'Выбрана: ' + o.path : ''; onPick && onPick(o);
    };
    box.addEventListener('click', e => {
      if (e.target.closest('.ad-ck')) return;                  // галочка — выбор, его ловит change
      const r = e.target.closest('.ad-ou'); if (!r) return;
      if (r.dataset.tw) {                                       // папка с вложенными — раскрыть / свернуть
        const k = low(r.dataset.dn); open.has(k) ? open.delete(k) : open.add(k);
        const y = box.scrollTop; draw(); box.scrollTop = y;
      } else pickDn(r.dataset.dn);                               // без вложенных — выбрать
    });
    box.addEventListener('change', e => { if (e.target.name === 'ou') pickDn(e.target.value); });
    q.addEventListener('input', draw); draw();
    const c = box.querySelector('.ad-ou.cur'); if (c) c.scrollIntoView({ block: 'nearest' });
    return () => sel;
  }

  // перевод
  async function dlgMove(u) {
    const ous = await ousList();
    const pl = u.pcs.map((p, i) => `<label class="ad-chk sm"><input type="checkbox" data-p="${i}" checked><span>${esc(p.name)} <small>${esc(p.path)}</small></span></label>`).join('');
    modal('Перевести в другой отдел', `
      <div class="ad-who">${esc(u.fio)} · <code>${esc(u.login)}</code> · сейчас «${esc(u.path)}»</div>
      ${ouPicker(u.ou)}
      ${u.pcs.length ? `<div class="f"><span>Перенести вместе с ним компьютеры</span><div class="ad-checks">${pl}</div></div>` : '<div class="ad-note">Компьютеров сотрудника не найдено — переносится только учётка. Компьютер можно перенести отдельно из его карточки.</div>'}
      ${chk('mAttrs', 'Поправить отдел и должность в карточке AD', true)}
      <div class="ad-grid3" id="mFields">
        <label class="f"><span>Отдел</span><input type="text" id="mDep" maxlength="128" value="${esc(u.department)}"></label>
        <label class="f"><span>Должность</span><input type="text" id="mTitle" maxlength="128" value="${esc(u.title)}"></label>
        <label class="f"><span>Подразделение</span><input type="text" id="mDiv" maxlength="256" value="${esc(u.division)}"></label>
        ${(S.marks || []).length ? `<label class="f" style="grid-column:1/-1"><span>Athena и Mercury (учреждение)</span>${markSelect('mMark', u.mark)}<small>Слово в «${esc(S.mark_attr)}» — по нему «Athena» и «Mercury» загружают сотрудника в своё учреждение</small></label>` : ''}
      </div>`, foot('Перевести'), async () => {
      const ou = pick();
      if (!ou) throw new Error('Выберите папку, куда перевести');
      const body = { ou, pcs: [...dlg.querySelectorAll('[data-p]:checked')].map(i => u.pcs[i.dataset.p].guid), attrs: $('mAttrs').checked };
      if (body.attrs) Object.assign(body, { department: $('mDep').value, title: $('mTitle').value, division: $('mDiv').value });
      if (body.attrs && $('mMark') && !$('mMark').selectedOptions[0].disabled) body.mark = $('mMark').value;
      const d = await post(`/adm/api/user/${u.guid}/move`, body);
      st.ous = null;
      report('Сотрудник переведён', d.steps);
    });
    const pick = bindOus(ous, u.ou, o => { if (o && !$('mDep').dataset.touched) $('mDep').value = o.path.split(' › ').pop(); });
    $('mDep').addEventListener('input', () => { $('mDep').dataset.touched = 1; });
    $('mAttrs').addEventListener('change', () => { $('mFields').classList.toggle('off', !$('mAttrs').checked); });
    $('ouQ').focus();
  }

  async function dlgPcMove(p) {
    const ous = await ousList();
    modal('Перенести компьютер', `<div class="ad-who">${esc(p.name)} · сейчас «${esc(p.path)}»</div>${ouPicker(p.ou)}`, foot('Перенести'), async () => {
      const ou = pick(); if (!ou) throw new Error('Выберите папку');
      report('Компьютер перенесён', (await post(`/adm/api/pc/${p.guid}/move`, { ou })).steps);
    });
    const pick = bindOus(ous, p.ou);
    $('ouQ').focus();
  }

  function dlgPcToggle(p, on) {
    modal(on ? 'Включить компьютер' : 'Отключить компьютер', `<div class="ad-who">${esc(p.name)}${p.fio ? ' · ' + esc(p.fio) : ''}</div>
      <div class="ad-note">${on ? 'Компьютер снова сможет входить в домен.' : 'На отключённый компьютер не войти доменной учёткой, пока его не включат.'}</div>`,
    foot(on ? 'Включить' : 'Отключить', on ? 'primary' : 'danger solid'), async () => {
      report(on ? 'Компьютер включён' : 'Компьютер отключён', (await post(`/adm/api/pc/${p.guid}/${on ? 'enable' : 'disable'}`)).steps);
    });
  }

  async function act(what, ds) {
    const x = st.sel && st.sel.data;
    try {
      if (what === 'back') { st.sel = null; renderList(); renderCard(); return; }
      if (what === 'copy') { toast(await copy(ds.text) ? 'Скопировано' : 'Не удалось скопировать'); return; }
      if (what === 'openpc') { open('pc', ds.guid); return; }
      if (what === 'owner') { st.flag = ''; st.q = x.fio; setNav(); renderSearch(); load(); return; }
      if (!x) return;
      if (what === 'password') await dlgPassword(x);
      else if (what === 'unlock') { await post(`/adm/api/user/${x.guid}/unlock`); toast('Блокировка снята'); reload(); }
      else if (what === 'disable') dlgDisable(x);
      else if (what === 'enable') dlgEnable(x);
      else if (what === 'move') await dlgMove(x);
      else if (what === 'edit') dlgEdit(x);
      else if (what === 'pcmove') await dlgPcMove(x);
      else if (what === 'pcenable') dlgPcToggle(x, true);
      else if (what === 'pcdisable') dlgPcToggle(x, false);
    } catch (e) { toast(e.message); }
  }

  // ---------------------------------------------------------------- журнал и настройки
  async function renderLog() {
    main.innerHTML = '<h1 class="ad-h1">Журнал действий</h1><div class="ad-empty">Загружаю…</div>';
    try {
      const d = await get('/adm/api/log');
      main.innerHTML = `<h1 class="ad-h1">Журнал действий <small>последние 200 — полный журнал в «Администрирование → Журналы»</small></h1>` + (d.items.length ? `
        <div class="ad-log">${d.items.map(r => `<div class="ad-lr"><time>${esc(fmt(r.at))}</time><b>${esc(r.action)}</b><span>${esc(r.target)}</span><em>${esc(r.who)}</em>${r.details ? `<small>${esc(r.details)}</small>` : ''}</div>`).join('')}</div>`
        : '<div class="ad-empty">Пока ничего не делали</div>');
    } catch (e) { main.innerHTML = `<div class="ad-empty err">${esc(e.message)}</div>`; }
  }

  async function renderSettings() {
    main.innerHTML = '<h1 class="ad-h1">Настройки</h1><div class="ad-empty">Загружаю…</div>';
    let d;
    try { d = await get('/adm/api/settings'); } catch (e) { main.innerHTML = `<div class="ad-empty err">${esc(e.message)}</div>`; return; }
    main.innerHTML = `<h1 class="ad-h1">Настройки</h1>
      <form class="ad-set" id="setForm">
        <label class="f"><span>Папки (OU), с которыми работает раздел — по одной в строке</span>
          <textarea id="sBases" rows="4" class="mono" spellcheck="false" placeholder="${esc(d.default || 'OU=Площадка,DC=corp,DC=local')}">${esc(d.bases)}</textarea>
          <small>Пусто — папки учреждений из «Active Directory»${d.default ? ': ' + esc(d.default.replace(/\n/g, '; ')) : ''}. За их пределами портал ничего не ищет и не меняет — даже если служебной учётке AD разрешает больше.</small></label>
        <label class="f"><span>Папка для отключённых учёток</span><input type="text" id="sDis" class="mono" value="${esc(d.disabled_ou)}" placeholder="OU=Уволенные,OU=Площадка Северный,OU=Company,DC=corp,DC=local" spellcheck="false">
          <small>Необязательно. Если задана — при отключении учётку можно сразу убрать туда, а при включении вернуть на место. Папку создайте в оснастке AD, служебной учётке нужны права и на неё.</small></label>
        <div class="f"><span>Признаки «Athena» — какое слово какому учреждению</span>
          <div class="ad-marks" id="sMarks"></div>
          <div><button class="btn sm" type="button" id="sMarkAdd">+ Добавить признак</button></div>
          <small>Слово записывается в карточку AD сотрудника (атрибут ниже). По нему «Athena» загружает человека в своё учреждение, а здесь видно, к какому учреждению он относится. При заведении и переводе слово выбирается из этого списка.</small></div>
        <label class="f"><span>Атрибут AD для признака</span><input type="text" id="sAttr" class="mono" value="${esc(d.mark_attr)}" spellcheck="false" style="max-width:280px">
          <small>Обычно employeeType — тот же, что в «Active Directory» → «Загрузка сотрудников»</small></label>
        ${d.problems.length ? `<div class="flash warn">${d.problems.map(esc).join('<br>')}</div>` : ''}
        <div class="ad-err" id="setErr" hidden></div>
        <div><button class="btn primary" type="submit">Сохранить</button></div>
      </form>`;
    const orgOpts = cur => `<option value="">— учреждение —</option>` + d.orgs.map(o => `<option value="${o.id}" ${o.id === cur ? 'selected' : ''}>${esc(o.name)}</option>`).join('');
    const loadHint = (v, org) => {
      const o = d.orgs.find(x => x.id === org); if (!o || !v) return '';
      if (!o.load) return 'У этого учреждения в «Active Directory» загрузка по признаку не настроена';
      return o.load.toLowerCase() !== v.toLowerCase() ? `«Athena» этого учреждения сейчас загружает «${esc(o.load)}», а не «${esc(v)}» — поправьте в «Active Directory» → «Загрузка сотрудников»` : '';
    };
    const row = (m = { v: '', org: null }) => `<div class="ad-mrow"><input type="text" class="mono" maxlength="32" placeholder="udf" value="${esc(m.v)}" aria-label="Слово">
      <select aria-label="Учреждение">${orgOpts(m.org)}</select><button class="btn sm ghost danger" type="button" data-del title="Убрать">✕</button><small class="ad-mhint">${loadHint(m.v, m.org)}</small></div>`;
    const hint = e => { const r = e.target.closest('.ad-mrow'); if (r) r.querySelector('.ad-mhint').innerHTML = loadHint(r.querySelector('input').value.trim(), +r.querySelector('select').value || null); };
    $('sMarks').innerHTML = d.marks.map(row).join('');
    $('sMarkAdd').onclick = () => { $('sMarks').insertAdjacentHTML('beforeend', row()); $('sMarks').lastElementChild.querySelector('input').focus(); };
    $('sMarks').addEventListener('click', e => { if (e.target.closest('[data-del]')) e.target.closest('.ad-mrow').remove(); });
    $('sMarks').addEventListener('input', hint);
    $('sMarks').addEventListener('change', hint);
    $('setForm').addEventListener('submit', async e => {
      e.preventDefault();
      try {
        const marks = [...$('sMarks').querySelectorAll('.ad-mrow')].map(r => ({ v: r.querySelector('input').value.trim(), org: +r.querySelector('select').value || null }));
        const r = await post('/adm/api/settings', { bases: $('sBases').value, disabled_ou: $('sDis').value, marks, mark_attr: $('sAttr').value });
        S.marks = r.marks.map(m => ({ v: m.v, name: (d.orgs.find(o => o.id === m.org) || {}).name || '' })); S.mark_attr = r.mark_attr;
        st.ous = null;
        toast('Сохранено — обновите страницу, чтобы увидеть изменения'); $('setErr').hidden = true;
      } catch (err) { $('setErr').textContent = err.message; $('setErr').hidden = false; }
    });
  }

  // ---------------------------------------------------------------- меню слева
  // ---------------------------------------------------------------- руководитель (поиск в папках раздела — «Настройки»)
  function mgrPicker(id, cur) {
    return `<div class="f"><span>Руководитель <small class="ad-hint">необязательно · поиск в папках раздела</small></span>
      <div class="ad-mgr" id="${id}" data-dn="${esc(cur && cur.dn || '')}">
        <div class="ad-mgrsel"${cur ? '' : ' hidden'}><span class="ad-ico user">${ICON.user}</span><span class="ad-rt"><b class="ad-mgrn">${esc(cur ? cur.fio || cur.login : '')}</b>
          <small class="ad-mgrs">${esc(cur ? [cur.login, cur.title, cur.path].filter(Boolean).join(' · ') : '')}</small></span>
          <button type="button" class="btn sm ghost" data-mgrclr title="Убрать руководителя">✕ Убрать</button></div>
        <input type="search" class="ad-mgrq" placeholder="Логин или фамилия руководителя" autocomplete="off"${cur ? ' hidden' : ''}>
        <div class="ad-like ad-mgrl"></div></div></div>`;
  }
  /* -> функция, которая вернёт DN выбранного руководителя ('' — без руководителя) */
  function bindMgr(id) {
    const box = $(id), q = box.querySelector('.ad-mgrq'), list = box.querySelector('.ad-mgrl'), sel = box.querySelector('.ad-mgrsel');
    let t = 0, found = [];
    const show = p => {
      box.dataset.dn = p ? p.dn : '';
      sel.hidden = !p; q.hidden = !!p; list.innerHTML = ''; q.value = '';
      if (p) { sel.querySelector('.ad-mgrn').textContent = p.fio || p.login;
               sel.querySelector('.ad-mgrs').textContent = [p.login, p.title, p.path].filter(Boolean).join(' · '); }
      else q.focus();
    };
    q.addEventListener('input', () => { clearTimeout(t); t = setTimeout(async () => {
      const s = q.value.trim();
      if (s.length < 2) { list.innerHTML = ''; return; }
      try {
        found = (await get('/adm/api/people?q=' + encodeURIComponent(s))).items;
        list.innerHTML = found.map((p, i) => `<button type="button" class="ad-likebtn${p.disabled ? ' dis' : ''}" data-i="${i}">${esc(p.fio || p.login)}
          <small>${esc([p.login, p.title, p.path].filter(Boolean).join(' · '))}${p.disabled ? ' · отключена' : ''}</small></button>`).join('')
          || '<div class="ad-empty sm">Не найдено</div>';
      } catch (e) { list.innerHTML = `<div class="ad-empty sm err">${esc(e.message)}</div>`; }
    }, 300); });
    list.addEventListener('click', e => { const b = e.target.closest('[data-i]'); if (b) show(found[+b.dataset.i]); });
    box.querySelector('[data-mgrclr]').onclick = () => show(null);
    return () => box.dataset.dn || '';
  }

  // ---------------------------------------------------------------- изменить данные учётки
  function dlgEdit(u) {
    const fioOk = S.fio_attr !== '';
    const pl = u.pcs.map((p, i) => `<label class="ad-chk sm"><input type="checkbox" data-p="${i}" checked><span>${esc(p.name)} <small>${esc(p.path)}</small></span></label>`).join('');
    const inp = (id, label, v, n, cls = '') => `<label class="f"><span>${label}</span><input type="text" id="${id}" maxlength="${n}" value="${esc(v || '')}" class="${cls}"></label>`;
    modal('Изменить данные', `
      <div class="ad-who"><code>${esc(u.login)}</code> · ${esc(u.path)} <small class="ad-mute">— логин и папка здесь не меняются; папка — «Перевести в другой отдел»</small></div>
      ${fioOk ? `<label class="f"><span>Ф.И.О. (кириллицей)</span><input type="text" id="eFio" maxlength="200" value="${esc(u.fio)}"></label>
        ${u.pcs.length ? `<div class="f" id="ePcsBox" hidden><span>Заменить Ф.И.О. и в описании его компьютеров</span><div class="ad-checks">${pl}</div>
          <small>По описанию портал узнаёт компьютеры сотрудника — без замены они пропадут из его карточки</small></div>` : ''}` : ''}
      <div class="ad-grid3">
        ${inp('eGiven', 'Имя (латиница)', u.given, 64)}${inp('eSn', 'Фамилия (латиница)', u.sn, 64)}${inp('eIni', 'Инициалы', u.initials, 6)}
        ${inp('eTitle', 'Должность', u.title, 128)}${inp('eDep', 'Отдел', u.department, 64)}${inp('eDiv', 'Подразделение', u.division, 256)}
        ${inp('ePhone', 'Телефон', u.phone, 64)}${inp('eOffice', 'Кабинет', u.office, 128)}${inp('eMail', 'Почта', u.mail, 256)}
      </div>
      ${mgrPicker('eMgr', u.manager_info)}
      ${(S.marks || []).length ? `<label class="f"><span>Athena и Mercury (учреждение)</span>${markSelect('eMark', u.mark)}</label>` : ''}`,
    foot('Сохранить'), async () => {
      const v = id => $(id).value;
      const body = { given: v('eGiven'), sn: v('eSn'), initials: v('eIni'), title: v('eTitle'), department: v('eDep'),
        division: v('eDiv'), phone: v('ePhone'), office: v('eOffice'), mail: v('eMail'), manager: mgr() };
      if (fioOk) body.fio = v('eFio');
      if ($('eMark') && !$('eMark').selectedOptions[0].disabled) body.mark = $('eMark').value;
      if (fioOk && $('ePcsBox') && !$('ePcsBox').hidden) body.pcs = [...dlg.querySelectorAll('#ePcsBox [data-p]:checked')].map(i => u.pcs[i.dataset.p].guid);
      const d = await post(`/adm/api/user/${u.guid}/edit`, body);
      report('Данные сохранены', d.steps);
    });
    const mgr = bindMgr('eMgr');
    if (fioOk && $('ePcsBox')) $('eFio').addEventListener('input', () => { $('ePcsBox').hidden = $('eFio').value.trim() === u.fio.trim(); });
    (fioOk ? $('eFio') : $('eTitle')).focus();
  }

  // ---------------------------------------------------------------- завести новое
  // Как принято в домене: логин JN.Abdirasulov, компьютер ABDIRASULOV-JN — подставляет сервер (/api/suggest) по Ф.И.О.,
  // всё можно поправить; правленое руками поле больше не перезаписывается.
  const touched = el => { el.addEventListener('input', () => { el.dataset.t = 1; }); };
  const fill = (el, v) => { if (el && !el.dataset.t) el.value = v || ''; };
  function busyMark(el, where, what) {
    el.textContent = where ? `${what} уже есть: ${where}` : (where === '' ? 'свободно' : '');
    el.className = 'ad-busy ' + (where ? 'bad' : where === '' ? 'ok' : '');
  }

  async function dlgNewUser(pre = {}) {  // pre — из заявки «Приём на работу» (#new/user?fio=…&onboard=<id заявки>)
    const ous = await ousList();
    let pw = ''; try { pw = (await get('/adm/api/password')).password; } catch (e) { /* впишут сами */ }
    modal('Новая учётка', `
      <label class="f"><span>Ф.И.О. (кириллицей — пойдёт в «Описание»)</span><input type="text" id="nFio" maxlength="200" placeholder="Абдирасулов Жонибек Нуралиевич" autocomplete="off" value="${esc(pre.fio || '')}"></label>
      ${pre.onboard ? '<div class="ad-who">По заявке «Приём на работу» — заведённая учётка запишется в неё сама</div>' : ''}
      <div class="ad-grid3">
        <label class="f"><span>Логин</span><input type="text" id="nLogin" class="mono" maxlength="20" spellcheck="false"><small id="nLoginBusy" class="ad-busy"></small></label>
        <label class="f"><span>Имя (латиница)</span><input type="text" id="nGiven" maxlength="64"></label>
        <label class="f"><span>Фамилия (латиница)</span><input type="text" id="nSn" maxlength="64"></label>
      </div>
      ${ouPicker('', 'Папка (отдел)')}
      <div class="ad-grid3">
        <label class="f"><span>Должность</span><input type="text" id="nTitle" maxlength="128" value="${esc(pre.title || '')}"></label>
        <label class="f"><span>Отдел</span><input type="text" id="nDep" maxlength="64" value="${esc(pre.dep || '')}"${pre.dep ? ' data-t="1"' : ''}></label>
        <label class="f"><span>Подразделение</span><input type="text" id="nDiv" maxlength="256"></label>
        <label class="f"><span>Телефон</span><input type="text" id="nPhone" maxlength="64" value="${esc(pre.phone || '')}"></label>
        <label class="f"><span>Кабинет</span><input type="text" id="nOffice" maxlength="128"></label>
        <label class="f"><span>Инициал отчества</span><input type="text" id="nIni" maxlength="6"></label>
      </div>
      <label class="f"><span>Пароль</span><div class="ad-pw"><input type="text" id="pw" class="mono" value="${esc(pw)}" spellcheck="false" autocomplete="off">
        <button class="btn" type="button" id="pwGen">Другой</button></div><small>Виден целиком — проверьте глазами; второй раз вводить не нужно</small></label>
      ${chk('nMust', 'Сменить пароль при первом входе', true)}
      <div class="f"><span>Группы как у сотрудника <small class="ad-hint">необязательно</small></span>
        <input type="search" id="nLike" placeholder="Логин или фамилия коллеги из того же отдела" autocomplete="off">
        <div class="ad-like" id="nLikeList"></div><div class="ad-checks" id="nGroups" hidden></div></div>
      ${chk('nPcOn', 'Сразу завести его компьютер', false)}
      <label class="f" id="nPcBox" hidden><span>Имя компьютера</span><input type="text" id="nPc" class="mono" maxlength="15" spellcheck="false"><small id="nPcBusy" class="ad-busy"></small></label>
      ${mgrPicker('nMgr')}
      ${(S.marks || []).length ? `<label class="f"><span>Athena и Mercury (учреждение)</span>${markSelect('nMark')}<small>Сотрудник сразу появится в «Athena» и «Mercury» этого учреждения. Не выбрано — не появится. Запишется в «${esc(S.mark_attr)}»</small></label>` : ''}`,
    foot('Завести'), async () => {
      const ou = pick(); if (!ou) throw new Error('Выберите папку (отдел)');
      const v = id => $(id).value;
      const groups = [...dlg.querySelectorAll('#nGroups input:checked')].map(i => i.value);
      const d = await post('/adm/api/create/user', { fio: v('nFio'), login: v('nLogin'), given: v('nGiven'), sn: v('nSn'), initials: v('nIni'), ou,
        title: v('nTitle'), department: v('nDep'), division: v('nDiv'), phone: v('nPhone'), office: v('nOffice'), password: v('pw'),
        must_change: $('nMust').checked, pc: $('nPcOn').checked ? v('nPc') : '', mark: $('nMark') ? $('nMark').value : '', manager: mgrN(), groups, onboard: pre.onboard || '' });
      const login = v('nLogin'), pass = v('pw');
      showCreated('user', d.guid);
      report('Учётка заведена', d.steps, `<div class="ad-pwshow"><span>Логин и пароль для сотрудника</span><code>${esc(login)}</code><code>${esc(pass)}</code>
        <button class="btn sm" type="button" id="pwCopy">Скопировать</button><small>Портал пароль не хранит и больше не покажет.</small></div>`);
      $('pwCopy').onclick = async () => { $('pwCopy').textContent = await copy(`${login}\n${pass}`) ? 'Скопировано ✓' : 'Не вышло — выделите вручную'; };
    });
    const mgrN = bindMgr('nMgr');
    ['nLogin', 'nGiven', 'nSn', 'nIni', 'nPc', 'nDep', 'nDiv'].forEach(id => touched($(id)));
    const pick = bindOus(ous, '', o => { if (!o) return; const p = o.path.split(' › '); fill($('nDep'), p[p.length - 1]); fill($('nDiv'), p[0]); });
    let t = 0, seq = 0;
    const check = () => { clearTimeout(t); t = setTimeout(async () => {
      const my = ++seq, fio = $('nFio').value.trim();
      try {
        const q = new URLSearchParams({ fio, login: $('nLogin').dataset.t ? $('nLogin').value : '', pc: $('nPcOn').checked && $('nPc').dataset.t ? $('nPc').value : '' });
        const d = await get('/adm/api/suggest?' + q);
        if (my !== seq) return;
        fill($('nLogin'), d.login); fill($('nGiven'), d.given); fill($('nSn'), d.sn); fill($('nIni'), d.initials); fill($('nPc'), d.pc);
        busyMark($('nLoginBusy'), $('nLogin').value ? d.taken.login : undefined, 'Логин');
        busyMark($('nPcBusy'), $('nPcOn').checked && $('nPc').value ? d.taken.pc : undefined, 'Компьютер');
      } catch (e) { /* подсказка не обязательна */ }
    }, 350); };
    ['nFio', 'nLogin', 'nPc'].forEach(id => $(id).addEventListener('input', check));
    if (pre.fio) check();  // из заявки: логин, имя и фамилия латиницей — сразу
    $('nPcOn').addEventListener('change', () => { $('nPcBox').hidden = !$('nPcOn').checked; check(); });
    $('pwGen').onclick = async () => { try { $('pw').value = (await get('/adm/api/password')).password; } catch (e) { fail(e.message); } };
    // группы как у коллеги
    let lt = 0;
    $('nLike').addEventListener('input', () => { clearTimeout(lt); lt = setTimeout(async () => {
      const q = $('nLike').value.trim(), box = $('nLikeList');
      if (q.length < 2) { box.innerHTML = ''; return; }
      try {
        const users = (await get('/adm/api/search?q=' + encodeURIComponent(q))).items.filter(x => x.kind === 'user').slice(0, 6);
        box.innerHTML = users.map(x => `<button type="button" class="ad-likebtn" data-g="${esc(x.guid)}">${esc(x.fio || x.login)} <small>${esc(x.login)} · ${esc(x.path)}</small></button>`).join('')
          || '<div class="ad-empty sm">Не найдено</div>';
      } catch (e) { box.innerHTML = `<div class="ad-empty sm err">${esc(e.message)}</div>`; }
    }, 300); });
    $('nLikeList').addEventListener('click', async e => {
      const b = e.target.closest('[data-g]'); if (!b) return;
      try {
        const d = await get('/adm/api/groups/' + b.dataset.g), box = $('nGroups');
        $('nLikeList').innerHTML = ''; $('nLike').value = `${d.fio || d.login} (${d.login})`;
        box.hidden = false;
        box.innerHTML = d.groups.length ? d.groups.map(g => `<label class="ad-chk sm"><input type="checkbox" value="${esc(g.dn)}" ${g.mine ? 'checked' : ''}><span>${esc(g.name)}${g.mine ? '' : ' <small>вне управляемых папок — AD может не дать</small>'}</span></label>`).join('')
          : '<div class="ad-empty sm">У него нет групп, кроме основной</div>';
      } catch (err) { fail(err.message); }
    });
    $('nFio').focus();
  }

  async function dlgNewPc() {
    const ous = await ousList();
    modal('Новый компьютер', `
      <label class="f"><span>Ф.И.О. владельца (пойдёт в «Описание» — по нему портал найдёт его ПК)</span><input type="text" id="cFio" maxlength="200" autocomplete="off"></label>
      <label class="f"><span>Имя компьютера</span><input type="text" id="cName" class="mono" maxlength="15" spellcheck="false" placeholder="ABDIRASULOV-JN"><small id="cBusy" class="ad-busy"></small></label>
      ${ouPicker('', 'Папка (отдел)')}
      <div class="ad-note">Компьютер заводится заранее: потом его вводят в домен под этим же именем, и он сразу окажется в нужной папке.</div>`,
    foot('Завести'), async () => {
      const ou = pick(); if (!ou) throw new Error('Выберите папку');
      const d = await post('/adm/api/create/pc', { name: $('cName').value, ou, descr: $('cFio').value });
      showCreated('pc', d.guid);
      report('Компьютер заведён', d.steps);
    });
    touched($('cName'));
    const pick = bindOus(ous, '');
    let t = 0;
    const check = () => { clearTimeout(t); t = setTimeout(async () => {
      try {
        const d = await get('/adm/api/suggest?' + new URLSearchParams({ fio: $('cFio').value, pc: $('cName').dataset.t ? $('cName').value : '' }));
        fill($('cName'), d.pc);
        busyMark($('cBusy'), $('cName').value ? d.taken.pc : undefined, 'Компьютер');
      } catch (e) { /* не обязательно */ }
    }, 350); };
    $('cFio').addEventListener('input', check); $('cName').addEventListener('input', check);
    $('cFio').focus();
  }

  async function dlgNewOu() {
    const ous = await ousList();
    modal('Новая папка (OU)', `
      ${ouPicker('', 'Внутри папки')}
      <label class="f"><span>Название</span><input type="text" id="oName" maxlength="64" placeholder="Например: Цех 3" autocomplete="off"></label>
      <label class="f"><span>Описание <small class="ad-hint">необязательно</small></span><input type="text" id="oDescr" maxlength="200"></label>`,
    foot('Создать'), async () => {
      const parent = pick(); if (!parent) throw new Error('Выберите, внутри какой папки создать');
      const d = await post('/adm/api/create/ou', { parent, name: $('oName').value, descr: $('oDescr').value });
      st.ous = null;
      report('Папка создана', d.steps);
    });
    const pick = bindOus(ous, '');
    $('ouQ').focus();
  }

  function showCreated(kind, guid) {
    if (st.view !== 'search') { st.view = 'search'; st.flag = ''; setNav(); renderSearch(); }
    if (guid) st.sel = { kind, guid, data: null };
  }

  function setNav() {
    document.querySelectorAll('.ps-side [data-flag], .ps-side [data-view]').forEach(a => {
      a.classList.toggle('on', st.view === 'search' ? a.dataset.flag === st.flag && !a.dataset.view : a.dataset.view === st.view);
    });
  }
  document.querySelector('.ps-side').addEventListener('click', e => {
    const a = e.target.closest('[data-flag], [data-view], [data-new]'); if (!a) return;
    e.preventDefault();
    if (a.dataset.new) {
      ({ user: dlgNewUser, pc: dlgNewPc, ou: dlgNewOu })[a.dataset.new]().catch(err => toast(err.message));
      return;
    }
    if (a.dataset.view) { st.view = a.dataset.view; setNav(); (st.view === 'log' ? renderLog : renderSettings)(); return; }
    st.view = 'search'; st.flag = a.dataset.flag; st.sel = null; st.items = [];
    setNav(); renderSearch(); load();
  });

  renderSearch();
  // ссылка на карточку: /adm/#user/<guid> (из заявки «TO DO») или #pc/<guid>
  const deep = location.hash.match(/^#(user|pc)\/([0-9a-f-]{36})$/i);
  if (deep) open(deep[1].toLowerCase(), deep[2].toLowerCase());
  // новая учётка по заявке «Приём на работу»: /adm/#new/user?fio=…&title=…&dep=…&phone=…&onboard=<id заявки>
  const nu = location.hash.match(/^#new\/user\?(.*)$/);
  if (nu) {
    const q = new URLSearchParams(nu[1]);
    window.history.replaceState(null, '', location.pathname + location.search);
    if (!R.c) toast('Заводить учётки вам не разрешено — права выдаёт администратор портала');
    else dlgNewUser({ fio: q.get('fio') || '', title: q.get('title') || '', dep: q.get('dep') || '', phone: q.get('phone') || '',
      onboard: /^\d+$/.test(q.get('onboard') || '') ? q.get('onboard') : '' }).catch(err => toast(err.message));
  }
})();
