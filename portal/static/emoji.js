/* Смайлики портала: окошко выбора — для статуса («Мой профиль») и сообщений чата.
   Картинки не нужны: смайлики рисует шрифт Windows (Segoe UI Emoji), интернет не требуется.
   Флаги стран Windows сам не рисует (показывает буквы «UZ») — для них в портале свой шрифт static/flags.woff2 (app.css).
   Берём смайлики не новее Emoji 13 — их знает и Windows 10.
   window.Emoji.pick(кнопка, смайлик => …, {multi}) — открыть окошко у кнопки; Esc или щелчок мимо — закрыть.
   multi (чат): после выбора окошко не закрывается — можно набрать несколько смайликов подряд; закроется само,
   если мышь ушла с окошка и кнопки и не вернулась за LEAVE мс (случайно увели — успеете вернуть). */
(() => {
// флаги стран — по двухбуквенным кодам: сначала соседи, потом остальные по алфавиту
const FLAGS = ('UZ RU KZ KG TJ TM AZ BY UA GE AM MD TR CN KR JP IN AE SA US GB DE FR IT ES ' +
  'AD AF AG AI AL AO AQ AR AS AT AU AW AX BA BB BD BE BF BG BH BI BJ BL BM BN BO BR BS BT BW BZ CA CC CD CF CG CH CI CK CL CM CO CR CU CV CW CX CY CZ ' +
  'DJ DK DM DO DZ EC EE EG EH ER ET EU FI FJ FK FM FO GA GD GF GG GH GI GL GM GN GP GQ GR GS GT GU GW GY HK HN HR HT HU ID IE IL IM IO IQ IR IS ' +
  'JE JM JO KE KH KI KM KN KP KW KY LA LB LC LI LK LR LS LT LU LV LY MA MC ME MG MH MK ML MM MN MO MP MQ MR MS MT MU MV MW MX MY MZ ' +
  'NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY QA RE RO RS RW SB SC SD SE SG SH SI SK SL SM SN SO SR SS ST SV SX SY SZ ' +
  'TC TD TF TG TH TK TL TN TO TT TV TW TZ UG UN UY VA VC VE VG VI VN VU WF WS XK YE YT ZA ZM ZW').split(' ');
const flag = cc => String.fromCodePoint(...[...cc].map(ch => 0x1F1E6 + ch.charCodeAt(0) - 65));

const GROUPS = [
  ['Часто', '👍 👌 🙏 😊 😂 🤝 ✅ ❌ ❗ ❓ 🔥 👀 💯 🎉 ❤️ 😉 🤣 😁 😎 🤔 😅 😢 😡 💩 🥳 👏 💪 🙈 🤦 🤷 ☕ 🍵'],
  ['Смайлики', '😀 😃 😄 😁 😆 😅 🤣 😂 🙂 🙃 😉 😊 😇 🥰 😍 🤩 😘 😗 ☺️ 😚 😙 🥲 😋 😛 😜 🤪 😝 🤑 🤗 🤭 🤫 🤔 🤐 🤨 😐 😑 😶 😏 😒 🙄 😬 🤥 ' +
    '😌 😔 😪 🤤 😴 😷 🤒 🤕 🤢 🤮 🤧 🥵 🥶 🥴 😵 🤯 🤠 🥳 🥸 😎 🤓 🧐 😕 😟 🙁 ☹️ 😮 😯 😲 😳 🥺 😦 😧 😨 😰 😥 😢 😭 😱 😖 😣 😞 😓 😩 😫 🥱 ' +
    '😤 😡 😠 🤬 😈 👿 💀 ☠️ 💩 🤡 👹 👺 👻 👽 👾 🤖 🎃 😺 😸 😹 😻 😼 😽 🙀 😿 😾 🙈 🙉 🙊 💋 💌 💘 💝 💖 💗 💓 💞 💕 💟 ❣️ 💔 ❤️ 🧡 💛 💚 💙 💜 🤎 🖤 🤍 ' +
    '💯 💢 💥 💫 💦 💨 🕳️ 💬 🗨️ 🗯️ 💭 💤'],
  ['Люди', '👋 🤚 🖐️ ✋ 🖖 👌 🤌 🤏 ✌️ 🤞 🤟 🤘 🤙 👈 👉 👆 🖕 👇 ☝️ 👍 👎 ✊ 👊 🤛 🤜 👏 🙌 👐 🤲 🤝 🙏 ✍️ 💅 🤳 💪 🦾 🦵 🦶 👂 👃 🧠 🦷 👀 👁️ 👅 👄 ' +
    '👶 🧒 👦 👧 🧑 👱 👨 🧔 👩 🧓 👴 👵 🙍 🙎 🙅 🙆 💁 🙋 🧏 🙇 🤦 🤷 🧑‍⚕️ 🧑‍🎓 🧑‍🏫 🧑‍⚖️ 🧑‍🌾 🧑‍🍳 🧑‍🔧 🧑‍🏭 🧑‍💼 🧑‍🔬 🧑‍💻 🧑‍🎤 🧑‍🎨 🧑‍✈️ 🧑‍🚀 🧑‍🚒 ' +
    '👮 🕵️ 💂 👷 🤴 👸 👳 👲 🧕 🤵 👰 🤰 🤱 👼 🎅 🤶 🦸 🦹 🧙 🧚 🧛 🧜 🧝 🧞 🧟 💆 💇 🚶 🧍 🧎 🏃 💃 🕺 🕴️ 👯 🧖 🧗 🤺 🏇 ⛷️ 🏂 🏌️ 🏄 🚣 🏊 ⛹️ 🏋️ 🚴 🚵 🤸 🤼 🤽 🤾 🤹 🧘 🛀 🛌 ' +
    '👭 👫 👬 💏 💑 👪 🗣️ 👤 👥 👣'],
  ['Животные и природа', '🐶 🐱 🐭 🐹 🐰 🦊 🐻 🐼 🐨 🐯 🦁 🐮 🐷 🐽 🐸 🐵 🙈 🐔 🐧 🐦 🐤 🐣 🐥 🦆 🦅 🦉 🦇 🐺 🐗 🐴 🦄 🐝 🐛 🦋 🐌 🐞 🐜 🦟 🦗 🕷️ 🕸️ 🦂 🐢 🐍 🦎 🦖 🦕 ' +
    '🐙 🦑 🦐 🦞 🦀 🐡 🐠 🐟 🐬 🐳 🐋 🦈 🐊 🐅 🐆 🦓 🦍 🦧 🐘 🦛 🦏 🐪 🐫 🦒 🦘 🐃 🐂 🐄 🐎 🐖 🐏 🐑 🦙 🐐 🦌 🐕 🐩 🦮 🐈 🐓 🦃 🦚 🦜 🦢 🦩 🕊️ 🐇 🦝 🦨 🦡 🦦 🦥 🐁 🐀 🐿️ 🦔 🐾 🐉 🐲 ' +
    '🌵 🎄 🌲 🌳 🌴 🌱 🌿 ☘️ 🍀 🎍 🍃 🍂 🍁 🍄 🌾 💐 🌷 🌹 🥀 🌺 🌸 🌼 🌻 🌞 🌝 🌛 🌜 🌚 🌕 🌖 🌗 🌘 🌑 🌒 🌓 🌔 🌙 🌎 🌍 🌏 🪐 💫 ⭐ 🌟 ✨ ⚡ ☄️ 💥 🔥 🌪️ 🌈 ' +
    '☀️ 🌤️ ⛅ 🌥️ ☁️ 🌦️ 🌧️ ⛈️ 🌩️ 🌨️ ❄️ ☃️ ⛄ 🌬️ 💨 💧 💦 ☔ ☂️ 🌊 🌫️'],
  ['Еда и напитки', '🍏 🍎 🍐 🍊 🍋 🍌 🍉 🍇 🍓 🍈 🍒 🍑 🥭 🍍 🥥 🥝 🍅 🍆 🥑 🥦 🥬 🥒 🌶️ 🌽 🥕 🧄 🧅 🥔 🍠 🥐 🥯 🍞 🥖 🥨 🧀 🥚 🍳 🧈 🥞 🧇 🥓 🥩 🍗 🍖 🌭 🍔 🍟 🍕 ' +
    '🥪 🥙 🧆 🌮 🌯 🥗 🥘 🥫 🍝 🍜 🍲 🍛 🍣 🍱 🥟 🦪 🍤 🍙 🍚 🍘 🍥 🥠 🥮 🍢 🍡 🍧 🍨 🍦 🥧 🧁 🍰 🎂 🍮 🍭 🍬 🍫 🍿 🍩 🍪 🌰 🥜 🍯 ' +
    '🥛 🍼 ☕ 🍵 🧃 🥤 🧋 🍶 🍺 🍻 🥂 🍷 🥃 🍸 🍹 🧉 🍾 🧊 🥄 🍴 🍽️ 🥣 🥡 🥢 🧂'],
  ['Действия', '⚽ 🏀 🏈 ⚾ 🥎 🎾 🏐 🏉 🥏 🎱 🏓 🏸 🏒 🏑 🥍 🏏 🥅 ⛳ 🏹 🎣 🤿 🥊 🥋 🎽 🛹 🛼 🛷 ⛸️ 🥌 🎿 ⛷️ 🏂 🏋️ 🤼 🤸 ⛹️ 🤺 🤾 🏌️ 🏇 🧘 🏄 🏊 🤽 🚣 🧗 🚵 🚴 ' +
    '🏆 🥇 🥈 🥉 🏅 🎖️ 🏵️ 🎗️ 🎫 🎟️ 🎪 🤹 🎭 🎨 🎬 🎤 🎧 🎼 🎹 🥁 🎷 🎺 🎸 🪕 🎻 🎲 ♟️ 🎯 🎳 🎮 🕹️ 🎰 🧩 🧸 🎉 🎊 🎈 🎁 🎀 🎆 🎇 🧨 🎑 🎐 🎏 🎎 🧧 ' +
    '🚶 🏃 💃 🕺 🛀 🛌 🧖 💆 💇 🛒 🛍️ 🎓 📚 💼 🗳️'],
  ['Путешествия и места', '🚗 🚕 🚙 🚌 🚎 🏎️ 🚓 🚑 🚒 🚐 🛻 🚚 🚛 🚜 🦯 🦽 🦼 🛴 🚲 🛵 🏍️ 🛺 🚨 🚔 🚍 🚘 🚖 🚡 🚠 🚟 🚃 🚋 🚞 🚝 🚄 🚅 🚈 🚂 🚆 🚇 🚊 🚉 ' +
    '✈️ 🛫 🛬 🛩️ 💺 🛰️ 🚀 🛸 🚁 🛶 ⛵ 🚤 🛥️ 🛳️ ⛴️ 🚢 ⚓ ⛽ 🚧 🚦 🚥 🚏 🗺️ 🧭 🧳 🌐 🗿 🗽 🗼 🏰 🏯 🏟️ 🎡 🎢 🎠 ⛲ ⛱️ 🏖️ 🏝️ 🏜️ 🌋 ⛰️ 🏔️ 🗻 🏕️ ⛺ ' +
    '🏠 🏡 🏘️ 🏚️ 🏗️ 🏭 🏢 🏬 🏣 🏤 🏥 🏦 🏨 🏪 🏫 🏩 💒 🏛️ ⛪ 🕌 🕍 🛕 🕋 ⛩️ 🛤️ 🛣️ 🗾 🏞️ 🌅 🌄 🌠 🌇 🌆 🏙️ 🌃 🌌 🌉 🌁'],
  ['Работа', '💻 🖥️ ⌨️ 🖱️ 🖨️ 📱 ☎️ 📞 📠 🔌 🔋 💾 💿 📀 🗄️ 📁 📂 📄 📃 📑 📊 📈 📉 📅 🗓️ 📌 📍 📎 🖇️ ✏️ 🖊️ 📝 🔧 🔨 🛠️ ⚙️ 🔩 🧰 🔒 🔓 🔑 📦 🚚 🏭 🏢 ⚡ 🔥 💡 🧯 ⏳ ⏰ ⏱️ 🧾 💼 📧 📨 📬 🖧'],
  ['Объекты', '⌚ 📱 📲 💻 ⌨️ 🖥️ 🖨️ 🖱️ 🖲️ 🗜️ 💽 💾 💿 📀 📼 📷 📸 📹 🎥 📽️ 🎞️ 📞 ☎️ 📟 📠 📺 📻 🎙️ 🎚️ 🎛️ 🧭 ⏱️ ⏲️ ⏰ 🕰️ ⌛ ⏳ 📡 🔋 🔌 💡 🔦 🕯️ 🪔 🧯 🛢️ ' +
    '💸 💵 💴 💶 💷 💰 💳 💎 ⚖️ 🧰 🔧 🔨 ⚒️ 🛠️ ⛏️ 🔩 ⚙️ 🧱 ⛓️ 🧲 🔫 💣 🧨 🪓 🔪 🗡️ ⚔️ 🛡️ 🚬 ⚰️ ⚱️ 🏺 🔮 📿 🧿 💈 ⚗️ 🔭 🔬 🕳️ 🩹 🩺 💊 💉 🩸 🧬 🦠 🧫 🧪 🌡️ ' +
    '🧹 🧺 🧻 🚽 🚰 🚿 🛁 🧼 🧽 🧴 🛎️ 🔑 🗝️ 🚪 🪑 🛋️ 🛏️ 🧸 🖼️ 🛍️ 🛒 🎁 🎈 🎀 ✉️ 📩 📨 📧 💌 📥 📤 📦 🏷️ 📪 📫 📬 📭 📮 📯 📜 📃 📄 📑 🧾 📊 📈 📉 🗒️ 🗓️ 📆 📅 🗑️ ' +
    '📇 🗃️ 🗳️ 🗄️ 📋 📁 📂 🗂️ 🗞️ 📰 📓 📔 📒 📕 📗 📘 📙 📚 📖 🔖 🧷 🔗 📎 🖇️ 📐 📏 🧮 📌 📍 ✂️ 🖊️ 🖋️ ✒️ 🖌️ 🖍️ 📝 ✏️ 🔍 🔎 🔏 🔐 🔒 🔓 ' +
    '👓 🕶️ 🥽 🥼 🦺 👔 👕 👖 🧣 🧤 🧥 🧦 👗 👘 👙 👚 👛 👜 👝 🎒 👞 👟 🥾 👠 👡 👢 👑 👒 🎩 🎓 🧢 ⛑️ 💄 💍 🌂 ☂️'],
  ['Статус', '🏠 🚗 🚌 🚶 ✈️ 🍽️ ☕ 🍵 🎓 📚 🏖️ 🌴 🤒 🏥 🎧 🔕 🌙 💤 🏃 ⛔ 🚧 📵 🧘 🎂'],
  ['Символы', '✅ ☑️ ✔️ ❌ ❎ ⚠️ ❗ ❕ ❓ ❔ ‼️ ⁉️ 💯 ⭐ 🌟 ✨ 🎉 🎊 🎁 🏆 🥇 ❤️ 🧡 💛 💚 💙 💜 🤎 🖤 🤍 💔 ❣️ 💕 💞 💓 💗 💖 💘 💝 💟 ' +
    '🟢 🟡 🟠 🔴 🟣 🔵 🟤 ⚪ ⚫ 🟥 🟧 🟨 🟩 🟦 🟪 🟫 ⬛ ⬜ 🔶 🔷 🔸 🔹 🔺 🔻 💠 🔘 🔳 🔲 ➕ ➖ ➗ ✖️ ♾️ 💲 💱 ™️ ©️ ®️ 〰️ ➰ ➿ ' +
    '🔄 🔁 🔂 🔀 🔃 🆗 🆕 🆙 🆒 🆓 🆖 🆘 🆚 🆔 🅰️ 🅱️ 🆎 🆑 🅾️ 🅿️ ℹ️ 🔝 🔚 🔙 🔛 🔜 ⬆️ ↗️ ➡️ ↘️ ⬇️ ↙️ ⬅️ ↖️ ↕️ ↔️ ↩️ ↪️ ⤴️ ⤵️ ' +
    '▶️ ⏸️ ⏹️ ⏺️ ⏭️ ⏮️ ⏯️ ⏩ ⏪ ⏫ ⏬ ◀️ 🔼 🔽 #️⃣ *️⃣ 0️⃣ 1️⃣ 2️⃣ 3️⃣ 4️⃣ 5️⃣ 6️⃣ 7️⃣ 8️⃣ 9️⃣ 🔟 🔢 🔤 🔠 🔡 🔣 🎵 🎶 ' +
    '⛔ 🚫 📛 🚷 🚯 🚳 🚱 🔞 📵 🚭 ☢️ ☣️ ♻️ ⚜️ 🔱 🔰 ✳️ ❇️ 🌀 💤 💢 ♨️ 🏧 🚾 ♿ 🚹 🚺 🚻 🚼 🛂 🛃 🛄 🛅 ' +
    '☮️ ✝️ ☪️ 🕉️ ☯️ ☦️ ✡️ 🔯 🕎 🛐 ⚛️ ♈ ♉ ♊ ♋ ♌ ♍ ♎ ♏ ♐ ♑ ♒ ♓ ⛎ 🕐 🕑 🕒 🕓 🕔 🕕 🕖 🕗 🕘 🕙 🕚 🕛'],
  ['Флаги', '🏁 🚩 🎌 🏴 🏳️ 🏳️‍🌈 🏴‍☠️ ' + FLAGS.map(flag).join(' ')],
];
// подсказка у флага — название страны по-русски («Узбекистан»), у остальных — сам смайлик
let names = null;
try { names = new Intl.DisplayNames(['ru'], { type: 'region' }); } catch (e) { /* старый браузер — без названий */ }
const TITLES = new Map(FLAGS.map(cc => [flag(cc), (names && names.of(cc)) || cc]));

const LEAVE = 2500;
let box = null, onPick = null, anchor = null, multi = false, leaveTimer = 0;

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
    if (!t.dataset.e) return;
    const f = onPick;
    if (!multi) close();
    if (f) f(t.dataset.e);
    if (multi && anchor) place();  // поле ввода могло вырасти и сдвинуть кнопку
  });
  box.addEventListener('mouseenter', stay);
  box.addEventListener('mouseleave', away);
  box.addEventListener('mousedown', e => e.preventDefault());  // поле ввода не теряет курсор
}

