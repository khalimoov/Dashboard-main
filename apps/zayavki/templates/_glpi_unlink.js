// Окно «Отвязать заявку GLPI» (_glpi_unlink.html, views/glpi.py)
(() => {
  const dlg = document.getElementById('glpiUnDlg'), btn = document.getElementById('glpiUnlinkBtn');
  if (!dlg || !btn) return;
  const URL_ = window.BASE + '/api/requests/{{ r.id }}/glpi/unlink';
  const steps = [...dlg.querySelectorAll('[data-step]')];
  const show = name => steps.forEach(s => { s.hidden = s.dataset.step !== name; });
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);

  function fill(d) {
    if (d.state === 'none') { location.reload(); return; }
    if (d.state === 'busy') {
      dlg.querySelector('[data-actions]').innerHTML = (d.actions || []).map(a => '<li>' + esc(a) + '</li>').join('');
      const u = dlg.querySelector('[data-url]'); u.href = d.url || '#'; u.hidden = !d.url;
    }
    if (d.state === 'error') dlg.querySelector('[data-err]').textContent = d.error || 'ошибка';
    show(d.state);
  }

  async function load() {
    show('load');
    try {
      const r = await fetch(URL_);
      const d = await r.json().catch(() => ({ error: 'HTTP ' + r.status }));
      fill(r.ok ? d : { state: 'error', error: d.error || ('HTTP ' + r.status) });
    } catch (e) { fill({ state: 'error', error: 'нет связи с порталом' }); }
  }

  async function go(mode, b) {
    const body = { delete: mode !== 'keep', force: mode === 'force' };
    const all = [...dlg.querySelectorAll('[data-go]')];
    all.forEach(x => { x.disabled = true; });
    const was = b.textContent; b.textContent = 'Подождите…';
    try {
      const r = await fetch(URL_, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const d = await r.json().catch(() => ({ error: 'HTTP ' + r.status }));
      if (r.ok) { location.reload(); return; }
      if (r.status === 409 && d.state === 'busy') fill(d);  // пока окно было открыто, в GLPI с заявкой что-то сделали
      else alert(d.error || ('Ошибка: HTTP ' + r.status));
    } catch (e) { alert('Нет связи с порталом'); }
    finally { all.forEach(x => { x.disabled = false; }); b.textContent = was; }
  }

  btn.addEventListener('click', () => { dlg.showModal(); load(); });
  dlg.addEventListener('click', ev => {
    if (ev.target.closest('[data-close]')) { dlg.close(); return; }
    if (ev.target.closest('[data-retry]')) { load(); return; }
    const g = ev.target.closest('[data-go]');
    if (g) go(g.dataset.go, g);
  });
})();
