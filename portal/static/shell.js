/* Шапка портала (portal/templates/_shell_top.html) — во всех приложениях: меню человека и чат на любой странице:
   счётчик непрочитанного на вкладке «Чат», звук и уведомление Windows о новом сообщении. В самом чате всё это
   делает chat.js (счётчик — через window.psChatCount).

   Как узнаём о новом: /chat/api/unread отдаёт счётчик, самое новое непрочитанное и адрес доставки (events.py);
   по доставке приходит «есть новое» — сразу спрашиваем /chat/api/unread. Доставка недоступна или молчит
   (антивирус держит поток) — спрашиваем сами: раз в 8 с, в фоне — раз в 15 с.
   Звенит один раз на сообщение, сколько бы вкладок портала ни было открыто: номер последнего «прозвеневшего»
   сообщения — в localStorage 'chat.seen' (его же пишет chat.js). */
(() => {
  const btn = document.getElementById('psMe'), menu = document.getElementById('psMenu');
  if (btn && menu) {
    const open = on => { menu.hidden = !on; btn.setAttribute('aria-expanded', on ? 'true' : 'false'); };
    btn.addEventListener('click', e => { e.stopPropagation(); open(menu.hidden); });
    document.addEventListener('click', e => { if (!menu.hidden && !menu.contains(e.target)) open(false); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && !menu.hidden) { open(false); btn.focus(); } });
  }
  const cnt = document.getElementById('psChatCnt');
  window.psChatCount = n => { if (cnt) { cnt.hidden = !n; cnt.textContent = n > 99 ? '99+' : String(n || ''); } };
  if (!cnt || document.getElementById('chatApp')) return;  // в самом чате — своя доставка

  // ---- звук и уведомление
  const store = { get: k => { try { return localStorage.getItem(k); } catch (e) { return null; } },
                  set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* без запоминания */ } } };
  const FRESH = 5 * 60000;  // старше — без звука: портал открыли после перерыва, о старом звенеть незачем
  let actx = null;
  function audio() {
    try { actx = actx || new (window.AudioContext || window.webkitAudioContext)(); if (actx.state === 'suspended') actx.resume().catch(() => {}); }
    catch (e) { actx = null; }
    return actx;
  }
  // браузер разрешает звук странице только после щелчка или клавиши в ней
  document.addEventListener('pointerdown', audio, { once: true, capture: true });
  document.addEventListener('keydown', audio, { once: true, capture: true });
  document.addEventListener('click', () => {  // разрешение на уведомления Windows — по первому щелчку (только https или по политике)
    if (window.Notification && window.isSecureContext && Notification.permission === 'default') Notification.requestPermission().catch(() => {});
  }, { once: true });
  function beep() {
    const a = audio();
    if (!a || a.state !== 'running') return false;
    [[880, 0], [1320, 0.12]].forEach(([f, t]) => {
      const o = a.createOscillator(), g = a.createGain(), at = a.currentTime + t;
      o.frequency.value = f; o.type = 'sine'; g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(0.18, at + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, at + 0.18);
      o.connect(g).connect(a.destination); o.start(at); o.stop(at + 0.2);
    });
    return true;
  }
  function ding(m, device) {
    if (m.id <= (+store.get('chat.seen') || 0)) return;  // уже прозвенело — в другой вкладке или в самом чате
    store.set('chat.seen', String(m.id));
    if (device || Date.now() - Date.parse(m.at) > FRESH) return;  // device: звенит программа уведомлений Windows
    const soundOn = store.get('chat.sound') !== 'off';
    const played = soundOn && beep();
    if (window.Notification && window.isSecureContext && Notification.permission === 'granted') {
      try {
        const text = m.b || (m.f ? '📎 ' + m.f : 'Новое сообщение');
        // свой сигнал не прозвучал (на странице ещё ничего не нажимали) — пусть звучит уведомление Windows
        const n = new Notification(m.k === 'dm' ? m.a : m.t, { body: m.k === 'dm' ? text : `${m.a}: ${text}`, tag: 'chat-' + m.c,
                                                             silent: played || !soundOn });
        n.onclick = () => { window.focus(); location.href = '/chat/#c' + m.c; n.close(); };
      } catch (e) { /* без уведомления */ }
    }
  }

  // ---- доставка
  let es = null, esOk = false, beatAt = 0, timer = null, nextAt = 0, retryAt = 0, soon = null;
  const live = () => esOk && Date.now() - beatAt < 40000;
  const beat = () => { beatAt = Date.now(); };
  async function check() {
    try {
      const r = await fetch('/chat/api/unread', { cache: 'no-store', credentials: 'same-origin' });
      if (!r.ok) return;
      const d = await r.json();
      window.psChatCount(d.n || 0);
      if (d.last) ding(d.last, d.device);
      if (d.events && !es && window.EventSource && Date.now() > retryAt) connect(d.events);
    } catch (e) { /* нет связи — в следующий раз */ }
  }
  function schedule() {
    clearTimeout(timer);
    const ms = live() ? 60000 : (document.hidden ? 15000 : 8000);
    nextAt = Date.now() + ms;
    timer = setTimeout(async () => { await check(); schedule(); }, ms);
  }
  function connect(url) {
    try { es = new EventSource(url, { withCredentials: true }); } catch (e) { es = null; retryAt = Date.now() + 60000; return; }
    es.addEventListener('hello', () => { esOk = true; beat(); schedule(); });
    es.addEventListener('ping', beat);
    es.addEventListener('presence', beat);
    es.addEventListener('chat', () => { beat(); clearTimeout(soon); soon = setTimeout(check, 300); });
    es.onerror = () => {
      esOk = false;
      if (es && es.readyState === EventSource.CLOSED) { es = null; retryAt = Date.now() + 60000; }  // отказ — через минуту снова
    };
  }
  // доставка замолчала — не ждать минуту до следующей проверки
  setInterval(() => { if (!live() && nextAt - Date.now() > 16000) schedule(); }, 5000);
  document.addEventListener('visibilitychange', () => { if (!document.hidden && !live()) check(); });
  // счётчик и звук — общие для вкладок: прочитали в чате — обновить и здесь
  window.addEventListener('storage', e => { if (e.key === 'chat.seen' && !document.hidden) check(); });
  check().then(schedule);
})();
