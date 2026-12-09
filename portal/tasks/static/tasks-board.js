/* «TO DO»: Kanban-доска группы. Колонки — статусы группы в их порядке, карточки перетаскиваются между колонками
   и внутри колонки (POST /tasks/api/issues/<id>/move: новый статус и место между соседями).
   Клавиши: J/K — по колонке, ←/→ — между колонками, Пробел — панель, Enter — открыть, X — выделить. */
(() => {
  'use strict';
  const { esc, $, $$ } = TK;

  TK.boardPage = el => {
    const teamId = +el.dataset.team;
    const key = 'tk.board.' + teamId;
    const saved = TK.store.get(key, {});
    const state = { filters: saved.filters || {}, q: '', hidden: saved.hidden || null };
    const states = TK.states(teamId);
    if (!state.hidden) state.hidden = states.filter(s => s.type === 'backlog' || s.type === 'canceled').map(s => s.id);
    let issues = [], cur = null, dragging = null;
    const sel = new Set();
    const bar = document.getElementById('tkBar');
    const save = () => TK.store.set(key, { filters: state.filters, hidden: state.hidden });
    const fb = TK.filterBar(bar, state, () => { save(); render(); }, { noGroup: true });
    // какие колонки показывать — справа в строке фильтров
    const colsBtn = document.createElement('button');
    colsBtn.type = 'button'; colsBtn.className = 'btn sm ghost'; colsBtn.textContent = 'Колонки';
    colsBtn.title = 'Какие статусы показывать на доске';
    colsBtn.onclick = async () => {
      const shown = states.filter(s => !state.hidden.includes(s.id)).map(s => s.id);
      const v = await TK.pick({ anchor: colsBtn, title: 'Колонки доски', multi: true, value: shown, items: states.map(s => ({ id: s.id, label: s.name, html: TK.stateIcon(s) })) });
      if (v === undefined) return;
      state.hidden = states.map(s => s.id).filter(id => !v.includes(id));
      save(); render();
    };

    TK.newDefaults = () => ({ team_id: teamId, state_id: cur ? (issues.find(i => i.id === cur) || {}).state && issues.find(i => i.id === cur).state.id : undefined });

    async function load() {
      if (dragging) return;
      try {
        const d = await TK.api('GET', `/issues?team=${teamId}&view=all`);
        issues = d.issues; TK.setRev(d.rev);
        render();
      } catch (e) { el.innerHTML = `<div class="tk-empty-big">${esc(e.message)}</div>`; }
    }
    const columns = () => states.filter(s => !state.hidden.includes(s.id));
    const inCol = (list, sid) => list.filter(i => i.state.id === sid).sort((a, b) => a.sort - b.sort || b.id - a.id);

    function card(i) {
      const labels = (i.labels || []).map(id => TK.label(id)).filter(Boolean);
      return `<article class="tk-card${sel.has(i.id) ? ' sel' : ''}${cur === i.id ? ' cur' : ''}" draggable="true" data-id="${i.id}" tabindex="-1">
        <div class="tk-card-h"><span class="tk-ident">${esc(i.ident)}</span><span class="tk-fill"></span>
          <button type="button" class="tk-cell-a" data-f="assignee" title="${esc(i.assignee ? i.assignee.name : 'Не назначен')}">${TK.avatar(i.assignee, 'xs')}</button></div>
        <a class="tk-card-t" href="${TK.url(i)}" draggable="false" tabindex="-1">${esc(i.title)}</a>
        <div class="tk-card-f">
          <button type="button" class="tk-cell-p" data-f="priority" title="Приоритет: ${esc(TK.PRIO[i.priority])}">${TK.prioIcon(i.priority)}</button>
          ${labels.map(TK.labelChip).join('')}
          ${i.requester ? `<span class="tk-req" title="Для кого: ${esc(i.requester.name)}">${TK.icon.person}${esc(TK.shortName(i.requester.name))}</span>` : ''}
          ${i.project ? `<span class="tk-prj" title="Проект: ${esc(i.project.name)}">${TK.icon.project}${esc(i.project.name)}</span>` : ''}
          ${i.due ? `<button type="button" class="tk-due ${TK.dueClass(i.due, i.state.type)}" data-f="due">${TK.icon.due}${esc(TK.dueText(i.due))}</button>` : ''}${i.kind === 'request' ? TK.slaBadge(i) : ''}
          ${i.children ? `<span class="tk-subcnt">${TK.icon.sub}${i.children_done}/${i.children}</span>` : ''}
          ${i.comments ? `<span class="tk-cc">${TK.icon.comment}${i.comments}</span>` : ''}
        </div></article>`;
    }

    function render() {
      const list = TK.applyFilters(issues, state);
      fb.draw(issues); fb.count(list.length);
      const r = $('.tk-bar-r', bar); if (r && !r.contains(colsBtn)) r.prepend(colsBtn);
      el.innerHTML = columns().map(s => {
        const items = inCol(list, s.id);
        return `<section class="tk-col" data-state="${s.id}" aria-label="${esc(s.name)}">
          <h2 class="tk-col-h">${TK.stateIcon(s)}<span>${esc(s.name)}</span><b>${items.length}</b><span class="tk-fill"></span>
            <button type="button" class="btn icon ghost sm" data-add="${s.id}" title="Новая задача в «${esc(s.name)}»" aria-label="Новая задача в статусе ${esc(s.name)}">+</button></h2>
          <div class="tk-col-b">${items.map(card).join('') || '<div class="tk-col-empty">Перетащите сюда</div>'}</div></section>`;
      }).join('') || '<div class="tk-empty-big">Все колонки скрыты — включите их кнопкой «Колонки»</div>';
      selBar();
    }
    const visible = () => { const list = TK.applyFilters(issues, state); return columns().map(s => inCol(list, s.id)); };
    function mark(scroll) {
      $$('.tk-card.cur', el).forEach(c => c.classList.remove('cur'));
      const c = cur && el.querySelector(`.tk-card[data-id="${cur}"]`);
      if (c) { c.classList.add('cur'); if (scroll) c.scrollIntoView({ block: 'nearest', inline: 'nearest' }); }
    }
    function selBar() {
      let b = document.getElementById('tkSel');
      if (!sel.size) { if (b) b.remove(); return; }
      if (!b) { b = document.createElement('div'); b.id = 'tkSel'; b.className = 'tk-selbar'; document.body.appendChild(b); }
      b.innerHTML = `<b>Выбрано: ${sel.size}</b><button type="button" data-b="state">Статус</button><button type="button" data-b="assignee">Исполнитель</button>
        <button type="button" data-b="priority">Приоритет</button><button type="button" data-b="labels">Метка</button><button type="button" data-b="project">Проект</button>
        <button type="button" data-b="del" class="danger">Удалить</button><button type="button" data-b="clear" aria-label="Снять выделение">${TK.icon.x}</button>`;
      b.onclick = e => {
        const x = e.target.closest('[data-b]'); if (!x) return;
        const items = issues.filter(i => sel.has(i.id));
        if (x.dataset.b === 'clear') { sel.clear(); render(); } else if (x.dataset.b === 'del') TK.remove(items); else TK.bulkEdit(x.dataset.b, items, x);
      };
    }

    // ---- щелчки
    el.addEventListener('click', e => {
      const add = e.target.closest('[data-add]');
      if (add) { TK.createIssue({ team_id: teamId, state_id: +add.dataset.add }); return; }
      const c = e.target.closest('.tk-card'); if (!c) return;
      const it = issues.find(i => i.id === +c.dataset.id);
      cur = it.id; mark();
      const f = e.target.closest('[data-f]');
      if (f) { e.preventDefault(); TK.edit(f.dataset.f, it, f); return; }
      if (e.shiftKey) { e.preventDefault(); sel.has(it.id) ? sel.delete(it.id) : sel.add(it.id); render(); return; }
      if (e.ctrlKey || e.metaKey) return;
      e.preventDefault();
      TK.peek(it.ident);
    });
    el.addEventListener('dblclick', e => { const c = e.target.closest('.tk-card'); if (c && !e.target.closest('[data-f]')) location.href = TK.url(issues.find(i => i.id === +c.dataset.id)); });

    // ---- перетаскивание
    let ph = null;
    const placeholder = () => { if (!ph) { ph = document.createElement('div'); ph.className = 'tk-card-ph'; } return ph; };
    el.addEventListener('dragstart', e => {
      const c = e.target.closest('.tk-card'); if (!c) return;
      dragging = +c.dataset.id;
      e.dataTransfer.effectAllowed = 'move';
      try { e.dataTransfer.setData('text/plain', issues.find(i => i.id === dragging).ident); } catch (err) { /* */ }
      placeholder().style.height = c.offsetHeight + 'px';
      setTimeout(() => c.classList.add('dragging'), 0);
    });
    el.addEventListener('dragend', () => {
      $$('.tk-card.dragging', el).forEach(c => c.classList.remove('dragging'));
      if (ph) ph.remove();
      $$('.tk-col.over', el).forEach(c => c.classList.remove('over'));
      setTimeout(() => { dragging = null; }, 50);
    });
    el.addEventListener('dragover', e => {
      if (!dragging) return;
      const col = e.target.closest('.tk-col'); if (!col) return;
      e.preventDefault();
      $$('.tk-col.over', el).forEach(c => c !== col && c.classList.remove('over'));
      col.classList.add('over');
      const body = $('.tk-col-b', col), cards = $$('.tk-card:not(.dragging)', body);
      const empty = $('.tk-col-empty', body); if (empty) empty.remove();
      const after = cards.find(c => { const r = c.getBoundingClientRect(); return e.clientY < r.top + r.height / 2; });
      body.insertBefore(placeholder(), after || null);
    });
    el.addEventListener('drop', async e => {
      if (!dragging) return;
      const col = e.target.closest('.tk-col'); if (!col) return;
      e.preventDefault();
      const id = dragging, it = issues.find(i => i.id === id), sid = +col.dataset.state;
      const body = $('.tk-col-b', col);
      const seq = Array.from(body.children).filter(x => x.classList.contains('tk-card') && !x.classList.contains('dragging') || x === ph);
      const at = seq.indexOf(ph);
      const prev = at > 0 ? +seq[at - 1].dataset.id : null, next = at >= 0 && seq[at + 1] ? +seq[at + 1].dataset.id : null;
      const same = it.state.id === sid && ((prev && prev === neighbour(it, -1)) || (!prev && next === neighbour(it, 1)));
      if (ph) ph.remove();
      if (same) { dragging = null; return; }
      // сразу на месте, потом — сервер
      const st = TK.states(teamId).find(s => s.id === sid);
      const ps = prev ? issues.find(i => i.id === prev).sort : null, ns = next ? issues.find(i => i.id === next).sort : null;
      it.state = Object.assign({}, it.state, { id: st.id, name: st.name, type: st.type, color: st.color });
      it.sort = ps != null && ns != null ? (ps + ns) / 2 : ps != null ? ps + 1024 : ns != null ? ns - 1024 : 0;
      cur = id; dragging = null; render(); mark();
      try {
        const d = await TK.api('POST', `/issues/${id}/move`, { state_id: sid, prev_id: prev, next_id: next });
        Object.assign(it, d.issue); TK.emit('issue', d.issue);
      } catch (err) { TK.fail(err); load(); }
    });
    const neighbour = (it, d) => { const col = inCol(issues, it.state.id); const k = col.findIndex(x => x.id === it.id); const n = col[k + d]; return n ? n.id : null; };

    TK.on('issue', upd => { const i = issues.findIndex(x => x.id === upd.id); if (i >= 0) { issues[i] = Object.assign({}, issues[i], upd); render(); mark(); } });
    TK.on('reload', load);
    TK.on('removed', ids => ids.forEach(id => sel.delete(id)));
    TK.watch(load);

    // ---- клавиши (tasks-keys.js)
    const pos = () => { const cols = visible(); for (let c = 0; c < cols.length; c++) { const r = cols[c].findIndex(i => i.id === cur); if (r >= 0) return [c, r, cols]; } return [-1, -1, cols]; };
    const curIssue = () => issues.find(i => i.id === cur) || null;
    TK.board = {
      move: d => {
        let [c, r, cols] = pos();
        if (c < 0) { c = cols.findIndex(x => x.length); if (c < 0) return; r = d > 0 ? -1 : cols[c].length; }
        const n = cols[c][Math.max(0, Math.min(cols[c].length - 1, r + d))];
        if (n) { cur = n.id; mark(true); if (TK.peekOpen()) TK.peek(n.ident); }
      },
      col: d => {
        let [c, r, cols] = pos();
        if (c < 0) { TK.board.move(1); return; }
        for (let k = c + d; k >= 0 && k < cols.length; k += d) {
          if (cols[k].length) { const n = cols[k][Math.min(r, cols[k].length - 1)]; cur = n.id; mark(true); if (TK.peekOpen()) TK.peek(n.ident); return; }
        }
      },
      current: curIssue,
      selected: () => sel.size ? issues.filter(i => sel.has(i.id)) : (curIssue() ? [curIssue()] : []),
      toggle: () => { if (cur) { sel.has(cur) ? sel.delete(cur) : sel.add(cur); render(); mark(); } },
      extend: d => { if (cur) sel.add(cur); TK.board.move(d); if (cur) sel.add(cur); render(); mark(); },
      clearSel: () => { if (!sel.size) return false; sel.clear(); render(); mark(); return true; },
      selectAll: () => { visible().flat().forEach(i => sel.add(i.id)); render(); },
      open: () => { const i = curIssue(); if (i) location.href = TK.url(i); },
      peek: () => { const i = curIssue(); if (i) TK.peekOpen() && TK.peekRef === i.ident ? TK.closePeek() : TK.peek(i.ident); },
    };
    load();
  };
})();
