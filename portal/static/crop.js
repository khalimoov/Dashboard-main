/* Выбор части фото: Crop.open(file, { title, square, save }) — окно, где фото двигают мышью и приближают
   колесом или ползунком. «Сохранить» отдаёт JPEG 512×512 (Blob) в save(blob); save бросает ошибку — она видна в окне,
   окно не закрывается. square — квадрат со скруглёнными углами (каналы чата), иначе круг (люди);
   tip: false — без строки-подсказки под ползунком.
   Общий для «Моего профиля» и чата, оформление — people.css (.pf-dlg). */
(() => {
const SIZE = 320, R = SIZE / 2 - 12, OUT = 512, MAX = 10 * 1024 * 1024;
let dlg, cv, ctx, zoomEl, errEl, okBtn, titleEl;
let img = null, base = 1, zoom = 1, ox = 0, oy = 0, drag = null, opts = {};

function build() {
  dlg = document.createElement('dialog');
  dlg.className = 'pf-dlg'; dlg.id = 'cropDlg'; dlg.setAttribute('aria-labelledby', 'cropTitle');
  dlg.innerHTML = `<div class="pf-dlg-h"><h2 id="cropTitle"></h2></div>
  <div class="pf-dlg-b">
    <canvas id="cropCv" width="${SIZE}" height="${SIZE}" aria-label="Передвиньте фото мышью"></canvas>
    <label class="pf-zoom"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M8 11h6"/></svg>
      <input type="range" id="cropZoom" min="1" max="4" step="0.01" value="1" aria-label="Приблизить">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M8 11h6M11 8v6"/></svg></label>
    <small class="muted" id="cropTip">Передвиньте фото мышью, колесом или ползунком — приблизьте.</small>
    <div class="pf-err" id="cropErr" role="alert" hidden></div>
  </div>
  <div class="pf-dlg-f"><button type="button" class="btn" id="cropCancel">Отмена</button><button type="button" class="btn primary" id="cropOk">Сохранить фото</button></div>`;
  document.body.appendChild(dlg);
  cv = dlg.querySelector('#cropCv'); ctx = cv.getContext('2d'); zoomEl = dlg.querySelector('#cropZoom');
  errEl = dlg.querySelector('#cropErr'); okBtn = dlg.querySelector('#cropOk'); titleEl = dlg.querySelector('#cropTitle');

  cv.addEventListener('pointerdown', e => { drag = { x: e.clientX, y: e.clientY, ox, oy }; cv.setPointerCapture(e.pointerId); });
  cv.addEventListener('pointermove', e => {
    if (!drag) return;
    const k = SIZE / cv.getBoundingClientRect().width;
    ox = drag.ox + (e.clientX - drag.x) * k; oy = drag.oy + (e.clientY - drag.y) * k; clamp(); draw();
  });
  cv.addEventListener('pointerup', () => { drag = null; });
  cv.addEventListener('wheel', e => {
    e.preventDefault(); const r = cv.getBoundingClientRect();
    setZoom(Math.min(4, Math.max(1, zoom * (e.deltaY < 0 ? 1.1 : 1 / 1.1))), (e.clientX - r.left) * SIZE / r.width, (e.clientY - r.top) * SIZE / r.height);
  }, { passive: false });
  zoomEl.addEventListener('input', () => setZoom(+zoomEl.value));
  dlg.querySelector('#cropCancel').addEventListener('click', () => dlg.close());
  dlg.addEventListener('close', () => { if (img) { URL.revokeObjectURL(img.src); img = null; } });
  okBtn.addEventListener('click', async () => {
    const out = document.createElement('canvas'); out.width = out.height = OUT;
    const k = OUT / (2 * R), o = out.getContext('2d');
    o.fillStyle = '#fff'; o.fillRect(0, 0, OUT, OUT);
    o.drawImage(img, (ox - (SIZE / 2 - R)) * k, (oy - (SIZE / 2 - R)) * k, img.width * base * zoom * k, img.height * base * zoom * k);
    const blob = await new Promise(res => out.toBlob(res, 'image/jpeg', 0.9));
    okBtn.disabled = true;
    try { await opts.save(blob); dlg.close(); }
    catch (err) { errEl.textContent = err.message; errEl.hidden = false; }
    finally { okBtn.disabled = false; }
  });
}

function shape(c) {
  c.beginPath();
  if (opts.square) c.roundRect(SIZE / 2 - R, SIZE / 2 - R, 2 * R, 2 * R, R * 0.27);
  else c.arc(SIZE / 2, SIZE / 2, R, 0, Math.PI * 2);
}
function clamp() {
  const w = img.width * base * zoom, h = img.height * base * zoom, c = SIZE / 2;
  ox = Math.min(c - R, Math.max(c + R - w, ox)); oy = Math.min(c - R, Math.max(c + R - h, oy));
}
function draw() {
  ctx.clearRect(0, 0, SIZE, SIZE);
  ctx.drawImage(img, ox, oy, img.width * base * zoom, img.height * base * zoom);
  ctx.save();
  ctx.fillStyle = 'rgba(8, 22, 42, .55)'; ctx.beginPath(); ctx.rect(0, 0, SIZE, SIZE);  // затемнить всё, кроме окошка
  if (opts.square) ctx.roundRect(SIZE / 2 - R, SIZE / 2 - R, 2 * R, 2 * R, R * 0.27);
  else ctx.arc(SIZE / 2, SIZE / 2, R, 0, Math.PI * 2);
  ctx.fill('evenodd');
  ctx.strokeStyle = 'rgba(255,255,255,.9)'; ctx.lineWidth = 2; shape(ctx); ctx.stroke();
  ctx.restore();
}
function setZoom(z, cx = SIZE / 2, cy = SIZE / 2) {
  const k = z / zoom; ox = cx - (cx - ox) * k; oy = cy - (cy - oy) * k; zoom = z; clamp(); draw();
  zoomEl.value = String(z);
}

/* -> Promise: открылось окно (true) или файл не подошёл (Error с текстом для человека) */
function open(file, o) {
  return new Promise((resolve, reject) => {
    if (!file) return resolve(false);
    if (file.size > MAX) return reject(new Error('Фото больше 10 МБ — выберите поменьше'));
    if (!dlg) build();
    opts = o || {};
    const url = URL.createObjectURL(file), im = new Image();
    im.onload = () => {
      img = im; base = (2 * R) / Math.min(im.width, im.height); zoom = 1;
      ox = SIZE / 2 - im.width * base / 2; oy = SIZE / 2 - im.height * base / 2;
      titleEl.textContent = opts.title || 'Фото';
      dlg.querySelector('#cropTip').hidden = opts.tip === false;
      zoomEl.value = '1'; errEl.hidden = true; draw(); dlg.showModal(); resolve(true);
    };
    im.onerror = () => { URL.revokeObjectURL(url); reject(new Error('Не получилось открыть этот файл как фото')); };
    im.src = url;
  });
}

window.Crop = { open };
})();