function show(i) {
  box.querySelectorAll('.em-tabs button').forEach(b => b.classList.toggle('on', +b.dataset.g === i));
  const grid = box.querySelector('.em-grid');
  grid.innerHTML = [...new Set(GROUPS[i][1].split(' ').filter(Boolean))]
    .map(e => `<button type="button" data-e="${e}" title="${TITLES.get(e) || e}">${e}</button>`).join('');
  grid.scrollTop = 0;
}

/* Окошко одной высоты на всех вкладках — вкладки не прыгают, переключать можно, ведя мышь по одной строке.
   Над кнопкой (если сверху места больше) — держится нижним краем, под кнопкой — верхним. Длинная вкладка — прокрутка. */
function place() {
  const r = anchor.getBoundingClientRect(), w = box.offsetWidth, grid = box.querySelector('.em-grid');
  const up = r.top >= innerHeight - r.bottom;
  const room = (up ? r.top : innerHeight - r.bottom) - 16;  // от кнопки до края окна, с отступами 8px
  const tabs = box.querySelector('.em-tabs').offsetHeight;
  grid.style.height = Math.max(80, Math.min(272, room - tabs - 18)) + 'px';
  box.style.left = Math.min(Math.max(8, r.left), innerWidth - w - 8) + 'px';
  if (up) { box.style.top = 'auto'; box.style.bottom = (innerHeight - r.top + 8) + 'px'; }
  else { box.style.bottom = 'auto'; box.style.top = (r.bottom + 8) + 'px'; }
}

