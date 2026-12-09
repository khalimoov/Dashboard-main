/* База знаний (views/kb.py): кнопка «Скопировать» у блоков кода, ссылка на статью, печать; редактор статьи —
   кнопки разметки, вставка скриншота Ctrl+V, перетаскивание файлов (грузятся сразу: /kb/api/upload), «Просмотр». */
(() => {
  const $ = id => document.getElementById(id);

  // подтверждение опасных действий
  document.querySelectorAll('form[data-confirm]').forEach(f => f.addEventListener('submit', e => { if (!confirm(f.dataset.confirm)) e.preventDefault(); }));
  document.querySelectorAll('button[data-confirm]').forEach(b => b.addEventListener('click', e => { if (!confirm(b.dataset.confirm)) e.preventDefault(); }));

  function copy(text) {
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(text);
    // по http буфер обмена браузер не даёт — старый способ
    const t = document.createElement('textarea');
    t.value = text; t.style.position = 'fixed'; t.style.opacity = '0';
    document.body.appendChild(t); t.select();
    try { document.execCommand('copy'); } finally { t.remove(); }
    return Promise.resolve();
  }
  function flashBtn(b, text) {
    const old = b.innerHTML; b.textContent = text; b.disabled = true;
    setTimeout(() => { b.innerHTML = old; b.disabled = false; }, 1400);
  }

  // ---------------------------------------------------------------- статья
  function codeButtons(root) {
    root.querySelectorAll('.kb-code').forEach(box => {
      if (box.querySelector('.kb-copy')) return;
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'kb-copy'; b.textContent = 'Скопировать';
      b.addEventListener('click', () => copy(box.querySelector('code').textContent).then(() => flashBtn(b, 'Скопировано ✓')));
      box.appendChild(b);
    });
  }
  document.querySelectorAll('.kb-body').forEach(codeButtons);
  const linkBtn = $('kbCopyLink');
  if (linkBtn) linkBtn.addEventListener('click', () => copy(location.origin + location.pathname).then(() => flashBtn(linkBtn, 'Ссылка скопирована ✓')));
  const printBtn = $('kbPrint');
  if (printBtn) printBtn.addEventListener('click', () => window.print());

  // ---------------------------------------------------------------- редактор
  const form = $('kbForm'), ta = $('kbBody');
  if (!form || !ta) return;
  const preview = $('kbPreview'), upBox = $('kbUp');
  let dirty = false, saving = false;
  ta.addEventListener('input', () => { dirty = true; });
  form.addEventListener('input', () => { dirty = true; });
  window.addEventListener('beforeunload', e => { if (dirty && !saving) { e.preventDefault(); e.returnValue = ''; } });
  form.addEventListener('submit', () => { saving = true; setTimeout(() => { const b = $('kbSave'); b.disabled = true; b.textContent = 'Сохраняю…'; }, 0); });

  // вставить текст на место выделения; sel — выделить кусок вставленного [от, до]
  function put(text, sel) {
    ta.focus();
    const a = ta.selectionStart, b = ta.selectionEnd;
    ta.setRangeText(text, a, b, 'end');
    if (sel) ta.setSelectionRange(a + sel[0], a + sel[1]);
    dirty = true;
    ta.dispatchEvent(new Event('input'));
  }
  // обернуть выделенное: **…**
  function wrap(left, right, hint) {
    const a = ta.selectionStart, b = ta.selectionEnd, s = ta.value.slice(a, b) || hint;
    put(left + s + right, [left.length, left.length + s.length]);
  }
  // в начало каждой выделенной строки
  function lines(prefix, hint) {
    let a = ta.selectionStart, b = ta.selectionEnd;
    a = ta.value.lastIndexOf('\n', a - 1) + 1;
    const end = ta.value.indexOf('\n', b);
    b = end < 0 ? ta.value.length : end;
    ta.setSelectionRange(a, b);
    const src = ta.value.slice(a, b) || hint;
    const out = src.split('\n').map((l, i) => (typeof prefix === 'function' ? prefix(i) : prefix) + l).join('\n');
    put(out, [0, out.length]);
  }
  // отдельным блоком: с пустыми строками до и после
  function block(text, sel) {
    const a = ta.selectionStart, before = ta.value.slice(0, a);
    const pre = !before || before.endsWith('\n\n') ? '' : before.endsWith('\n') ? '\n' : '\n\n';
    put(pre + text + '\n', sel ? [pre.length + sel[0], pre.length + sel[1]] : null);
  }
  const ACT = {
    h2: () => lines('# ', 'Заголовок'),
    h3: () => lines('## ', 'Подзаголовок'),
    b: () => wrap('**', '**', 'жирный текст'),
    i: () => wrap('*', '*', 'курсив'),
    code: () => wrap('`', '`', 'команда'),
    kbd: () => wrap('[[', ']]', 'Ctrl+C'),
    ul: () => lines('- ', 'пункт'),
    ol: () => lines(i => `${i + 1}. `, 'шаг'),
    note: () => block('> [!warning] Внимание\n> текст', [24, 29]),
    tip: () => block('> [!tip] Совет\n> текст', [17, 22]),
    pre: () => { const s = ta.value.slice(ta.selectionStart, ta.selectionEnd) || 'команда'; block('```\n' + s + '\n```', [4, 4 + s.length]); },
    table: () => block('| Что | Где | Примечание |\n|---|---|---|\n|  |  |  |', [2, 5]),
    link: () => {
      const s = ta.value.slice(ta.selectionStart, ta.selectionEnd) || 'текст ссылки';
      const url = prompt('Адрес ссылки (http://… или /kb/<номер статьи>)', 'http://');
      if (url === null) return;
      put(`[${s}](${url.trim()})`, [1, 1 + s.length]);
    },
  };
  form.querySelectorAll('[data-md]').forEach(b => b.addEventListener('click', () => { if (!preview.hidden) setMode('edit'); ACT[b.dataset.md](); }));
  ta.addEventListener('keydown', e => {
    if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
    const k = e.key.toLowerCase();
    if (k === 'b' || k === 'и') { e.preventDefault(); ACT.b(); }
    else if (k === 'i' || k === 'ш') { e.preventDefault(); ACT.i(); }
  });
  // Tab в списке — отступ (вложенный пункт), а не уход из поля
  ta.addEventListener('keydown', e => {
    if (e.key !== 'Tab' || e.ctrlKey || e.altKey) return;
    const a = ta.selectionStart, ls = ta.value.lastIndexOf('\n', a - 1) + 1, line = ta.value.slice(ls, ta.value.indexOf('\n', a) < 0 ? undefined : ta.value.indexOf('\n', a));
    if (!/^\s*([-*+]|\d+[.)])\s/.test(line)) return;
    e.preventDefault();
    if (e.shiftKey) { if (line.startsWith('  ')) { ta.setSelectionRange(ls, ls + 2); put(''); ta.setSelectionRange(a - 2, a - 2); } }
    else { ta.setSelectionRange(ls, ls); put('  '); ta.setSelectionRange(a + 2, a + 2); }
  });
  // Enter в списке — следующий пункт; Enter в пустом пункте — конец списка
  ta.addEventListener('keydown', e => {
    if (e.key !== 'Enter' || e.shiftKey || e.ctrlKey || e.altKey || ta.selectionStart !== ta.selectionEnd) return;
    const a = ta.selectionStart, ls = ta.value.lastIndexOf('\n', a - 1) + 1, line = ta.value.slice(ls, a);
    const m = line.match(/^(\s*)([-*+]|(\d+)([.)]))\s(.*)$/);
    if (!m) return;
    e.preventDefault();
    if (!m[5].trim()) { ta.setSelectionRange(ls, a); put('\n'); return; }
    put('\n' + m[1] + (m[3] ? `${+m[3] + 1}${m[4]}` : m[2]) + ' ');
  });

  // ---- загрузка файлов
  async function upload(file) {
    const row = document.createElement('div');
    row.className = 'kb-up-r'; row.textContent = `Загружаю «${file.name || 'скриншот'}»…`;
    upBox.hidden = false; upBox.appendChild(row);
    const fd = new FormData();
    fd.append('file', file, file.name || `скриншот-${new Date().toISOString().slice(0, 19).replace(/[T:]/g, '-')}.png`);
    try {
      const r = await fetch('/kb/api/upload', { method: 'POST', body: fd, credentials: 'same-origin' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || 'Не удалось загрузить');
      if (d.img) block(d.md); else put(d.md + ' ');
      row.remove();
    } catch (err) {
      row.classList.add('bad'); row.textContent = `«${file.name || 'скриншот'}»: ${err.message}`;
      setTimeout(() => row.remove(), 8000);
    }
    if (!upBox.children.length) upBox.hidden = true;
  }
  async function uploadAll(files) { for (const f of files) await upload(f); }
  ta.addEventListener('paste', e => {
    const files = [...(e.clipboardData ? e.clipboardData.files : [])];
    if (!files.length) return;
    e.preventDefault();
    uploadAll(files);
  });
  const ed = $('kbEd');
  ['dragenter', 'dragover'].forEach(t => ed.addEventListener(t, e => { if (e.dataTransfer && [...e.dataTransfer.types].includes('Files')) { e.preventDefault(); ed.classList.add('over'); } }));
  ['dragleave', 'drop'].forEach(t => ed.addEventListener(t, e => { if (t === 'dragleave' && ed.contains(e.relatedTarget)) return; ed.classList.remove('over'); }));
  ed.addEventListener('drop', e => {
    if (!e.dataTransfer || !e.dataTransfer.files.length) return;
    e.preventDefault();
    setMode('edit');
    uploadAll([...e.dataTransfer.files]);
  });
  $('kbFile').addEventListener('change', e => { uploadAll([...e.target.files]); e.target.value = ''; });

  // ---- просмотр
  async function setMode(m) {
    form.querySelector(`input[name=kbmode][value=${m}]`).checked = true;
    if (m === 'edit') { preview.hidden = true; ta.hidden = false; ta.focus(); return; }
    preview.innerHTML = '<p class="muted">Готовлю просмотр…</p>';
    preview.style.minHeight = ta.offsetHeight + 'px';
    ta.hidden = true; preview.hidden = false;
    try {
      const r = await fetch('/kb/api/preview', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
                                                  body: JSON.stringify({ body: ta.value }) });
      const d = await r.json();
      preview.innerHTML = d.html || '<p class="muted">Текста пока нет</p>';
      codeButtons(preview);
    } catch (e) { preview.innerHTML = '<p class="muted">Не удалось показать — нет связи с сервером</p>'; }
  }
  form.querySelectorAll('input[name=kbmode]').forEach(r => r.addEventListener('change', () => setMode(r.value)));
})();
