"""Новости портала: последние — на главном экране справа (home.index -> latest), все — /news/.

Разделы (CATEGORIES): «Новости», «Объявления», «Поздравления», «Мероприятия» — фильтр вверху списка, цветная метка
у каждой новости. Список — компактные карточки (обложка слева, начало текста, автор); сама новость — автор с фото,
текст, картинки плиткой (открываются поверх страницы), файлы.

Читают все вошедшие; пишут, правят и удаляют администраторы портала и те, кому в карточке пользователя дано
«Публикует новости» (users.can_news). Текст — обычный: переносы строк сохраняются, адреса http(s):// становятся
ссылками. Вложения — любые файлы (news_files): картинки показываются в новости (первая — обложка, она же значок
в колонке на главном экране), остальное (PDF, Word, Excel, архивы…) — списком «скачать».
"""
import io
import mimetypes
import os
import re
from datetime import datetime, timedelta, timezone

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from markupsafe import Markup, escape

from .. import audit
from ..auth import current_user, login_required
from ..db import get_db

bp = Blueprint("news", __name__, url_prefix="/news")

MAX_TITLE = 200
MAX_BODY = 20000
MAX_FILE = 50 * 1024 * 1024     # одно вложение
MAX_FILES = 20                  # вложений у новости
VIEW_SIDE = 1600                # картинка в новости
THUMB_SIDE = 240                # значок в колонке на главном экране
PER_PAGE = 15
FRESH_DAYS = 3                  # «новое» — опубликовано за последние дни
SNIPPET = 160                   # символов текста в колонке на главном экране
IMAGE_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp", "GIF": "image/gif",
                 "BMP": "image/bmp"}


# раздел: (ключ, как в списке, одна новость). Новый раздел — строкой сюда и цветом в portal.css (.ncat-<ключ>)
CATEGORIES = [
    ("news", "Новости", "Новость"),
    ("announce", "Объявления", "Объявление"),
    ("congrats", "Поздравления", "Поздравление"),
    ("event", "Мероприятия", "Мероприятие"),
]
CAT = {k: dict(key=k, name=n, one=o) for k, n, o in CATEGORIES}
GALLERY_SHOW = 5                # картинок плиткой в новости; остальные — «+N» (все — в просмотре)


def can_edit(u):
    return bool(u and (u.get("is_admin") or u.get("can_news")))


# ---------------------------------------------------------------- текст

_URL = re.compile(r"https?://[^\s<>\"']+[^\s<>\"'.,;:!?)\]]")


def render_body(text):
    """Текст новости -> HTML: всё экранировано, адреса — ссылки, переносы — CSS (white-space: pre-line)."""
    out, pos = [], 0
    for m in _URL.finditer(text or ""):
        out.append(escape(text[pos:m.start()]))
        url = m.group(0)
        out.append(Markup('<a href="{0}" target="_blank" rel="noopener noreferrer">{0}</a>').format(url))
        pos = m.end()
    out.append(escape((text or "")[pos:]))
    return Markup("").join(out)


def snippet(text, n=SNIPPET):
    s = " ".join((text or "").split())
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0].rstrip(",.;:—-") + "…"


_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа", "сентября", "октября",
           "ноября", "декабря")


def when(v):
    """Дата для людей: «сегодня, 14:05», «вчера, 09:30», «12 ноября», «3 марта 2025»."""
    from ..text import LOCAL
    if not v:
        return ""
    v = v.astimezone(LOCAL) if LOCAL else v.astimezone()
    today = datetime.now(v.tzinfo).date()
    if v.date() == today:
        return f"сегодня, {v:%H:%M}"
    if v.date() == today - timedelta(days=1):
        return f"вчера, {v:%H:%M}"
    return f"{v.day} {_MONTHS[v.month - 1]}" + ("" if v.year == today.year else f" {v.year}")


def size_text(n):
    if n < 1024:
        return f"{n} Б"
    if n < 1024 * 1024:
        return f"{n / 1024:.0f} КБ"
    return f"{n / 1024 / 1024:.1f} МБ".replace(".", ",")


def _clean(s, n):
    s = (s or "").replace("\r\n", "\n").replace("\r", "\n")
    s = "".join(ch for ch in s if ch in "\n\t" or ch >= " ")
    return s.strip()[:n]


def _file_name(name):
    name = os.path.basename((name or "").replace("\\", "/"))
    name = "".join(ch for ch in name if ch >= " " and ch not in '<>:"/\\|?*').strip(" .")
    return name[-180:] or "файл"


