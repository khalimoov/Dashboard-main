/* Смайлики портала: окошко выбора — для статуса («Мой профиль») и сообщений чата.
   Картинки не нужны: смайлики рисует шрифт Windows (Segoe UI Emoji), интернет не требуется.
   window.Emoji.pick(кнопка, смайлик => …) — открыть окошко у кнопки; Esc или щелчок мимо — закрыть. */
(() => {
const GROUPS = [
  ['Часто', '👍 👌 🙏 😊 😂 🤝 ✅ ❌ ❗ ❓ 🔥 👀 💯 🎉 ❤️ 😉'],
  ['Лица', '😀 😃 😄 😁 😆 😅 🤣 😂 🙂 🙃 😉 😊 😇 🥰 😍 😘 😋 😛 😜 🤪 😎 🤓 🧐 🤔 🤨 😐 😑 😶 🙄 😏 😬 😌 😔 😪 😴 😷 🤒 🤕 🤧 🥵 🥶 😵 🤯 🥳 😕 😟 🙁 😮 😲 😳 🥺 😢 😭 😱 😤 😡 🤬 🤗 🤫 🤭 🫡'],
  ['Жесты', '👍 👎 👌 ✌️ 🤞 🤙 👋 👏 🙌 🙏 💪 🤝 ✋ ☝️ 👉 👈 👆 👇 🫶 ✍️ 🤷 🙋 🙅 🙆 🤦'],
  ['Работа', '💻 🖥️ ⌨️ 🖱️ 🖨️ 📱 ☎️ 📞 📠 🔌 🔋 💾 💿 📀 🗄️ 📁 📂 📄 📃 📑 📊 📈 📉 📅 🗓️ 📌 📍 📎 🖇️ ✏️ 🖊️ 📝 🔧 🔨 🛠️ ⚙️ 🔩 🧰 🔒 🔓 🔑 📦 🚚 🏭 🏢 ⚡ 🔥 💡 🧯 ⏳ ⏰ ⏱️ 🧾 💼 📧 📨 📬 🖧'],
  ['Статус', '🏠 🚗 🚌 🚶 ✈️ 🍽️ ☕ 🍵 🎓 📚 🏖️ 🌴 🤒 🏥 🎧 🔕 🌙 💤 🏃 ⛔ 🚧 📵 🧘 🎂'],
  ['Значки', '✅ ☑️ ✔️ ❌ ❎ ⚠️ ❗ ❕ ❓ ❔ ‼️ ⁉️ 💯 ⭐ 🌟 ✨ 🎉 🎊 🎁 🏆 🥇 ❤️ 🧡 💛 💚 💙 💜 🤍 🖤 🟢 🟡 🔴 🔵 ⚪ ⚫ ➕ ➖ ✖️ 🔄 🔁 🆗 🆕 🆙 🔝 ⬆️ ⬇️ ➡️ ⬅️ ▶️ ⏸️ ⏹️'],
];
let box = null, onPick = null, anchor = null;

function build() {
  box = document.createElement('div');
  box.className = 'em-box';
  box.setAttribute('role', 'dialog');
  box.setAttribute('aria-label', 'Смайлики');
  box.innerHTML = '<div class="em-tabs">' + GROUPS.map((g, i) => `<button type="button" data-g="${i}" title="${g[0]}" aria-label="${g[0]}"${i ? '' : ' class="on"'}>${g[1].split(' ')[0]}</button>`).join('') + '</div>' +
    '<div class="em-grid"></div>';
  document.body.appendChild(box);
  box.addEventListener('click', e => {
    const t = e.target.closest('button');
    if (!t) return;
    if (t.dataset.g != null) { show(+t.dataset.g); return; }
    if (t.dataset.e) { const f = onPick; close(); if (f) f(t.dataset.e); }
  });
  box.addEventListener('mousedown', e => e.preventDefault());  // поле ввода не теряет курсор
}

function show(i) {
  box.querySelectorAll('.em-tabs button').forEach(b => b.classList.toggle('on', +b.dataset.g === i));
  box.querySelector('.em-grid').innerHTML = GROUPS[i][1].split(' ').filter(Boolean)
    .map(e => `<button type="button" data-e="${e}" title="${e}">${e}</button>`).join('');
}

/* Окошко одной высоты на всех вкладках — вкладки не прыгают, переключать можно, ведя мышь по одной строке.
   Над кнопкой (если сверху места больше) — держится нижним краем, под кнопкой — верхним. Длинная вкладка — прокрутка. */
function place() {
  const r = anchor.getBoundingClientRect(), w = box.offsetWidth, grid = box.querySelector('.em-grid');
  const up = r.top >= innerHeight - r.bottom;
  const room = (up ? r.top : innerHeight - r.bottom) - 16;  // от кнопки до края окна, с отступами 8px
  const tabs = box.querySelector('.em-tabs').offsetHeight;
  grid.style.height = Math.max(80, Math.min(236, room - tabs - 18)) + 'px';
  box.style.left = Math.min(Math.max(8, r.left), innerWidth - w - 8) + 'px';
  if (up) { box.style.top = 'auto'; box.style.bottom = (innerHeight - r.top + 8) + 'px'; }
  else { box.style.bottom = 'auto'; box.style.top = (r.bottom + 8) + 'px'; }
}

function close() {
  if (box) box.hidden = true;
  onPick = null; anchor = null;
}

function pick(btn, fn) {
  if (!box) build();
  if (!box.hidden && anchor === btn) { close(); return; }
  anchor = btn; onPick = fn;
  box.hidden = false;
  show(0);
  place();
}

document.addEventListener('mousedown', e => { if (box && !box.hidden && !box.contains(e.target) && e.target !== anchor && !anchor?.contains(e.target)) close(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && box && !box.hidden) { close(); e.stopPropagation(); } }, true);
addEventListener('resize', () => { if (box && !box.hidden) place(); });

window.Emoji = { pick, close };
})();
