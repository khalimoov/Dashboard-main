"""Простая разметка текста задач и комментариев — без внешних библиотек, весь текст экранируется.

    **жирный**   `код`   ```блок кода```   - пункт списка   1. нумерованный   > цитата
    ссылки http(s)://…   номера задач SET-42 — ссылки на задачу   @логин — упоминание
"""
import re

from markupsafe import Markup, escape

_URL = re.compile(r"(https?://[^\s<>\"']+[^\s<>\"'.,;:!?)\]])")
_IDENT = re.compile(r"(?<![\w/-])([A-Z][A-Z0-9]{1,5}-\d{1,7})(?![\w-])")
_MENTION = re.compile(r"(?<![\w@./=\"])@([A-Za-z0-9._-]{2,64})")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_CODE = re.compile(r"`([^`\n]+)`")


def mentions(text):
    """Логины, упомянутые через @, в нижнем регистре."""
    return {m.lower().rstrip(".") for m in _MENTION.findall(text or "")}


def _inline(line, base):
    """Одна строка: экранировать, потом ссылки, номера задач, упоминания, жирный, код."""
    parts = re.split(r"(`[^`\n]+`)", line)
    out = []
    for p in parts:
        if p.startswith("`") and p.endswith("`") and len(p) > 1:
            out.append(f"<code>{escape(p[1:-1])}</code>")
            continue
        s = str(escape(p))
        s = _URL.sub(lambda m: f'<a href="{m.group(1)}" target="_blank" rel="noopener noreferrer">{m.group(1)}</a>', s)
        s = _IDENT.sub(lambda m: f'<a class="tk-ref" href="{base}/issue/{m.group(1)}">{m.group(1)}</a>', s)
        s = _MENTION.sub(lambda m: f'<span class="tk-mention">@{m.group(1)}</span>', s)
        s = _BOLD.sub(r"<b>\1</b>", s)
        out.append(s)
    return "".join(out)


def render(text, base="/tasks"):
    """Текст -> безопасный HTML."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    html, para, lst = [], [], None

    def flush_para():
        if para:
            html.append("<p>" + "<br>".join(_inline(x, base) for x in para) + "</p>")
            para.clear()

    def flush_list():
        nonlocal lst
        if lst:
            tag, items = lst
            html.append(f"<{tag}>" + "".join(f"<li>{_inline(x, base)}</li>" for x in items) + f"</{tag}>")
            lst = None

    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.strip().startswith("```"):
            flush_para(), flush_list()
            block = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                block.append(lines[i])
                i += 1
            html.append(f"<pre><code>{escape(chr(10).join(block))}</code></pre>")
            i += 1
            continue
        m_ul = re.match(r"^\s*[-*•]\s+(.*)$", ln)
        m_ol = re.match(r"^\s*\d+[.)]\s+(.*)$", ln)
        if m_ul or m_ol:
            flush_para()
            tag = "ul" if m_ul else "ol"
            if not lst or lst[0] != tag:
                flush_list()
                lst = (tag, [])
            lst[1].append((m_ul or m_ol).group(1))
        elif ln.startswith(">"):
            flush_para(), flush_list()
            html.append(f"<blockquote>{_inline(ln[1:].strip(), base)}</blockquote>")
        elif not ln.strip():
            flush_para(), flush_list()
        else:
            flush_list()
            para.append(ln)
        i += 1
    flush_para(), flush_list()
    return Markup("".join(html))


def plain(text, limit=200):
    t = " ".join((text or "").replace("`", "").replace("**", "").split())
    return t if len(t) <= limit else t[:limit - 1] + "…"