# ---------------------------------------------------------------- вложения

def _jpeg(im, side):
    from PIL import Image
    im = im.copy()
    im.thumbnail((side, side), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=85, optimize=True, progressive=True)
    return out.getvalue(), im.width, im.height


def make_file(name, data):
    """Загруженный файл -> поля news_files. Картинка (JPG, PNG, WebP, GIF, BMP) — ещё и view/thumb для показа.
    ValueError — файл слишком большой или пустой."""
    name = _file_name(name)
    if not data:
        raise ValueError(f"«{name}» — пустой файл")
    if len(data) > MAX_FILE:
        raise ValueError(f"«{name}» больше {MAX_FILE // 1024 // 1024} МБ — такой файл не прикрепить")
    f = dict(name=name, mime=mimetypes.guess_type(name)[0] or "application/octet-stream", size=len(data), data=data,
             view=None, thumb=None, w=None, h=None)
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 60_000_000  # «бомба» из огромной картинки не развернётся в память
    try:
        im = Image.open(io.BytesIO(data))
        fmt = im.format
        if fmt not in IMAGE_FORMATS:
            return f
        im.load()
    except Exception:  # noqa: BLE001 — не картинка — просто файл
        return f
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    f["view"], f["w"], f["h"] = _jpeg(im, VIEW_SIDE)
    f["thumb"] = _jpeg(im, THUMB_SIDE)[0]
    f["mime"] = IMAGE_FORMATS[fmt]
    return f


_EXT = {"pdf": "pdf", "doc": "doc", "docx": "doc", "rtf": "doc", "odt": "doc", "txt": "txt", "xls": "xls",
        "xlsx": "xls", "csv": "xls", "ods": "xls", "ppt": "ppt", "pptx": "ppt", "zip": "zip", "rar": "zip",
        "7z": "zip", "gz": "zip", "tar": "zip", "exe": "exe", "msi": "exe", "dwg": "dwg", "vsd": "doc",
        "vsdx": "doc", "jpg": "img", "jpeg": "img", "png": "img", "gif": "img", "bmp": "img", "webp": "img",
        "tif": "img", "tiff": "img", "mp4": "vid", "avi": "vid", "mkv": "vid", "mov": "vid", "mp3": "vid"}


def _file_view(r):
    ext = r["name"].rsplit(".", 1)[-1].lower() if "." in r["name"] else ""
    img = r["w"] is not None
    return dict(id=r["id"], name=r["name"], size=size_text(r["size"]), img=img, w=r["w"], h=r["h"],
                ext=ext[:4].upper() or "ФАЙЛ", kind=_EXT.get(ext, "other"),
                url=url_for("news.file", fid=r["id"]),
                view=url_for("news.file", fid=r["id"], kind="view") if img else None,
                thumb=url_for("news.file", fid=r["id"], kind="thumb") if img else None)


def _files(db, ids):
    """Вложения новостей (без самих данных): {news_id: [файл]}."""
    out = {i: [] for i in ids}
    if ids:
        for r in db.all("SELECT id, news_id, name, size, w, h FROM news_files WHERE news_id = ANY(:ids) "
                        "ORDER BY sort, id", ids=list(ids)):
            out[r["news_id"]].append(_file_view(r))
    return out


# ---------------------------------------------------------------- чтение

_COLS = ("SELECT n.id, n.title, n.body, n.pinned, n.category, n.created_at, n.updated_at, "
         "u.id AS author_id, u.name AS author, u.position AS author_pos, u.avatar_v AS author_av, e.name AS editor "
         "FROM news n LEFT JOIN users u ON u.id = n.author_id LEFT JOIN users e ON e.id = n.updated_by ")


def _view(r, files):
    fresh = r["created_at"] and r["created_at"] > datetime.now(timezone.utc) - timedelta(days=FRESH_DAYS)
    edited = r["updated_at"] and r["created_at"] and r["updated_at"] - r["created_at"] > timedelta(minutes=5)
    images = [f for f in files if f["img"]]
    from ..profile import initials
    who = dict(id=r["author_id"], name=r["author"], pos=r["author_pos"] or "", av=r["author_av"] or 0,
               i=initials(r["author"])) if r["author"] else None
    return dict(r, fresh=bool(fresh), edited=bool(edited), snippet=snippet(r["body"]), when=when(r["created_at"]),
                cat=CAT.get(r["category"], CAT["news"]), who=who,
                files=files, cover=images[0] if images else None, images=images, gallery=images[1:],
                docs=[f for f in files if not f["img"]])


