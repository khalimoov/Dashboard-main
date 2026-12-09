/* «TO DO» → «Заявки пользователей»: окно новой заявки, выбор полей заявки (ПК, учётная запись, оборудование,
   инв. номер, программа, вид проблемы), окно-форма для ремонта, журнал ремонтов.
   Заявка — та же задача (kind = 'request'): список, доска, панель, клавиши и входящие — общие. */
(() => {
  'use strict';
  const { esc, $, $$ } = TK;
  const META = TK.meta;
  const DIRS = META.dirs || { equipment: [], programs: [], problems: [] };
  const PC_TYPES = ['Компьютер', 'Ноутбук', 'Моноблок'];
  const store = {
    get: (k, d) => { try { const v = localStorage.getItem(k); return v == null ? d : JSON.parse(v); } catch (e) { return d; } },
    set: (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* */ } },
  };

  // ------------------------------------------------------------------ списки для панелей выбора
  const ADD = { problems: 'вид проблемы', equipment: 'оборудование', programs: 'программу' };
  /* что предлагать после оборудования («Настройки заявок» → «Что предлагать»): у оборудования programs / problems —
     список подходящих (null — все, [] — ничего). Нет оборудования — весь справочник. */
  const eqById = id => DIRS.equipment.find(e => e.id === id);
  TK.reqAllowed = (k, eqId) => {
    const eq = eqId && eqById(eqId), ids = eq ? eq[k] : null;
    return ids == null ? DIRS[k] : DIRS[k].filter(x => ids.includes(x.id));
  };
  TK.reqFits = (k, eqId, id) => !id || TK.reqAllowed(k, eqId).some(x => x.id === id);
  const dirList = (k, noneLabel, eqId) => (noneLabel ? [{ id: 'none', label: noneLabel }] : []).concat(
    (k === 'equipment' ? DIRS[k] : TK.reqAllowed(k, eqId)).map(x => ({ id: x.id, label: x.name })))
    .concat(META.me && META.me.dirs_edit ? [{ id: '__add', label: `+ Добавить ${ADD[k]}…`, hint: 'появится у всех' }] : []);
  /* «+ Добавить …» в списке: новое значение справочника — сразу в выбор у всех (как в «Настройках заявок») */
  const addDir = async k => {
    const v = await TK.form({ title: `Добавить ${ADD[k]}`, sub: 'появится в выборе у всех', ok: 'Добавить',
      fields: [{ k: 'name', label: 'Название', required: true }] });
    if (!v) return undefined;
    try {
      const d = await TK.api('POST', '/dirs/' + k, { name: v.name });
      DIRS[k].push(d.item);
      TK.toast(`Добавлено: «${esc(d.item.name)}» — теперь в выборе у всех`);
      return d.item.id;
    } catch (e) { TK.fail(e); return undefined; }
  };
  const pickDir = async (k, opt) => {
    let v = await TK.pick(Object.assign({ items: dirList(k, opt.none, opt.eq) }, opt));
    if (v === '__add') v = await addDir(k);
    return v;
  };
  TK.devNames = {};
  /* ПК — по оборудованию заявки, к которому отнесён тип из учёта («Системный блок…» → «Компьютер»), или по названию типа */
  const eqName = id => (DIRS.equipment.find(e => e.id === id) || {}).name;
  const isPc = x => PC_TYPES.includes(eqName(x.equipment_id)) || PC_TYPES.includes(x.equipment);
  /* строка выбора техники: «инв. номер — категория», ниже полное название (модель, тип) и у кого / где / IP */
  const devItem = (x, owner) => ({ id: x.id, html: TK.icon.device,
    label: `${x.inv ? 'Инв. ' + x.inv : 'Без инв. номера'} — ${x.category || eqName(x.equipment_id) || x.equipment || 'техника'}`,
    tag: owner && x.owner_id === owner ? 'закреплено за ним' : '',
    sub: [[x.name, x.equipment].filter(Boolean).join(' · '),
      [x.owner_id === owner ? '' : x.owner, x.dept, x.place, x.ip && 'IP ' + x.ip, x.status !== 'В эксплуатации' ? x.status : ''].filter(Boolean).join(' · ')],
    keys: [x.inv, x.ip, x.owner].join(' ') });
  /* техника из учёта: owner — учётная запись заявки: пока ничего не ввели, только её техника (нет такой — вся);
     equipment — только этого типа, pc — сначала ПК */
  const devicesRemote = (opt = {}) => async q => {
    const p = new URLSearchParams({ q, limit: 40 });
    if (opt.owner) p.set('owner', opt.owner);
    if (opt.equipment) p.set('equipment', opt.equipment);
    const d = await TK.api('GET', '/devices?' + p);
    let list = d.devices;
    list.forEach(x => { TK.devNames[x.id] = x; });
    if (opt.pc) list = list.filter(isPc).concat(list.filter(x => !isPc(x)));
    if (opt.owner) {
      const mine = list.filter(x => x.owner_id === opt.owner);
      list = !q && mine.length ? mine : mine.concat(list.filter(x => x.owner_id !== opt.owner));
    }
    return (opt.none ? [{ id: 'none', label: opt.none }] : []).concat(list.map(x => devItem(x, opt.owner)));
  };
  TK.devicesRemote = devicesRemote;
  const accountsRemote = async q => (await TK.peopleRemote(q)).filter(x => x.id !== 'none');

  // ------------------------------------------------------------------ выбор полей заявки (страница, панель, список)
  const baseChoose = TK.choose;
  TK.choose = async (field, issue, anchor) => {
    const isReq = issue.kind === 'request';
    if (field === 'requester' && isReq) {
      const v = await TK.pick({ anchor, wide: true, title: 'Учётная запись', remote: accountsRemote, value: issue.requester && issue.requester.id, placeholder: 'Ф.И.О., логин, подразделение' });
      return v === undefined ? null : { requester_id: v };
    }
    if (field === 'pc') {
      const own = issue.requester && issue.requester.id;
      const v = await TK.pick({ anchor, wide: true, cls: 'dev', title: own ? 'ПК — техника сотрудника; поиск — по всей' : 'ПК',
        remote: devicesRemote({ owner: own, pc: true, none: issue.pc ? 'Без ПК' : '' }),
        value: issue.pc ? issue.pc.id : 'none', placeholder: 'Инв. номер, модель, IP, Ф.И.О.' });
      if (v === undefined) return null;
      const ch = { pc_id: v === 'none' ? null : v }, x = v !== 'none' && TK.devNames[v];
      if (x && issue.id) {  // уже созданная заявка: дополняем только пустое, заполненное не трогаем
        if (x.owner_id && !issue.requester) ch.requester_id = x.owner_id;
        if (x.equipment_id && !issue.equipment && DIRS.equipment.some(e => e.id === x.equipment_id)) { ch.equipment_id = x.equipment_id; ch.item_id = v; }
      }
      return ch;
    }
    if (field === 'equipment') {
      const v = await pickDir('equipment', { anchor, title: 'Оборудование', value: issue.equipment && issue.equipment.id });
      if (v === undefined || (issue.equipment && v === issue.equipment.id)) return null;
      const ch = { equipment_id: v };
      if (issue.item) ch.item_id = null;  // единица другого типа уже не подходит
      return ch;
    }
    if (field === 'item') {
      if (!issue.equipment) { TK.toast('Сначала выберите оборудование', 'err'); return null; }
      const v = await TK.pick({ anchor, wide: true, cls: 'dev', title: 'Инв. номер — ' + issue.equipment.name, remote: devicesRemote({ owner: issue.requester && issue.requester.id, equipment: issue.equipment.id, none: issue.item ? 'Без инв. номера' : '' }),
        value: issue.item ? issue.item.id : 'none', placeholder: 'Инв. номер, модель, IP' });
      if (v === undefined) return null;
      const ch = { item_id: v === 'none' ? null : v }, x = v !== 'none' && TK.devNames[v];
      // ПК заявки был этой же техникой (или не указан) — он следует за инв. номером: компьютер — он и ПК
      if (issue.id && (!issue.pc || (issue.item && issue.pc.id === issue.item.id))) ch.pc_id = x && isPc(x) ? v : null;
      return ch;
    }
    if (field === 'program') {
      const v = await pickDir('programs', { anchor, title: 'Программа', none: 'Без программы', value: issue.program ? issue.program.id : 'none',
        eq: issue.equipment && issue.equipment.id });
      return v === undefined ? null : { program_id: v === 'none' ? null : v };
    }
    if (field === 'problem') {
      const v = await pickDir('problems', { anchor, title: 'Вид проблемы', value: issue.problem && issue.problem.id,
        eq: issue.equipment && issue.equipment.id });
      return v === undefined ? null : { problem_id: v };
    }
    return baseChoose(field, issue, anchor);
  };

  // ------------------------------------------------------------------ окно-форма (ремонт, техника)
  /* TK.form({title, fields: [{k, label, type: text|textarea|date|select|radio, items: [{id, label}], value, required, hint}], ok})
     -> Promise: {k: value} или null, если закрыли. */
  TK.form = opt => new Promise(resolve => {
    const wrap = document.createElement('div');
    wrap.className = 'tk-modal';
    const field = f => {
      const id = 'tkf-' + f.k, req = f.required ? ' required' : '';
      const v = f.value == null ? '' : f.value;
      let input;
      if (f.type === 'textarea') input = `<textarea id="${id}" name="${f.k}" rows="${f.rows || 3}"${req} placeholder="${esc(f.placeholder || '')}">${esc(v)}</textarea>`;
      else if (f.type === 'select') input = `<select id="${id}" name="${f.k}"${req}>${f.blank ? `<option value="">${esc(f.blank)}</option>` : ''}${f.items.map(x => `<option value="${esc(x.id)}"${String(x.id) === String(v) ? ' selected' : ''}>${esc(x.label)}</option>`).join('')}</select>`;
      else if (f.type === 'radio') input = `<div class="tk-radios" role="radiogroup" aria-labelledby="${id}-l">${f.items.map((x, i) => `<label><input type="radio" name="${f.k}" value="${esc(x.id)}"${String(x.id) === String(v) || (!v && f.required && i === 0 && f.first) ? ' checked' : ''}${req}> ${esc(x.label)}</label>`).join('')}</div>`;
      else input = `<input id="${id}" name="${f.k}" type="${f.type || 'text'}" value="${esc(v)}"${req}${f.max ? ` max="${esc(f.max)}"` : ''}${f.min ? ` min="${esc(f.min)}"` : ''}${f.type === 'number' ? ' step="1"' : ''} placeholder="${esc(f.placeholder || '')}">`;
      return `<div class="tk-ff"><label id="${id}-l" for="${id}">${esc(f.label)}${f.required ? ' <i class="tk-req-star" aria-hidden="true">*</i>' : ''}</label>${input}${f.hint ? `<small class="muted">${esc(f.hint)}</small>` : ''}</div>`;
    };
    wrap.innerHTML = `<form class="tk-dialog tk-form" role="dialog" aria-modal="true" aria-label="${esc(opt.title)}" novalidate>
      <div class="tk-dialog-h"><b>${esc(opt.title)}</b>${opt.sub ? `<span class="muted tk-small">${esc(opt.sub)}</span>` : ''}<button type="button" class="btn icon ghost sm tk-x" aria-label="Закрыть">${TK.icon.x}</button></div>
      <div class="tk-form-b">${opt.fields.map(field).join('')}</div>
      <div class="tk-dialog-f"><span class="tk-fill"></span><button type="button" class="btn sm tk-cancel">Отмена</button>
        <button type="submit" class="btn sm primary${opt.danger ? ' danger' : ''}">${esc(opt.ok || 'Сохранить')} <kbd>Ctrl Enter</kbd></button></div></form>`;
    document.body.appendChild(wrap);
    document.documentElement.classList.add('tk-noscroll');
    const form = $('form', wrap);
    const end = v => { wrap.remove(); document.documentElement.classList.remove('tk-noscroll'); document.removeEventListener('keydown', keys, true); resolve(v); };
    const submit = () => {
      const out = {};
      for (const f of opt.fields) {
        const el = form.elements[f.k];
        const v = f.type === 'radio' ? (form.querySelector(`input[name="${f.k}"]:checked`) || {}).value || '' : el.value.trim();
        if (f.required && !v) { TK.toast(`Заполните: ${esc(f.label)}`, 'err'); (f.type === 'radio' ? form.querySelector(`input[name="${f.k}"]`) : el).focus(); return; }
        out[f.k] = v;
      }
      end(out);
    };
    const keys = e => {
      if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); end(null); }
      else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submit(); }
    };
    document.addEventListener('keydown', keys, true);
    form.addEventListener('submit', e => { e.preventDefault(); submit(); });
    $('.tk-x', wrap).onclick = () => end(null); $('.tk-cancel', wrap).onclick = () => end(null);
    const first = form.querySelector('input:not([type=radio]), select, textarea, input[type=radio]:checked, input[type=radio]');
    if (first) first.focus();
  });

  // ------------------------------------------------------------------ увольнение сотрудника
  /* Заявка «Увольнение» (portal/offboard.py): выбрать сотрудника, причину — и открыть заявку с шагами
     (техника, полномочия, учётка AD). Уже есть незакрытая — откроется она. */
  TK.createOffboard = async (anchor, defaults = {}) => {
    let eid = defaults.employee_id;
    if (!eid) {
      const v = await TK.pick({ anchor: anchor || document.querySelector('.tk-head') || document.body, wide: true, title: 'Увольнение: какой сотрудник',
        remote: accountsRemote, placeholder: 'Ф.И.О., логин, подразделение' });
      if (v === undefined || v === 'none') return;
      eid = v;
    }
    const name = defaults.name || TK.peopleNames[eid] || 'сотрудник';
    const f = await TK.form({ title: 'Увольнение сотрудника', sub: name, ok: 'Завести заявку', fields: [
      { k: 'reason', label: 'Причина', value: 'Уволился', hint: 'В заявке: технику переоформить или сдать на склад, полномочия — заявка на удаление, учётку AD — отключить. Уведомление — тем, у кого есть «AD»' }] });
    if (!f) return;
    try {
      const d = await TK.api('POST', '/offboard', { employee_id: eid, reason: f.reason });
      TK.toast(`Увольнение ${d.created ? 'заведено' : 'уже было заведено'}: <a href="${TK.base}/issue/${encodeURIComponent(d.ident)}">${esc(d.ident)}</a>`);
      TK.emit('reload');
      if (TK.peek) TK.peek(d.ident); else location.href = `${TK.base}/issue/${encodeURIComponent(d.ident)}`;
    } catch (e) { TK.fail(e); }
  };

  // ------------------------------------------------------------------ приём на работу
  /* Заявка «Приём на работу» (portal/onboard.py): Ф.И.О., должность, отдел, первый рабочий день — и заявка с шагами
     (учётка AD, техника со склада, заявка на полномочия). Уже есть незакрытая на того же человека — откроется она. */
  TK.createOnboard = async (defaults = {}) => {
    const f = await TK.form({ title: 'Приём сотрудника', sub: 'новый сотрудник — подготовить учётку, технику и полномочия', ok: 'Завести заявку', fields: [
      { k: 'fio', label: 'Ф.И.О.', value: defaults.fio || '', required: true, placeholder: 'Фамилия Имя Отчество' },
      { k: 'position', label: 'Должность', value: defaults.position || '' },
      { k: 'department', label: 'Отдел', value: defaults.department || '' },
      { k: 'phone', label: 'Телефон', value: defaults.phone || '' },
      { k: 'start_date', label: 'Первый рабочий день', type: 'date', value: defaults.start_date || '', hint: 'Станет сроком заявки' },
      { k: 'descr', label: 'Что ещё нужно', type: 'textarea', rows: 2, value: '', placeholder: 'Например: ноутбук, доступ к 1С, рация' }] });
    if (!f) return;
    try {
      const d = await TK.api('POST', '/onboard', f);
      TK.toast(`Приём ${d.created ? 'заведён' : 'уже был заведён'}: <a href="${TK.base}/issue/${encodeURIComponent(d.ident)}">${esc(d.ident)}</a>`);
      TK.emit('reload');
      if (TK.peek) TK.peek(d.ident); else location.href = `${TK.base}/issue/${encodeURIComponent(d.ident)}`;
    } catch (e) { TK.fail(e); }
  };

  // ------------------------------------------------------------------ перевод в другой отдел
  /* Заявка «Перевод» (portal/transfer.py): сотрудник → папка AD нового отдела → отдел, должность, с какого дня — и заявка
     с шагами (учётка AD, техника, полномочия). Уже есть незакрытый перевод этого сотрудника — откроется он.
     Сотрудник без учётки AD — только отдел и должность (поправятся в общем списке). */
  TK.createTransfer = async (defaults = {}, anchor) => {
    const at = anchor || document.querySelector('.tk-head') || document.body;
    let eid = defaults.employee_id;
    if (!eid) {
      const v = await TK.pick({ anchor: at, wide: true, title: 'Перевод: какой сотрудник', remote: accountsRemote, placeholder: 'Ф.И.О., логин, подразделение' });
      if (v === undefined || v === 'none') return;
      eid = v;
    }
    const go = ident => { TK.emit('reload'); if (TK.peek) TK.peek(ident); else location.href = `${TK.base}/issue/${encodeURIComponent(ident)}`; };
    let e, ous = [];
    try {
      e = await TK.api('GET', `/transfer/employee/${eid}`);
      if (e.case) { TK.toast(`Перевод уже заведён: <a href="${TK.base}/issue/${encodeURIComponent(e.case.ident)}">${esc(e.case.ident)}</a>`); go(e.case.ident); return; }
      if (e.ad) ous = (await TK.api('GET', '/transfer/ous')).ous || [];
    } catch (err) { TK.fail(err); return; }
    let ou = null;
    if (e.ad) {
      const cur = (e.ou || '').toLowerCase();
      const v = await TK.pick({ anchor: at, wide: true, title: `Куда перевести ${e.name}: папка AD нового отдела`, placeholder: 'Название отдела, цеха…',
        items: ous.filter(o => o.dn.toLowerCase() !== cur).map(o => ({ id: o.dn, label: o.path.split(' › ').pop(), hint: o.path, keys: o.path })) });
      if (v === undefined) return;
      ou = ous.find(o => o.dn === v);
      if (!ou) return;
    }
    const last = ou ? ou.path.split(' › ').pop() : '';
    const now = [e.path || e.department, e.position].filter(Boolean).join(' · ') || '—';
    const f = await TK.form({ title: 'Перевод сотрудника', sub: `${e.name}: ${now}${ou ? ' → ' + ou.path : ''}`,
      ok: 'Завести заявку', fields: [
        { k: 'to_department', label: ou ? 'Отдел в карточке AD' : 'Новый отдел', value: last, required: true,
          hint: ou ? 'Учётка и её компьютеры переедут в выбранную папку кнопкой «Перевести в AD» в заявке; по полю «Отдел» «Athena» узнаёт отдел сотрудника' : 'У сотрудника нет учётки AD — отдел поправится в общем списке' },
        { k: 'to_position', label: 'Новая должность', value: e.position || '', hint: 'Не меняется — оставьте как есть' },
        { k: 'move_date', label: 'С какого дня', type: 'date', value: '', hint: 'Станет сроком заявки' },
        { k: 'descr', label: 'Примечание', type: 'textarea', rows: 2, value: '', placeholder: 'Например: ПК остаётся на старом месте, нужен доступ к 1С склада' }] });
    if (!f) return;
    try {
      const d = await TK.api('POST', '/transfer', { employee_id: eid, to_ou: ou ? ou.dn : '', to_department: f.to_department,
        to_position: f.to_position, move_date: f.move_date, descr: f.descr });
      TK.toast(`Перевод ${d.created ? 'заведён' : 'уже был заведён'}: <a href="${TK.base}/issue/${encodeURIComponent(d.ident)}">${esc(d.ident)}</a>`);
      go(d.ident);
    } catch (err) { TK.fail(err); }
  };

  // ------------------------------------------------------------------ окно новой заявки
  /* Поля: учётная запись (обязательно) → оборудование (обязательно: техника из учёта — поиск по инв. номеру,
     номенклатуре, типу, Ф.И.О., IP — или только тип) → программа (по желанию) → вид проблемы (обязательно) → доп. информация.
     Обычно начинают с учётной записи: её техника из учёта — одна единица подставляется сама, несколько — открывается
     выбор. Можно и с оборудования: выбрали технику — подтягиваются её тип (по сопоставлению в настройках) и владелец.
     Отдельного поля «ПК» нет: выбранная техника — компьютер, она же записывается ПК заявки (pc_id). */
  let open = false;
  TK.createRequest = (defaults = {}) => {
    if (open) return;
    const reqTeams = META.teams.filter(t => t.requests);
    const teams = reqTeams.length ? reqTeams : META.teams;
    if (!teams.length) { TK.toast('Нет ни одной группы — заведите группу заявок в настройках', 'err'); return; }
    open = true;
    const last = store.get('tk.lastReqTeam');
    const pickTeam = id => teams.find(t => t.id === +id);
    const d = {
      team_id: (pickTeam(defaults.team_id) || pickTeam(last) || teams[0]).id, state_id: null, priority: 0,
      assignee_id: defaults.assignee_id || null, labels: [],
      requester: defaults.requester_id ? { id: +defaults.requester_id, name: defaults.requester_name || 'сотрудник' } : null,
      pc: null, equipment: null, item: null, program: null, problem: null,
    };
    const wrap = document.createElement('div');
    wrap.className = 'tk-modal';
    const row = (f, label, req, hint) => `<div class="tk-rf"><span class="tk-rf-l" id="tkrf-${f}">${label}${req ? ' <i class="tk-req-star" title="обязательно">*</i>' : ''}${hint ? `<small>${hint}</small>` : ''}</span>
      <button type="button" class="tk-rf-v" data-f="${f}" aria-labelledby="tkrf-${f}"></button></div>`;
    wrap.innerHTML = `<div class="tk-dialog tk-req-dialog" role="dialog" aria-modal="true" aria-label="Новая заявка">
      <div class="tk-dialog-h"><button type="button" class="tk-chip set" data-f="team" title="Группа"></button><span class="muted">›</span><b>Новая заявка</b>
        <button type="button" class="btn sm ghost tk-on-new" title="Заявка «Приём на работу»: завести учётку AD, выдать технику со склада, заявка на полномочия">Приём сотрудника…</button>
        <button type="button" class="btn sm ghost tk-tr-new" title="Заявка «Перевод»: учётку AD и компьютеры — в папку нового отдела, технику — с ним или на склад, полномочия — пересмотреть">Перевод сотрудника…</button>
        <button type="button" class="btn sm ghost tk-ob-new" title="Заявка «Увольнение»: технику переоформить или сдать на склад, полномочия удалить, учётку AD отключить">Увольнение сотрудника…</button>
        <button type="button" class="btn icon ghost sm tk-x" aria-label="Закрыть">${TK.icon.x}</button></div>
      <div class="tk-rf-grid">
        ${row('requester', 'Учётная запись', true)}
        <div class="tk-rf"><span class="tk-rf-l" id="tkrf-equipment">Оборудование <i class="tk-req-star" title="обязательно">*</i><small>из учёта или только тип</small></span>
          <div class="tk-rf-pair tk-rf-dev"><button type="button" class="tk-rf-v" data-f="item" aria-label="Техника из учёта: инв. номер, номенклатура, тип, IP"></button>
          <button type="button" class="tk-rf-v" data-f="equipment" aria-label="Тип оборудования" title="Тип — подставится из выбранной техники"></button></div></div>
        ${row('program', 'Программа', false, 'по желанию')}
        ${row('problem', 'Вид проблемы', true)}
        <div class="tk-rf tk-rf-top"><label class="tk-rf-l" for="tkReqDescr">Доп. информация</label>
          <textarea id="tkReqDescr" class="tk-req-descr" rows="3" placeholder="Что случилось, что уже пробовали, кабинет, телефон… (необязательно)"></textarea></div>
        <div class="tk-rf"><label class="tk-rf-l" for="tkReqTitle">Название<small>по желанию</small></label>
          <input type="text" id="tkReqTitle" class="tk-req-title" maxlength="300"></div>
      </div>
      <div class="tk-new-props">
        <button type="button" class="tk-chip" data-f="assignee" title="Прикрепить сотрудника ИТ — исполнителя"></button>
        <button type="button" class="tk-chip" data-f="state"></button><button type="button" class="tk-chip" data-f="priority"></button>
</div>
      <div class="tk-dialog-f"><label class="tk-small"><input type="checkbox" class="tk-more"> Создать ещё</label><span class="tk-fill"></span>
        <button type="button" class="btn sm tk-cancel">Отмена</button><button type="button" class="btn sm primary tk-save">Создать заявку <kbd>Ctrl Enter</kbd></button></div></div>`;
    document.body.appendChild(wrap);
    document.documentElement.classList.add('tk-noscroll');
    const el = f => $(`[data-f="${f}"]`, wrap);
    const descr = $('#tkReqDescr', wrap), title = $('#tkReqTitle', wrap);
    const muted = t => `<span class="muted">${t}</span>`;
    const autoTitle = () => d.problem ? `${d.problem.name} — ${[d.equipment && d.equipment.name, d.program && d.program.name].filter(Boolean).join(', ')}`.replace(/ — $/, '') : '';
    const fake = () => ({ kind: 'request', team_id: d.team_id, state: TK.states(d.team_id).find(s => s.id === d.state_id), priority: d.priority,
      assignee_id: d.assignee_id, requester: d.requester, labels: d.labels, pc: d.pc, equipment: d.equipment, item: d.item, program: d.program, problem: d.problem });
    const draw = () => {
      const t = TK.team(d.team_id), sts = TK.states(d.team_id);
      if (!sts.find(s => s.id === d.state_id)) d.state_id = (sts.find(s => s.default) || sts[0] || {}).id;
      const st = sts.find(s => s.id === d.state_id), asg = TK.person(d.assignee_id);
      el('team').innerHTML = `<span class="tk-team-dot tk-c${t.color}"></span>${esc(t.name)}`;
      el('item').title = d.item ? d.item.name : 'Техника из учёта: инв. номер, номенклатура, тип, Ф.И.О., IP. Нет в учёте — выберите только тип';
      el('requester').innerHTML = TK.icon.person + (d.requester ? `<span>${esc(d.requester.name)}${d.requester.hint ? `<small>${esc(d.requester.hint)}</small>` : ''}</span>` : muted('Ф.И.О. или логин…'));
      el('item').innerHTML = TK.icon.device + (d.item ? esc(d.item.name.split(' · ').slice(0, 2).join(' · ')) : muted('Инв. номер, модель, тип…'));
      el('equipment').innerHTML = d.equipment ? esc(d.equipment.name) : muted('Тип…');
      const eqId = d.equipment && d.equipment.id;
      if (d.program && !TK.reqFits('programs', eqId, d.program.id)) d.program = null;   // сменили оборудование —
      if (d.problem && !TK.reqFits('problems', eqId, d.problem.id)) d.problem = null;   // неподходящее убираем
      el('program').closest('.tk-rf').hidden = !!eqId && !TK.reqAllowed('programs', eqId).length;  // телефон, принтер — без «Программы»
      el('program').innerHTML = d.program ? esc(d.program.name) : muted('Не выбрана');
      el('problem').innerHTML = d.problem ? esc(d.problem.name) : muted('Выбрать…');
      el('assignee').innerHTML = TK.avatar(asg, 'xs') + esc(asg ? asg.name : 'Исполнитель');
      el('assignee').classList.toggle('set', !!asg);
      el('state').innerHTML = TK.stateIcon(st) + esc(st ? st.name : 'Статус'); el('state').classList.add('set');
      el('priority').innerHTML = TK.prioIcon(d.priority) + (d.priority ? esc(TK.PRIO[d.priority]) : 'Приоритет');
      el('priority').classList.toggle('set', !!d.priority);
      title.placeholder = autoTitle() || 'Соберётся из вида проблемы и оборудования';
    };
    const devOf = (id, src) => { const x = TK.devNames[id]; return x ? { id, name: x.label, equipment_id: x.equipment_id, equipment: x.equipment, owner_id: x.owner_id, owner: x.owner } : (src || null); };
    /* выбрали технику (сами или из техники сотрудника): её тип — в «Оборудование» (тип не сопоставлен — остаётся
       выбранный вручную), компьютер — он же ПК заявки; учётная запись не указана — владелец техники */
    const takeDevice = x => {
      d.item = devOf(x.id);
      d.pc = isPc(x) ? d.item : null;
      const eq = x.equipment_id && DIRS.equipment.find(e => e.id === x.equipment_id);
      if (eq) d.equipment = eq;
      if (x.owner_id && !d.requester) d.requester = { id: x.owner_id, name: x.owner, hint: x.dept };
    };
    const afterAccount = async () => {
      if (d.item || !d.requester) return;
      const who = d.requester;
      let mine;
      try {
        const r = await TK.api('GET', `/devices?owner=${who.id}&limit=40`);
        r.devices.forEach(x => { TK.devNames[x.id] = x; });
        mine = r.devices.filter(x => x.owner_id === who.id);
      } catch (e) { return; /* подсказка — не обязательна */ }
      if (!mine.length || d.requester !== who || d.item || !wrap.isConnected) return;
      if (mine.length === 1) { takeDevice(mine[0]); draw(); el(d.equipment ? 'problem' : 'equipment').focus(); return; }
      mine = mine.filter(isPc).concat(mine.filter(x => !isPc(x)));
      const v = await TK.pick({ anchor: el('item'), wide: true, cls: 'dev', title: `Техника сотрудника — ${mine.length}`,
        items: [{ id: 'none', label: 'Не выбирать — укажу вручную' }].concat(mine.map(x => devItem(x, null))),
        placeholder: 'Инв. номер, модель, IP' });
      if (v === undefined || v === 'none' || d.requester !== who || !wrap.isConnected) return;
      takeDevice(TK.devNames[v]); draw();
      const next = !d.equipment ? 'equipment' : !d.problem ? 'problem' : null;
      if (next) el(next).focus();
    };
    wrap.addEventListener('click', async e => {
      const b = e.target.closest('[data-f]');
      if (!b || b.disabled) return;
      const f = b.dataset.f;
      if (f === 'team') {
        const v = await TK.pick({ anchor: b, title: 'Группа', items: teams.map(t => ({ id: t.id, label: t.name, hint: t.key, html: `<span class="tk-team-dot tk-c${t.color}"></span>` })), value: d.team_id });
        if (v !== undefined && v !== d.team_id) { d.team_id = v; d.state_id = null; d.labels = d.labels.filter(id => { const l = TK.label(id); return l && (!l.team_id || l.team_id === v); }); }
        draw(); return;
      }
      if (f === 'item') {  // техника — по всему учёту (пока ничего не ввели — закреплённая за учётной записью)
        const own = d.requester && d.requester.id;
        const v = await TK.pick({ anchor: b, wide: true, cls: 'dev', title: own ? 'Техника сотрудника; поиск — по всему учёту' : 'Техника из учёта',
          remote: devicesRemote({ owner: own, pc: true, none: d.item ? 'Без инв. номера — только тип' : '' }),
          value: d.item ? d.item.id : 'none', placeholder: 'Инв. номер, номенклатура, тип, Ф.И.О., IP' });
        if (v === undefined) { b.focus(); return; }
        if (v === 'none') { d.item = null; d.pc = null; } else if (TK.devNames[v]) takeDevice(TK.devNames[v]);
        draw();
        const next = !d.requester ? 'requester' : !d.equipment ? 'equipment' : !d.problem ? 'problem' : null;
        (next ? el(next) : b).focus();
        return;
      }
      const ch = await TK.choose(f, fake(), b);
      if (!ch) { b.focus(); return; }
      if ('requester_id' in ch) {
        const prev = d.requester && d.requester.id;
        const pi = TK.peopleInfo[ch.requester_id] || {};
        d.requester = { id: ch.requester_id, name: TK.peopleNames[ch.requester_id] || 'сотрудник', hint: [pi.position, pi.dept].filter(Boolean).join(' · ') };
        if (prev !== ch.requester_id) {
          // подставленная техника прежнего сотрудника новому не подходит — предложим его технику
          if (prev && d.item && d.item.owner_id === prev) { d.item = null; d.pc = null; }
          afterAccount();
        }
      }
      if ('equipment_id' in ch) {  // сменили тип — выбранная техника другого типа уже не подходит
        d.equipment = DIRS.equipment.find(x => x.id === ch.equipment_id) || null;
        // (у техники без сопоставленного типа тип выбирают вручную — её не трогаем)
        if (d.item && d.item.equipment_id && d.equipment && d.item.equipment_id !== d.equipment.id) { d.item = null; d.pc = null; }
      }
      if ('program_id' in ch) d.program = ch.program_id ? DIRS.programs.find(x => x.id === ch.program_id) : null;
      if ('problem_id' in ch) d.problem = DIRS.problems.find(x => x.id === ch.problem_id) || null;
      if ('state_id' in ch) d.state_id = ch.state_id;
      if ('priority' in ch) d.priority = ch.priority;
      if ('assignee_id' in ch) d.assignee_id = ch.assignee_id;
      if ('labels' in ch) d.labels = ch.labels;
      draw();
      // следующее пустое обязательное поле — сразу в фокус
      const next = !d.requester ? 'requester' : !d.equipment ? 'equipment' : !d.problem ? 'problem' : null;
      if (next && ['requester', 'equipment', 'program'].includes(f)) el(next).focus(); else b.focus();
    });
    const close = () => { wrap.remove(); open = false; document.documentElement.classList.remove('tk-noscroll'); document.removeEventListener('keydown', keys, true); };
    $('.tk-ob-new', wrap).onclick = () => { if (!dirty() || confirm('Закрыть новую заявку без сохранения?')) { close(); TK.createOffboard(); } };
    $('.tk-tr-new', wrap).onclick = () => { if (!dirty() || confirm('Закрыть новую заявку без сохранения?')) { close(); TK.createTransfer(); } };
    $('.tk-on-new', wrap).onclick = () => { if (!dirty() || confirm('Закрыть новую заявку без сохранения?')) { close(); TK.createOnboard(); } };
    const dirty = () => d.requester || d.item || d.equipment || d.problem || descr.value.trim();
    const save = async () => {
      const miss = !d.requester ? 'requester' : !d.equipment ? 'equipment' : !d.problem ? 'problem' : null;
      if (miss) {
        TK.toast({ requester: 'Выберите учётную запись — для кого заявка', equipment: 'Выберите оборудование', problem: 'Выберите вид проблемы' }[miss], 'err');
        el(miss).classList.add('err'); el(miss).focus(); setTimeout(() => el(miss) && el(miss).classList.remove('err'), 1500);
        return;
      }
      const btn = $('.tk-save', wrap); btn.disabled = true;
      try {
        const r = await TK.api('POST', '/issues', { kind: 'request', team_id: d.team_id, title: title.value.trim(), descr: descr.value,
          requester_id: d.requester.id, pc_id: d.pc && d.pc.id, equipment_id: d.equipment.id, item_id: d.item && d.item.id,
          program_id: d.program && d.program.id, problem_id: d.problem.id, state_id: d.state_id, priority: d.priority,
          assignee_id: d.assignee_id, labels: d.labels });
        store.set('tk.lastReqTeam', d.team_id);
        TK.toast(`Заявка <a href="${TK.url(r.issue)}">${esc(r.issue.ident)}</a> — ${esc(r.issue.title)}`);
        TK.emit('created', r.issue); TK.emit('reload');
        if ($('.tk-more', wrap).checked) {  // ещё заявка того же сотрудника: остаётся учётная запись
          Object.assign(d, { pc: null, equipment: null, item: null, program: null, problem: null });
          descr.value = ''; title.value = ''; draw(); el('item').focus(); btn.disabled = false;
        } else close();
      } catch (e) { TK.fail(e); btn.disabled = false; }
    };
    const keys = e => {
      if (e.key === 'Escape' && !document.querySelector('.tk-pick')) { e.preventDefault(); e.stopPropagation(); if (!dirty() || confirm('Закрыть без сохранения?')) close(); }
      else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); save(); }
    };
    document.addEventListener('keydown', keys, true);
    $('.tk-x', wrap).onclick = () => { if (!dirty() || confirm('Закрыть без сохранения?')) close(); };
    $('.tk-cancel', wrap).onclick = close; $('.tk-save', wrap).onclick = save;
    draw();
    if (d.requester) afterAccount();
    el(d.requester ? 'item' : 'requester').focus();
  };

  // ------------------------------------------------------------------ ремонт из заявки
  // мастер по ремонту — роль «Мастер» в «Athena»; никому не назначена — любой сотрудник ИТ
  const staffItems = () => ((META.masters && META.masters.length) ? META.masters : META.staff)
    .map(s => ({ id: s.id, label: s.name + (s.id === META.me.id ? ' (я)' : '') }));
  TK.repairStart = async issue => {
    const opts = [issue.item, issue.pc].filter(Boolean).map(x => ({ id: x.id, label: x.name }));
    if (!opts.length) { TK.toast('Укажите в заявке ПК или инв. номер оборудования — что отправляем в ремонт', 'err', 6000); return null; }
    const v = await TK.form({ title: 'Отправить в ремонт', sub: issue.ident, ok: 'Отправить', fields: [
      { k: 'item_id', label: 'Техника', type: opts.length > 1 ? 'select' : 'radio', items: opts, value: opts[0].id, required: true },
      { k: 'master_id', label: 'Мастер', type: 'select', items: staffItems(), required: true,
        value: [issue.assignee_id, META.me.id].find(id => staffItems().some(x => x.id === id)) || '' ,
        blank: staffItems().length > 1 ? 'Выберите мастера…' : '' },
      { k: 'from_date', label: 'Поступил в ремонт', type: 'date', value: TK.iso(TK.today()), max: TK.iso(TK.today()), required: true },
      { k: 'note', label: 'Причина — с чем поступил', type: 'textarea', value: issue.problem ? issue.problem.name : '', placeholder: 'Не держит заряд, полосит печать…' },
    ] });
    if (!v) return null;
    try { const d = await TK.api('POST', `/issues/${issue.id}/repair`, v); TK.toast('Отправлено в ремонт'); TK.emit('issue', d.issue); return d; }
    catch (e) { TK.fail(e); return null; }
  };
  TK.repairClose = async rep => {
    const v = await TK.form({ title: 'Вернуть из ремонта', sub: [rep.inv, rep.type_name].filter(Boolean).join(' · '), ok: 'Вернуть', fields: [
      { k: 'to_date', label: 'Дата возврата', type: 'date', value: TK.iso(TK.today()), min: rep.from_date, max: TK.iso(TK.today()), required: true },
      { k: 'result', label: 'Итог', type: 'radio', items: (META.repair_results || []).map(x => ({ id: x, label: x })), required: true, first: true },
      { k: 'done_note', label: 'Что сделали', type: 'textarea', placeholder: 'Заменён блок питания, почищен…' },
    ] });
    if (!v) return null;
    try { const d = await TK.api('POST', `/repairs/${rep.id}/close`, v); TK.toast('Возвращено из ремонта: ' + esc(v.result)); return d.repair; }
    catch (e) { TK.fail(e); return null; }
  };
  TK.repairEdit = async rep => {
    const v = await TK.form({ title: 'Ремонт', sub: [rep.inv, rep.type_name].filter(Boolean).join(' · '), fields: [
      { k: 'master_id', label: 'Мастер', type: 'select', items: staffItems(), value: rep.master_id, required: true },
      { k: 'from_date', label: 'Поступил в ремонт', type: 'date', value: rep.from_date, max: rep.to_date || TK.iso(TK.today()), required: true },
      { k: 'note', label: 'Причина', type: 'textarea', value: rep.note },
    ].concat(rep.to_date ? [{ k: 'done_note', label: 'Что сделали', type: 'textarea', value: rep.done_note }] : []) });
    if (!v) return null;
    try { return (await TK.api('PATCH', `/repairs/${rep.id}`, v)).repair; } catch (e) { TK.fail(e); return null; }
  };
  const days = n => `${n} ${TK.plural(n, ['день', 'дня', 'дней'])}`;
  TK.repairLine = (r, opt = {}) => `<div class="tk-rep${r.to_date ? ' done' : ''}${r.overdue ? ' over' : ''}" data-rep="${r.id}">
      <span class="tk-rep-i">${TK.icon.wrench}</span>
      <div class="tk-rep-b"><div><b>${esc(r.inv || '—')}</b> ${esc(r.type_name)}${opt.issue && r.ident ? ` · <a href="${TK.url(r.ident)}">${esc(r.ident)}</a>` : ''}</div>
        <div class="tk-small">${r.to_date ? `${esc(TK.fmtDate(r.from_date, true))} — ${esc(TK.fmtDate(r.to_date, true))} · <span class="tk-rep-res r-${r.result === 'Исправлено' ? 'ok' : r.result === 'Списано' ? 'off' : 'back'}">${esc(r.result)}</span>`
          : `в ремонте с ${esc(TK.fmtDate(r.from_date, true))} · ${days(r.days)}`} · мастер ${esc(TK.shortName(r.master_name))}</div>
        ${r.note ? `<div class="tk-small muted">Причина: ${esc(r.note)}</div>` : ''}${r.done_note ? `<div class="tk-small">Сделано: ${esc(r.done_note)}</div>` : ''}</div>
      <span class="tk-rep-a">${r.to_date ? '' : '<button type="button" class="btn sm" data-rep-close>Вернуть</button>'}
        <button type="button" class="btn sm ghost icon" data-rep-edit title="Изменить" aria-label="Изменить">${TK.icon.more}</button></span></div>`;

  // ------------------------------------------------------------------ экспорт: выпадающие списки, учётные записи, столбцы
  TK.exportPage = form => {
    const summary = ms => {
      const on = $$('input[type=checkbox]:checked', ms).map(x => x.closest('label').querySelector('span').textContent.trim());
      $('.tk-ms-v', ms).textContent = !on.length ? ms.dataset.all : on.length <= 2 ? on.join(', ') : `${on.slice(0, 2).join(', ')} +${on.length - 2}`;
      ms.classList.toggle('set', !!on.length);
    };
    $$('details.tk-ms', form).forEach(ms => {
      summary(ms);
      ms.addEventListener('change', () => summary(ms));
      const q = $('.tk-ms-q', ms);
      if (q) q.addEventListener('input', () => {
        const t = q.value.trim().toLowerCase().replace(/ё/g, 'е');
        $$('.tk-ms-list label', ms).forEach(l => { l.hidden = t && !l.textContent.toLowerCase().replace(/ё/g, 'е').includes(t); });
      });
      $('[data-ms="none"]', ms).onclick = () => { $$('input[type=checkbox]', ms).forEach(x => { x.checked = false; }); summary(ms); };
      ms.addEventListener('toggle', () => { if (ms.open) { $$('details.tk-ms[open]', form).forEach(o => { if (o !== ms) o.open = false; }); if (q) q.focus(); } });
    });
    document.addEventListener('mousedown', e => { $$('details.tk-ms[open]', form).forEach(o => { if (!o.contains(e.target)) o.open = false; }); });
    // период: быстрый выбор очищает даты, своя дата — переключает на «Свой»
    $$('input[name=p]', form).forEach(r => r.addEventListener('change', () => { if (r.value) { form.elements.from.value = ''; form.elements.to.value = ''; } }));
    ['from', 'to'].forEach(n => form.elements[n].addEventListener('change', () => { const own = $('input[name=p][value=""]', form); if (own) own.checked = true; }));
    // учётные записи
    const acc = $('#tkExAcc'), list = $('.tk-acc-list', acc);
    const accNone = () => { $('.tk-acc-none', list).hidden = !!$('.tk-acc', list); };
    accNone();
    $('[data-acc-add]', acc).onclick = async e => {
      const v = await TK.pick({ anchor: e.target, title: 'Учётная запись', remote: async q => (await TK.peopleRemote(q)).filter(x => x.id !== 'none'), placeholder: 'Ф.И.О., логин, подразделение' });
      if (v === undefined || $(`input[name=requester][value="${v}"]`, list)) return;
      const chip = document.createElement('span');
      chip.className = 'tk-acc';
      chip.innerHTML = `<input type="hidden" name="requester" value="${esc(v)}">${esc(TK.peopleNames[v] || v)}<button type="button" aria-label="Убрать">×</button>`;
      list.insertBefore(chip, $('.tk-acc-none', list));
      accNone();
    };
    list.addEventListener('click', e => { if (e.target.closest('button')) { e.target.closest('.tk-acc').remove(); accNone(); } });
    // столбцы: порядок стрелками
    $('#tkCols').addEventListener('click', e => {
      const b = e.target.closest('[data-mv]'); if (!b) return;
      const li = b.closest('li'), d = +b.dataset.mv;
      if (d < 0 && li.previousElementSibling) li.parentNode.insertBefore(li, li.previousElementSibling);
      if (d > 0 && li.nextElementSibling) li.parentNode.insertBefore(li.nextElementSibling, li);
      b.focus();
    });
    form.addEventListener('submit', e => {
      const act = e.submitter && e.submitter.value;
      if ((act === 'preset_save' || act === 'preset_update') && !form.elements.preset_name.value.trim() && act === 'preset_save') {
        e.preventDefault(); TK.toast('Введите название настройки', 'err'); form.elements.preset_name.focus();
      }
      if (!$$('input[name=col]:checked', form).length && !act) { e.preventDefault(); TK.toast('Отметьте хотя бы один столбец', 'err'); }
    });
  };

  // ------------------------------------------------------------------ журнал ремонтов
  TK.repairsPage = root => {
    const key = 'tk.repairs';
    const st = Object.assign({ status: 'open', q: '' }, store.get(key, {}));
    let rows = [];
    const tabs = $('#tkRepTabs'), tiles = $('#tkRepTiles'), list = $('#tkRepList'), q = $('#tkRepQ');
    q.value = st.q || '';
    const tabsDraw = () => $$('[data-st]', tabs).forEach(b => { b.classList.toggle('on', b.dataset.st === st.status); b.setAttribute('aria-selected', b.dataset.st === st.status); });
    async function load() {
      try {
        const d = await TK.api('GET', `/repairs?status=${st.status}&q=${encodeURIComponent(st.q || '')}`);
        rows = d.repairs; TK.setRev(d.rev);
        const s = d.stats;
        tiles.innerHTML = [['В ремонте', s.open, ''], ['Дольше 14 дней', s.overdue, s.overdue ? 'warn' : ''], ['Вернули за 30 дней', s.closed30, ''],
          ['Списано за год', s.written_off, ''], ['Средний срок, дней', s.avg_days == null ? '—' : String(s.avg_days).replace('.', ','), '']]
          .map(([l, v, c]) => `<div class="tk-tile ${c}"><b>${esc(v)}</b><span>${esc(l)}</span></div>`).join('');
        list.innerHTML = rows.length ? rows.map(r => TK.repairLine(r, { issue: true })).join('')
          : `<div class="tk-empty-big">${st.q ? 'Ничего не найдено' : st.status === 'open' ? 'Сейчас в ремонте ничего нет' : 'Записей нет'}</div>`;
      } catch (e) { list.innerHTML = `<div class="tk-empty-big">${esc(e.message)}</div>`; }
    }
    tabs.addEventListener('click', e => { const b = e.target.closest('[data-st]'); if (!b) return; st.status = b.dataset.st; store.set(key, st); tabsDraw(); load(); });
    let t; q.addEventListener('input', () => { clearTimeout(t); t = setTimeout(() => { st.q = q.value.trim(); store.set(key, st); load(); }, 200); });
    list.addEventListener('click', async e => {
      const line = e.target.closest('[data-rep]'); if (!line) return;
      const r = rows.find(x => x.id === +line.dataset.rep);
      if (e.target.closest('[data-rep-close]')) { if (await TK.repairClose(r)) load(); }
      else if (e.target.closest('[data-rep-edit]')) {
        const v = await TK.pick({ anchor: e.target.closest('button'), title: r.inv || 'Ремонт', items: [{ id: 'edit', label: 'Изменить…' }].concat(META.me.admin ? [{ id: 'del', label: 'Удалить запись…' }] : []) });
        if (v === 'edit' && await TK.repairEdit(r)) load();
        if (v === 'del' && confirm('Удалить запись о ремонте? Если ремонт не закрыт, технике вернётся статус «В эксплуатации».')) {
          try { await TK.api('DELETE', '/repairs/' + r.id); load(); } catch (err) { TK.fail(err); }
        }
      }
    });
    TK.watch(load);
    tabsDraw(); load();
  };
})();
