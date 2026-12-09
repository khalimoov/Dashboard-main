/* «TO DO» → «Сводка по заявкам»: итоги за период, «поступило / выполнено» по дням (неделям, месяцам) и разрезы —
   виды проблем, оборудование, программы, подразделения, группы, исполнители, статусы.
   Один ряд фильтров над всеми графиками; подсказка — по наведению и с клавиатуры; у графика есть таблица;
   строка разреза ведёт в «Экспорт» с тем же периодом и этим значением. Данные — GET /tasks/api/summary. */
(() => {
  'use strict';
  const { esc, $, $$ } = TK;
  const NS = 'http://www.w3.org/2000/svg';
  const MON = ['янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
  const MON1 = ['янв', 'фев', 'мар', 'апр', 'май', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек'];
  const num = n => Number(n || 0).toLocaleString('ru-RU');
  const reqs = n => `${num(n)} ${TK.plural(Number(n) || 0, ['заявка', 'заявки', 'заявок'])}`;
  const hours = h => h == null ? '—' : h < 1 ? 'меньше часа' : h < 48 ? `${String(Math.round(h * 10) / 10).replace('.', ',')} ч` : `${String(Math.round(h / 2.4) / 10).replace('.', ',')} дн.`;
  const store = {
    get: (k, d) => { try { return JSON.parse(localStorage.getItem(k)) || d; } catch (e) { return d; } },
    set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* */ } },
  };
  const el = (tag, attrs = {}, parent) => {
    const x = document.createElementNS(NS, tag);
    Object.entries(attrs).forEach(([k, v]) => x.setAttribute(k, v));
    if (parent) parent.appendChild(x);
    return x;
  };

  TK.summaryPage = root => {
    const form = $('#tkSumF'), body = $('#tkSumBody'), tip = $('#tkTip'), exp = $('#tkSumExport');
    const st = Object.assign({ p: 'month', from: '', to: '', team: '', dept: '' }, store.get('tk.summary', {}));
    let data = null, seq = 0, showTable = false;
    // фильтры -> форма
    const radio = $(`input[name=p][value="${st.p}"]`, form); if (radio) radio.checked = true;
    form.elements.from.value = st.from; form.elements.to.value = st.to;
    form.elements.team.value = st.team; form.elements.dept.value = st.dept;
    const params = () => {
      const p = new URLSearchParams();
      if (st.p) p.set('p', st.p); else { if (st.from) p.set('from', st.from); if (st.to) p.set('to', st.to); }
      if (st.team) p.set('team', st.team);
      if (st.dept) p.set('dept', st.dept);
      return p;
    };
    form.addEventListener('change', e => {
      const t = e.target;
      if (t.name === 'p') { st.p = t.value; if (st.p) { st.from = st.to = ''; form.elements.from.value = form.elements.to.value = ''; } }
      else if (t.name === 'from' || t.name === 'to') { st[t.name] = t.value; st.p = ''; $('input[name=p][value=""]', form).checked = true; }
      else st[t.name] = t.value;
      store.set('tk.summary', st);
      load();
    });
    form.addEventListener('submit', e => e.preventDefault());

    async function load() {
      const my = ++seq;
      body.classList.add('tk-stale');  // прежний вид остаётся, пока не пришли новые данные
      try {
        const d = await TK.api('GET', '/summary?' + params());
        if (my !== seq) return;
        data = d;
        if (!st.p) { form.elements.from.value = d.period.from; form.elements.to.value = d.period.to; }
        const ep = new URLSearchParams({ p: d.period.p || '', from: d.period.from, to: d.period.to });
        if (st.team) ep.set('team', st.team);
        if (st.dept) ep.set('dept', st.dept);
        exp.href = `${TK.base}/export?${ep}`;
        render();
      } catch (e) { body.innerHTML = `<div class="tk-empty-big">${esc(e.message)}</div>`; }
      body.classList.remove('tk-stale');
    }

    const drill = (key, val) => {
      const p = new URLSearchParams({ p: data.period.p || '', from: data.period.from, to: data.period.to });
      if (st.team && key !== 'team') p.set('team', st.team);
      if (st.dept && key !== 'dept') p.set('dept', st.dept);
      if (val === null || val === undefined) { if (key === 'assignee' || key === 'program') p.set(key, 'none'); else return null; }
      else p.set(key, val);
      return `${TK.base}/export?${p}`;
    };

    function render() {
      const t = data.totals;
      const per = `${TK.fmtDate(data.period.from, true)} — ${TK.fmtDate(data.period.to, true)}`;
      const tiles = [
        ['Поступило', num(t.total), per],
        ['Открыто сейчас', num(t.open), t.total ? `${Math.round(100 * t.open / t.total)}% от поступивших` : ''],
        ['Выполнено', num(t.done), t.total ? `${Math.round(100 * t.done / t.total)}% от поступивших` : ''],
        ['Отменено', num(t.canceled), ''],
        ['Без исполнителя', num(t.unassigned), t.unassigned ? 'открытые, никто не прикреплён' : 'у всех открытых есть исполнитель'],
        ['Время решения', hours(t.median_hours), t.avg_hours != null ? `медиана · в среднем ${hours(t.avg_hours)}` : 'нет выполненных'],
        // нормы сроков групп (tasks/sla.py) — плитки, только если нормы где-то есть
        ...(t.sla_done || t.sla_over ? [
          ['В срок по норме', t.sla_done ? `${Math.round(100 * t.sla_met / t.sla_done)}%` : '—', t.sla_done ? `${num(t.sla_met)} из ${num(t.sla_done)} выполненных` : 'выполненных с нормой нет'],
          ['Просрочено сейчас', num(t.sla_over), t.sla_over ? 'открытые, норма срока прошла' : 'открытые укладываются в норму'],
        ] : []),
      ];
      body.innerHTML = `<div class="tk-tiles tk-sum-tiles">${tiles.map(([l, v, s]) => `<div class="tk-tile"><span>${esc(l)}</span><b>${esc(v)}</b>${s ? `<small>${esc(s)}</small>` : ''}</div>`).join('')}</div>
        <section class="panel tk-chart" id="tkFlow"><div class="panel-h"><h2>Поступило и выполнено</h2><small class="muted">${esc({ day: 'по дням', week: 'по неделям', month: 'по месяцам' }[data.series.step])}</small>
          <span class="tk-fill"></span><button type="button" class="btn sm ghost" data-table aria-pressed="${showTable}">${showTable ? 'График' : 'Таблица'}</button></div>
          <div class="panel-b"><div class="tk-legend" aria-hidden="true"><span><i class="k1"></i>Поступило</span><span><i class="k2"></i>Выполнено</span></div><div class="tk-line-box"></div></div></section>
        <div class="tk-sum-grid">${[
          ['problems', 'Виды проблем', 'problem'], ['equipment', 'Оборудование', 'equipment'], ['programs', 'Программы', 'program'],
          ['depts', 'Подразделения', 'dept'], ['assignees', 'Исполнители', 'assignee'], ['teams', 'Группы', 'team'], ['states', 'Статусы', null],
        ].map(([k, title, key]) => bars(k, title, key)).join('')}</div>`;
      if (!t.total) {
        $('.tk-sum-grid', body).innerHTML = '<div class="tk-empty-big">За этот период заявок нет</div>';
      }
      $('[data-table]', body).onclick = () => { showTable = !showTable; render(); };
      drawLine($('.tk-line-box', body));
    }

    // ---------------------------------------------------------------- разрезы: горизонтальные полосы
    const LIMIT = 8;
    function bars(k, title, key) {
      const rows = data[k] || [];
      if (!rows.length) return '';
      const max = Math.max(...rows.map(r => r.n), 1);
      const row = (r, i) => {
        const href = key ? drill(key, r.key) : null;
        const w = Math.max(0.5, 100 * r.n / max);
        const tag = href ? 'a' : 'div';
        return `<${tag} class="tk-hb${i >= LIMIT ? ' more' : ''}"${href ? ` href="${esc(href)}"` : ' tabindex="0"'} data-k="${esc(k)}" data-i="${i}"
          aria-label="${esc(r.name)}: ${esc(reqs(r.n))}, открыто ${r.open}, выполнено ${r.done}">
          <span class="tk-hb-l">${esc(r.name)}</span><span class="tk-hb-t"><i style="width:${w.toFixed(1)}%"></i></span><span class="tk-hb-v">${num(r.n)}</span></${tag}>`;
      };
      return `<section class="panel tk-chart tk-bars" data-k="${esc(k)}"><div class="panel-h"><h2>${esc(title)}</h2><small class="muted">заявок</small></div>
        <div class="panel-b">${rows.map(row).join('')}
        ${rows.length > LIMIT ? `<button type="button" class="btn sm ghost tk-hb-all" data-all>Показать все (${rows.length})</button>` : ''}</div></section>`;
    }
    body.addEventListener('click', e => {
      const all = e.target.closest('[data-all]');
      if (all) { const box = all.closest('.tk-bars'); box.classList.toggle('open'); all.textContent = box.classList.contains('open') ? 'Свернуть' : `Показать все (${$$('.tk-hb', box).length})`; }
    });
    // подсказка у полосы — наведение и фокус
    const showTip = (x, y, html) => {
      tip.innerHTML = html; tip.hidden = false;
      const w = tip.offsetWidth, h = tip.offsetHeight;
      tip.style.left = Math.min(innerWidth - w - 8, Math.max(8, x + 14)) + 'px';
      tip.style.top = Math.max(8, y - h - 10 < 8 ? y + 18 : y - h - 10) + 'px';
    };
    const hideTip = () => { tip.hidden = true; };
    const barTip = (b, x, y) => {
      const r = data[b.dataset.k][+b.dataset.i];
      showTip(x, y, `<b>${esc(reqs(r.n))}</b><span>${esc(r.name)}</span><small>открыто ${num(r.open)} · выполнено ${num(r.done)}${b.tagName === 'A' ? '<br>щелчок — выгрузить эти заявки' : ''}</small>`);
    };
    body.addEventListener('pointermove', e => { const b = e.target.closest('.tk-hb'); if (b) barTip(b, e.clientX, e.clientY); else if (!e.target.closest('.tk-line-box')) hideTip(); });
    body.addEventListener('pointerleave', hideTip);
    body.addEventListener('focusin', e => { const b = e.target.closest('.tk-hb'); if (b) { const r = b.getBoundingClientRect(); barTip(b, r.left + r.width / 2, r.top); } });
    body.addEventListener('focusout', hideTip);

    // ---------------------------------------------------------------- поступило / выполнено: линии
    const fmtX = (iso, step, long) => {
      const d = TK.day(iso);
      if (step === 'month') return `${MON1[d.getMonth()]} ${d.getFullYear()}`;
      if (step === 'week') return `${long ? 'неделя с ' : ''}${d.getDate()} ${MON[d.getMonth()]}`;
      return `${d.getDate()} ${MON[d.getMonth()]}${long ? ' ' + d.getFullYear() : ''}`;
    };
    function drawLine(box) {
      const rows = data.series.rows, step = data.series.step;
      if (showTable) {
        box.innerHTML = `<div class="tk-scroll-y"><table class="t mid"><thead><tr><th>${step === 'day' ? 'День' : step === 'week' ? 'Неделя' : 'Месяц'}</th><th class="n">Поступило</th><th class="n">Выполнено</th></tr></thead>
          <tbody>${rows.map(r => `<tr><td>${esc(fmtX(r.d, step, true))}</td><td class="n">${num(r.created)}</td><td class="n">${num(r.done)}</td></tr>`).join('')}</tbody></table></div>`;
        return;
      }
      box.innerHTML = '';
      const W = Math.max(320, box.clientWidth), H = 220, M = { l: 34, r: 104, t: 12, b: 26 };
      const iw = W - M.l - M.r, ih = H - M.t - M.b;
      const max = Math.max(1, ...rows.map(r => Math.max(r.created, r.done)));
      const stepY = max <= 4 ? 1 : max <= 10 ? 2 : Math.ceil(max / 4 / 5) * 5;
      const top = Math.ceil(max / stepY) * stepY;
      const x = i => M.l + (rows.length < 2 ? iw / 2 : iw * i / (rows.length - 1));
      const y = v => M.t + ih - ih * v / top;
      const svg = el('svg', { viewBox: `0 0 ${W} ${H}`, width: W, height: H, class: 'tk-line', role: 'img', tabindex: 0,
        'aria-label': `Поступило и выполнено ${step === 'day' ? 'по дням' : step === 'week' ? 'по неделям' : 'по месяцам'}. Всего поступило ${data.totals.total}, выполнено ${rows.reduce((a, r) => a + r.done, 0)}. Стрелки влево и вправо — значения.` }, box);
      const grid = el('g', { class: 'grid' }, svg);
      for (let v = 0; v <= top; v += stepY) {
        el('line', { x1: M.l, x2: W - M.r + 8, y1: y(v), y2: y(v) }, grid);
        el('text', { x: M.l - 8, y: y(v) + 4, 'text-anchor': 'end', class: 'tick' }, grid).textContent = num(v);
      }
      const every = Math.max(1, Math.ceil(rows.length / Math.max(2, Math.floor(iw / 72))));
      rows.forEach((r, i) => {
        if (i % every && i !== rows.length - 1) return;
        if (i !== rows.length - 1 && rows.length - 1 - i < every / 2 && i % every === 0 && i) return;
        el('text', { x: x(i), y: H - 6, 'text-anchor': rows.length < 2 ? 'middle' : i === 0 ? 'start' : i === rows.length - 1 ? 'end' : 'middle', class: 'tick' }, grid).textContent = fmtX(r.d, step);
      });
      const series = [['created', 'Поступило', 's1'], ['done', 'Выполнено', 's2']];
      series.forEach(([k, , cls]) => {
        el('path', { d: rows.map((r, i) => `${i ? 'L' : 'M'}${x(i).toFixed(1)},${y(r[k]).toFixed(1)}`).join(''), class: 'ln ' + cls }, svg);
      });
      // подписи на концах линий: имя и последнее значение; близко — разводим
      const last = rows.length - 1;
      const ends = series.map(([k, name, cls]) => ({ k, name, cls, v: rows[last][k], y: y(rows[last][k]) }));
      if (Math.abs(ends[0].y - ends[1].y) < 16) { const mid = (ends[0].y + ends[1].y) / 2, up = ends[0].v >= ends[1].v ? 0 : 1; ends[up].y = mid - 8; ends[1 - up].y = mid + 8; }
      ends.forEach(e => {
        el('circle', { cx: x(last), cy: y(rows[last][e.k]), r: 4, class: 'dot ' + e.cls }, svg);
        const tx = el('text', { x: x(last) + 10, y: e.y + 4, class: 'end' }, svg);
        tx.textContent = `${e.name} `;
        el('tspan', { class: 'v' }, tx).textContent = num(e.v);
      });
      // перекрестие и подсказка: ближайшая точка по X, все ряды сразу
      const cross = el('line', { y1: M.t, y2: M.t + ih, class: 'cross', visibility: 'hidden' }, svg);
      const hov = series.map(([, , cls]) => el('circle', { r: 4, class: 'dot hov ' + cls, visibility: 'hidden' }, svg));
      const hit = el('rect', { x: M.l - 6, y: M.t, width: iw + 12, height: ih, class: 'hit' }, svg);
      let cur = -1;
      const at = (i, cx, cy) => {
        cur = Math.max(0, Math.min(last, i));
        const r = rows[cur], px = x(cur);
        cross.setAttribute('x1', px); cross.setAttribute('x2', px); cross.setAttribute('visibility', 'visible');
        series.forEach(([k], j) => { hov[j].setAttribute('cx', px); hov[j].setAttribute('cy', y(r[k])); hov[j].setAttribute('visibility', 'visible'); });
        const b = svg.getBoundingClientRect();
        showTip(cx != null ? cx : b.left + px * b.width / W, cy != null ? cy : b.top + M.t,
          `<span>${esc(fmtX(r.d, step, true))}</span><div class="tk-tip-r"><i class="k1"></i><b>${num(r.created)}</b> поступило</div><div class="tk-tip-r"><i class="k2"></i><b>${num(r.done)}</b> выполнено</div>`);
      };
      const off = () => { cross.setAttribute('visibility', 'hidden'); hov.forEach(h => h.setAttribute('visibility', 'hidden')); hideTip(); };
      hit.addEventListener('pointermove', e => {
        const b = svg.getBoundingClientRect(), px = (e.clientX - b.left) * W / b.width;
        at(rows.length < 2 ? 0 : Math.round((px - M.l) / iw * last), e.clientX, e.clientY);
      });
      hit.addEventListener('pointerleave', off);
      svg.addEventListener('keydown', e => {
        if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') { e.preventDefault(); e.stopPropagation(); at(cur < 0 ? last : cur + (e.key === 'ArrowRight' ? 1 : -1)); }
        if (e.key === 'Home' || e.key === 'End') { e.preventDefault(); at(e.key === 'Home' ? 0 : last); }
        if (e.key === 'Escape') off();
      });
      svg.addEventListener('blur', off);
    }

    let rt;
    addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(() => { if (data && !showTable) drawLine($('.tk-line-box', body)); }, 150); });
    TK.watch(load);
    load();
  };
})();
