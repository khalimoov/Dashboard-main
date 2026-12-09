/* «TO DO»: горячие клавиши (как в Linear) и палитра команд Ctrl+K.
   Клавиша определяется по e.code — работает и в русской раскладке (C = С, S = Ы…). В полях ввода клавиши молчат.
   В портале Ctrl+K открывает общий поиск (portal/static/shell.js): команды модуля отдаются ему через window.psCommands. */
(() => {
  'use strict';
  const { esc, $, $$ } = TK;
  const B = TK.base;

  // над чем действовать: выделенные в списке / на доске, иначе открытая задача
  const targets = () => {
    if (TK.list) { const s = TK.list.selected(); if (s.length) return s; }
    if (TK.board) { const s = TK.board.selected(); if (s.length) return s; }
    if (TK.view && TK.view.current()) return [TK.view.current()];
    if (TK.inbox && TK.inbox.current() && TK.view) return [];
    return [];
  };
  const anchorOf = issue => issue && (document.querySelector(`.tk-row.cur[data-id="${issue.id}"]`) || document.querySelector(`.tk-card.cur[data-id="${issue.id}"]`)
    || document.querySelector(`.tk-row[data-id="${issue.id}"], .tk-card[data-id="${issue.id}"]`));
  const edit = field => {
    const t = targets();
    if (!t.length) { TK.toast('Сначала выберите задачу: J / K или щелчок', 'err'); return; }
    const viewIssue = TK.view && TK.view.current();
    const panelShowsIt = viewIssue && t.length === 1 && t[0].id === viewIssue.id && (TK.peekOpen() || document.getElementById('tkIssue') || document.getElementById('tkInboxView'));
    if (panelShowsIt) TK.view.edit(field);
    else TK.bulkEdit(field, t, anchorOf(t[0]));
  };
  const assignMe = () => {
    const t = targets(); if (!t.length) return;
    const me = TK.meta.me.id, all = t.every(i => i.assignee_id === me);
    if (t.length === 1) TK.update(t[0], { assignee_id: all ? null : me }).then(r => { if (r && TK.view && TK.view.current() && TK.view.current().id === t[0].id) TK.view.reload(); });
    else TK.bulk(t, { assignee_id: all ? null : me });
  };
  const teamPage = () => location.pathname.match(/\/team\/([A-Z0-9]+)(\/board)?/);

  // ------------------------------------------------------------------ команды (палитра и справка)
  const cmds = () => {
    const t = targets(), one = t.length === 1 ? t[0] : null, out = [];
    const tgt = one ? one.ident : t.length ? `выбрано ${t.length}` : '';
    if (t.length) {
      out.push(
        { t: 'Сменить статус…', s: tgt, k: 'S', run: () => edit('state') },
        { t: 'Приоритет…', s: tgt, k: 'P', run: () => edit('priority') },
        { t: 'Исполнитель…', s: tgt, k: 'A', run: () => edit('assignee') },
        { t: 'Назначить себе', s: tgt, k: 'I', run: assignMe },
        ...(t.every(i => i.kind === 'request') ? [] : [{ t: 'Метки…', s: tgt, k: 'L', run: () => edit('labels') }]),
        { t: 'Проект…', s: tgt, k: 'Shift P', run: () => edit('project') },
        { t: 'Срок…', s: tgt, k: 'Shift D', run: () => edit('due') },
        { t: 'Для кого / учётная запись…', s: tgt, k: 'R', run: () => edit('requester') });
      if (t.every(i => i.kind === 'request')) out.push(
        { t: 'Оборудование…', s: tgt, run: () => edit('equipment') }, { t: 'Вид проблемы…', s: tgt, run: () => edit('problem') },
        { t: 'Программа…', s: tgt, run: () => edit('program') }, { t: 'ПК…', s: tgt, run: () => edit('pc') });
      if (one && one.kind === 'request' && TK.repairStart) out.push({ t: 'Отправить в ремонт…', s: tgt, run: () => TK.repairStart(one).then(d => d && TK.view && TK.view.reload()) });
      out.push({ t: t.every(i => i.archived) ? 'Вернуть из архива' : 'В архив', s: tgt, run: () => TK.archive(t, !t.every(i => i.archived)) });
      if (one) out.push({ t: 'Перенести в группу…', s: tgt, run: () => edit('team') },
        { t: 'Скопировать ссылку', s: tgt, k: 'Ctrl Shift ,', run: () => TK.copyLink(one) },
        { t: 'Открыть задачу', s: tgt, k: 'Enter', run: () => { location.href = TK.url(one); } });
      out.push({ t: 'Удалить…', s: tgt, k: 'Delete', run: () => TK.remove(t) });
    }
    out.push({ t: 'Новая задача', s: 'Создать', k: 'C', run: () => TK.createIssue(TK.newDefaults ? TK.newDefaults() : {}) },
      { t: 'Новая заявка', s: 'Создать', k: 'Shift C', run: () => TK.createIssue({ kind: 'request' }) },
      { t: 'Приём сотрудника на работу…', s: 'Создать', run: () => TK.createOnboard && TK.createOnboard() },
      { t: 'Перевод сотрудника в другой отдел…', s: 'Создать', run: () => TK.createTransfer && TK.createTransfer() },
      { t: 'Увольнение сотрудника…', s: 'Создать', run: () => TK.createOffboard && TK.createOffboard() },
      { t: 'Заявки', s: 'Перейти', k: 'G Z', run: () => { location.href = B + '/requests'; } },
      { t: 'Ремонты', s: 'Перейти', run: () => { location.href = B + '/repairs'; } },
      { t: 'Сводка по заявкам', s: 'Перейти', run: () => { location.href = B + '/summary'; } },
      { t: 'Экспорт заявок', s: 'Перейти', run: () => { location.href = B + '/export'; } },
      { t: 'Сотрудники ИТ — кто чем занят', s: 'Перейти', run: () => { location.href = B + '/staff'; } },
      { t: 'Новый проект', s: 'Создать', run: () => { location.href = B + '/projects#new'; } },
      { t: 'Входящие', s: 'Перейти', k: 'G I', run: () => { location.href = B + '/inbox'; } },
      { t: 'Мои задачи', s: 'Перейти', k: 'G M', run: () => { location.href = B + '/'; } },
      { t: 'Проекты', s: 'Перейти', k: 'G P', run: () => { location.href = B + '/projects'; } },
      { t: 'Roadmap', s: 'Перейти', k: 'G R', run: () => { location.href = B + '/roadmap'; } },
      { t: 'Сотрудники', s: 'Перейти', run: () => { location.href = B + '/people'; } },
      ...(TK.meta.me.lead ? [] : [{ t: 'Настройки', s: 'Перейти', run: () => { location.href = B + '/settings'; } }]));
    TK.meta.teams.forEach(tm => out.push({ t: `${tm.name} — задачи`, s: 'Группа ' + tm.key, run: () => { location.href = `${B}/team/${tm.key}`; } },
      { t: `${tm.name} — доска`, s: 'Группа ' + tm.key, run: () => { location.href = `${B}/team/${tm.key}/board`; } },
      { t: `${tm.name} — бэклог`, s: 'Группа ' + tm.key, run: () => { location.href = `${B}/team/${tm.key}?view=backlog`; } }));
    if (teamPage()) out.push({ t: teamPage()[2] ? 'Показать списком' : 'Показать доской', s: 'Вид', k: 'Ctrl B', run: toggleBoard });
    out.push({ t: 'Тёмная / светлая тема', s: 'Оформление', run: () => { const b = document.getElementById('themeBtn'); if (b) b.click(); } },
      { t: 'Горячие клавиши', s: 'Справка', k: '?', run: () => TK.help() });
    return out;
  };
  // для общего поиска портала: [{t, s, k, run}]
  window.psCommands = cmds;

  const toggleBoard = () => { const m = teamPage(); if (m) location.href = `${B}/team/${m[1]}${m[2] ? '' : '/board'}`; };

  // ------------------------------------------------------------------ палитра Ctrl+K (если нет общего поиска портала)
  let pal = null;
  TK.palette = () => {
    const portal = document.getElementById('psFind');
    if (portal) { portal.click(); return; }
    if (pal) { $('input', pal).select(); return; }
    let list = [], cur = 0, seq = 0, timer;
    pal = document.createElement('div');
    pal.className = 'ps-find'; pal.setAttribute('role', 'dialog'); pal.setAttribute('aria-modal', 'true'); pal.setAttribute('aria-label', 'Поиск и команды');
    pal.innerHTML = `<div class="ps-find-in"><div class="ps-find-q"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>
      <input type="search" placeholder="Команда, номер задачи SET-42, слова из названия, проект, сотрудник…" autocomplete="off" spellcheck="false" aria-label="Поиск и команды"><kbd>Esc</kbd></div>
      <div class="ps-find-list" role="listbox"></div>
      <div class="ps-find-foot"><span><kbd>↑</kbd><kbd>↓</kbd> выбор</span><span><kbd>Enter</kbd> выполнить</span><span><kbd>Ctrl</kbd>+<kbd>Enter</kbd> в новой вкладке</span><span class="ps-find-fill"></span><span><kbd>?</kbd> все клавиши</span></div></div>`;
    document.body.appendChild(pal);
    document.documentElement.classList.add('ps-find-open');
    const input = $('input', pal), box = $('.ps-find-list', pal);
    const norm = s => String(s || '').toLowerCase().replace(/ё/g, 'е');
    const draw = (found = []) => {
      const q = norm(input.value.trim());
      const commands = cmds().filter(c => !q || norm(c.t + ' ' + c.s).includes(q)).slice(0, q ? 8 : 14).map(c => Object.assign({ g: 'Команды' }, c));
      list = commands.concat(found);
      if (cur >= list.length) cur = 0;
      let g = '';
      box.innerHTML = list.length ? list.map((it, i) => {
        const head = it.g !== g ? `<div class="ps-find-g">${esc(it.g)}</div>` : '';
        g = it.g;
        return `${head}<a class="ps-find-it${i === cur ? ' on' : ''}" ${it.u ? `href="${esc(it.u)}"` : 'href="#"'} data-i="${i}" role="option" aria-selected="${i === cur}">
          <span class="ps-find-ico">${it.st ? TK.stateIcon({ type: it.st, color: it.sc }) : it.g === 'Команды' ? '›' : it.g === 'Проекты' ? TK.icon.project : it.g === 'Сотрудники' ? TK.icon.person : '•'}</span>
          <span class="ps-find-t"><b>${esc(it.t)}</b>${it.s ? `<small>${esc(it.s)}</small>` : ''}</span>${it.k ? `<em>${esc(it.k)}</em>` : ''}</a>`;
      }).join('') : '<div class="ps-find-none">Ничего не нашлось</div>';
      const on = $('.on', box); if (on) on.scrollIntoView({ block: 'nearest' });
    };
    const search = () => {
      const q = input.value.trim(), my = ++seq;
      cur = 0; draw();
      clearTimeout(timer);
      if (!q) return;
      timer = setTimeout(async () => {
        try {
          const d = await TK.api('GET', '/search?q=' + encodeURIComponent(q));
          if (my !== seq) return;
          draw([].concat(...d.groups.map(gr => gr.items.map(x => Object.assign({ g: gr.title }, x)))));
        } catch (e) { /* без результатов поиска */ }
      }, 150);
    };
    const close = () => { if (!pal) return; pal.remove(); pal = null; document.documentElement.classList.remove('ps-find-open'); };
    const go = (i, newTab) => {
      const it = list[i]; if (!it) return;
      if (it.u) { close(); if (newTab) window.open(it.u, '_blank'); else location.href = it.u; return; }
      close(); setTimeout(() => it.run(), 0);
    };
    input.addEventListener('input', search);
    input.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown') { cur = Math.min(list.length - 1, cur + 1); draw(list.filter(x => x.g !== 'Команды')); e.preventDefault(); }
      else if (e.key === 'ArrowUp') { cur = Math.max(0, cur - 1); draw(list.filter(x => x.g !== 'Команды')); e.preventDefault(); }
      else if (e.key === 'Enter') { e.preventDefault(); go(cur, e.ctrlKey || e.metaKey); }
      else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); }
    });
    box.addEventListener('click', e => { const a = e.target.closest('[data-i]'); if (!a) return; if (e.ctrlKey || e.metaKey) return; e.preventDefault(); go(+a.dataset.i); });
    pal.addEventListener('mousedown', e => { if (e.target === pal) close(); });
    draw();
    input.focus();
  };

  // ------------------------------------------------------------------ справка
  const HELP = [
    ['Везде', [['C', 'Новая задача (на странице заявок — заявка)'], ['Shift C', 'Новая заявка'], ['Ctrl K', 'Поиск и команды'],
      ['G I · G M · G Z', 'Входящие · Мои задачи · Заявки'], ['G P · G R', 'Проекты · Roadmap'], ['?', 'Эта справка']]],
    ['Список и доска', [['J / K, ↓ / ↑', 'Следующая / предыдущая задача'], ['← / →', 'Соседняя колонка доски'], ['Пробел', 'Боковая панель задачи'], ['Enter', 'Открыть задачу'],
      ['X', 'Выделить'], ['Shift J / K', 'Выделять подряд'], ['Ctrl A', 'Выделить все'], ['Esc', 'Снять выделение, закрыть панель'], ['F', 'Фильтр'], ['/', 'Поиск по названию'], ['Ctrl B', 'Список ↔ доска']]],
    ['Задача (выбранные)', [['S', 'Статус'], ['P', 'Приоритет (в панели: цифры 0–4)'], ['A', 'Исполнитель'], ['I', 'Назначить себе'], ['L', 'Метки'], ['R', 'Для кого'],
      ['Shift P', 'Проект'], ['Shift D', 'Срок'], ['E', 'Переименовать'], ['M', 'Комментарий'], ['Shift A', 'В архив / из архива'], ['Delete', 'Удалить'], ['Ctrl Enter', 'Сохранить, отправить']]],
    ['Входящие', [['J / K', 'Следующее / предыдущее'], ['E', 'Прочитано / не прочитано'], ['H', 'Напомнить завтра']]],
  ];
  TK.help = () => {
    if ($('.tk-help')) return;
    const w = document.createElement('div');
    w.className = 'tk-modal tk-help';
    w.innerHTML = `<div class="tk-dialog" role="dialog" aria-modal="true" aria-label="Горячие клавиши"><div class="tk-dialog-h"><b>Горячие клавиши</b><span class="tk-fill"></span><button type="button" class="btn icon ghost sm" aria-label="Закрыть">${TK.icon.x}</button></div>
      <div class="tk-help-b">${HELP.map(([h, rows]) => `<section><h3>${esc(h)}</h3><dl>${rows.map(([k, v]) => `<dt>${k.split(' · ').map(x => x.split(' ').map(y => /^[\/\-↓↑←→]$|^или$/.test(y) ? esc(y) : `<kbd>${esc(y)}</kbd>`).join(' ')).join(' · ')}</dt><dd>${esc(v)}</dd>`).join('')}</dl></section>`).join('')}</div>
      <div class="tk-dialog-f muted tk-small">Клавиши работают в любой раскладке. В полях ввода они не срабатывают — Esc выводит из поля.</div></div>`;
    document.body.appendChild(w);
    const close = () => { w.remove(); document.removeEventListener('keydown', k, true); };
    const k = e => { if (e.key === 'Escape' || e.key === '?') { e.preventDefault(); e.stopPropagation(); close(); } };
    document.addEventListener('keydown', k, true);
    w.addEventListener('mousedown', e => { if (e.target === w || e.target.closest('button')) close(); });
  };

  // ------------------------------------------------------------------ обработка клавиш
  let gPrefix = 0;
  const typing = el => el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
  const busy = () => $('.tk-pick') || $('.tk-modal') || pal;
  const KEY = e => (e.code || '').replace(/^Key/, '').replace(/^Digit/, '');

  document.addEventListener('keydown', e => {
    const k = KEY(e);
    // Ctrl+K — палитра (если нет общего поиска портала: там Ctrl+K ловит shell.js)
    if ((e.ctrlKey || e.metaKey) && !e.altKey && !e.shiftKey && k === 'K' && !document.getElementById('psFind')) { e.preventDefault(); TK.palette(); return; }
    if (typing(e.target)) {
      if (e.key === 'Escape' && !busy()) e.target.blur();
      return;
    }
    if (busy() || e.altKey) return;
    const ctrl = e.ctrlKey || e.metaKey;
    if (ctrl) {
      if (k === 'B' && teamPage()) { e.preventDefault(); toggleBoard(); }
      else if (k === 'A' && (TK.list || TK.board)) { e.preventDefault(); (TK.list || TK.board).selectAll(); }
      else if (e.shiftKey && e.code === 'Comma') { const t = targets(); if (t.length === 1) { e.preventDefault(); TK.copyLink(t[0]); } }
      return;
    }
    if (gPrefix && Date.now() - gPrefix < 1200) {
      gPrefix = 0;
      const to = { I: '/inbox', M: '/', P: '/projects', R: '/roadmap', S: TK.meta.me.lead ? null : '/settings', Z: '/requests' }[k];
      if (to) { e.preventDefault(); location.href = B + to; return; }
      if (k === 'B') { const m = teamPage(); if (m) { e.preventDefault(); location.href = `${B}/team/${m[1]}/board`; return; } }
    }
    if (e.key === '?' || (e.code === 'Slash' && e.shiftKey)) { e.preventDefault(); TK.help(); return; }
    if (e.code === 'Slash') { if (TK.focusSearch) { e.preventDefault(); TK.focusSearch(); } return; }
    if (e.key === 'Escape') {
      if (TK.list && TK.list.clearSel()) return;
      if (TK.board && TK.board.clearSel()) return;
      TK.closePeek();
      return;
    }
    const nav = TK.inbox || TK.board || TK.list;
    const down = k === 'J' || e.key === 'ArrowDown', up = k === 'K' || e.key === 'ArrowUp';
    if ((down || up) && nav) {
      e.preventDefault();
      if (e.shiftKey && nav.extend) nav.extend(down ? 1 : -1); else nav.move(down ? 1 : -1);
      return;
    }
    if ((e.key === 'ArrowLeft' || e.key === 'ArrowRight') && TK.board) { e.preventDefault(); TK.board.col(e.key === 'ArrowRight' ? 1 : -1); return; }
    if (e.key === 'Enter' && nav && nav.open) { e.preventDefault(); nav.open(); return; }
    if (e.key === 'Enter' && TK.inbox) { const n = TK.inbox.current(); if (n && n.ident) location.href = TK.url(n.ident); return; }
    if (e.code === 'Space' && nav && nav.peek) { e.preventDefault(); nav.peek(); return; }
    if (e.key === 'Delete') { const t = targets(); if (t.length) { e.preventDefault(); TK.remove(t); } return; }
    if (e.shiftKey) {
      if (k === 'P') { e.preventDefault(); edit('project'); }
      else if (k === 'D') { e.preventDefault(); edit('due'); }
      else if (k === 'C') { e.preventDefault(); TK.createIssue(Object.assign({}, TK.newDefaults ? TK.newDefaults() : {}, { kind: 'request' })); }
      else if (k === 'A') { const t = targets(); if (t.length) { e.preventDefault(); TK.archive(t, !t.every(i => i.archived)); } }
      else if ((k === 'J' || k === 'K') && nav && nav.extend) { e.preventDefault(); nav.extend(k === 'J' ? 1 : -1); }
      return;
    }
    if (TK.inbox && (k === 'E' || k === 'H')) { e.preventDefault(); k === 'E' ? TK.inbox.read() : TK.inbox.snooze(); return; }
    const act = {
      C: () => TK.createIssue(TK.newDefaults ? TK.newDefaults() : {}),
      S: () => edit('state'), P: () => edit('priority'), A: () => edit('assignee'), L: () => edit('labels'), R: () => edit('requester'),
      I: assignMe, X: () => (TK.list || TK.board) && (TK.list || TK.board).toggle(),
      F: () => TK.focusFilter && TK.focusFilter(),
      E: () => { if (TK.view && TK.view.current() && (TK.peekOpen() || document.getElementById('tkIssue'))) TK.view.title(); },
      M: () => { if (TK.view && TK.view.current() && (TK.peekOpen() || document.getElementById('tkIssue') || document.getElementById('tkInboxView'))) TK.view.comment(); },
      G: () => { gPrefix = Date.now(); },
    }[k];
    if (act) { e.preventDefault(); act(); }
  });
})();
