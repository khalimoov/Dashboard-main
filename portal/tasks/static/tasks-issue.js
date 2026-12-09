/* «TO DO»: вид одной задачи — на своей странице, в боковой панели списка/доски и справа во «Входящих».
   Название и описание правятся на месте, свойства — щелчком (те же панели выбора, что в списке), подзадачи, связи,
   лента «Активность» (история и комментарии), комментарий — Ctrl+Enter. Данные — GET /tasks/api/issues/<номер>. */
(() => {
  'use strict';
  const { esc, $, $$ } = TK;

  const EV = {
    created: () => 'создал(а) задачу',
    title: (o, n) => `переименовал(а): «${esc(o && o.v)}» → «${esc(n && n.v)}»`,
    descr: () => 'изменил(а) описание',
    state: (o, n) => `сменил(а) статус: ${o ? TK.stateIcon(o) + esc(o.name) : '—'} → ${n ? TK.stateIcon(n) + esc(n.name) : '—'}`,
    priority: (o, n) => `приоритет: ${esc(o ? o.name : '—')} → ${n ? TK.prioIcon(n.id) + esc(n.name) : '—'}`,
    accepted: () => '<b class="tk-ev-ok">принял(а) задачу</b>',
    progress: (o, n) => `отметил(а) прогресс: ${esc(o ? o.v : 0)}% → <b>${esc(n ? n.v : 0)}%</b>`,
    assignee: (o, n) => n && o ? `передал(а) задачу: ${esc(o.name)} → <b>${esc(n.name)}</b>`
      : n ? `назначил(а) исполнителем <b>${esc(n.name)}</b>` : `снял(а) исполнителя ${esc(o ? o.name : '')}`,
    requester: (o, n) => n ? `для кого: <b>${esc(n.name)}</b>` : `убрал(а) «для кого» (${esc(o ? o.name : '')})`,
    labels: (o, n) => {
      const a = new Map((o || []).map(x => [x.id, x.name])), b = new Map((n || []).map(x => [x.id, x.name]));
      const add = [...b].filter(([k]) => !a.has(k)).map(([, v]) => v), rm = [...a].filter(([k]) => !b.has(k)).map(([, v]) => v);
      return 'метки: ' + [add.length ? '+ ' + esc(add.join(', ')) : '', rm.length ? '− ' + esc(rm.join(', ')) : ''].filter(Boolean).join('; ');
    },
    project: (o, n) => n ? `проект: <b>${esc(n.name)}</b>` : `убрал(а) из проекта ${esc(o ? o.name : '')}`,
    milestone: (o, n) => n ? `этап: <b>${esc(n.name)}</b>` : 'убрал(а) этап',
    parent: (o, n) => n ? `сделал(а) подзадачей ${esc(n.name)}` : `отвязал(а) от ${esc(o ? o.name : '')}`,
    due: (o, n) => n ? `срок: <b>${esc(TK.fmtDate(n.v, true))}</b>` : 'убрал(а) срок',
    estimate: (o, n) => n && n.v != null ? `оценка: ${esc(n.v)}` : 'убрал(а) оценку',
    team: (o, n) => `перенёс(ла) в группу <b>${esc(n.name)}</b> (${esc(o.ident)} → ${esc(n.ident)})`,
    relation: (o, n) => n ? `связал(а) с ${esc(n.name)}` : `убрал(а) связь с ${esc(o ? o.name : '')}`,
    archived: () => 'отправил(а) в архив', restored: () => 'вернул(а) из корзины', deleted: () => 'удалил(а) в корзину',
    unarchived: () => 'вернул(а) из архива',
    pc: (o, n) => n ? `ПК: <b>${esc(n.name)}</b>` : `убрал(а) ПК ${esc(o ? o.name : '')}`,
    equipment: (o, n) => `оборудование: ${esc(o ? o.name : '—')} → <b>${esc(n ? n.name : '—')}</b>`,
    item: (o, n) => n ? `инв. номер: <b>${esc(n.name)}</b>` : `убрал(а) инв. номер ${esc(o ? o.name : '')}`,
    program: (o, n) => n ? `программа: <b>${esc(n.name)}</b>` : `убрал(а) программу ${esc(o ? o.name : '')}`,
    problem: (o, n) => `вид проблемы: ${esc(o ? o.name : '—')} → <b>${esc(n ? n.name : '—')}</b>`,
    offboard: (o, n) => `увольнение: ${esc(n ? n.text : '')}`,
    onboard: (o, n) => `приём: ${esc(n ? n.text : '')}`,
    transfer: (o, n) => `перевод: ${esc(n ? n.text : '')}`,
    file: (o, n) => n ? `прикрепил(а) файл <b>${esc(n.name)}</b>` : `убрал(а) файл «${esc(o ? o.name : '')}»`,
    sla: (o, n) => `<b class="tk-sla-ev">${esc(n ? n.text : '')}</b>`,
    repair: (o, n) => n && n.act === 'close' ? `вернул(а) из ремонта ${esc(n.name)}: <b>${esc(n.result)}</b>`
      : `отправил(а) в ремонт ${esc(n ? n.name : '')}, мастер <b>${esc(n ? n.master : '')}</b>`,
  };

  TK.issueView = (box, ref, opt = {}) => {
    const mode = opt.mode || 'page';
    const gen = box._gen = (box._gen || 0) + 1;  // панель одна на разные задачи: старые подписки молчат
    const live = () => box._gen === gen && box.isConnected;
    let data = null, editingDescr = false, evAll = 0;  // evAll — id задачи, у которой история раскрыта целиком
    box.innerHTML = '<div class="tk-loading">Загрузка…</div>';
    box.classList.add('tk-iv-host');

    async function load(r = ref) {
      if (!live()) return;
      try {
        const d = await TK.api('GET', '/issues/' + encodeURIComponent(r));
        if (!live()) return;
        data = d;
        ref = data.issue.ident;
        render();
      } catch (e) { box.innerHTML = `<div class="tk-empty-big">${esc(e.message)}</div>`; }
    }

    /* вложения: «Прикрепить файл», перетаскивание на карточку, скриншот Ctrl+V (не в поле ввода текста) */
    async function upFiles(list) {
      if (!data || !list.length) return;
      const id = data.issue.id;
      let n = 0;
      TK.toast(`Загружаю: ${list.length}…`);
      for (const f of list) { try { await TK.upload(f, id); n++; } catch (err) { TK.fail(err); } }
      if (n) { TK.toast(`Прикреплено: ${n}`); if (data && data.issue.id === id) load(); }
    }
    function pickFiles() {
      const inp = document.createElement('input');
      inp.type = 'file'; inp.multiple = true;
      inp.onchange = () => upFiles(Array.from(inp.files));
      inp.click();
    }
    /* обработчики свойствами, а не addEventListener: тот же контейнер открывает следующую задачу — старые заменяются */
    box.ondragover = e => { if (data && e.dataTransfer && [...e.dataTransfer.types].includes('Files')) { e.preventDefault(); box.classList.add('tk-drop'); } };
    box.ondragleave = e => { if (!box.contains(e.relatedTarget)) box.classList.remove('tk-drop'); };
    box.ondrop = e => { box.classList.remove('tk-drop'); const l = TK.eventFiles(e); if (l.length) { e.preventDefault(); upFiles(l); } };
    /* вставили картинку (скриншот) — во вложения: и в поле комментария/описания, где текстом её не вставить */
    box.onpaste = e => { const l = TK.eventFiles(e); if (l.length && !e.target.matches('.tk-iv-title')) { e.preventDefault(); upFiles(l); } };

    /* «Активность» коротко: подряд идущие смены статуса одним человеком (в пределах 15 мин) — одной строкой
       «A → C · 3 изм.»; в длинной цепочке изменений без комментариев видны первое и два последних, остальное —
       кнопкой «Показать ещё N изменений». Комментарии видны всегда. */
    const isReqKind = it => it.kind === 'request';

    function feed(list, all) {
      const out = [];
      for (const a of list) {
        const p = out[out.length - 1];
        if (a.type === 'event' && a.kind === 'state' && p && p.type === 'event' && p.kind === 'state'
            && (p.actor && p.actor.id) === (a.actor && a.actor.id) && new Date(a.at) - new Date(p.at) < 15 * 60000) {
          out[out.length - 1] = Object.assign({}, p, { new: a.new, at: a.at, times: (p.times || 1) + 1 });
        } else out.push(a);
      }
      if (all) return out;
      const res = [];
      for (let i = 0; i < out.length;) {
        if (out[i].type !== 'event') { res.push(out[i++]); continue; }
        let j = i; while (j < out.length && out[j].type === 'event') j++;
        const run = out.slice(i, j);
        if (run.length > 4) res.push(run[0], { type: 'more', n: run.length - 3 }, ...run.slice(-2)); else res.push(...run);
        i = j;
      }
      return res;
    }

    // передать задачу другому сотруднику ИТ: новый исполнитель + необязательный комментарий «почему»
    async function handoff(it) {
      const me = TK.meta.me.id;
      const staff = TK.meta.staff.filter(s => s.id !== it.assignee_id);
      if (!staff.length) { TK.toast('Некому передать — других сотрудников ИТ нет', 'err'); return; }
      const v = await TK.form({ title: 'Передать задачу', sub: it.ident + (it.assignee ? ' · сейчас: ' + it.assignee.name : ''), ok: 'Передать', fields: [
        { k: 'to', label: 'Кому', type: 'select', blank: 'Выберите сотрудника…', required: true,
          items: staff.map(s => ({ id: s.id, label: s.name + (s.id === me ? ' (я)' : '') + (s.position ? ' — ' + s.position : '') })) },
        { k: 'why', label: 'Комментарий', type: 'textarea', placeholder: 'Почему передаёте, что уже сделано… (необязательно)' }] });
      if (!v) return;
      await apply({ assignee_id: +v.to });
      if (v.why && data.issue.assignee_id === +v.to) {
        try { const d = await TK.api('POST', `/issues/${data.issue.id}/comments`, { body: v.why }); data.activity = d.activity; render(); }
        catch (e) { TK.fail(e); }
      }
      TK.toast('Задача передана: ' + esc(TK.person(+v.to) ? TK.person(+v.to).name : ''));
    }

    // строка «Активности»: изменение — мелко, комментарий — пузырём; noActs — без «Изменить / Удалить» (окно «Вся история»)
    const actLi = (a, it, noActs) => a.type === 'more'
      ? `<li class="tk-ev-more"><button type="button" data-a="ev-more">··· ещё ${a.n} ${TK.plural(a.n, ['изменение', 'изменения', 'изменений'])}</button></li>`
      : a.type === 'event'
      ? `<li class="tk-ev">${TK.avatar(a.actor, 'xs')}<div class="tk-ev-t"><b>${esc(a.actor ? TK.shortName(a.actor.name) : 'Система')}</b> ${a.kind === 'created' && isReqKind(it) ? 'создал(а) заявку' : (EV[a.kind] || (() => esc(a.kind)))(a.old, a.new)}${a.times ? ` <small class="tk-ev-x" title="Статус меняли ${a.times} раза подряд">· ${a.times} изм.</small>` : ''}</div><time datetime="${esc(a.at)}" title="${esc(TK.when(a.at))}">${esc(TK.ago(a.at))}</time></li>`
      : `<li class="tk-cm" data-cm="${a.id}">${TK.avatar(a.actor)}<div class="tk-cm-b"><div class="tk-cm-h"><b>${esc(a.actor ? a.actor.name : '—')}</b><time title="${esc(TK.when(a.at))}">${esc(TK.ago(a.at))}</time>${a.edited ? '<small class="muted">изменён</small>' : ''}
          ${!noActs && (a.author_id === TK.meta.me.id || data.can.manage) ? `<span class="tk-cm-acts">${a.author_id === TK.meta.me.id ? '<button type="button" data-cmedit>Изменить</button>' : ''}<button type="button" data-cmdel>Удалить</button></span>` : ''}</div>
          <div class="tk-md">${a.html}</div></div></li>`;

    /* «Активность» заявки в панели: умещаем последние записи — старые сверху убираются, вместо них «··· ещё N ранее».
       Каждый раз — с полного списка (feedHtml); размер блока поменялся (подгрузилась учётка AD, окно) — заново сам. */
    let feedHtml = [], feedObs = null;
    function fitFeed() {
      const f = $('.tk-rq-feed', box);
      if (!f) return;
      if (!f._obs) {  // новый список после render(): следить за его высотой
        if (feedObs) feedObs.disconnect();
        feedObs = new ResizeObserver(() => { if (f.isConnected) fitFeed(); });
        feedObs.observe(f); f._obs = true; f._h = -1;
      }
      if (f._h === f.clientHeight) return;  // высота та же — уже подогнано
      f._h = f.clientHeight;
      f.innerHTML = feedHtml.join('');
      const over = () => f.scrollHeight > f.clientHeight + 1;
      let hidden = 0, more = null;
      while (over() && f.children.length > (more ? 2 : 1)) {
        (more ? more.nextElementSibling : f.firstElementChild).remove();
        hidden++;
        if (!more) { more = document.createElement('li'); more.className = 'tk-ev-more'; f.prepend(more); }
        more.innerHTML = `<button type="button" data-a="hist-all">··· ещё ${hidden} ранее — вся история</button>`;
      }
    }
    // «Вся история» — окно поверх, вся лента целиком (карточка сама не прокручивается)
    function histAll(it) {
      const w = document.createElement('div');
      w.className = 'tk-modal';
      w.innerHTML = `<div class="tk-dialog tk-hist-dlg" role="dialog" aria-modal="true" aria-label="Вся история">
        <div class="tk-dialog-h"><b>Активность · ${esc(it.ident)}</b><span class="tk-fill"></span><button type="button" class="btn icon ghost sm tk-x" aria-label="Закрыть">${TK.icon.x}</button></div>
        <ol class="tk-feed tk-hist-feed">${feed(data.activity, true).map(a => actLi(a, it, true)).join('') || '<li class="muted">Пока пусто</li>'}</ol></div>`;
      document.body.appendChild(w);
      const close = () => { w.remove(); document.removeEventListener('keydown', esc_, true); };
      const esc_ = e => { if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); close(); } };
      document.addEventListener('keydown', esc_, true);
      w.addEventListener('click', e => { if (e.target === w || e.target.closest('.tk-x')) close(); });
      const l = w.querySelector('.tk-hist-feed'); l.scrollTop = l.scrollHeight;
    }

    // ---------------------------------------------------------------- увольнение (заявка offboard)
    /* Шаги — живые данные разделов: техника «Athena», полномочия «Mercury», учётка AD (GET …/offboard).
       Загружаются отдельно от карточки и держатся в obData, пока не обновим (после действия или «Проверить ещё раз»). */
    let obData = null, obFor = 0, obBusy = false;
    async function obLoad(force) {
      const it = data && data.issue;
      if (!it || !it.offboard || obBusy || (!force && obFor === it.id && obData)) return;
      obBusy = true;
      try { obData = await TK.api('GET', `/issues/${it.id}/offboard`); obFor = it.id; }
      catch (e) { obData = { error: e.message }; obFor = it.id; }
      obBusy = false;
      if (live()) obPaint();
    }
    const obBlk = (title, body, act = '', cls = '') => `<section class="tk-rq-blk ${cls}"><div class="tk-rq-h">${title}${act ? `<span class="tk-rq-act">${act}</span>` : ''}</div>${body}</section>`;
    function obHtml(d) {
      if (!d) return `<div class="tk-ob-wait muted tk-small">Проверяю технику, полномочия и учётку AD…</div>`;
      if (d.error) return obBlk('Увольнение', `<div class="tk-ob-pad err-text">${esc(d.error)}</div>`, '<button type="button" data-a="ob-refresh">Проверить ещё раз</button>');
      const ok = !d.left.length;
      const head = `<div class="tk-ob-sum ${ok ? 'ok' : 'warn'}"><span>${ok ? '✓ Всё оформлено — заявку можно закрыть'
        : '<b>Не оформлено:</b> ' + d.left.map(esc).join('; ') + '. Закрыть заявку можно, когда всё сделано.'}</span>
        <button type="button" class="tk-ob-re" data-a="ob-refresh" title="Проверить ещё раз">↻</button></div>`;
      const its = d.items || [];
      const itRow = x => `<div class="tk-ob-it" data-ob-item="${esc(x.id)}">
            <a href="${esc(x.url)}" class="tk-ob-inv" title="Открыть в «Athena»">${esc(x.inv || 'без номера')}</a>
            <span class="tk-ob-what" title="${esc(x.registry)}">${esc(x.what)}</span>
            <span class="tk-ob-acts"><button type="button" data-a="ob-to-emp">Переоформить…</button><button type="button" data-a="ob-to-wh">На склад…</button></span></div>`;
      // техника по разделам «Athena»: у каждого раздела свои ответственные (по ролям: мастер, программист, связист)
      const secs = d.sections && d.sections.length ? d.sections : (its.length ? [{ registry: 'Техника', items: its, who: [] }] : []);
      const itemsBlk = obBlk(`Техника <small>${its.length ? '· ' + its.length + ' ед. за сотрудником' : ''}</small>`,
        its.length ? `<div class="tk-ob-list">${secs.map(g => `<div class="tk-ob-sec"><b>${esc(g.registry)}</b> <span class="muted">· ${g.items.length} ед.${g.who && g.who.length ? ' · отвечают: ' + esc(g.who.join(', ')) : ''}</span></div>${g.items.map(itRow).join('')}`).join('')}</div>`
          : `<div class="tk-ob-pad tk-ob-ok">✓ За сотрудником ничего не числится</div>`,
        its.length > 1 ? '<button type="button" data-a="ob-all-wh">Всё на склад…</button>' : '', its.length ? '' : 'done');
      const rg = d.rights || {};
      const rl = rg.list || [];
      const rightsBlk = obBlk(`Полномочия <small>${rl.length ? '· ' + rl.length + ' действующих' : ''}</small>`,
        rg.error ? `<div class="tk-ob-pad muted">«Mercury»: ${esc(rg.error)}</div>`
          : rl.length ? `<div class="tk-ob-list">${rl.slice(0, 3).map(x => `<div class="tk-ob-r">${esc([x.system, x.resource].filter(Boolean).join(' › '))}${x.permission ? ` <span class="muted">· ${esc(x.permission)}</span>` : ''}</div>`).join('')}${rl.length > 3 ? `<div class="tk-ob-r muted">… ещё ${rl.length - 3}</div>` : ''}</div>`
          : `<div class="tk-ob-pad tk-ob-ok">✓ Действующих полномочий нет${rg.revoking ? ` <span class="muted">· на снятии: ${rg.revoking}</span>` : ''}</div>`,
        [rl.length && rg.revoke_url ? `<a href="${esc(rg.revoke_url)}" title="Черновик заявки на удаление всех действующих полномочий">Заявка на удаление всех</a>` : '',
         rg.url ? `<a href="${esc(rg.url)}">В «Mercury»</a>` : ''].join(''), rl.length ? '' : 'done');
      const ad = d.ad || {};
      const adOn = ad.exists && !ad.disabled;
      const adBlk = obBlk('Учётка AD', `<div class="tk-ob-pad tk-ob-ad">${ad.login ? `<code>${esc(ad.login)}</code>` : ''}
          ${!ad.exists ? '<span class="tag">удалена из AD</span>' : ad.disabled ? '<span class="tag ok">отключена</span>' : '<span class="tag warn">ещё включена</span>'}
          ${ad.note ? `<span class="muted tk-small">${esc(ad.note)}</span>` : ''}</div>`,
        ad.url && ad.exists ? `<a href="${esc(ad.url)}" title="Отключить учётку и её компьютеры">${adOn ? 'Отключить в «AD»' : 'Открыть'}</a>` : '', adOn ? '' : 'done');
      return head + itemsBlk + rightsBlk + adBlk;
    }
    function obPaint() { const b = $('[data-ob]', box); if (b) b.innerHTML = obHtml(obData && obFor === (data && data.issue.id) ? obData : null); }
    async function obMove(moves) {
      const it = data.issue;
      try {
        obData = await TK.api('POST', `/issues/${it.id}/offboard/items`, { moves }); obFor = it.id;
        TK.toast((obData.done || []).map(esc).join('<br>') || 'Готово');
        load();
      } catch (e) { TK.fail(e); obLoad(true); }
    }
    async function obPickEmp(anchor) {
      const v = await TK.pick({ anchor, wide: true, title: 'Переоформить на сотрудника', placeholder: 'Ф.И.О., логин, подразделение',
        remote: async q => (await TK.peopleRemote(q)).filter(x => x.id !== 'none' && x.id !== data.issue.requester.id) });
      return v === undefined || v === 'none' ? null : 'e' + v;
    }
    async function obPickWh(anchor) {
      const whs = (obData && obData.warehouses) || [];
      if (!whs.length) { TK.toast('В «Athena» у учреждения нет складов — заведите склад', 'err'); return null; }
      const v = await TK.pick({ anchor, title: 'Сдать на склад', items: whs.map(w => ({ id: w.id, label: w.name })) });
      return v === undefined ? null : 'w' + v;
    }

    // ---------------------------------------------------------------- приём на работу (заявка onboard)
    /* Шаги (GET …/onboard, portal/onboard.py): учётка AD (завести в «AD» с заполненными полями или указать сотрудника),
       техника со склада «Athena» (или «не нужна»), заявка на полномочия в «Mercury» (или «не нужны»). */
    let onData = null, onFor = 0, onBusy = false;
    async function onLoad(force) {
      const it = data && data.issue;
      if (!it || !it.onboard || onBusy || (!force && onFor === it.id && onData)) return;
      onBusy = true;
      try { onData = await TK.api('GET', `/issues/${it.id}/onboard`); onFor = it.id; }
      catch (e) { onData = { error: e.message }; onFor = it.id; }
      onBusy = false;
      if (!live()) return;
      onPaint();
      // сотрудник только что привязался (учётка загрузилась из AD) — карточка заявки показывает его
      if (onData && onData.employee && !(data.issue.requester && data.issue.requester.id === onData.employee.id)) load();
    }
    function onHtml(d) {
      if (!d) return `<div class="tk-ob-wait muted tk-small">Проверяю учётку AD, технику и полномочия…</div>`;
      if (d.error) return obBlk('Приём на работу', `<div class="tk-ob-pad err-text">${esc(d.error)}</div>`, '<button type="button" data-a="on-refresh">Проверить ещё раз</button>');
      const ok = !d.left.length, skip = new Set(d.case.skip || []), emp = d.employee;
      const head = `<div class="tk-ob-sum ${ok ? 'ok' : 'warn'}"><span>${ok ? '✓ Всё готово — заявку можно закрыть'
        : '<b>Не сделано:</b> ' + d.left.map(esc).join('; ') + '. Закрыть заявку можно, когда всё сделано.'}</span>
        <button type="button" class="tk-ob-re" data-a="on-refresh" title="Проверить ещё раз">↻</button></div>`;
      const c = d.case;
      const facts = [c.position, c.department, c.start_date ? 'выходит ' + TK.fmtDate(c.start_date, true) : ''].filter(Boolean).join(' · ');
      const ad = d.ad || {};
      const adSkip = skip.has('ad') && !d.ad_ok;  // учётка не нужна: у сотрудника нет компьютера (рация, телефон)
      const adBlk = obBlk('Учётка AD', `<div class="tk-ob-pad tk-ob-ad">${adSkip ? '✓ Не нужна' : d.ad_ok
          ? `${ad.login ? `<code>${esc(ad.login)}</code>` : ''}<span class="tag ok">${emp ? 'есть' : 'заведена'}</span>${ad.note ? `<span class="muted tk-small">${esc(ad.note)}</span>` : ''}`
          : ad.exists && ad.disabled ? `<code>${esc(ad.login)}</code><span class="tag warn">отключена</span>`
            : `<span class="tag warn">ещё нет</span><span class="muted tk-small">${esc(c.fio)}${facts ? ' · ' + esc(facts) : ''}</span>`}</div>`,
        [!d.ad_ok && !adSkip && TK.meta.adm && TK.meta.adm.v ? `<a href="${esc(ad.create_url)}" title="Окно «Новая учётка» в «AD» — Ф.И.О., должность и отдел уже вписаны; заведённая учётка запишется в заявку">Завести в «AD»</a>` : '',
         !emp ? '<button type="button" data-a="on-link" title="Учётка уже есть — выбрать сотрудника из общего списка">Указать сотрудника…</button>' : '',
         ad.url && d.ad_ok ? `<a href="${esc(ad.url)}">Открыть</a>` : '',
         d.ad_ok ? '' : `<button type="button" data-a="on-skip" data-step="ad" data-on="${adSkip ? '' : '1'}" title="${adSkip ? 'Учётку всё-таки заводить' : 'Компьютер не нужен — только рация, телефон и т.п.'}">${adSkip ? 'Нужна' : 'Не нужна'}</button>`].join(''),
        d.ad_ok || adSkip ? 'done' : '');
      const its = d.items || [];
      const wait = !emp ? (adSkip ? 'укажите сотрудника («Указать сотрудника…» выше) — его заводят вручную в общем списке или в «Athena» → «Сотрудники»' : 'после учётки AD — когда сотрудник появится в портале')
        : !d.in_asset ? 'сотрудник ещё не загрузился в «Athena» (у учётки должен быть признак «Athena» учреждения)' : '';
      const itemsBlk = obBlk(`Техника <small>${its.length ? '· ' + its.length + ' ед. выдано' : ''}</small>`,
        skip.has('items') && !its.length ? '<div class="tk-ob-pad tk-ob-ok">✓ Не нужна</div>'
          : its.length ? `<div class="tk-ob-list">${its.map(x => `<div class="tk-ob-it"><a href="${esc(x.url)}" class="tk-ob-inv">${esc(x.inv || 'без номера')}</a><span class="tk-ob-what">${esc(x.what)}</span></div>`).join('')}</div>`
            : `<div class="tk-ob-pad muted">${esc(wait || 'за сотрудником ничего не числится')}</div>`,
        [!skip.has('items') && emp && d.in_asset ? `<button type="button" data-a="on-give">${its.length ? 'Выдать ещё…' : 'Выдать со склада…'}</button>` : '',
         its.length ? '' : `<button type="button" data-a="on-skip" data-step="items" data-on="${skip.has('items') ? '' : '1'}">${skip.has('items') ? 'Нужна' : 'Не нужна'}</button>`].join(''),
        its.length || skip.has('items') ? 'done' : '');
      const rg = d.rights || {};
      const reqs = rg.requests || [], rl = rg.list || [];
      const rightsBlk = obBlk(`Полномочия <small>${rl.length ? '· ' + rl.length + ' действующих' : ''}</small>`,
        rg.error ? `<div class="tk-ob-pad muted">«Mercury»: ${esc(rg.error)}</div>`
          : skip.has('rights') && !d.rights_ok ? '<div class="tk-ob-pad tk-ob-ok">✓ Не нужны</div>'
            : reqs.length || rl.length ? `<div class="tk-ob-list">${reqs.map(x => `<div class="tk-ob-r">${x.url ? `<a href="${esc(x.url)}">Заявка ${esc(x.number || '')}</a>` : 'Заявка ' + esc(x.number || '')} <span class="muted">· ${esc(x.status || '')}</span></div>`).join('')}
                ${!reqs.length ? `<div class="tk-ob-r">${rl.length} действующих</div>` : ''}</div>`
              : `<div class="tk-ob-pad muted">${!emp ? 'после учётки AD — когда сотрудник появится в портале' : !d.zid ? 'сотрудник ещё не загрузился в «Mercury»' : 'заявки на полномочия ещё нет'}</div>`,
        [!d.rights_ok && !skip.has('rights') && rg.new_url ? `<a href="${esc(rg.new_url)}" title="Новая заявка в «Mercury» — сотрудник уже вписан">Заявка на полномочия</a>` : '',
         rg.url ? `<a href="${esc(rg.url)}">В «Mercury»</a>` : '',
         d.rights_ok ? '' : `<button type="button" data-a="on-skip" data-step="rights" data-on="${skip.has('rights') ? '' : '1'}">${skip.has('rights') ? 'Нужны' : 'Не нужны'}</button>`].join(''),
        d.rights_ok || skip.has('rights') ? 'done' : '');
      return head + adBlk + itemsBlk + rightsBlk;
    }
    function onPaint() { const b = $('[data-on]', box); if (b) b.innerHTML = onHtml(onData && onFor === (data && data.issue.id) ? onData : null); }
    async function onGive(anchor) {
      const it = data.issue;
      const find = async q => (await TK.api('GET', `/issues/${it.id}/onboard/stock?q=${encodeURIComponent(q || '')}`)).items
        .map(x => ({ id: x.id, label: `${x.inv || 'без номера'} · ${x.what}`, hint: x.warehouse }));
      let first;
      try { first = await find(''); } catch (e) { TK.fail(e); return; }
      if (!first.length) { TK.toast('На складах учреждения в «Athena» свободной техники нет', 'err'); return; }
      const v = await TK.pick({ anchor, wide: true, title: 'Выдать со склада', placeholder: 'Инв. номер, тип, модель', items: first, remote: find });
      if (v === undefined || v === null || v === 'none') return;
      try {
        onData = await TK.api('POST', `/issues/${it.id}/onboard/items`, { items: [v] }); onFor = it.id;
        TK.toast((onData.done || []).map(esc).join('<br>') || 'Выдано');
        load();
      } catch (e) { TK.fail(e); onLoad(true); }
    }
    async function onLink(anchor) {
      const it = data.issue;
      const v = await TK.pick({ anchor, wide: true, title: 'Какой это сотрудник', placeholder: 'Ф.И.О., логин, подразделение',
        remote: async q => (await TK.peopleRemote(q)).filter(x => x.id !== 'none') });
      if (v === undefined || v === 'none') return;
      try { const d = await TK.api('POST', `/issues/${it.id}/onboard/link`, { employee_id: v }); onData = d.steps; onFor = it.id; data = d; render(); }
      catch (e) { TK.fail(e); }
    }
    async function onSkip(step, on) {
      const it = data.issue;
      try { const d = await TK.api('POST', `/issues/${it.id}/onboard/skip`, { step, on }); onData = d.steps; onFor = it.id; data = d; render(); }
      catch (e) { TK.fail(e); }
    }

    // ---------------------------------------------------------------- перевод в другой отдел (заявка transfer)
    /* Шаги (GET …/transfer, portal/transfer.py): учётка AD и компьютеры — «Перевести в AD» (папка нового отдела, «Отдел»
       и «Должность» в карточке AD, сразу загрузка из AD — отдел меняется везде); техника «Athena» — с ним в новый отдел,
       на склад или другому; полномочия «Mercury» — новая заявка или «не меняются»; внизу — история переводов. */
    let trData = null, trFor = 0, trBusy = false;
    async function trLoad(force) {
      const it = data && data.issue;
      if (!it || !it.transfer || trBusy || (!force && trFor === it.id && trData)) return;
      trBusy = true;
      try { trData = await TK.api('GET', `/issues/${it.id}/transfer`); trFor = it.id; }
      catch (e) { trData = { error: e.message }; trFor = it.id; }
      trBusy = false;
      if (live()) trPaint();
    }
    const SRC = { transfer: 'по заявке', ad: 'по данным AD', manual: 'вручную' };
    const plc = x => [x.department || x.subdivision, x.position].filter(Boolean).join(' · ') || '—';
    function trHtml(d) {
      if (!d) return `<div class="tk-ob-wait muted tk-small">Проверяю учётку AD, технику и полномочия…</div>`;
      if (d.error) return obBlk('Перевод', `<div class="tk-ob-pad err-text">${esc(d.error)}</div>`, '<button type="button" data-a="tr-refresh">Проверить ещё раз</button>');
      const ok = !d.left.length, skip = new Set(d.case.skip || []), c = d.case, ad = d.ad || {};
      const head = `<div class="tk-ob-sum ${ok ? 'ok' : 'warn'}"><span>${ok ? '✓ Перевод оформлен — заявку можно закрыть'
        : '<b>Не сделано:</b> ' + d.left.map(esc).join('; ') + '. Закрыть заявку можно, когда всё сделано.'}</span>
        <button type="button" class="tk-ob-re" data-a="tr-refresh" title="Проверить ещё раз">↻</button></div>`;
      const way = obBlk(`Перевод${c.move_date ? ` <small>с ${esc(TK.fmtDate(c.move_date, true))}</small>` : ''}`,
        `<div class="tk-tr-way"><span class="tk-tr-from" title="Откуда">${esc(c.was.text || '—')}</span><span class="tk-tr-ar" aria-label="куда">→</span><b title="Куда">${esc(c.will.text)}</b></div>`);
      // 1. учётка AD
      const canMove = TK.meta.adm && TK.meta.adm.m;
      let adBody, adAct = '';
      if (ad.no_ad) {
        adBody = `<div class="tk-ob-pad tk-ob-ad">${d.ad_ok ? '<span class="tag ok">поправлено</span>' : `<span class="tag warn">сейчас: ${esc(plc(d.employee))}</span>`}<span class="muted tk-small">${esc(ad.note)}</span></div>`;
        adAct = d.ad_ok ? '' : '<button type="button" data-a="tr-ad" title="Новый отдел и должность — в общий список сотрудников">Поправить в общем списке</button>';
      } else if (d.ad_ok) {
        adBody = `<div class="tk-ob-pad tk-ob-ad">${ad.login ? `<code>${esc(ad.login)}</code>` : ''}<span class="tag ok">${ad.in_place ? 'в новом отделе' : 'перенесена'}</span>
          ${ad.moved_by ? `<span class="muted tk-small">перевёл(а) ${esc(ad.moved_by)}</span>` : ''}${ad.note ? `<span class="muted tk-small">${esc(ad.note)}</span>` : ''}</div>`;
      } else {
        const pcs = ad.pcs || [];
        adBody = `<div class="tk-ob-pad tk-ob-ad">${ad.login ? `<code>${esc(ad.login)}</code>` : ''}<span class="tag warn">в старом отделе</span><span class="muted tk-small">${esc(ad.cur_path || '')}</span>${ad.note ? `<span class="muted tk-small">${esc(ad.note)}</span>` : ''}</div>
          ${pcs.length ? `<div class="tk-tr-pcs"><span class="muted tk-small">Компьютеры — вместе с учёткой:</span>${pcs.map(x => `<label><input type="checkbox" data-tr-pc="${esc(x.guid)}" checked> ${esc(x.name)} <small class="muted">${esc(x.path)}</small></label>`).join('')}</div>` : ''}`;
        adAct = canMove ? `<button type="button" data-a="tr-ad" title="Учётку (и отмеченные компьютеры) — в «${esc(c.will.path)}», «Отдел» и «Должность» — в карточку AD; сразу загрузка из AD">Перевести в AD</button>`
          : '<span class="muted tk-small" title="Права выдаёт администратор портала">нужно право «AD»: переводить</span>';
      }
      if (ad.url) adAct += `<a href="${esc(ad.url)}">Открыть</a>`;
      const adBlk = obBlk(ad.no_ad ? 'Общий список сотрудников' : 'Учётка AD', adBody, adAct, d.ad_ok ? 'done' : '');
      // 2. техника
      const its = d.items || [];
      const dep = d.ad_ok && d.asset_dept && d.asset_dept.department;  // до перевода учётки в «Athena» ещё старый отдел
      const itRow = x => `<div class="tk-ob-it" data-tr-item="${esc(x.id)}">
          <a href="${esc(x.url)}" class="tk-ob-inv" title="Открыть в «Athena»">${esc(x.inv || 'без номера')}</a>
          <span class="tk-ob-what" title="${esc(x.registry)}${x.dept ? ' · отдел: ' + esc(x.dept) : ''}">${esc(x.what)}${x.dept ? ` <small class="muted">· ${esc(x.dept)}</small>` : ''}</span>
          ${x.here && d.ad_ok ? '<span class="tag ok">в новом отделе</span>' : d.ad_ok && !skip.has('items') ? `<span class="tk-ob-acts"><button type="button" data-a="tr-keep" title="Остаётся за ним — в его новом отделе «Athena»">С ним</button><button type="button" data-a="tr-to-emp">Другому…</button><button type="button" data-a="tr-to-wh">На склад…</button></span>` : ''}</div>`;
      const itemsBlk = obBlk(`Техника <small>${its.length ? '· ' + its.length + ' ед. за сотрудником' + (dep ? ` · новый отдел в «Athena»: ${esc(dep)}` : '') : ''}</small>`,
        !d.in_asset ? '<div class="tk-ob-pad muted">Сотрудника нет в «Athena»</div>'
          : !its.length ? '<div class="tk-ob-pad tk-ob-ok">✓ За сотрудником ничего не числится</div>'
            : `${!d.ad_ok ? '<div class="tk-ob-pad muted tk-small">Сначала учётка AD: после перевода «Athena» узнает новый отдел, и технику можно будет оформить</div>' : skip.has('items') ? '<div class="tk-ob-pad tk-ob-ok">✓ Остаётся как есть</div>' : ''}<div class="tk-ob-list">${its.map(itRow).join('')}</div>`,
        [d.ad_ok && d.pending > 1 && !skip.has('items') ? '<button type="button" data-a="tr-keep-all" title="Всё остаётся за ним — в его новом отделе">Всё с ним</button>' : '',
         its.length && (d.pending || skip.has('items')) ? `<button type="button" data-a="tr-skip" data-step="items" data-on="${skip.has('items') ? '' : '1'}" title="${skip.has('items') ? 'Оформить технику по новому отделу' : 'Техника остаётся в старом отделе — не оформлять'}">${skip.has('items') ? 'Оформить' : 'Оставить как есть'}</button>` : ''].join(''),
        d.items_ok ? 'done' : '');
      // 3. полномочия
      const rg = d.rights || {}, reqs = rg.requests || [], rl = rg.list || [];
      const rightsBlk = obBlk(`Полномочия <small>${rl.length ? '· ' + rl.length + ' действующих' : ''}</small>`,
        rg.error ? `<div class="tk-ob-pad muted">«Mercury»: ${esc(rg.error)}</div>`
          : reqs.length ? `<div class="tk-ob-list">${reqs.map(x => `<div class="tk-ob-r">${x.url ? `<a href="${esc(x.url)}">Заявка ${esc(x.number || '')}</a>` : 'Заявка ' + esc(x.number || '')} <span class="muted">· ${esc([x.action, x.status].filter(Boolean).join(' · '))}</span></div>`).join('')}</div>`
            : skip.has('rights') ? '<div class="tk-ob-pad tk-ob-ok">✓ Не меняются</div>'
              : `<div class="tk-ob-pad muted">${!d.zid ? 'сотрудника нет в «Mercury»' : 'после перевода заявок ещё не было: выдать нужные в новом отделе, снять ненужные'}</div>`,
        [!reqs.length && !skip.has('rights') && rg.new_url ? `<a href="${esc(rg.new_url)}" title="Новая заявка в «Mercury» — сотрудник уже вписан">Выдать новые</a>` : '',
         !reqs.length && !skip.has('rights') && rl.length && rg.revoke_url ? `<a href="${esc(rg.revoke_url)}" title="Черновик заявки на удаление действующих полномочий">Снять старые</a>` : '',
         rg.url ? `<a href="${esc(rg.url)}">В «Mercury»</a>` : '',
         reqs.length ? '' : `<button type="button" data-a="tr-skip" data-step="rights" data-on="${skip.has('rights') ? '' : '1'}">${skip.has('rights') ? 'Пересмотреть' : 'Не меняются'}</button>`].join(''),
        d.rights_ok ? 'done' : '');
      // история переводов сотрудника
      const mv = d.moves || [];
      const movesBlk = mv.length ? obBlk(`История переводов <small>· ${mv.length}</small>`, `<div class="tk-ob-list">${mv.map(m => `<div class="tk-ob-r tk-tr-mv"><span class="muted">${esc(TK.fmtDate(m.at.slice(0, 10), true))}</span>
          ${esc(plc(m.from))} <span class="tk-tr-ar">→</span> <b>${esc(plc(m.to))}</b> <span class="muted tk-small">· ${esc(SRC[m.source] || '')}${m.case ? ' ' + esc(m.case) : ''}${m.who ? ', ' + esc(m.who) : ''}</span></div>`).join('')}</div>`, '', 'done') : '';
      return head + way + adBlk + itemsBlk + rightsBlk + movesBlk;
    }
    function trPaint() { const b = $('[data-tr]', box); if (b) b.innerHTML = trHtml(trData && trFor === (data && data.issue.id) ? trData : null); }
    async function trPost(url, body, ok) {
      const it = data.issue;
      try {
        const d = await TK.api('POST', `/issues/${it.id}/transfer/${url}`, body);
        trData = d.steps; trFor = it.id; const done = d.done; delete d.steps; delete d.done; data = d; render();
        if (done && done.length) TK.toast(done.map(esc).join('<br>'), done.some(t => t.startsWith('не вышло')) ? 'err' : undefined);
        else if (ok) TK.toast(ok);
        TK.emit('issue', data.issue);
      } catch (e) { TK.fail(e); trLoad(true); }
    }
    async function trPickWh(anchor) {
      const whs = (trData && trData.warehouses) || [];
      if (!whs.length) { TK.toast('В «Athena» у учреждения нет складов — заведите склад', 'err'); return null; }
      const v = await TK.pick({ anchor, title: 'Сдать на склад', items: whs.map(w => ({ id: w.id, label: w.name })) });
      return v === undefined ? null : 'w' + v;
    }

    const prop = (f, label, value, title) => `<div class="tk-prop"><span class="tk-prop-l">${label}</span>
      <button type="button" class="tk-prop-v" data-f="${f}" title="${esc(title || label)}">${value}</button></div>`;
    // только для чтения (не выбирается): телефон заявителя из AD
    const info = (f, label, value, title) => `<div class="tk-prop"><span class="tk-prop-l">${label}</span>
      <div class="tk-prop-v tk-prop-ro" title="${esc(title || label)}">${value}</div></div>`;
    // задача с исполнителем: статус меняет только исполнитель, автор или руководитель (issues.can_change_state)
    const NO_STATE = 'Статус меняет исполнитель, автор или руководитель';
    const PHONE_ICO = '<svg class="tk-ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A16 16 0 0 1 3 6a2 2 0 0 1 2-2"/></svg>';

    // ---------------------------------------------------------------- «AD» из заявки
    /* Состояние учётки сотрудника заявки и быстрые действия (права — «AD»: сбрасывает пароли).
       Что сделали — комментарием в заявку (сам пароль в комментарий не пишется). */
    let adCache = null;  // {guid, cls, html, login} — список обновляется опросом, AD при этом не спрашиваем заново
    function adFill(sec) {
      if (!sec) return;
      if (adCache && adCache.guid === sec.dataset.adguid) {
        const b = sec.querySelector('.tk-ad-box'); b.className = adCache.cls; b.innerHTML = adCache.html; sec.dataset.login = adCache.login;
      } else adState(sec);
    }
    async function adCall(url, body) {
      const r = await fetch(url, { method: body === undefined ? 'GET' : 'POST', credentials: 'same-origin',
        headers: body === undefined ? { Accept: 'application/json' } : { 'Content-Type': 'application/json', Accept: 'application/json' },
        body: body === undefined ? undefined : JSON.stringify(body) });
      let d = null; try { d = await r.json(); } catch (e) { /* не JSON */ }
      if (!r.ok || !d || d.ok === false) throw new Error((d && d.error) || ('Ошибка ' + r.status));
      return d;
    }
    async function adState(sec) {
      const box = sec.querySelector('.tk-ad-box'), guid = sec.dataset.adguid;
      try {
        const u = (await adCall(`/adm/api/user/${encodeURIComponent(guid)}`)).user;
        const tags = [];
        tags.push(u.disabled ? '<span class="tag revoke">отключена</span>' : '<span class="tag ok">включена</span>');
        if (u.locked) tags.push('<span class="tag warn">заблокирована</span>');
        if (u.must_change) tags.push('<span class="tag">сменить пароль при входе</span>');
        else if (u.pw_expires) {
          const days = Math.floor((new Date(u.pw_expires) - new Date()) / 864e5);
          tags.push(days < 0 ? '<span class="tag warn">пароль истёк</span>' : `<span class="tag${days <= 5 ? ' warn' : ''}">пароль ещё ${days} дн.</span>`);
        }
        const p = TK.meta.adm.p && !u.disabled && !u.protected;
        box.className = 'tk-ad-box';
        box.innerHTML = `<div class="tk-ad-who" title="${esc((u.login || '') + ' · ' + (u.path || ''))}"><code>${esc(u.login)}</code> <span class="muted">${esc(u.path || '')}</span></div>
          <div class="tk-ad-tags">${tags.join('')}</div>
          ${p ? `<div class="tk-ad-acts">${u.locked ? '<button type="button" class="btn sm" data-a="ad-unlock">Разблокировать</button>' : ''}
            <button type="button" class="btn sm" data-a="ad-pass">Сбросить пароль</button></div>` : ''}`;
        sec.dataset.login = u.login;
      } catch (e) { box.className = 'tk-ad-box muted tk-small'; box.textContent = 'AD: ' + e.message; }
      adCache = { guid, cls: box.className, html: box.innerHTML, login: sec.dataset.login || '' };
    }
    async function adNote(it, text) {  // запись в заявку — комментарием; состояние учётки — заново
      adCache = null;
      try { const d = await TK.api('POST', `/issues/${it.id}/comments`, { body: text }); data.activity = d.activity; render(); }
      catch (e) { TK.fail(e); }
    }
    async function adUnlock(it) {
      const sec = box.querySelector('.tk-iv-ad'); if (!sec) return;
      try {
        await adCall(`/adm/api/user/${encodeURIComponent(sec.dataset.adguid)}/unlock`, {});
        TK.toast('Блокировка снята');
        await adNote(it, `AD: снята блокировка учётки \`${sec.dataset.login || ''}\``);
      } catch (e) { TK.fail(e); }
    }
    async function adPassword(it) {
      const sec = box.querySelector('.tk-iv-ad'); if (!sec) return;
      let gen = '';
      try { gen = (await adCall('/adm/api/password')).password; } catch (e) { TK.fail(e); return; }
      const f = await TK.form({ title: 'Сбросить пароль', sub: sec.dataset.login || '', ok: 'Сбросить',
        fields: [{ k: 'password', label: 'Новый пароль', value: gen, required: true, hint: 'Предложен по правилам домена — можно заменить. Второй раз вводить не нужно' },
                 { k: 'must', label: 'При входе', type: 'radio', value: '1', items: [{ id: '1', label: 'сменить пароль (рекомендуется)' }, { id: '0', label: 'оставить этот' }] }] });
      if (!f) return;
      try {
        await adCall(`/adm/api/user/${encodeURIComponent(sec.dataset.adguid)}/password`, { password: f.password, must_change: f.must === '1', unlock: true });
        try { await navigator.clipboard.writeText(f.password); } catch (e) { /* без буфера */ }
        TK.toast(`Пароль сброшен: <code>${esc(f.password)}</code> — скопирован, передайте сотруднику`, 'ok', 15000);
        await adNote(it, `AD: сброшен пароль учётки \`${sec.dataset.login || ''}\`` + (f.must === '1' ? ', при входе — сменить' : ''));
      } catch (e) { TK.fail(e); }
    }

    function render() {
      const it = data.issue, team = TK.team(it.team_id) || { key: it.team_key, name: it.team_key, color: 0 };
      const labels = (it.labels || []).map(id => TK.label(id)).filter(Boolean);
      const muted = t => `<span class="muted">${t}</span>`;
      const isReq = it.kind === 'request';
      const hr = !!(it.offboard || it.onboard || it.transfer);  // увольнение / приём / перевод: вместо проблемы — шаги по разделам
      const props = isReq ? [
        (data.can.state === false ? info : prop)('state', 'Статус', TK.stateIcon(it.state) + esc(it.state.name), data.can.state === false ? NO_STATE : 'Статус'),
        prop('assignee', 'Исполнитель', TK.avatar(it.assignee, 'xs') + (it.assignee ? esc(it.assignee.name) : muted('Не прикреплён')), 'Сотрудник ИТ, который решает заявку'),
        prop('requester', it.onboard ? 'Новый сотрудник' : 'Учётная запись', TK.icon.person + (it.requester ? `<span>${esc(it.requester.name)}<small>${esc([it.login, it.requester.dept].filter(Boolean).join(' · '))}</small></span>`
          : it.onboard ? `<span>${esc(it.onboard_fio)}<small>учётки AD ещё нет</small></span>` : muted('Не указана'))),
        // телефон заявителя (из AD — core.employees.phone); номера нет — «телефон отсутствует»
        it.requester ? info('phone', 'Телефон', PHONE_ICO + (it.requester.phone ? `<a href="tel:${esc(it.requester.phone.replace(/[^\d+]/g, ''))}">${esc(it.requester.phone)}</a>` : muted('телефон отсутствует')), 'Телефон сотрудника из AD') : '',
        hr ? '' : prop('equipment', 'Оборудование', it.equipment ? esc(it.equipment.name) : muted('—')),
        hr ? '' : prop('item', 'Инв. номер', TK.icon.device + (it.item ? esc(it.item.name) : muted('Не выбран'))),
        // отдельное поле «ПК» осталось только у старых заявок, где ПК — не та техника, что в «Инв. номер»
        it.pc && (!it.item || it.item.id !== it.pc.id) ? prop('pc', 'ПК', TK.icon.device + esc(it.pc.name)) : '',
        !hr && (it.program || !it.equipment || (TK.reqAllowed && TK.reqAllowed('programs', it.equipment.id).length))
          ? prop('program', 'Программа', it.program ? esc(it.program.name) : muted('Без программы')) : '',
        hr ? '' : prop('problem', 'Вид проблемы', it.problem ? esc(it.problem.name) : muted('—')),
        prop('priority', 'Приоритет', TK.prioIcon(it.priority) + esc(TK.PRIO[it.priority])),
        prop('due', 'Срок', TK.icon.due + (it.due ? `<span class="tk-due ${TK.dueClass(it.due, it.state.type)}">${esc(TK.fmtDate(it.due, true))}</span>` : muted('Без срока'))),
        it.sla ? info('sla', 'Норма', TK.slaBadge(it, true) || muted('выполнена в срок'), 'Норма срока группы (настройки группы → «Нормы сроков заявок»)') : '',
        prop('team', 'Группа', `<span class="tk-team-dot tk-c${team.color}"></span>` + esc(team.name)),
      ].join('') : [
        (data.can.state === false ? info : prop)('state', 'Статус', TK.stateIcon(it.state) + esc(it.state.name), data.can.state === false ? NO_STATE : 'Статус'),
        prop('priority', 'Приоритет', TK.prioIcon(it.priority) + esc(TK.PRIO[it.priority])),
        prop('assignee', 'Исполнитель', TK.avatar(it.assignee, 'xs') + (it.assignee ? esc(it.assignee.name) : '<span class="muted">Не назначен</span>')),
        // в задачах проекта «Для кого» не нужно — работа не для конкретного сотрудника
        it.project && !it.requester ? '' : prop('requester', 'Для кого', TK.icon.person + (it.requester ? `<span>${esc(it.requester.name)}${it.requester.dept ? `<small>${esc(it.requester.dept)}</small>` : ''}</span>` : '<span class="muted">Не указан</span>')),
        prop('labels', 'Метки', labels.length ? labels.map(TK.labelChip).join('') : TK.icon.label + '<span class="muted">Добавить</span>'),
        prop('project', 'Проект', TK.icon.project + (it.project ? esc(it.project.name) : '<span class="muted">Без проекта</span>')),
        it.project ? prop('milestone', 'Этап', TK.icon.milestone + (it.milestone ? esc(it.milestone.name) : '<span class="muted">Без этапа</span>')) : '',
        prop('due', 'Срок', TK.icon.due + (it.due ? `<span class="tk-due ${TK.dueClass(it.due, it.state.type)}">${esc(TK.fmtDate(it.due, true))}</span>` : '<span class="muted">Без срока</span>')),
        prop('estimate', 'Оценка', TK.icon.est + (it.estimate != null ? esc(it.estimate) : '<span class="muted">—</span>')),
        prop('team', 'Группа', `<span class="tk-team-dot tk-c${team.color}"></span>` + esc(team.name)),
      ].join('');
      const header = `<div class="tk-iv-top">
          <nav class="tk-crumbs" aria-label="Путь"><a href="${TK.base}/team/${esc(it.team_key)}">${esc(team.name)}</a><span>›</span><b>${esc(it.ident)}</b>${it.deleted ? '<span class="tag revoke">в корзине</span>' : ''}${it.archived ? '<span class="tag">в архиве</span>' : ''}</nav>
          <div class="tk-iv-acts">
            <button type="button" class="btn sm ghost icon tk-sub-btn${data.subscribed ? ' on' : ''}" data-a="sub" title="${data.subscribed ? 'Вы следите — уведомления приходят во «Входящие». Отписаться' : 'Следить за задачей'}" aria-pressed="${data.subscribed}">${TK.icon.bell}</button>
            <button type="button" class="btn sm ghost icon" data-a="link" title="Скопировать ссылку" aria-label="Скопировать ссылку">${TK.icon.link}</button>
            ${mode !== 'page' ? `<a class="btn sm ghost icon" href="${TK.url(it)}" title="Открыть страницу задачи — Enter" aria-label="Открыть страницу задачи">${TK.icon.open}</a>` : ''}
            <button type="button" class="btn sm ghost icon" data-a="more" title="Ещё" aria-label="Ещё">${TK.icon.more}</button>
            ${mode === 'panel' ? `<button type="button" class="btn sm ghost icon" data-a="close" title="Закрыть — Esc" aria-label="Закрыть">${TK.icon.x}</button>` : ''}
          </div></div>`;
      const parent = data.parent ? `<a class="tk-parent" href="${TK.url(data.parent)}">${TK.icon.sub} Подзадача ${esc(data.parent.ident)} · ${esc(data.parent.title)}</a>` : '';
      const descr = editingDescr
        ? `<div class="tk-descr-edit"><textarea class="tk-descr-in" rows="8" placeholder="Описание. **жирный**, \`код\`, - список, SET-42 — ссылка на задачу, @логин — упоминание">${esc(it.descr)}</textarea>
           <div class="btns"><button type="button" class="btn sm primary" data-a="descr-save">Сохранить <kbd>Ctrl Enter</kbd></button><button type="button" class="btn sm" data-a="descr-cancel">Отмена</button></div></div>`
        : isReq && it.descr
          /* у заявки доп. информация — то, что сказал пользователь: выделена плашкой, чтобы сразу бросалась в глаза */
          ? `<div class="tk-descr tk-descr-req" data-a="descr-edit" title="Щёлкните, чтобы изменить"><div class="tk-descr-req-h">${TK.icon.info || '<b aria-hidden="true">!</b>'}Доп. информация</div><div class="tk-md">${it.descr_html}</div></div>`
          : `<div class="tk-descr tk-md${it.descr ? '' : ' tk-descr-none'}" data-a="descr-edit" title="Щёлкните, чтобы изменить">${it.descr ? it.descr_html : `<p class="muted">${isReq ? 'Добавить доп. информацию…' : 'Добавить описание…'}</p>`}</div>`;
      /* исполнитель принимает задачу, потом отмечает прогресс (процент и что сделано); пока не принял — видно всем */
      const me = TK.meta.me.id, mine = it.assignee_id === me, open = it.state.type !== 'completed' && it.state.type !== 'canceled';
      const pct = it.state.type === 'completed' ? 100 : (it.percent || 0);
      const work = isReq ? '' : `<section class="tk-iv-work">
          ${it.assignee_id && !it.accepted && open ? (mine
            ? `<div class="tk-accept"><b>Вам поручена задача.</b> Примите её — или передайте, если работа не ваша.
                <span class="btns"><button type="button" class="btn sm primary" data-a="accept">Принять</button><button type="button" class="btn sm" data-a="handoff">Передать…</button></span></div>`
            : `<div class="tk-accept wait">Ожидает, пока <b>${esc(it.assignee ? it.assignee.name : '')}</b> примет задачу</div>`) : ''}
          ${it.assignee_id && it.accepted ? `<div class="tk-accepted muted tk-small">✓ ${esc(it.assignee ? TK.shortName(it.assignee.name) : '')} принял(а) задачу ${esc(TK.when(it.accepted))}</div>` : ''}
          <div class="tk-iv-pct"><span class="tk-prog" title="Выполнено ${pct}%"><i style="width:${pct}%"></i></span><b>${pct}%</b>
            ${open && (mine || data.can.manage) && (it.accepted || !it.assignee_id || !mine) ? '<button type="button" class="btn sm" data-a="progress">Отметить прогресс</button>' : ''}</div>
        </section>`;
      const adGuid = isReq && it.requester && it.requester.guid && TK.meta.adm && TK.meta.adm.v ? it.requester.guid : '';
      // всё о сотруднике (заявки, техника, полномочия, учётка AD) — общая карточка портала, открывается сбоку
      const personKey = it.requester ? (it.requester.guid ? 'g' + it.requester.guid : 't' + it.requester.id) : '';
      const personBtn = personKey && window.PSPeople ? `<p class="tk-person-card"><button type="button" class="btn sm ghost" data-a="person" data-key="${esc(personKey)}">${TK.icon.person} Всё о сотруднике «${esc(TK.shortName(it.requester.name))}»: техника, заявки, полномочия</button></p>` : '';
      const adSec = adGuid ? `<section class="tk-iv-sec tk-iv-ad" data-adguid="${esc(adGuid)}"><h3>Учётная запись в AD
          <a class="btn sm ghost" href="/adm/#user/${esc(adGuid)}" title="Открыть в «AD»">Открыть</a></h3>
          <div class="tk-ad-box muted tk-small">Проверяю в AD…</div></section>` : '';
      const repairs = isReq ? `<section class="tk-iv-sec tk-iv-rep"><h3>Ремонт <button type="button" class="btn sm ghost" data-a="repair">${TK.icon.wrench} Отправить в ремонт</button></h3>
          ${(data.repairs || []).map(r => TK.repairLine(r)).join('')}</section>` : '';
      /* вложения: документы и картинки (files.py); убрать — кто прикрепил или руководитель группы */
      const fl = data.files || [];
      const canDelFile = f => f.uploader_id === TK.meta.me.id || data.can.manage;
      const fileList = fl.length ? `<div class="tk-files">${fl.map(f => TK.fileChip(f, canDelFile(f))).join('')}</div>` : '';
      const filesSec = `<section class="tk-iv-sec tk-iv-files"><h3>Вложения ${fl.length ? `<small>${fl.length}</small>` : ''}
          <button type="button" class="btn sm ghost" data-a="attach" title="Документ или картинка; можно перетащить файл сюда или вставить скриншот Ctrl+V">${TK.icon.clip} Прикрепить файл</button></h3>
          ${fileList}</section>`;
      const children = `<section class="tk-iv-sec"><h3>Подзадачи ${data.children.length ? `<small>${data.children.filter(c => c.state.type === 'completed').length}/${data.children.length}</small>` : ''}
          <button type="button" class="btn sm ghost" data-a="child">+ Подзадача</button></h3>
          ${data.children.length ? `<div class="tk-rows tk-mini">${data.children.map(c => TK.row(c)).join('')}</div>` : ''}</section>`;
      const rels = `<section class="tk-iv-sec"><h3>Связи <button type="button" class="btn sm ghost" data-a="rel">+ Связь</button></h3>
          ${data.relations.map(r => `<div class="tk-rel"><span class="tk-rel-k k-${r.kind}">${esc(r.name)}</span>${TK.stateIcon(r.issue.state)}<a href="${TK.url(r.issue)}"><span class="tk-ident">${esc(r.issue.ident)}</span> ${esc(r.issue.title)}</a>
            <button type="button" class="btn icon ghost sm" data-rel="${r.id}" title="Убрать связь" aria-label="Убрать связь">${TK.icon.x}</button></div>`).join('')}</section>`;
      const all = evAll === it.id;
      const evCount = data.activity.filter(a => a.type === 'event').length;
      const activity = `<section class="tk-iv-sec tk-activity"><h3>Активность${all && evCount > 5 ? ' <button type="button" class="btn sm ghost" data-a="ev-less">Свернуть</button>' : ''}</h3><ol class="tk-feed">${feed(data.activity, all).map(a => actLi(a, it)).join('')}</ol>
          <div class="tk-cbox">${TK.avatar(TK.meta.me)}<div class="tk-cbox-in"><textarea rows="2" placeholder="Комментарий… @логин — упомянуть коллегу" aria-label="Комментарий"></textarea>
            <div class="btns"><button type="button" class="btn sm primary" data-a="comment">Отправить <kbd>Ctrl Enter</kbd></button></div></div></div></section>`;
      /* внизу карточки — все статусы группы кнопками: закрыть задачу одним нажатием, не листая к началу */
      const foot = `<div class="tk-iv-foot"><label class="tk-iv-foot-l" for="tkStSel${gen}">Статус</label>
          <span class="tk-st-sel-w st-${esc(it.state.type)}">${TK.stateIcon(it.state)}<select id="tkStSel${gen}" class="tk-st-sel" data-sel="state"${data.can.state === false ? ` disabled title="${esc(NO_STATE)}"` : ''}>
            ${TK.states(it.team_id).map(s => `<option value="${s.id}"${s.id === it.state.id ? ' selected' : ''}>${esc(s.name)}</option>`).join('')}</select></span>
          <span class="tk-fill"></span>
          <button type="button" class="btn sm" data-a="handoff" title="Передать задачу другому сотруднику ИТ">${TK.icon.person} Передать…</button></div>`;
      const meta = `<div class="tk-iv-meta muted tk-small">Создал(а) ${esc(it.creator ? it.creator.name : '—')} · ${esc(TK.when(it.created))}<br>Изменена ${esc(TK.ago(it.updated))}${it.completed ? ' · завершена ' + esc(TK.fmtDate(it.completed.slice(0, 10), true)) : ''}</div>`;
      if (isReq && mode === 'panel') {
        /* заявка в боковой панели — блоками «Заявка / Заявитель / Проблема / Доп. информация / Учётка AD / Ремонт ·
           Подзадачи · Связи / Активность»; всё в высоту окна без прокрутки: в «Активности» — последние записи,
           что не уместилось — «Вся история» (окно) */
        const blk = (title, body, act = '', cls = '', attrs = '') => `<section class="tk-rq-blk ${cls}" ${attrs}><div class="tk-rq-h">${title}${act ? `<span class="tk-rq-act">${act}</span>` : ''}</div>${body}</section>`;
        const btn = (a, text, extra = '') => `<button type="button" data-a="${a}" ${extra}>${text}</button>`;
        const req = it.requester;
        const reqFld = prop('requester', it.onboard ? 'Ф.И.О.' : 'Учётная запись', req ? `<span title="${esc([req.name, it.login, req.dept].filter(Boolean).join(' · '))}">${esc(req.name)}</span>`
          : it.onboard ? `<span title="Учётки AD ещё нет — сотрудник появится после неё">${esc(it.onboard_fio)}</span>` : muted('Не указана'));
        const phone = req ? info('phone', 'Телефон', req.phone ? `<a href="tel:${esc(req.phone.replace(/[^\d+]/g, ''))}">${esc(req.phone)}</a>` : muted('отсутствует'), 'Телефон сотрудника из AD') : info('phone', 'Телефон', muted('—'));
        const descrBlk = editingDescr
          ? blk('Доп. информация', `<div class="tk-rq-descr-edit">${descr}</div>`, '', 'warn')
          : it.descr
            ? blk('Доп. информация', `<div class="tk-md tk-rq-info" data-a="descr-edit" title="Щёлкните, чтобы изменить">${it.descr_html}</div>`, btn('descr-edit', 'Изменить'), 'warn')
            : blk('Доп. информация <small>нет</small>', '', btn('descr-edit', 'Добавить'), 'tk-rq-none');
        const adBlk = adGuid ? blk('Учётная запись в AD', '<div class="tk-ad-box muted tk-small">Проверяю в AD…</div>',
          `<a href="/adm/#user/${esc(adGuid)}" title="Открыть в «AD»">Открыть</a>`, 'tk-iv-ad', `data-adguid="${esc(adGuid)}"`) : '';
        const reps = data.repairs || [];
        const mini = (title, n, act) => `<div class="tk-rq-mini">${title} <em>${n}</em><span class="tk-rq-act">${act}</span></div>`;
        const minis = [
          fl.length ? '' : mini('Вложения', '0', btn('attach', '+', 'title="Прикрепить документ или картинку"')),
          reps.length ? '' : mini('Ремонт', 'нет', btn('repair', 'В ремонт')),
          data.children.length ? '' : mini('Подзадачи', '0', btn('child', '+', 'title="Новая подзадача"')),
          data.relations.length ? '' : mini('Связи', '0', btn('rel', '+', 'title="Связать с задачей"')),
        ].filter(Boolean);
        const full = [
          fl.length ? blk(`Вложения <small>· ${fl.length}</small>`, fileList, btn('attach', `${TK.icon.clip} Прикрепить`)) : '',
          reps.length ? blk(`Ремонт <small>· ${reps.length}</small>`, `<div class="tk-rq-list">${reps.map(r => TK.repairLine(r)).join('')}</div>`, btn('repair', `${TK.icon.wrench} В ремонт`)) : '',
          data.children.length ? blk(`Подзадачи <small>${data.children.filter(c => c.state.type === 'completed').length}/${data.children.length}</small>`,
            `<div class="tk-rows tk-mini">${data.children.map(c => TK.row(c)).join('')}</div>`, btn('child', '+ Подзадача')) : '',
          data.relations.length ? blk(`Связи <small>· ${data.relations.length}</small>`, `<div class="tk-rq-list">${data.relations.map(r => `<div class="tk-rel"><span class="tk-rel-k k-${r.kind}">${esc(r.name)}</span>${TK.stateIcon(r.issue.state)}<a href="${TK.url(r.issue)}"><span class="tk-ident">${esc(r.issue.ident)}</span> ${esc(r.issue.title)}</a>
            <button type="button" class="btn icon ghost sm" data-rel="${r.id}" title="Убрать связь" aria-label="Убрать связь">${TK.icon.x}</button></div>`).join('')}</div>`, btn('rel', '+ Связь')) : '',
        ].join('');
        const histBlk = blk(`Активность <small>· ${data.activity.length}</small>`,
          `<ol class="tk-feed tk-rq-feed">${(feedHtml = feed(data.activity, true).map(a => actLi(a, it))).join('')}</ol>
           <div class="tk-cbox tk-rq-cbox">${TK.avatar(TK.meta.me, 'xs')}<textarea rows="1" placeholder="Комментарий… Enter — отправить, Shift+Enter — новая строка" aria-label="Комментарий"></textarea>
             <button type="button" class="btn sm primary" data-a="comment">Отправить</button></div>`,
          btn('hist-all', 'Вся история'), 'tk-rq-hist');
        box.innerHTML = `<div class="tk-iv tk-iv-${mode} tk-rq">${header}
          <div class="tk-iv-body"><div class="tk-iv-main">${parent}
            <textarea class="tk-iv-title" rows="1" maxlength="300" aria-label="Название заявки">${esc(it.title)}</textarea>
            ${blk(`Заявка <small>создал(а) ${esc(it.creator ? TK.shortName(it.creator.name) : '—')} · ${esc(TK.ago(it.created))}</small>${TK.slaBadge(it, true)}`, `<div class="tk-rq-g4">${[
              (data.can.state === false ? info : prop)('state', 'Статус', TK.stateIcon(it.state) + esc(it.state.name), data.can.state === false ? NO_STATE : 'Статус'),
              prop('priority', 'Приоритет', TK.prioIcon(it.priority) + esc(TK.PRIO[it.priority])),
              prop('assignee', 'Исполнитель', TK.avatar(it.assignee, 'xs') + (it.assignee ? `<span>${esc(TK.shortName(it.assignee.name))}</span>` : muted('Не прикреплён')), 'Сотрудник ИТ, который решает заявку'),
              prop('due', 'Срок', it.due ? `<span class="tk-due ${TK.dueClass(it.due, it.state.type)}">${esc(TK.fmtDate(it.due, true))}</span>` : muted('Без срока')),
            ].join('')}</div>`)}
            ${blk(it.offboard || it.transfer ? 'Сотрудник' : it.onboard ? 'Новый сотрудник' : 'Заявитель', `<div class="tk-rq-g3">${reqFld}${phone}${prop('team', 'Группа', `<span class="tk-team-dot tk-c${team.color}"></span><span>${esc(team.name)}</span>`)}</div>`,
              personKey && window.PSPeople ? `<button type="button" data-a="person" data-key="${esc(personKey)}" title="Техника, заявки, полномочия сотрудника">Всё о сотруднике ›</button>` : '')}
            ${hr ? '' : blk('Проблема', `<div class="tk-rq-g4">${[
              prop('problem', 'Вид проблемы', it.problem ? `<b>${esc(it.problem.name)}</b>` : muted('—')),
              prop('equipment', 'Оборудование', it.equipment ? esc(it.equipment.name) : muted('—')),
              prop('item', 'Инв. номер', it.item ? `<span title="${esc(it.item.name)}">${esc(it.item.name.split(' · ')[0])}</span>` : muted('не выбран')),
              it.program || !it.equipment || (TK.reqAllowed && TK.reqAllowed('programs', it.equipment.id).length)
                ? prop('program', 'Программа', it.program ? esc(it.program.name) : muted('—')) : '',
              it.pc && (!it.item || it.item.id !== it.pc.id) ? prop('pc', 'ПК', `<span title="${esc(it.pc.name)}">${esc(it.pc.name.split(' · ')[0])}</span>`) : '',
            ].join('')}</div>`)}
            ${it.offboard ? '<div class="tk-ob" data-ob></div>' : it.onboard ? `<div class="tk-ob" data-on></div>${descrBlk}` : it.transfer ? `<div class="tk-ob" data-tr></div>${descrBlk}` : `${descrBlk}${adBlk}
            ${minis.length ? `<div class="tk-rq-row" style="--n:${minis.length}">${minis.join('')}</div>` : ''}${full}`}
            ${histBlk}</div></div>${it.deleted ? '' : foot}</div>`;
      } else box.innerHTML = `<div class="tk-iv tk-iv-${mode}">${header}
        <div class="tk-iv-body"><div class="tk-iv-main">${parent}
          <textarea class="tk-iv-title" rows="1" maxlength="300" aria-label="Название задачи">${esc(it.title)}</textarea>
          ${mode === 'page' ? '' : `<div class="tk-iv-props-row">${props}</div>`}
          ${work}${it.offboard ? '<div class="tk-ob" data-ob></div>' : it.onboard ? '<div class="tk-ob" data-on></div>' : it.transfer ? '<div class="tk-ob" data-tr></div>' : ''}${descr}${filesSec}${personBtn}${hr ? '' : adSec + repairs}${children}${rels}${activity}</div>
          ${mode === 'page' ? `<aside class="tk-iv-side">${props}${meta}</aside>` : ''}</div>${it.deleted ? '' : foot}</div>`;
      if (mode === 'page') document.title = `${it.ident} ${it.title} · TO DO`;
      const title = $('.tk-iv-title', box);
      const fit = () => { title.style.height = 'auto'; title.style.height = title.scrollHeight + 'px'; };
      fit(); requestAnimationFrame(fit); title.addEventListener('input', fit);
      title.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); title.blur(); } if (e.key === 'Escape') { title.value = it.title; title.blur(); } });
      title.addEventListener('blur', () => { const v = title.value.replace(/\s+/g, ' ').trim(); if (v && v !== it.title) apply({ title: v }); else title.value = it.title; });
      adFill($('.tk-iv-ad', box));
      if (it.offboard) { obPaint(); obLoad(); }
      if (it.onboard) { onPaint(); onLoad(); }
      if (it.transfer) { trPaint(); trLoad(); }
      fitFeed();
      if (editingDescr) { const d = $('.tk-descr-in', box); d.focus(); d.setSelectionRange(d.value.length, d.value.length); }
    }

    async function apply(changes) {
      if (!changes) return;
      try {
        data = await TK.api('PATCH', '/issues/' + data.issue.id, changes);
        render();
        TK.emit('issue', data.issue);
      } catch (e) {
        TK.fail(e);
        if (e.status === 409) { editingDescr = true; }
      }
    }

    box.onclick = async e => {
      if (!data) return;
      const it = data.issue;
      const fdel = e.target.closest('[data-file-del]');
      if (fdel) {
        e.preventDefault();
        const f = (data.files || []).find(x => x.id === +fdel.dataset.fileDel);
        if (!f || !confirm(`Убрать файл «${f.name}» из задачи?`)) return;
        try { await TK.api('DELETE', '/files/' + f.id); load(); } catch (err) { TK.fail(err); }
        return;
      }
      const f = e.target.closest('[data-f]');
      if (f) {
        e.preventDefault();
        const row = f.closest('.tk-row');
        if (row) { const c = data.children.find(x => x.id === +row.dataset.id); if (c) { const r = await TK.edit(f.dataset.f, c, f); if (r) load(); } return; }
        apply(await TK.choose(f.dataset.f, it, f));
        return;
      }
      const row = e.target.closest('.tk-row');
      if (row && !e.ctrlKey && !e.metaKey) { e.preventDefault(); const c = data.children.find(x => x.id === +row.dataset.id); if (c) (mode === 'panel' ? TK.peek(c.ident) : location.href = TK.url(c)); return; }
      const repl = e.target.closest('[data-rep]');
      if (repl) {
        const r = (data.repairs || []).find(x => x.id === +repl.dataset.rep);
        if (e.target.closest('[data-rep-close]')) { if (await TK.repairClose(r)) load(); }
        else if (e.target.closest('[data-rep-edit]') && await TK.repairEdit(r)) load();
        return;
      }
      const relx = e.target.closest('[data-rel]');
      if (relx) { try { data = await TK.api('DELETE', `/issues/${it.id}/relations/${relx.dataset.rel}`); render(); } catch (err) { TK.fail(err); } return; }
      const cm = e.target.closest('[data-cm]');
      if (cm && e.target.closest('[data-cmdel]')) {
        if (!confirm('Удалить комментарий?')) return;
        try { const d = await TK.api('DELETE', '/comments/' + cm.dataset.cm); data.activity = d.activity; render(); } catch (err) { TK.fail(err); }
        return;
      }
      if (cm && e.target.closest('[data-cmedit]')) { editComment(cm); return; }
      const a = e.target.closest('[data-a]');
      if (!a) return;
      const act = a.dataset.a;
      if (act === 'close') opt.onClose && opt.onClose();
      else if (act === 'link') TK.copyLink(it);
      else if (act === 'sub') {
        try { await TK.api('POST', `/issues/${it.id}/subscribe`, { on: !data.subscribed }); data.subscribed = !data.subscribed; render(); TK.toast(data.subscribed ? 'Вы следите за задачей' : 'Вы больше не следите за задачей'); } catch (err) { TK.fail(err); }
      }
      else if (act === 'descr-edit' && !e.target.closest('a')) { editingDescr = true; render(); }
      else if (act === 'descr-cancel') { editingDescr = false; render(); }
      else if (act === 'descr-save') saveDescr();
      else if (act === 'comment') sendComment();
      else if (act === 'attach') pickFiles();
      else if (act === 'child') TK.createIssue({ team_id: it.team_id, parent_id: it.id, project_id: it.project && it.project.id, requester_id: it.requester && it.requester.id, requester_name: it.requester && it.requester.name });
      else if (act === 'rel') addRelation(a);
      else if (act === 'ad-unlock') adUnlock(it);
      else if (act === 'ad-pass') adPassword(it);
      else if (act === 'repair') { const d = await TK.repairStart(it); if (d) { data = d; render(); } }
      else if (act === 'more') more(a);
      else if (act === 'ev-more') { evAll = it.id; render(); }
      else if (act === 'hist-all') histAll(it);
      else if (act === 'ob-refresh') obLoad(true);
      else if (act === 'on-refresh') onLoad(true);
      else if (act === 'on-give') onGive(a);
      else if (act === 'on-link') onLink(a);
      else if (act === 'on-skip') onSkip(a.dataset.step, !!a.dataset.on);
      else if (act === 'tr-refresh') trLoad(true);
      else if (act === 'tr-ad') {
        const pcs = [...box.querySelectorAll('[data-tr-pc]:checked')].map(x => x.dataset.trPc);
        const d = trData || {}, ad = d.ad || {};
        if (!ad.no_ad && !confirm(`Перевести ${d.employee ? d.employee.name : 'сотрудника'} в «${d.case.will.path}»?\n\nУчётка${pcs.length ? ' и компьютеры (' + pcs.length + ')' : ''} переедут в эту папку, «Отдел» и «Должность» запишутся в карточку AD. Отдел сменится в общем списке, «Mercury» и «Athena» после загрузки из AD (минута-две).`)) return;
        a.disabled = true;
        trPost('ad', { pcs });
      }
      else if (act === 'tr-keep') { const row = a.closest('[data-tr-item]'); if (row) trPost('items', { moves: [{ item: row.dataset.trItem, to: 'keep' }] }); }
      else if (act === 'tr-keep-all') trPost('items', { moves: ((trData && trData.items) || []).filter(x => !x.here).map(x => ({ item: x.id, to: 'keep' })) });
      else if (act === 'tr-to-emp' || act === 'tr-to-wh') {
        const row = a.closest('[data-tr-item]'); if (!row) return;
        const to = act === 'tr-to-emp' ? await obPickEmp(a) : await trPickWh(a);
        if (to) trPost('items', { moves: [{ item: row.dataset.trItem, to }] });
      }
      else if (act === 'tr-skip') trPost('skip', { step: a.dataset.step, on: !!a.dataset.on });
      else if (act === 'ob-to-emp' || act === 'ob-to-wh') {
        const row = a.closest('[data-ob-item]'); if (!row) return;
        const to = act === 'ob-to-emp' ? await obPickEmp(a) : await obPickWh(a);
        if (to) obMove([{ item: row.dataset.obItem, to }]);
      }
      else if (act === 'ob-all-wh') {
        const to = await obPickWh(a);
        if (to && confirm(`Сдать на склад всю технику сотрудника (${(obData.items || []).length} ед.)?`)) obMove((obData.items || []).map(x => ({ item: x.id, to })));
      }
      else if (act === 'ev-less') { evAll = 0; render(); }
      else if (act === 'handoff') handoff(it);
      else if (act === 'person' && window.PSPeople) PSPeople.open(a.dataset.key, { tab: isReqKind(it) ? 'items' : 'tasks' });
      else if (act === 'accept') {
        try { data = await TK.api('POST', `/issues/${it.id}/accept`, {}); render(); TK.emit('issue', data.issue); TK.toast('Задача принята'); }
        catch (err) { TK.fail(err); }
      }
      else if (act === 'progress') {
        const v = await TK.form({ title: 'Прогресс задачи', sub: it.ident, ok: 'Сохранить', fields: [
          { k: 'body', label: 'Что сделано', type: 'textarea', placeholder: 'Какая работа выполнена' },
          { k: 'percent', label: 'Готово, %', type: 'number', value: it.state.type === 'completed' ? 100 : (it.percent || 0), min: '0', max: '100' }] });
        if (!v) return;
        try { data = await TK.api('POST', `/issues/${it.id}/progress`, v); render(); TK.emit('issue', data.issue); }
        catch (err) { TK.fail(err); }
      }
    };
    box.onchange = async e => {
      const s = e.target.closest('[data-sel="state"]');
      if (!s || !data) return;
      const id = +s.value;
      if (id !== data.issue.state.id) { await apply({ state_id: id }); const n = $('[data-sel="state"]', box); if (n) n.focus(); }
    };
    box.onkeydown = e => {
      if (e.target.matches('.tk-descr-in')) {
        if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); saveDescr(); }
        if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); editingDescr = false; render(); }
      }
      if (e.target.matches('.tk-cbox textarea') && e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); sendComment(); }
      // заявка в панели: строка комментария — Enter отправляет, Shift+Enter — новая строка
      else if (e.target.matches('.tk-rq-cbox textarea') && e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendComment(); }
    };

    async function saveDescr() {
      const v = $('.tk-descr-in', box).value;
      editingDescr = false;
      if (v === data.issue.descr) { render(); return; }
      await apply({ descr: v, ver: data.issue.ver });
    }
    async function sendComment() {
      const ta = $('.tk-cbox textarea', box), body = ta.value.trim();
      if (!body) { ta.focus(); return; }
      try {
        const d = await TK.api('POST', `/issues/${data.issue.id}/comments`, { body });
        data.activity = d.activity; render();
        const f = $('.tk-feed', box); if (f && f.lastElementChild) f.lastElementChild.scrollIntoView({ block: 'nearest' });
      } catch (e) { TK.fail(e); }
    }
    function editComment(li) {
      const a = data.activity.find(x => x.type === 'comment' && x.id === +li.dataset.cm);
      const b = $('.tk-md', li);
      b.innerHTML = `<textarea rows="3">${esc(a.body)}</textarea><div class="btns"><button type="button" class="btn sm primary">Сохранить</button><button type="button" class="btn sm">Отмена</button></div>`;
      const [ok, no] = $$('button', b), ta = $('textarea', b);
      ta.focus();
      const save = async () => { try { const d = await TK.api('PATCH', '/comments/' + a.id, { body: ta.value }); data.activity = d.activity; render(); } catch (e) { TK.fail(e); } };
      ok.onclick = save; no.onclick = render;
      ta.onkeydown = e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); } if (e.key === 'Escape') { e.stopPropagation(); render(); } };
    }
    async function addRelation(anchor) {
      const kind = await TK.pick({ anchor, title: 'Связь', items: [{ id: 'blocks', label: 'Блокирует задачу…' }, { id: 'related', label: 'Связана с задачей…' }, { id: 'duplicate', label: 'Дубликат задачи…' }] });
      if (!kind) return;
      const other = await TK.pick({ anchor, title: 'Какая задача', placeholder: 'Номер или слова из названия', remote: async q => {
        if (!q) return [];
        const d = await TK.api('GET', '/search?q=' + encodeURIComponent(q));
        const g = d.groups.find(x => x.key === 'tasks');
        return g ? g.items.filter(x => !x.t.startsWith(data.issue.ident + ' ')).map(x => ({ id: x.t.split(/\s+/)[0], label: x.t, hint: x.s })) : [];
      } });
      if (!other) return;
      try { data = await TK.api('POST', `/issues/${data.issue.id}/relations`, { kind, other }); render(); } catch (e) { TK.fail(e); }
    }
    async function more(anchor) {
      const it = data.issue;
      const items = [{ id: 'team', label: 'Перенести в другую группу…' }, { id: 'parent', label: it.parent_id ? 'Отвязать от родительской' : 'Сделать подзадачей…' },
        { id: 'copy', label: 'Скопировать номер ' + it.ident }];
      if (!it.deleted) items.push({ id: 'archive', label: it.archived ? 'Вернуть из архива' : 'В архив' });
      if (it.deleted) items.push({ id: 'restore', label: 'Вернуть из корзины' });
      else if (data.can.delete) items.push({ id: 'delete', label: 'Удалить…' });
      const v = await TK.pick({ anchor, title: it.ident, items });
      if (v === 'team') apply(await TK.choose('team', it, anchor));
      else if (v === 'parent') {
        if (it.parent_id) return apply({ parent_id: null });
        const p = await TK.pick({ anchor, title: 'Родительская задача', placeholder: 'Номер или слова из названия', remote: async q => {
          if (!q) return [];
          const d = await TK.api('GET', '/search?q=' + encodeURIComponent(q));
          const g = d.groups.find(x => x.key === 'tasks');
          return g ? g.items.map(x => ({ id: x.t.split(/\s+/)[0], label: x.t, hint: x.s })) : [];
        } });
        if (!p) return;
        try { const d = await TK.api('GET', '/issues/' + encodeURIComponent(p)); apply({ parent_id: d.issue.id }); } catch (e) { TK.fail(e); }
      }
      else if (v === 'copy') { navigator.clipboard && window.isSecureContext ? navigator.clipboard.writeText(it.ident).then(() => TK.toast('Скопировано: ' + esc(it.ident))) : prompt('Номер задачи', it.ident); }
      else if (v === 'delete') { await TK.remove([it]); if (mode === 'panel') opt.onClose && opt.onClose(); else load(); }
      else if (v === 'archive') {
        try { data = await TK.api('POST', `/issues/${it.id}/archive`, { on: !it.archived }); render(); TK.toast(data.issue.archived ? 'В архиве' : 'Возвращена из архива'); TK.emit('reload'); } catch (e) { TK.fail(e); }
      }
      else if (v === 'restore') { try { await TK.api('POST', `/issues/${it.id}/restore`); load(); TK.emit('reload'); } catch (e) { TK.fail(e); } }
    }

    TK.on('issue', upd => { if (live() && data && upd.id === data.issue.id && upd.rev > data.issue.rev) load(); });
    // клавиши (tasks-keys.js): текущая задача и действия над ней
    TK.view = {
      current: () => data && data.issue,
      edit: field => { if (!data) return; const b = $(`.tk-prop-v[data-f="${field}"]`, box); TK.choose(field, data.issue, b).then(apply); },
      title: () => { const t = $('.tk-iv-title', box); if (t) { t.focus(); t.select(); } },
      comment: () => { const t = $('.tk-cbox textarea', box); if (t) { t.scrollIntoView({ block: 'center' }); t.focus(); } },
      descr: () => { editingDescr = true; render(); },
      reload: () => load(),
      apply,
    };
    TK.watch(() => { if (live() && !editingDescr && !box.contains(document.activeElement)) load(); });
    load(ref);
    return TK.view;
  };

  TK.issuePage = el => TK.issueView(el, el.dataset.ref, { mode: 'page' });
})();
