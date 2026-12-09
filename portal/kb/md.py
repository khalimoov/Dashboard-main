"""Разметка статей базы знаний — упрощённый Markdown, свой (библиотек и интернета на сервере нет).

    # Заголовок   ## Подзаголовок   ### Мелкий       (# в статье — это <h2>: <h1> — название статьи)
    **жирный**   *курсив*   ~~зачёркнутый~~   `код`   [[Ctrl+Alt+Del]] — клавиши
    [текст](https://адрес)   [другая статья](/kb/12)   ![подпись](/kb/f/5) — картинка из статьи
    - пункт      1. шаг      (вложенный список — отступ в 2 пробела)
    > цитата     > [!warning] Внимание — плашка (info, tip, warning, danger)
    ```           блок кода (команды, настройки) — с кнопкой «Скопировать»
    | Таблица | с | шапкой |   и строкой |---|---|---| под шапкой
    ---           линия

Всё, что написал человек, экранируется; теги HTML не проходят. Картинки — только файлы самой базы (/kb/f/<id>),
ссылки — http(s), mailto, адреса внутри портала (/…) и якоря (#…).
"""
import re

from markupsafe import Markup, escape

NOTES = {"info": "Обратите внимание", "tip": "Совет", "warning": "Внимание", "danger": "Осторожно"}
NOTE_ALIASES = {"note": "info", "important": "warning", "caution": "danger", "важно": "warning",
                "совет": "tip", "инфо": "info", "осторожно": "danger"}

_FENCE = re.compile(r"^\s*(```|~~~)(.*)$")
_HEAD = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
_HR = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_ITEM = re.compile(r"^(\s*)([-*+]|\d{1,3}[.)])\s+(.*)$")
_QUOTE = re.compile(r"^\s*>\s?(.*)$")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")
_NOTE = re.compile(r"^\[!(\w+)\]\s*(.*)$", re.I)

_IMG = re.compile(r"!\[([^\]\n]*)\]\(\s*([^)\s]+)\s*\)")
_LINK = re.compile(r"\[([^\]\n]+)\]\(\s*([^)\s]+)\s*\)")
_URL = re.compile(r"(?<![\w/\"'=])https?://[^\s<>\"']+[^\s<>\"'.,;:!?)\]]")
_KBD = re.compile(r"\[\[([^\[\]\n]{1,40})\]\]")
_CODE = re.compile(r"(`+)(.+?)\1", re.S)
_FILE = re.compile(r"^/kb/f/(\d+)$")


def safe_url(url):
    """Адрес ссылки или None, если такой нельзя (javascript:, data:, //чужой.сайт…)."""
    u = url.strip()
    low = u.lower()
    if low.startswith(("http://", "https://", "mailto:")):
        return u
    if u.startswith("#") or (u.startswith("/") and not u.startswith("//") and "\\" not in u):
        return u
    return None


def slug_text(s):
    """Текст заголовка без разметки — для оглавления."""
    s = _IMG.sub(r"\1", s)
    s = _LINK.sub(r"\1", s)
    s = _KBD.sub(r"\1", s)
    return re.sub(r"[*_~`]", "", s).strip()


class _Inline:
    """Строчная разметка. Готовые куски HTML прячутся за метками \\x00N\\x00, чтобы следующие замены
    (жирный, курсив) не испортили адреса и код."""

    def __init__(self):
        self.parts = []

    def _keep(self, html):
        self.parts.append(str(html))
        return f"\x00{len(self.parts) - 1}\x00"

    def emphasis(self, s):
        s = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<b>\1</b>", s)
        s = re.sub(r"__(?=\S)(.+?)(?<=\S)__", r"<b>\1</b>", s)
        s = re.sub(r"(?<![*\w])\*(?=\S)(.+?)(?<=\S)\*(?![*\w])", r"<i>\1</i>", s)
        s = re.sub(r"(?<![_\w])_(?=\S)(.+?)(?<=\S)_(?![_\w])", r"<i>\1</i>", s)
        s = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<s>\1</s>", s)
        return s

    def render(self, text):
        out = []
        pos = 0
        for m in _CODE.finditer(text):  # код — как есть, ничего внутри не трогаем
            out.append(self._plain(text[pos:m.start()]))
            out.append(self._keep(Markup("<code>{}</code>").format(m.group(2).strip(" ") or m.group(2))))
            pos = m.end()
        out.append(self._plain(text[pos:]))
        s = "".join(out)
        return Markup(re.sub(r"\x00(\d+)\x00", lambda m: self.parts[int(m.group(1))], s))

    def _plain(self, text):
        s = str(escape(text))  # дальше работаем с уже экранированным текстом

        def img(m):
            alt, url = m.group(1), _unescape(m.group(2))
            f = _FILE.match(url)
            if not f:  # картинки не из базы не показываем (сервер без интернета, CSP) — только подпись
                return alt
            return self._keep(_image(f.group(1), Markup(alt)))  # alt уже экранирован

        def link(m):
            label, url = m.group(1), safe_url(_unescape(m.group(2)))
            if not url:
                return label
            ext = url.lower().startswith(("http://", "https://"))
            attrs = ' target="_blank" rel="noopener noreferrer"' if ext else ""
            return self._keep(Markup('<a href="{}"{}>').format(url, Markup(attrs)) + Markup(self.emphasis(label))
                              + Markup("</a>"))

        def bare(m):
            url = _unescape(m.group(0))
            return self._keep(Markup('<a href="{0}" target="_blank" rel="noopener noreferrer">{0}</a>').format(url))

        s = _IMG.sub(img, s)
        s = _LINK.sub(link, s)
        s = _URL.sub(bare, s)
        s = _KBD.sub(lambda m: self._keep(_kbd(_unescape(m.group(1)))), s)
        s = self.emphasis(s)
        return s.replace("\n", "<br>")


