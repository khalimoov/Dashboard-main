// Окно «Создать заявку в GLPI» (_glpi_dialog.html, views/glpi.py)
(() => {
  const dlg = document.getElementById('glpiDlg'), btn = document.getElementById('glpiBtn');
  if (!dlg || !btn) return;
  const RID = {{ r.id }};
  const steps = [...dlg.querySelectorAll('[data-step]')];
  const show = name => steps.forEach(s => { s.hidden = s.dataset.step !== name; });
  const main = dlg.querySelector('[data-step=main]'), key = dlg.querySelector('[data-step=key]');
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const mem = (k, v) => { try { if (v === undefined) return localStorage.getItem('glpi.' + k) || ''; localStorage.setItem('glpi.' + k, v); } catch (e) { return ''; } };
  const kb = n => n > 1048576 ? (n / 1048576).toFixed(1).replace('.', ',') + ' МБ' : Math.max(1, Math.round(n / 1024)) + ' КБ';

  async function load() {
    show('load');
    let d;
    try {
      const r = await fetch(window.BASE + '/api/requests/' + RID + '/glpi/form');
      d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || ('Ошибка ' + r.status));
    } catch (e) {
      dlg.querySelector('[data-err]').textContent = e.message;
      return show('err');
    }
    if (d.exists) { location.reload(); return; }
    dlg.querySelectorAll('[data-glpi-link]').forEach(a => { a.href = d.glpi; });
    if (d.need_token) {
      key.querySelector('[data-key-err]').textContent = d.error || '';
      show('key');
      key.elements.token.value = '';
      key.elements.token.focus();
      return;
    }
    const f = main;
    f.elements.title.value = d.title;
    f.elements.content.value = d.content;
    f.elements.link_id.value = '';
    const opts = (sel, items, first) => {
      sel.innerHTML = `<option value="">${first}</option>` + items.map(x => `<option value="${x.id}">${esc(x.name)}</option>`).join('');
    };
    // список не прочитан (у профиля GLPI нет права), но номер задан в настройках Mercury — он один в списке
    const cats = d.categories.length ? d.categories : (d.category ? [{ id: d.category, name: d.category_name }] : []);
    const places = d.places.length ? d.places : (d.place ? [{ id: d.place, name: d.place_name }] : []);
    opts(f.elements.category, cats, '— без категории —');
    opts(f.elements.place, places, '— не указано —');
    // всегда — «Заявки подразделений» и «Главный офис» (так заводят вручную); поменять можно здесь же
    f.elements.category.value = d.category ? String(d.category) : '';
    f.elements.place.value = d.place ? String(d.place) : '';
    if (!cats.length || !places.length) toast('GLPI не отдал список ' + (!cats.length ? 'категорий' : 'местоположений') + ' — у профиля GLPI нет права его читать. Номер можно указать в Mercury → Настройки → GLPI', true);
    // первым — тот, кто создаёт заявку: так же GLPI ставит инициатора, когда заводят вручную
    const me = d.me && d.me.id ? `<label><input type="checkbox" name="requesters" value="${d.me.id}" checked> <b>${esc(d.me.name)}</b> <span class="muted small">это вы</span></label>` : '';
    const people = d.people.filter(p => !(p.glpi && me && p.glpi.id === d.me.id));
    dlg.querySelector('[data-people]').innerHTML = me + (people.length ? people.map(p => p.glpi
      ? `<label><input type="checkbox" name="requesters" value="${p.glpi.id}" checked> <b>${esc(p.glpi.name)}</b> <span class="muted small">${esc(p.login)}</span></label>`
      : `<div class="off"><span>${esc(p.fio)}</span> <span class="small">${p.login ? 'логин ' + esc(p.login) + ' в GLPI не найден' : 'нет логина AD в карточке сотрудника'}</span></div>`).join('')
      : d.people.length ? '' : '<div class="off">В заявке нет сотрудников</div>');
    dlg.querySelector('[data-files]').innerHTML = d.files.length ? d.files.map(x =>
      `<label><input type="checkbox" name="files" value="${x.id}" ${x.on ? 'checked' : ''}> ${esc(x.name)} <span class="muted small">${esc(x.kind)} · ${kb(x.size)}</span></label>`).join('')
      : '<div class="off">Файлов нет — заявка уйдёт без вложений</div>';
    show('main');
    f.elements.title.focus();
  }

  btn.addEventListener('click', () => { dlg.showModal(); load(); });
  dlg.addEventListener('click', ev => {
    if (ev.target.closest('[data-close]')) dlg.close();
    else if (ev.target.closest('[data-retry]')) load();
  });

  key.addEventListener('submit', async ev => {
    ev.preventDefault();
    const b = key.querySelector('.btn.primary'), errEl = key.querySelector('[data-key-err]');
    b.disabled = true; errEl.textContent = '';
    try {
      const r = await fetch(window.BASE + '/api/glpi/token', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: key.elements.token.value }) });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.error || ('Ошибка ' + r.status));
      toast('Ключ GLPI сохранён' + (d.name ? ': ' + d.name : ''));
      load();
    } catch (e) { errEl.textContent = e.message; }
    finally { b.disabled = false; }
  });

  dlg.querySelector('[data-forget]').addEventListener('click', async () => {
    if (!confirm('Удалить сохранённый ключ GLPI? Потом введёте новый.')) return;
    await api('DELETE', '/api/glpi/token');
    load();
  });

  main.addEventListener('submit', async ev => {
    ev.preventDefault();
    const f = main, b = f.querySelector('[data-submit]');
    const link = f.elements.link_id.value.trim();
    if (link && !confirm(`Не создавать новую, а привязать заявку GLPI № ${link}?`)) return;

    const body = {
      title: f.elements.title.value, content: f.elements.content.value, category: f.elements.category.value, place: f.elements.place.value, link_id: link,
      requesters: [...f.querySelectorAll('input[name=requesters]:checked')].map(i => i.value),
      files: [...f.querySelectorAll('input[name=files]:checked')].map(i => i.value),
    };
    b.disabled = true; b.textContent = link ? 'Привязываю…' : 'Создаю…';
    try {
      const d = await api('POST', '/api/requests/' + RID + '/glpi', body);
      if (d.failed && d.failed.length) alert('Заявка GLPI № ' + d.id + ' создана, но не загрузились файлы:\n' + d.failed.join('\n'));
      location.reload();
    } catch (e) { /* ошибку показал api() */ }
    finally { b.disabled = false; b.textContent = 'Создать заявку'; }
  });
})();
