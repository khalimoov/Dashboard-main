"""База знаний: разделы и статьи-инструкции (своя схема kb, своё подключение — пул kb_pool), поиск, файлы.

Кто что может:
  читать           все вошедшие — разделы для всех; разделы «только для ИТ» (sections.it_only) — те, кто пишет
  писать, править  администраторы портала и те, кому в карточке пользователя дано «Пишет в базу знаний»
                   (core.users.can_kb); они же заводят разделы

Страницы — views/kb.py, разметка статей — md.py. Журнал действий — портала (core.audit_log, область «kb»).
"""
import io
import mimetypes
import os
import re

from flask import current_app, g

from . import md

MAX_FILE = 50 * 1024 * 1024       # одно вложение
VIEW_SIDE = 1600                  # большая картинка показывается уменьшенной до этой стороны
KEEP_SIDE = 2000                  # картинка не больше — показывается как есть (скриншоты не теряют чёткость)
IMAGE_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp", "GIF": "image/gif", "BMP": "image/bmp"}
COLORS = 8


# ================================================================ подключение к схеме kb

def get_db():
    if "kb_db" not in g:
        g.kb_db = current_app.extensions["kb_pool"].get()
    return g.kb_db


def release_db(exc=None):
    db = g.pop("kb_db", None)
    if db is not None:
        from ..db import InterfaceError
        current_app.extensions["kb_pool"].put(db, broken=isinstance(exc, (InterfaceError, OSError)))


# ================================================================ права

def can_edit(u):
    return bool(u and (u.get("is_admin") or u.get("can_kb")))


def can_it(u):
    """Видит разделы «только для ИТ»."""
    return can_edit(u)


def sections(db, u, counts=True):
    """Разделы, видимые пользователю, по порядку; n — статей в разделе."""
    rows = db.all("SELECT s.id, s.name, s.descr, s.it_only, s.color, s.sort, "
                  "(SELECT count(*) FROM articles a WHERE a.section_id = s.id) AS n "
                  "FROM sections s ORDER BY s.sort, s.id")
    return [r for r in rows if can_it(u) or not r["it_only"]]


def article(db, aid, u):
    """Статья, если пользователь её видит, иначе None."""
    r = db.one("SELECT a.*, s.name AS section, s.it_only, s.color FROM articles a JOIN sections s ON s.id = a.section_id "
               "WHERE a.id = :id", id=aid)
    if not r or (r["it_only"] and not can_it(u)):
        return None
    return r


# ================================================================ поиск

_WORD = re.compile(r"[0-9A-Za-zА-Яа-яЁё]+")


def tsquery(q):
    """Строка поиска -> запрос PostgreSQL: каждое слово — по началу («принт» найдёт «принтер»), все слова сразу.
    None — искать нечего."""
    words = _WORD.findall((q or "").lower().replace("ё", "е"))[:8]
    return " & ".join(f"{w}:*" for w in words) or None


def search(db, u, q, limit=30, section=None):
    """Статьи по запросу: самые подходящие первыми. В найденном — кусок текста с выделенными словами (hl):
    \\x01слово\\x02 — шаблон экранирует текст и превращает метки в <mark>."""
    tq = tsquery(q)
    if not tq:
        return []
    it = can_it(u)
    like = "%" + q.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = db.all(
        "SELECT a.id, a.title, a.body, a.tags, a.section_id, a.updated_at, s.name AS section, s.color, "
        "ts_rank(a.tsv, q) + CASE WHEN lower(a.title) LIKE :like THEN 1 ELSE 0 END AS rank, "
        "ts_headline('russian', a.body, q, 'StartSel=\x01, StopSel=\x02, MaxWords=28, MinWords=12, "
        "MaxFragments=2, FragmentDelimiter=\" … \"') AS hl "
        "FROM articles a JOIN sections s ON s.id = a.section_id, to_tsquery('russian', :tq) q "
        "WHERE (a.tsv @@ q OR lower(a.title) LIKE :like) AND (:it OR NOT s.it_only) "
        "AND (CAST(:sec AS bigint) IS NULL OR a.section_id = :sec) "
        "ORDER BY rank DESC, a.updated_at DESC LIMIT :lim", tq=tq, like=like, it=it, sec=section, lim=limit)
    for r in rows:
        r["hl"] = md.plain(r["hl"] or "", 260) if r["hl"] else md.plain(r["body"], 200)
    return rows