def _unescape(s):
    return (s.replace("&#34;", '"').replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">")
             .replace("&amp;", "&"))


def _kbd(text):
    keys = [k.strip() for k in text.split("+") if k.strip()]
    return Markup('<span class="kb-keys">') + Markup("+").join(Markup("<kbd>{}</kbd>").format(k) for k in keys) \
        + Markup("</span>")


def _image(fid, alt):
    return Markup('<a class="kb-img" href="/kb/f/{0}?full=1" target="_blank" title="Открыть целиком">'
                  '<img src="/kb/f/{0}" alt="{1}" loading="lazy"></a>').format(fid, alt)


def inline(text):
    return _Inline().render(text)


# ---------------------------------------------------------------- блоки

def render(text):
    """Текст статьи -> (HTML, оглавление [(уровень 2|3, id, текст)])."""
    lines = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ").split("\n")
    toc = []
    html = _blocks(lines, toc)
    return Markup(html), toc


def _blocks(lines, toc, depth=0):
    out = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue

        m = _FENCE.match(line)
        if m:
            mark, buf = m.group(1), []
            i += 1
            while i < n and not lines[i].strip().startswith(mark):
                buf.append(lines[i])
                i += 1
            i += 1  # закрывающая ```
            out.append(Markup('<div class="kb-code"><pre><code>{}</code></pre></div>').format("\n".join(buf)))
            continue

        m = _HEAD.match(line)
        if m and depth == 0:
            level = min(len(m.group(1)) + 1, 5)
            hid = f"h{len(toc) + 1}"
            toc.append((level, hid, slug_text(m.group(2))))
            out.append(Markup('<h{0} id="{1}">{2}</h{0}>').format(level, hid, inline(m.group(2))))
            i += 1
            continue
        if m:  # заголовок внутри цитаты — просто жирная строка
            out.append(Markup("<p><b>{}</b></p>").format(inline(m.group(2))))
            i += 1
            continue

        if _HR.match(line) and not _ITEM.match(line):
            out.append("<hr>")
            i += 1
            continue

        if _QUOTE.match(line):
            buf = []
            while i < n and lines[i].strip() and _QUOTE.match(lines[i]):
                buf.append(_QUOTE.match(lines[i]).group(1))
                i += 1
            out.append(_quote(buf, toc, depth))
            continue

        if line.lstrip().startswith("|") and i + 1 < n and _TABLE_SEP.match(lines[i + 1]):
            buf = [line, lines[i + 1]]
            i += 2
            while i < n and lines[i].lstrip().startswith("|"):
                buf.append(lines[i])
                i += 1
            out.append(_table(buf))
            continue

        if _ITEM.match(line):
            items = []
            while i < n:
                cur = lines[i]
                im = _ITEM.match(cur)
                if im:
                    mark = im.group(2)
                    ordered = mark[0].isdigit()
                    items.append([len(im.group(1)), ordered, int(mark[:-1]) if ordered else 1, im.group(3)])
                    i += 1
                elif cur.strip() and items and (cur.startswith("  ") or not _starts_block(cur)):
                    items[-1][3] += "\n" + cur.strip()  # продолжение пункта
                    i += 1
                elif not cur.strip() and i + 1 < n and _ITEM.match(lines[i + 1]):
                    i += 1  # пустая строка между пунктами — тот же список
                else:
                    break
            out.append(_list(items))
            continue

        buf = []
        while i < n and lines[i].strip() and not (buf and _starts_block(lines[i])):
            buf.append(lines[i].strip())
            i += 1
        if len(buf) == 1 and _IMG.fullmatch(buf[0]):  # картинка одна в абзаце — с подписью
            im = _IMG.fullmatch(buf[0])
            f = _FILE.match(im.group(2))
            if f:
                cap = Markup("<figcaption>{}</figcaption>").format(im.group(1)) if im.group(1).strip() else ""
                out.append(Markup('<figure class="kb-fig">{}{}</figure>').format(_image(f.group(1), im.group(1)), cap))
                continue
        out.append(Markup("<p>{}</p>").format(inline("\n".join(buf))))
    return Markup("\n").join(Markup(x) for x in out)


