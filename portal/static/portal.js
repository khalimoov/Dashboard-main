// Портал: тема, переключатели, подсказки учёток AD
const themeBtn = document.getElementById('themeBtn');
if (themeBtn) themeBtn.addEventListener('click', () => {
  const t = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem('theme', t); } catch (e) { /* без запоминания */ }
});

// тема общая для всего портала IT-Portal: переключили в другой вкладке — сразу и здесь
addEventListener('storage', e => {
  if (e.key === 'theme' && (e.newValue === 'light' || e.newValue === 'dark')) document.documentElement.dataset.theme = e.newValue;
});
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

// переключатель из радиокнопок: выбранная — подсвечена
document.querySelectorAll('.kind-switch').forEach(sw => {
  const upd = () => sw.querySelectorAll('label').forEach(l => l.classList.toggle('on', l.querySelector('input').checked));
  sw.addEventListener('change', upd); upd();
});

// раскрытая форма правки — на экране
addEventListener('DOMContentLoaded', () => {
  const open = document.querySelector('[data-keep-visible]'); if (open) open.scrollIntoView({ block: 'nearest' });
});

// Подсказки учёток AD у поля логина: выбранная — логин и имя. enabled() — включены ли подсказки сейчас
function adAccounts(login, name, enabled) {
  if (!login) return;
  let timer, box, list = [], seq = 0;
  const close = () => { if (box) { box.remove(); box = null; } };
  document.addEventListener('click', e => { if (box && !box.contains(e.target) && e.target !== login) close(); });
  const pick = a => {
    if (!a || a.added || a.disabled) return;
    login.value = a.login; if (name) name.value = a.name;
    const pos = document.getElementById('uPos'); if (pos && a.position && !pos.value) pos.value = a.position;  // должность из AD
    close(); login.focus();
  };
  login.addEventListener('input', () => {
    clearTimeout(timer);
    if (!enabled()) return;
    const q = login.value.trim(), my = ++seq;
    if (q.length < 2) { close(); return; }
    timer = setTimeout(async () => {
      let data, err = '';
      try {
        const r = await fetch('/admin/api/ad/accounts?q=' + encodeURIComponent(q));
        data = await r.json().catch(() => null);
        if (!r.ok) err = (data && data.error) || ('Ошибка ' + r.status);
      } catch (e) { err = 'Нет связи с сервером'; }
      if (my !== seq) return;  // пока шёл запрос, ввели ещё
      close(); list = err ? [] : (data || []);
      box = document.createElement('div'); box.className = 'ac-list';
      box.innerHTML = err ? `<div class="ac-note gone">${esc(err)}</div>`
        : !list.length ? '<div class="ac-note">В AD такой учётки нет</div>'
        : list.map((a, k) => `<div data-k="${k}"${a.added || a.disabled ? ' class="off"' : ''}>${esc(a.fio || a.login)}`
            + (a.added ? ' <span class="tag">уже добавлен</span>' : a.disabled ? ' <span class="tag st-rejected">отключена в AD</span>' : '')
            + `<small><b class="mono">${esc(a.login)}</b>${a.position ? ' · ' + esc(a.position) : ''}</small></div>`).join('');
      box.onclick = ev => { const el = ev.target.closest('[data-k]'); if (el) pick(list[+el.dataset.k]); };
      login.parentElement.appendChild(box);
    }, 250);
  });
  login.addEventListener('keydown', e => {  // Enter — первая подходящая учётка, Esc — закрыть
    if (e.key === 'Escape') close();
    if (e.key !== 'Enter' || !box) return;
    const first = list.find(a => !a.added && !a.disabled);
    if (first) { e.preventDefault(); pick(first); }
  });
}
