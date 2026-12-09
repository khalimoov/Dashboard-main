/* «TO DO»: roadmap — проекты учреждения на шкале времени. Полоса = от начала до срока проекта, заливка — прогресс
   (готово / всего задач), ромбики — этапы, вертикальная линия — сегодня. Полосу можно тянуть мышью: за середину —
   сдвинуть сроки, за край — изменить начало или срок (PATCH /tasks/api/projects/<id>). */
(() => {
  'use strict';
  const { esc, $, $$ } = TK;
  const DAY = 864e5;
  const SCALE = { week: 26, month: 6, quarter: 2.2 };  // пикселей на день
  const MON = ['Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь', 'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь'];
  const HEALTH = { on_track: 'Идёт по плану', at_risk: 'Есть риск', off_track: 'Отстаёт' };
  const STATUS = Object.fromEntries(TK.meta.project_statuses.map(s => [s.id, s.name]));

  TK.roadmapPage = el => {
    const saved = TK.store.get('tk.roadmap', {});
    let scale = saved.scale || 'month', team = saved.team || '', projects = [], from, days, ppd;
    const teamSel = document.getElementById('tkRmTeam');
    if (teamSel) { teamSel.value = team; teamSel.onchange = () => { team = teamSel.value; save(); load(); }; }
    $$('[data-scale]').forEach(b => { b.classList.toggle('on', b.dataset.scale === scale); b.onclick = () => { scale = b.dataset.scale; $$('[data-scale]').forEach(x => x.classList.toggle('on', x === b)); save(); render(); toToday(); }; });
    const save = () => TK.store.set('tk.roadmap', { scale, team });
    const todayBtn = document.getElementById('tkRmToday'); if (todayBtn) todayBtn.onclick = () => toToday(true);

    async function load() {
      try { const d = await TK.api('GET', '/roadmap' + (team ? '?team=' + team : '')); projects = d.projects; render(); }
      catch (e) { el.innerHTML = `<div class="tk-empty-big">${esc(e.message)}</div>`; }
    }
    const x = iso => Math.round((TK.day(iso) - from) / DAY * ppd);
    const addDays = (iso, n) => { const d = TK.day(iso); d.setDate(d.getDate() + n); return TK.iso(d); };

    function render() {
      ppd = SCALE[scale];
      const dated = projects.filter(p => p.start || p.target), undated = projects.filter(p => !p.start && !p.target);
      const today = TK.today();
      let lo = new Date(today), hi = new Date(today);
      lo.setDate(lo.getDate() - 45); hi.setDate(hi.getDate() + 120);
      dated.forEach(p => [p.start, p.target, ...p.milestones.map(m => m.target)].filter(Boolean).forEach(iso => {
        const d = TK.day(iso); if (d < lo) lo = new Date(d); if (d > hi) hi = new Date(d);
      }));
      from = new Date(lo.getFullYear(), lo.getMonth() - (scale === 'quarter' ? 2 : 1), 1);
      const to = new Date(hi.getFullYear(), hi.getMonth() + 2, 1);
      days = Math.round((to - from) / DAY);
      const width = Math.round(days * ppd);
      // шкала: месяцы (и недели при крупном масштабе)
      let head = '', grid = '';
      for (let d = new Date(from); d < to; d = new Date(d.getFullYear(), d.getMonth() + 1, 1)) {
        const l = x(TK.iso(d)), w = x(TK.iso(new Date(d.getFullYear(), d.getMonth() + 1, 1))) - l;
        const name = scale === 'quarter' ? (d.getMonth() % 3 === 0 ? `${['I', 'II', 'III', 'IV'][d.getMonth() / 3]} кв. ${d.getFullYear()}` : '') : `${MON[d.getMonth()]}${d.getMonth() === 0 || +d === +from ? ' ' + d.getFullYear() : ''}`;
        head += `<div class="tk-rm-m${scale === 'quarter' && d.getMonth() % 3 ? ' sub' : ''}" style="left:${l}px;width:${w}px">${esc(name)}</div>`;
        grid += `<div class="tk-rm-g${scale === 'quarter' && d.getMonth() % 3 ? ' sub' : ''}" style="left:${l}px"></div>`;
      }
      if (scale === 'week') {
        for (let d = new Date(from); d < to; d.setDate(d.getDate() + 1)) {
          if (d.getDay() === 1) head += `<div class="tk-rm-w" style="left:${x(TK.iso(d))}px">${d.getDate()}</div>`;
          if (d.getDay() === 0 || d.getDay() === 6) grid += `<div class="tk-rm-we" style="left:${x(TK.iso(d))}px;width:${ppd}px"></div>`;
        }
      }
      const tx = x(TK.iso(today));
      const rows = dated.map(p => {
        const s = p.start || addDays(p.target, -14), t = p.target || addDays(p.start, 14);
        const l = x(s), w = Math.max(ppd, x(t) - l + ppd), pct = p.progress.pct != null ? p.progress.pct : (p.progress.total ? Math.round(100 * p.progress.done / p.progress.total) : 0);
        const ms = p.milestones.filter(m => m.target).map(m => `<span class="tk-rm-ms" style="left:${x(m.target) + ppd / 2}px" title="${esc(m.name)} — ${esc(TK.fmtDate(m.target, true))}, готово ${m.progress.pct != null ? m.progress.pct + '%' : m.progress.done + '/' + m.progress.total}"></span>`).join('');
        return `<div class="tk-rm-row" data-id="${p.id}">${ms}
          <div class="tk-rm-bar tk-c${p.color}${p.start ? '' : ' nostart'}${p.target ? '' : ' noend'} st-${p.status}" style="left:${l}px;width:${w}px" data-s="${s}" data-t="${t}"
               title="${esc(p.name)}: ${esc(TK.fmtDate(s, true))} — ${esc(TK.fmtDate(t, true))}. Готово ${pct}%">
            <i class="tk-rm-fill" style="width:${pct}%"></i><span class="tk-rm-h l" data-edge="s"></span><span class="tk-rm-lbl">${pct}% · ${esc(TK.fmtDate(t))}</span><span class="tk-rm-h r" data-edge="t"></span></div></div>`;
      }).join('');
      const names = dated.map(p => `<a class="tk-rm-name" href="${TK.base}/project/${p.id}" title="${esc(p.name)}">
          <span class="tk-team-dot tk-c${p.color}"></span><span class="tk-rm-n">${esc(p.name)}</span>
          ${p.health ? `<span class="tk-hdot h-${p.health}" title="${esc(HEALTH[p.health])}"></span>` : ''}<small>${esc(STATUS[p.status] || '')}</small>${p.lead ? TK.avatar(p.lead, 'xs') : ''}</a>`).join('');
      el.innerHTML = dated.length ? `<div class="tk-rm">
          <div class="tk-rm-left"><div class="tk-rm-corner">Проект</div>${names}</div>
          <div class="tk-rm-scroll"><div class="tk-rm-inner" style="width:${width}px">
            <div class="tk-rm-head">${head}</div><div class="tk-rm-grid">${grid}<div class="tk-rm-today" style="left:${tx + ppd / 2}px"><span>сегодня</span></div></div>
            <div class="tk-rm-rows">${rows}</div></div></div></div>`
        : '<div class="tk-empty-big">На roadmap пока пусто: у проектов нет дат.<br><a class="btn sm primary" href="' + TK.base + '/projects#new">Новый проект</a></div>';
      if (undated.length) el.insertAdjacentHTML('beforeend', `<div class="panel tk-rm-undated"><div class="panel-h"><h2>Без сроков</h2><small class="muted">поставьте даты — и проект появится на шкале</small></div>
        <div class="panel-b">${undated.map(p => `<a class="tk-chip set" href="${TK.base}/project/${p.id}"><span class="tk-team-dot tk-c${p.color}"></span>${esc(p.name)}</a>`).join(' ')}</div></div>`);
    }
    function toToday(smooth) {
      const sc = $('.tk-rm-scroll', el); if (!sc || !from) return;
      sc.scrollTo({ left: Math.max(0, x(TK.iso(TK.today())) - sc.clientWidth / 3), behavior: smooth ? 'smooth' : 'auto' });
    }

    // ---- перетаскивание полос
    let drag = null;
    el.addEventListener('mousedown', e => {
      const bar = e.target.closest('.tk-rm-bar'); if (!bar || e.button !== 0) return;
      e.preventDefault();
      drag = { bar, id: +bar.closest('.tk-rm-row').dataset.id, edge: e.target.dataset.edge || 'move', x0: e.clientX,
               l0: parseFloat(bar.style.left), w0: parseFloat(bar.style.width), s: bar.dataset.s, t: bar.dataset.t, moved: false };
      bar.classList.add('drag');
    });
    addEventListener('mousemove', e => {
      if (!drag) return;
      const dd = Math.round((e.clientX - drag.x0) / ppd);
      if (dd) drag.moved = true;
      const b = drag.bar;
      if (drag.edge === 'move') b.style.left = drag.l0 + dd * ppd + 'px';
      else if (drag.edge === 's') { const n = Math.min(dd, Math.round(drag.w0 / ppd) - 1); b.style.left = drag.l0 + n * ppd + 'px'; b.style.width = drag.w0 - n * ppd + 'px'; }
      else b.style.width = Math.max(ppd, drag.w0 + dd * ppd) + 'px';
      drag.dd = dd;
      const lbl = $('.tk-rm-lbl', b);
      const s = drag.edge === 't' ? drag.s : addDays(drag.s, drag.edge === 's' ? Math.min(dd, Math.round(drag.w0 / ppd) - 1) : dd);
      const t = drag.edge === 's' ? drag.t : addDays(drag.t, drag.edge === 't' ? Math.max(dd, 1 - Math.round(drag.w0 / ppd)) : dd);
      drag.ns = s; drag.nt = t;
      if (lbl) lbl.textContent = `${TK.fmtDate(s)} — ${TK.fmtDate(t)}`;
    });
    addEventListener('mouseup', async () => {
      if (!drag) return;
      const d = drag; drag = null;
      d.bar.classList.remove('drag');
      if (!d.moved) { location.href = `${TK.base}/project/${d.id}`; return; }
      const p = projects.find(x => x.id === d.id);
      const ch = {};
      if (d.edge !== 't') ch.start_date = d.ns;
      if (d.edge !== 's') ch.target_date = d.nt;
      try {
        const r = await TK.api('PATCH', `/projects/${d.id}`, ch);
        Object.assign(p, r.project, { lead: p.lead });
        TK.toast(`«${esc(p.name)}»: ${esc(TK.fmtDate(p.start, true))} — ${esc(TK.fmtDate(p.target, true))}`);
      } catch (e) { TK.fail(e); }
      render();
    });

    TK.watch(() => { if (!drag) load(); });
    load().then(() => toToday());
  };
})();