def _starts_block(line):
    return bool(_FENCE.match(line) or _HEAD.match(line) or _QUOTE.match(line) or _ITEM.match(line)
                or _HR.match(line) or line.lstrip().startswith("|"))


def _quote(buf, toc, depth):
    m = _NOTE.match(buf[0].strip()) if buf else None
    if m:
        kind = m.group(1).lower()
        kind = NOTE_ALIASES.get(kind, kind)
        if kind in NOTES:
            title = m.group(2).strip() or NOTES[kind]
            body = _blocks(buf[1:], toc, depth + 1)
            return Markup('<div class="kb-note n-{}"><b class="kb-note-t">{}</b>{}</div>').format(kind, inline(title), body)
    return Markup("<blockquote>{}</blockquote>").format(_blocks(buf, toc, depth + 1))


def _cells(line):
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith("\\|"):
        s = s[:-1]
    return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", s)]


def _table(buf):
    head = _cells(buf[0])
    aligns = []
    for c in _cells(buf[1]):
        c = c.strip()
        aligns.append("center" if c.startswith(":") and c.endswith(":") else "right" if c.endswith(":") else "")
    cols = len(head)

    def row(cells, tag):
        cells = (cells + [""] * cols)[:cols]
        return Markup("<tr>") + Markup("").join(
            Markup('<{0}{1}>{2}</{0}>').format(tag, Markup(f' class="a-{aligns[k]}"') if k < len(aligns) and aligns[k] else "",
                                               inline(c)) for k, c in enumerate(cells)) + Markup("</tr>")
    body = Markup("").join(row(_cells(r), "td") for r in buf[2:])
    return Markup('<div class="kb-table"><table><thead>{}</thead><tbody>{}</tbody></table></div>').format(
        row(head, "th"), body)


def _list(items):
    out, stack = [], []  # stack: (отступ, тег)
    for ind, ordered, start, text in items:
        tag = "ol" if ordered else "ul"
        if not stack or ind > stack[-1][0]:
            attr = f' start="{start}"' if ordered and start != 1 else ""
            out.append(f"<{tag}{attr}>")
            stack.append((ind, tag))
        else:
            while len(stack) > 1 and ind < stack[-1][0]:
                out.append(f"</li></{stack.pop()[1]}>")
            out.append("</li>")
            if stack[-1][1] != tag:
                out.append(f"</{stack.pop()[1]}>")
                out.append(f"<{tag}>")
                stack.append((ind, tag))
        out.append("<li>" + str(inline(text)))
    while stack:
        out.append(f"</li></{stack.pop()[1]}>")
    return Markup("".join(out))


def plain(text, n=200):
    """Начало статьи обычным текстом — для списков и поиска."""
    s = re.sub(r"```.*?```", " ", text or "", flags=re.S)
    s = _IMG.sub("", s)
    s = _LINK.sub(r"\1", s)
    s = _KBD.sub(r"\1", s)
    s = re.sub(r"^\s*(#{1,4}|>|[-*+]|\d{1,3}[.)])\s+", "", s, flags=re.M)
    s = re.sub(r"\[!\w+\]", "", s)
    s = re.sub(r"[*~`|]|__", "", s)
    s = re.sub(r"^\s*-{3,}\s*$", "", s, flags=re.M)
    s = " ".join(s.split())
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0].rstrip(",.;:—-") + "…"


def file_ids(text):
    """id файлов базы, на которые ссылается статья (картинки и ссылки /kb/f/<id>)."""
    return {int(x) for x in re.findall(r"\(\s*/kb/f/(\d+)(?:\?[^)\s]*)?\s*\)", text or "")}