def _views(db, rows):
    files = _files(db, [r["id"] for r in rows])
    return [_view(r, files[r["id"]]) for r in rows]


def latest(db, n=5):
    """Для главного экрана: закреплённые и последние."""
    return _views(db, db.all(_COLS + "ORDER BY n.pinned DESC, n.created_at DESC LIMIT :n", n=n))


def _one(db, nid):
    r = db.one(_COLS + "WHERE n.id = :id", id=nid)
    if not r:
        abort(404)
    return r


# ---------------------------------------------------------------- страницы

def _origin():
    """Откуда человек пришёл к новости — туда и ведёт «назад» (а после правки и удаления — тоже туда).
    Со списка «Все новости» ссылки несут ?from=list&p=<страница списка>; без них (главный экран, только что
    опубликованная новость) — «назад» на главную."""
    if request.args.get("from") == "list":
        p = max(1, request.args.get("p", 1, type=int))
        cat = request.args.get("cat") if request.args.get("cat") in CAT else None
        return dict(q={"from": "list", "p": p, **({"cat": cat} if cat else {})},
                    back=url_for("news.index", page=p if p > 1 else None, cat=cat),
                    back_title="Все новости")
    return dict(q={}, back="/", back_title="На главную")


@bp.route("/")
@login_required
def index():
    db = get_db()
    cat = request.args.get("cat") if request.args.get("cat") in CAT else None
    counts = {r["category"]: r["n"] for r in db.all("SELECT category, count(*) AS n FROM news GROUP BY category")}
    all_n = sum(counts.values())
    total = counts.get(cat, 0) if cat else all_n
    page = max(1, request.args.get("page", 1, type=int))
    pages = max(1, (total + PER_PAGE - 1) // PER_PAGE)
    page = min(page, pages)
    where = "WHERE n.category = :c " if cat else ""
    rows = db.all(_COLS + where + "ORDER BY n.pinned DESC, n.created_at DESC LIMIT :l OFFSET :o",
                  c=cat, l=PER_PAGE, o=(page - 1) * PER_PAGE)
    tabs = [dict(key=None, name="Все", n=all_n)] + [dict(CAT[k], n=counts.get(k, 0)) for k, _n, _o in CATEGORIES]
    return render_template("news.html", items=_views(db, rows), page=page, pages=pages, total=total,
                           can_edit=can_edit(current_user()), render_body=render_body, tabs=tabs, cat=cat,
                           q={"from": "list", "p": page, **({"cat": cat} if cat else {})}, back="/",
                           back_title="На главную")


@bp.route("/<int:nid>")
@login_required
def show(nid):
    db = get_db()
    return render_template("news.html", items=_views(db, [_one(db, nid)]), one=True, page=1, pages=1, total=1,
                           can_edit=can_edit(current_user()), render_body=render_body, **_origin())


@bp.route("/f/<int:fid>")
@bp.route("/f/<int:fid>/<kind>")
def file(fid, kind=""):
    """Вложение: без kind — сам файл (скачать), view — картинка для показа, thumb — значок.
    У вложения свой постоянный адрес, поэтому кэшировать можно надолго."""
    if not current_user():
        return Response("Нужно войти в портал", 401, mimetype="text/plain")
    if kind not in ("", "view", "thumb"):
        abort(404)
    col = {"": "data", "view": "view", "thumb": "thumb"}[kind]
    r = get_db().one(f"SELECT f.name, f.mime, d.{col} AS data FROM news_files f JOIN news_file_data d ON d.file_id = f.id "
                     "WHERE f.id = :id", id=fid)
    if not r or r["data"] is None:
        return Response("Нет такого файла", 404, mimetype="text/plain")
    if kind:
        resp = Response(bytes(r["data"]), mimetype="image/jpeg")
    else:
        from urllib.parse import quote
        resp = Response(bytes(r["data"]), mimetype="application/octet-stream")
        ascii_name = r["name"].encode("ascii", "replace").decode().replace('"', "_")
        resp.headers["Content-Disposition"] = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(r['name'])}"
    resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return resp