// мышь ушла с окошка и кнопки — закрыть через LEAVE мс, если не вернётся
function away(e) {
  if (!multi || !box || box.hidden) return;
  const to = e.relatedTarget;
  if (to && (box.contains(to) || anchor?.contains(to))) return;
  clearTimeout(leaveTimer);
  leaveTimer = setTimeout(close, LEAVE);
}
function stay() { clearTimeout(leaveTimer); }

function close() {
  clearTimeout(leaveTimer);
  if (box) box.hidden = true;
  if (anchor) { anchor.removeEventListener('mouseenter', stay); anchor.removeEventListener('mouseleave', away); }
  onPick = null; anchor = null; multi = false;
}

function pick(btn, fn, opts = {}) {
  if (!box) build();
  if (!box.hidden && anchor === btn) { close(); return; }
  if (!box.hidden) close();
  anchor = btn; onPick = fn; multi = !!opts.multi;
  btn.addEventListener('mouseenter', stay);
  btn.addEventListener('mouseleave', away);
  box.hidden = false;
  show(0);
  place();
}

/* Текст — одни смайлики? Сколько их (для крупного показа в чате, как в Телеграме); 0 — если есть что-то кроме смайликов. */
const EMO = /^(?:\p{Regional_Indicator}{2}|[#*0-9]\uFE0F?\u20E3|\p{Extended_Pictographic}[\p{Emoji_Modifier}\uFE0F\u200D\p{Extended_Pictographic}\u{E0020}-\u{E007F}]*)$/u;
function count(text) {
  const s = String(text || '').replace(/\s+/g, '');
  if (!s || s.length > 64) return 0;
  let parts;
  try { parts = [...new Intl.Segmenter('ru', { granularity: 'grapheme' }).segment(s)].map(x => x.segment); }
  catch (e) { return 0; }  // старый браузер — показываем как обычный текст
  return parts.every(p => EMO.test(p)) ? parts.length : 0;
}

document.addEventListener('mousedown', e => { if (box && !box.hidden && !box.contains(e.target) && e.target !== anchor && !anchor?.contains(e.target)) close(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && box && !box.hidden) { close(); e.stopPropagation(); } }, true);
addEventListener('resize', () => { if (box && !box.hidden) place(); });

window.Emoji = { pick, close, count };
})();