# ================================================================ файлы

def file_name(name):
    name = os.path.basename((name or "").replace("\\", "/"))
    name = "".join(ch for ch in name if ch >= " " and ch not in '<>:"/\\|?*').strip(" .")
    return name[-180:] or "файл"


def make_file(name, data):
    """Загруженный файл -> поля files/file_data. Картинка больше KEEP_SIDE — ещё и уменьшенная для показа (view).
    ValueError — пустой или слишком большой."""
    name = file_name(name)
    if not data:
        raise ValueError(f"«{name}» — пустой файл")
    if len(data) > MAX_FILE:
        raise ValueError(f"«{name}» больше {MAX_FILE // 1024 // 1024} МБ")
    f = dict(name=name, mime=mimetypes.guess_type(name)[0] or "application/octet-stream", size=len(data), data=data,
             view=None, w=None, h=None)
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 60_000_000
    try:
        im = Image.open(io.BytesIO(data))
        fmt = im.format
        if fmt not in IMAGE_FORMATS:
            return f
        im.load()
    except Exception:  # noqa: BLE001 — не картинка — просто файл
        return f
    f["mime"] = IMAGE_FORMATS[fmt]
    f["w"], f["h"] = im.size
    turned = fmt == "JPEG" and im.getexif().get(0x0112, 1) not in (0, 1)  # фото с телефона «лежит на боку»
    if fmt in ("PNG", "JPEG", "GIF", "WEBP") and max(im.size) <= KEEP_SIDE and not turned:
        return f  # показывается как есть: скриншот остаётся чётким
    im = ImageOps.exif_transpose(im)
    im.thumbnail((VIEW_SIDE, VIEW_SIDE), Image.LANCZOS)
    out = io.BytesIO()
    if fmt == "PNG" and im.mode in ("RGBA", "LA", "P", "RGB", "L"):  # скриншоты — PNG, чтобы текст остался чётким
        im.save(out, "PNG", optimize=True)
    else:
        if im.mode != "RGB":
            bg = Image.new("RGB", im.size, (255, 255, 255))
            im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        im.save(out, "JPEG", quality=88, optimize=True, progressive=True)
    f["view"] = out.getvalue()
    f["w"], f["h"] = im.size
    return f


def save_file(db, f, uploader_id, article_id=None):
    with db.tx():
        fid = db.insert("INSERT INTO files(article_id, uploader_id, name, mime, size, w, h) "
                        "VALUES(:a, :u, :n, :m, :s, :w, :h) RETURNING id", a=article_id, u=uploader_id, n=f["name"],
                        m=f["mime"], s=f["size"], w=f["w"], h=f["h"])
        db.run("INSERT INTO file_data(file_id, data, view) VALUES(:f, :d, :v)", f=fid, d=f["data"], v=f["view"])
    return fid


def attach_files(db, article_id, body, uploader_id):
    """Файлы, загруженные в редакторе этим человеком и упомянутые в тексте, — к статье. Брошенные загрузки (статью
    так и не сохранили) старше суток — удалить."""
    ids = md.file_ids(body)
    if ids:
        db.run("UPDATE files SET article_id = :a WHERE id = ANY(:ids) AND article_id IS NULL AND uploader_id = :u",
               a=article_id, ids=list(ids), u=uploader_id)
    db.run("DELETE FROM files WHERE article_id IS NULL AND created_at < now() - interval '1 day'")


def is_image(f):
    return f["w"] is not None