@bp.route("/new", methods=["GET", "POST"])
@bp.route("/<int:nid>/edit", methods=["GET", "POST"])
@login_required
def edit(nid=None):
    me = current_user()
    if not can_edit(me):
        abort(403, "Новости публикуют администраторы портала и те, кому это разрешено в карточке пользователя")
    db = get_db()
    old = _views(db, [_one(db, nid)])[0] if nid else None

    def form(n, code=200):
        o = _origin()
        cancel = url_for("news.show", nid=nid, **o["q"]) if nid else o["back"]
        return render_template("news_form.html", n=n, max_title=MAX_TITLE, max_body=MAX_BODY, cats=CATEGORIES,
                               cat_default=request.args.get("cat") if request.args.get("cat") in CAT else "news",
                               max_mb=MAX_FILE // 1024 // 1024, max_files=MAX_FILES, cancel=cancel), code

    if request.method == "GET":
        return form(old)

    f = request.form
    title, body, pinned = _clean(f.get("title"), MAX_TITLE), _clean(f.get("body"), MAX_BODY), bool(f.get("pinned"))
    category = f.get("category") if f.get("category") in CAT else "news"
    drop = {int(x) for x in f.getlist("drop") if x.isdigit()}
    keep = [x for x in (old["files"] if old else []) if x["id"] not in drop]

    def again(msg):
        flash(msg + ". Выбранные новые файлы прикрепите заново.", "error")
        n = dict(old or {}, id=nid, title=title, body=body, pinned=pinned, category=category)
        n["files"] = old["files"] if old else []
        n["drop"] = drop
        return form(n, 400)

    if len(title) < 3:
        return again("Напишите заголовок — хотя бы несколько слов")
    ups = [u for u in request.files.getlist("files") if u and u.filename]
    if len(keep) + len(ups) > MAX_FILES:
        return again(f"У новости — не больше {MAX_FILES} вложений")
    new = []
    try:
        for u in ups:
            new.append(make_file(u.filename, u.read(MAX_FILE + 1)))
    except ValueError as e:
        return again(str(e))

    with db.tx():
        if old:
            db.run("UPDATE news SET title = :t, body = :b, pinned = :p, category = :c, updated_at = now(), "
                   "updated_by = :u WHERE id = :id", t=title, b=body, p=pinned, c=category, u=me["id"], id=nid)
        else:
            nid = db.insert("INSERT INTO news(title, body, pinned, category, author_id) VALUES(:t, :b, :p, :c, :a) "
                            "RETURNING id", t=title, b=body, p=pinned, c=category, a=me["id"])
        if drop:
            db.run("DELETE FROM news_files WHERE news_id = :id AND id = ANY(:ids)", id=nid, ids=list(drop))
        sort = db.value("SELECT coalesce(max(sort), 0) FROM news_files WHERE news_id = :id", id=nid)
        for x in new:
            sort += 1
            fid = db.insert("INSERT INTO news_files(news_id, name, mime, size, w, h, sort) "
                            "VALUES(:id, :name, :mime, :size, :w, :h, :s) RETURNING id", id=nid, s=sort, name=x["name"],
                            mime=x["mime"], size=x["size"], w=x["w"], h=x["h"])
            # содержимое — отдельно (news_file_data): в резервную копию оно попадает один раз (portal/backup.py)
            db.run("INSERT INTO news_file_data(file_id, data, view, thumb) VALUES(:f, :d, :v, :t)",
                   f=fid, d=x["data"], v=x["view"], t=x["thumb"])
        changes = [f"раздел: {CAT[category]['name']}"] if not old or old["category"] != category else []
        if new:
            changes.append("прикреплено: " + ", ".join(x["name"] for x in new))
        if old and drop:
            changes.append("удалено: " + ", ".join(x["name"] for x in old["files"] if x["id"] in drop))
        audit.log(db, "news", "Изменена новость" if old else "Опубликована новость", title, "; ".join(changes))
    flash("Новость сохранена" if old else "Новость опубликована", "ok")
    return redirect(url_for("news.show", nid=nid, **_origin()["q"]))


@bp.route("/<int:nid>/delete", methods=["POST"])
@login_required
def delete(nid):
    if not can_edit(current_user()):
        abort(403, "Новости удаляют администраторы портала и те, кому это разрешено")
    db = get_db()
    old = _one(db, nid)
    with db.tx():
        db.run("DELETE FROM news WHERE id = :id", id=nid)
        audit.log(db, "news", "Удалена новость", old["title"])
    flash("Новость удалена", "ok")
    return redirect(_origin()["back"])
