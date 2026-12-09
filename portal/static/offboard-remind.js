/* Напоминания об увольнениях, приёмах на работу (kind: 'on', portal/onboard.py) и переводах (kind: 'tr', portal/transfer.py)
   в разделах портала («Athena», «Mercury», «AD»): по каждой незакрытой заявке в «TO DO» — что осталось сделать именно
   в этом разделе (GET /people/api/offboard?app=…, portal/offboard.py reminders).

   Где показывается: красная кнопка «⚠ N» в шапке портала (рядом с поиском) со списком под ней — ни меню раздела слева,
   ни кнопки страницы она не закрывает. Список сам раскрывается, когда в нём появилось новое (или в новом окне браузера);
   закрыли — до следующего нового (sessionStorage). Тем, кому открыто несколько учреждений (и администраторам), у каждого
   пункта — его учреждение. Нет шапки портала — та же кнопка в правом нижнем углу.
   Подключается в разделах одной строкой, своих стилей разделу не нужно. */
(() => {
  'use strict';
  if (window.__offboardRemind) return;
  window.__offboardRemind = true;
  const p = location.pathname;
  const app = p.startsWith('/asset') ? 'asset' : p.startsWith('/zayavki') ? 'zayavki' : p.startsWith('/adm') ? 'adm' : '';
  if (!app) return;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const css = `
.obr { position: relative; flex: none; display: flex; align-items: center; }
.obr.float { position: fixed; right: 16px; bottom: 16px; z-index: 900; }
.obr-btn { display: inline-flex; align-items: center; gap: 6px; height: 30px; padding: 0 11px; margin: 0; border: 0; border-radius: 15px;
  background: #c4321f; color: #fff; font: 600 12.5px/1 "Segoe UI", system-ui, sans-serif; cursor: pointer; white-space: nowrap; }
.obr-btn:hover, .obr-btn[aria-expanded="true"] { background: #a82515; }
.obr-btn:focus-visible { outline: 2px solid #fff; outline-offset: 2px; }
.obr-btn.new { animation: obr-pulse 1.6s ease-out 3; }
@keyframes obr-pulse { 0% { box-shadow: 0 0 0 0 rgba(229, 72, 52, .7); } 100% { box-shadow: 0 0 0 10px rgba(229, 72, 52, 0); } }
.obr-pop { position: absolute; right: 0; top: calc(100% + 8px); z-index: 950; width: min(420px, calc(100vw - 24px)); max-height: 70vh;
  display: flex; flex-direction: column; border-radius: 12px; border: 1px solid #f1b8b2; background: #fff; color: #0f1b2d;
  box-shadow: 0 14px 40px rgba(8, 22, 42, .25); font: 13px/1.45 "Segoe UI", system-ui, sans-serif; overflow: hidden; white-space: normal; }
.obr.float .obr-pop { top: auto; bottom: calc(100% + 8px); }
.obr-h { display: flex; align-items: center; gap: 8px; padding: 9px 8px 9px 14px; background: #fdecea; color: #b42318; font-weight: 700; }
.obr-h span { flex: 1; }
.obr-h button { border: 0; background: none; color: inherit; font: inherit; cursor: pointer; padding: 2px 7px; border-radius: 6px; }
.obr-h button:hover { background: rgba(180, 35, 24, .1); }
.obr-b { overflow: auto; padding: 4px 0; }
.obr-i { padding: 8px 14px; border-top: 1px solid #f3e1df; }
.obr-i:first-child { border-top: 0; }
.obr-i b { display: block; }
.obr-org { display: inline-block; margin: 2px 0 0; padding: 1px 7px; border-radius: 9px; background: #eef2f7; color: #44526a; font-size: 11.5px; font-weight: 600; }
.obr-i small { display: block; color: #5b6880; margin: 2px 0 6px; }
.obr-i a { display: inline-block; margin-right: 10px; color: #0b6670; font-weight: 600; text-decoration: none; }
.obr-i a:hover { text-decoration: underline; }
[data-theme="dark"] .obr-pop { background: #16202e; color: #e5ebf2; border-color: #6b2b25; }
[data-theme="dark"] .obr-h { background: #3a1815; color: #f5a79e; }
[data-theme="dark"] .obr-i { border-color: #2a3647; }
[data-theme="dark"] .obr-org { background: #233044; color: #b7c3d4; }
[data-theme="dark"] .obr-i small { color: #8f9db1; }
[data-theme="dark"] .obr-i a { color: #5fd0d8; }
@media (max-width: 900px) { .obr-btn .obr-t { display: none; } }`;

  const KEY = 'obr-seen';
  const seenGet = () => { try { return sessionStorage.getItem(KEY) || ''; } catch (e) { return ''; } };
  const seenSet = v => { try { sessionStorage.setItem(KEY, v); } catch (e) { /* без хранилища */ } };

  let box = null, sig = '';
  const pop = () => box && box.querySelector('.obr-pop');
  const btn = () => box && box.querySelector('.obr-btn');
  function setOpen(on) {
    if (!box) return;
    pop().hidden = !on;
    btn().setAttribute('aria-expanded', on ? 'true' : 'false');
    if (!on) seenSet(sig);  // закрыли — до следующего нового в списке
  }

  function mount() {
    box = document.createElement('div');
    box.className = 'obr';
    const right = document.querySelector('.ps-top .ps-right');
    if (right) right.insertBefore(box, right.querySelector('.ps-bell, .ps-me, .ps-theme'));
    else { box.classList.add('float'); document.body.appendChild(box); }
    document.addEventListener('click', e => { if (box && !box.contains(e.target) && !pop().hidden) setOpen(false); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && box && !pop().hidden) { setOpen(false); btn().focus(); } });
  }

  async function load() {
    let d;
    try {
      const r = await fetch('/people/api/offboard?app=' + app, { credentials: 'same-origin', headers: { Accept: 'application/json' } });
      if (!r.ok) return;
      d = await r.json();
    } catch (e) { return; }
    const items = (d && d.items) || [];
    if (!items.length) { if (box) { box.remove(); box = null; } return; }
    if (!document.getElementById('obr-css')) {
      const st = document.createElement('style'); st.id = 'obr-css'; st.textContent = css; document.head.appendChild(st);
    }
    const cnt = k => new Set(items.filter(x => (x.kind || 'off') === k).map(x => x.name)).size;
    const offs = cnt('off'), ons = cnt('on'), trs = cnt('tr');
    const people = new Set(items.map(x => x.name)).size;
    const head = ons && !offs && !trs ? `★ Нов${ons > 1 ? 'ые сотрудники: ' + ons : 'ый сотрудник'} — нужно подготовить`
      : trs && !offs && !ons ? `⇄ Перевод${trs > 1 ? 'ы сотрудников: ' + trs : ' сотрудника'} — нужно оформить`
        : offs && !ons && !trs ? `⚠ Уволен${offs > 1 ? 'ы сотрудники: ' + offs : ' сотрудник'} — нужно оформить`
          : '⚠ ' + [offs && `увольнения: ${offs}`, ons && `приём: ${ons}`, trs && `переводы: ${trs}`].filter(Boolean).join(' · ') + ' — нужно оформить';
    const short = ons && !offs && !trs ? 'приём' : trs && !offs && !ons ? 'переводы' : offs && !ons && !trs ? 'увольнения' : 'сотрудники';
    // «подпись» списка: закрыли — помним её; список изменился (новое увольнение или шаг) — раскрываем снова
    const was = sig;
    sig = items.map(x => x.ident + ':' + x.text).join('|');
    const fresh = !box;
    if (!box) mount();
    const isNew = fresh ? seenGet() !== sig : was !== sig;
    const open = isNew || (!fresh && !pop().hidden);
    const kind = x => x.kind === 'on' ? 'Приём: ' : x.kind === 'tr' ? 'Перевод: ' : '';
    box.innerHTML = `<button type="button" class="obr-btn${isNew ? ' new' : ''}" aria-haspopup="true" aria-expanded="false"
        title="${esc(head)}">⚠ ${people}<span class="obr-t"> · ${short}</span></button>
      <div class="obr-pop" role="dialog" aria-label="${esc(head)}" hidden>
        <div class="obr-h"><span>${esc(head)}</span><button type="button" data-close title="Закрыть — откроется снова, когда появится новое" aria-label="Закрыть">✕</button></div>
        <div class="obr-b">${items.map(x => `<div class="obr-i"><b>${kind(x)}${esc(x.name)}</b>${d.multi && x.org ? `<span class="obr-org">${esc(x.org)}</span>` : ''}<small>${esc(x.text)}</small>
          <a href="${esc(x.action)}">${esc(x.label)}</a>${x.action !== x.url ? `<a href="${esc(x.url)}">Заявка ${esc(x.ident)}</a>` : ''}</div>`).join('')}</div>
      </div>`;
    btn().onclick = () => setOpen(pop().hidden);
    box.querySelector('[data-close]').onclick = () => { setOpen(false); btn().focus(); };
    setOpen(open);
  }
  load();
  setInterval(() => { if (!document.hidden) load(); }, 120000);  // сделали в другой вкладке — список обновится
})();
