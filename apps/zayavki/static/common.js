// Общие помощники
// Тёмная / светлая тема: выбор запоминается в браузере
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
function toast(msg, err) {
  const t = document.createElement('div');
  t.className = 'toast' + (err ? ' err' : '');
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => t.remove(), err ? 4500 : 2200);
}
async function api(method, url, body) {
  const opt = { method, headers: {} };
  if (body instanceof FormData) opt.body = body;
  else if (body !== undefined) { opt.headers['Content-Type'] = 'application/json'; opt.body = JSON.stringify(body); }
  // адрес от корня приложения (/api/...) — внутри портала к нему добавляется /zayavki
  if (url.startsWith('/') && !url.startsWith('//') && window.BASE && !url.startsWith(window.BASE + '/')) url = window.BASE + url;
  const r = await fetch(url, opt);
  let data = null;
  try { data = await r.json(); } catch (e) { /* пусто */ }
  if (!r.ok) { const m = (data && data.error) || ('Ошибка ' + r.status); toast(m, true); throw new Error(m); }
  return data;
}
// Зона загрузки: <div class="drop"> с <input type=file> и <button data-pick>; файлы уходят формой сразу.
// <div class="drop" data-hold> — файлы только выбираются (уйдут вместе с формой), их имена — в [data-files]
document.querySelectorAll('.drop').forEach(drop => {
  const input = drop.querySelector('input[type=file]'), form = drop.closest('form'), names = drop.querySelector('[data-files]');
  const done = () => {
    if (!drop.hasAttribute('data-hold')) { if (input.files.length) form.requestSubmit(); return; }
    if (names) names.textContent = [...input.files].map(f => f.name).join(', ');
  };
  drop.querySelector('[data-pick]').addEventListener('click', () => input.click());
  input.addEventListener('change', done);
  ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', ev => { if (ev.dataTransfer.files.length) { input.files = ev.dataTransfer.files; done(); } });
  // «Что загружаете»: выбранный вид виден прямо в зоне и после загрузки не сбрасывается на вид по умолчанию
  const kind = form && form.querySelector('select[name=kind]');
  if (!kind) return;
  const key = 'uploadKind:' + form.action;
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) || 'null');
    if (saved && Date.now() - saved.t < 30 * 60 * 1000 && [...kind.options].some(o => o.value === saved.v)) kind.value = saved.v;
  } catch (e) { /* без памяти */ }
  const as = document.createElement('div');
  as.className = 'drop-as';
  drop.insertBefore(as, drop.querySelector('[data-pick]'));
  const show = () => { as.innerHTML = 'загрузятся как <b></b>'; as.querySelector('b').textContent = '«' + kind.selectedOptions[0].text + '»'; };
  show();
  kind.addEventListener('change', show);
  form.addEventListener('submit', () => { try { sessionStorage.setItem(key, JSON.stringify({ v: kind.value, t: Date.now() })); } catch (e) { /* без памяти */ } });
});
// Подсказка под полем в таблице — поверх страницы, иначе её обрезает прокрутка таблицы
function floatAc(box, input) {
  const r = input.getBoundingClientRect();
  box.classList.add('float');
  Object.assign(box.style, { top: r.bottom + 2 + 'px', left: r.left + 'px', minWidth: Math.max(r.width, 320) + 'px' });
  document.body.appendChild(box);
}
// После «Изменить», сохранения формы и т. п. страница открывается там же, где была, а не в самом начале.
// Меню, вкладки и листалка страниц — как обычно, с начала.
const KEEP = 'keepScroll';
function keepScroll() { try { sessionStorage.setItem(KEEP, JSON.stringify({ path: location.pathname, y: scrollY, t: Date.now() })); } catch (e) { /* без памяти */ } }
document.addEventListener('click', e => {
  const a = e.target.closest('a[href]');
  if (!a || a.target || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || a.closest('header, .ps-side, .tabs, .pager')) return;
  const u = new URL(a.href, location.href);
  if (u.origin === location.origin && u.pathname === location.pathname && !u.hash) keepScroll();
});
document.addEventListener('submit', e => { if (!e.defaultPrevented) keepScroll(); });
(() => {
  let k = null;
  try { k = JSON.parse(sessionStorage.getItem(KEEP)); sessionStorage.removeItem(KEEP); } catch (e) { /* без памяти */ }
  if (!k || k.path !== location.pathname || Date.now() - k.t > 60000 || location.hash) return;
  addEventListener('DOMContentLoaded', () => {
    scrollTo(0, k.y);
    // раскрытая форма правки — целиком на экране, сдвиг минимальный
    const open = document.querySelector('[data-keep-visible]'); if (open) open.scrollIntoView({ block: 'nearest' });
    // сообщение «сохранено» / ошибка — вверху страницы, его не видно: показать ещё и всплывающим
    document.querySelectorAll('main > .flash').forEach(f => {
      if (f.getBoundingClientRect().bottom < 0) toast(f.textContent, f.classList.contains('error'));
    });
  });
})();
// Окно предпросмотра бланка (PDF, как его сделает Word). load(fmt) — Promise<Response>; fmt 'docx' — сам .docx
function pdfPreview(title, load, docxName) {
  let pv = document.getElementById('pvShared');
  if (!pv) {
    pv = document.createElement('div'); pv.className = 'pv'; pv.id = 'pvShared'; pv.hidden = true;
    pv.innerHTML = '<div class="pv-box"><div class="pv-bar"><b>Предпросмотр</b><span class="muted small pv-name"></span>'
      + '<button class="btn" type="button" data-pv="docx">⭳ Скачать .docx</button><button class="btn" type="button" data-pv="close">Закрыть</button></div>'
      + '<div class="pv-wait"></div><iframe title="Предпросмотр бланка" hidden></iframe></div>';
    document.body.appendChild(pv);
    const close = () => { pv.seq++; pv.hidden = true; };
    pv.addEventListener('click', async e => {
      if (e.target === pv || e.target.dataset.pv === 'close') close();
      if (e.target.dataset.pv !== 'docx') return;
      try {
        const r = await pv.load('docx');
        if (!r.ok) throw new Error((await r.text()) || 'Ошибка ' + r.status);
        const a = document.createElement('a');
        a.href = URL.createObjectURL(await r.blob()); a.download = pv.docxName;
        a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 10000);
      } catch (err) { toast(err.message, true); }
    });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && !pv.hidden) close(); });
  }
  pv.seq = (pv.seq || 0) + 1;
  const seq = pv.seq, wait = pv.querySelector('.pv-wait'), frame = pv.querySelector('iframe');
  Object.assign(pv, { load, docxName: docxName || 'бланк.docx' });
  pv.querySelector('.pv-name').textContent = title;
  pv.hidden = false; frame.hidden = true; wait.hidden = false;
  wait.textContent = 'Готовлю PDF…';
  (async () => {
    try {
      const r = await load();
      if (!r.ok) throw new Error((await r.text()) || 'Ошибка ' + r.status);
      const b = await r.blob();
      if (seq !== pv.seq) return;
      if (frame.src.startsWith('blob:')) URL.revokeObjectURL(frame.src);
      frame.src = URL.createObjectURL(b); frame.hidden = false; wait.hidden = true;
    } catch (e) { if (seq === pv.seq) wait.textContent = e.message; }
  })();
}
function shortFio(fio) {
  const p = String(fio || '').trim().split(/\s+/).filter(Boolean);
  if (!p.length) return '';
  return (p[0] + ' ' + p.slice(1, 3).map(x => x[0].toUpperCase() + '.').join('')).trim();
}
