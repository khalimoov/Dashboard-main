"""База знаний — /kb/: инструкции для пользователей и внутренние записки ИТ-отдела. Логика — portal/kb,
разметка статей — portal/kb/md.py.

Читают все вошедшие (разделы «только для ИТ» — те, кто пишет); пишут администраторы портала и «Пишет в базу знаний».
Картинки и файлы загружаются сразу из редактора (вставка скриншота Ctrl+V, перетаскивание) и вставляются в текст
разметкой ![](/kb/f/<id>); при сохранении статьи — привязываются к ней. Каждое сохранение — редакция в «Истории».
"""
from flask import Blueprint, Response, abort, flash, jsonify, redirect, render_template, request, url_for
from markupsafe import Markup, escape

from .. import audit, kb, shell
from ..auth import current_user, login_required
from ..db import get_db as core_db
from ..kb import md

bp = Blueprint("kb", __name__, url_prefix="/kb")

MAX_TITLE = 200
MAX_BODY = 200_000
MAX_TAGS = 300

shell.register_tab("kb", "База знаний", "/kb/", "/static/kb.svg", lambda u: bool(u))


@bp.teardown_app_request
def _release(exc=None):
    kb.release_db(exc)


def _clean(s, n):
    s = (s or "").replace("\r\n", "\n").replace("\r", "\n")
    s = "".join(ch for ch in s if ch in "\n\t" or ch >= " ")
    return s.strip()[:n]


def _people(ids):
    """{id: dict(id, name, pos, av, i)} — авторы и правщики из пользователей портала."""
    from ..profile import initials
    ids = [i for i in set(ids) if i]
    if not ids:
        return {}
    return {r["id"]: dict(id=r["id"], name=r["name"], pos=r["position"] or "", av=r["avatar_v"] or 0,
                          i=initials(r["name"]))
            for r in core_db().all("SELECT id, name, position, avatar_v FROM users WHERE id = ANY(:ids)", ids=ids)}


def highlight(s):
    """Кусок текста из поиска: \\x01…\\x02 -> <mark>…</mark>, остальное экранировано."""
    out, open_ = [], False
    for ch in str(s or ""):
        if ch == "\x01" and not open_:
            out.append("<mark>")
            open_ = True
        elif ch == "\x02" and open_:
            out.append("</mark>")
            open_ = False
        elif ch not in "\x01\x02":
            out.append(str(escape(ch)))
    if open_:
        out.append("</mark>")
    return Markup("".join(out))


def _page(tpl, **kw):
    u = current_user()
    db = kb.get_db()
    secs = kb.sections(db, u)
    return render_template(tpl, active_app="kb", sections=secs, can_edit=kb.can_edit(u), can_it=kb.can_it(u),
                           hl=highlight, when=_when, **kw)


def _when(v):
    from .news import when
    return when(v)


def _need_edit():
    if not kb.can_edit(current_user()):
        abort(403, "Писать в базу знаний могут администраторы портала и те, кому это разрешено в карточке пользователя")


def _article(aid):
    a = kb.article(kb.get_db(), aid, current_user())
    if not a:
        abort(404)
    return a


# ================================================================ чтение

@bp.route("/")
@login_required
def index():
    u = current_user()
    db = kb.get_db()
    q = " ".join(request.args.get("q", "").split())[:200]
    sid = request.args.get("s", type=int)
    secs = kb.sections(db, u)
    sec = next((s for s in secs if s["id"] == sid), None) if sid else None
    if sid and not sec:
        abort(404)
    it = kb.can_it(u)
    if q:
        found = kb.search(db, u, q, limit=50, section=sec["id"] if sec else None)
        return _page("kb.html", mode="search", q=q, sec=sec, found=found)
    if sec:
        rows = db.all("SELECT id, title, body, tags, pinned, updated_at, views FROM articles WHERE section_id = :s "
                      "ORDER BY pinned DESC, lower(title)", s=sec["id"])
        for r in rows:
            r["snip"] = md.plain(r["body"], 180)
        return _page("kb.html", mode="section", q="", sec=sec, rows=rows)
    vis = "(:it OR NOT s.it_only)"
    cols = ("SELECT a.id, a.title, a.updated_at, a.views, a.pinned, a.section_id, s.name AS section, s.color "
            "FROM articles a JOIN sections s ON s.id = a.section_id WHERE " + vis)
    recent = db.all(cols + " ORDER BY a.updated_at DESC LIMIT 8", it=it)
    popular = db.all(cols + " AND a.views > 0 ORDER BY a.views DESC LIMIT 8", it=it)
    pinned = db.all(cols + " AND a.pinned ORDER BY a.updated_at DESC LIMIT 6", it=it)
    tops = {}
    for r in db.all("SELECT id, title, section_id, pinned FROM (SELECT a.id, a.title, a.section_id, a.pinned, "
                    "row_number() OVER (PARTITION BY a.section_id ORDER BY a.pinned DESC, a.views DESC, lower(a.title)) AS k "
                    "FROM articles a) t WHERE k <= 6"):
        tops.setdefault(r["section_id"], []).append(r)
    total = sum(s["n"] for s in secs)
    return _page("kb.html", mode="home", q="", sec=None, recent=recent, popular=popular, pinned=pinned, tops=tops,
                 total=total)


@bp.route("/<int:aid>")
@login_required
def show(aid):
    a = _article(aid)
    db = kb.get_db()
    db.run("UPDATE articles SET views = views + 1 WHERE id = :id", id=aid)
    html, toc = md.render(a["body"])
    who = _people([a["author_id"], a["updated_by"]])
    nver = db.value("SELECT count(*) FROM versions WHERE article_id = :id", id=aid)
    files = db.all("SELECT id, name, size, w FROM files WHERE article_id = :id ORDER BY id", id=aid)
    used = md.file_ids(a["body"])
    docs = [dict(f, size=_size(f["size"])) for f in files if f["w"] is None and f["id"] not in used]
    return _page("kb_article.html", a=a, html=html, toc=[t for t in toc if t[0] <= 3], author=who.get(a["author_id"]),
                 editor=who.get(a["updated_by"]), nver=nver, docs=docs, sec={"id": a["section_id"]})


def _size(n):
    from .news import size_text
    return size_text(n)


@bp.route("/f/<int:fid>")
def file(fid):
    """Файл статьи: картинка — для показа (?full=1 — исходная), остальное — скачать."""
    u = current_user()
    if not u:
        return Response("Нужно войти в портал", 401, mimetype="text/plain")
    db = kb.get_db()
    f = db.one("SELECT f.id, f.name, f.mime, f.w, f.article_id, f.uploader_id, s.it_only FROM files f "
               "LEFT JOIN articles a ON a.id = f.article_id LEFT JOIN sections s ON s.id = a.section_id "
               "WHERE f.id = :id", id=fid)
    if not f or (f["article_id"] is None and f["uploader_id"] != u["id"] and not kb.can_edit(u)) \
            or (f["it_only"] and not kb.can_it(u)):
        return Response("Нет такого файла", 404, mimetype="text/plain")
    full = request.args.get("full") == "1"
    img = f["w"] is not None
    col = "data" if (full or not img) else "coalesce(view, data)"
    d = db.one(f"SELECT {col} AS data, view IS NOT NULL AS has_view FROM file_data WHERE file_id = :id", id=fid)
    if not d:
        return Response("Нет такого файла", 404, mimetype="text/plain")
    if img:
        mime = f["mime"] if (full or not d["has_view"]) else ("image/png" if f["mime"] == "image/png" else "image/jpeg")
        resp = Response(bytes(d["data"]), mimetype=mime)
        if full and request.args.get("dl"):
            _attach(resp, f["name"])
    else:
        resp = Response(bytes(d["data"]), mimetype="application/octet-stream")
        _attach(resp, f["name"])
    resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"  # у файла свой постоянный id
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return resp


def _attach(resp, name):
    from urllib.parse import quote
    ascii_name = name.encode("ascii", "replace").decode().replace('"', "_")
    resp.headers["Content-Disposition"] = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(name)}"


# ================================================================ правка

@bp.route("/new", methods=["GET", "POST"])
@bp.route("/<int:aid>/edit", methods=["GET", "POST"])
@login_required
def edit(aid=None):
    _need_edit()
    me = current_user()
    db = kb.get_db()
    old = _article(aid) if aid else None
    secs = kb.sections(db, me)
    if not secs:
        flash("Сначала заведите раздел базы знаний", "error")
        return redirect(url_for("kb.sections_page"))

    def form(a, code=200, conflict=None):
        sel = request.args.get("s", type=int)
        return _page("kb_form.html", a=a, conflict=conflict, max_title=MAX_TITLE, max_tags=MAX_TAGS,
                     sec={"id": (a or {}).get("section_id") or sel}, max_mb=kb.MAX_FILE // 1024 // 1024,
                     default_section=sel if any(s["id"] == sel for s in secs) else secs[0]["id"]), code

    if request.method == "GET":
        return form(dict(old, rev=old["updated_at"].isoformat()) if old else None)

    f = request.form
    title, body, tags = _clean(f.get("title"), MAX_TITLE), _clean(f.get("body"), MAX_BODY), _clean(f.get("tags"), MAX_TAGS)
    tags = ", ".join(t.strip() for t in tags.replace("\n", ",").split(",") if t.strip())
    pinned = bool(f.get("pinned"))
    sid = f.get("section_id", type=int)
    draft = dict(old or {}, id=aid, title=title, body=body, tags=tags, pinned=pinned, section_id=sid,
                 rev=f.get("rev", ""))

    def again(msg):
        flash(msg, "error")
        return form(draft, 400)

    if len(title) < 3:
        return again("Напишите заголовок — хотя бы несколько слов")
    if not any(s["id"] == sid for s in secs):
        return again("Выберите раздел")
    if old and f.get("rev") != old["updated_at"].isoformat() and not f.get("force"):
        by = _people([old["updated_by"]]).get(old["updated_by"])
        flash("Пока вы правили, статью сохранил(а) " + (by["name"] if by else "кто-то другой")
              + f" ({_when(old['updated_at'])}). Сравните с текущей редакцией (откроется в новой вкладке) и сохраните ещё раз — "
              "ваш текст заменит её.", "error")
        draft["rev"] = old["updated_at"].isoformat()
        return form(draft, 409, conflict=True)

    with db.tx():
        if old:
            db.run("UPDATE articles SET title = :t, body = :b, tags = :g, pinned = :p, section_id = :s, "
                   "updated_by = :u, updated_at = now() WHERE id = :id",
                   t=title, b=body, g=tags, p=pinned, s=sid, u=me["id"], id=aid)
        else:
            aid = db.insert("INSERT INTO articles(section_id, title, body, tags, pinned, author_id, updated_by) "
                            "VALUES(:s, :t, :b, :g, :p, :u, :u) RETURNING id", s=sid, t=title, b=body, g=tags, p=pinned,
                            u=me["id"])
        changed = not old or (old["title"], old["body"], old["tags"], old["section_id"]) != (title, body, tags, sid)
        if changed:
            db.run("INSERT INTO versions(article_id, title, body, tags, section_id, by_id) VALUES(:a, :t, :b, :g, :s, :u)",
                   a=aid, t=title, b=body, g=tags, s=sid, u=me["id"])
        kb.attach_files(db, aid, body, me["id"])
    sec_name = next(s["name"] for s in secs if s["id"] == sid)
    audit.log(core_db(), "kb", "Изменена статья" if old else "Добавлена статья", title, f"раздел: {sec_name}")
    flash("Статья сохранена" if old else "Статья добавлена", "ok")
    return redirect(url_for("kb.show", aid=aid))


@bp.route("/<int:aid>/delete", methods=["POST"])
@login_required
def delete(aid):
    _need_edit()
    a = _article(aid)
    db = kb.get_db()
    db.run("DELETE FROM articles WHERE id = :id", id=aid)
    audit.log(core_db(), "kb", "Удалена статья", a["title"], f"раздел: {a['section']}")
    flash("Статья удалена", "ok")
    return redirect(url_for("kb.index", s=a["section_id"]))


@bp.route("/api/upload", methods=["POST"])
@login_required
def upload():
    if not kb.can_edit(current_user()):
        return jsonify(error="Нет прав"), 403
    up = request.files.get("file")
    if not up or not up.filename:
        return jsonify(error="Файл не выбран"), 400
    try:
        f = kb.make_file(up.filename, up.read(kb.MAX_FILE + 1))
    except ValueError as e:
        return jsonify(error=str(e)), 400
    fid = kb.save_file(kb.get_db(), f, current_user()["id"])
    img = f["w"] is not None
    label = f["name"].replace("[", "(").replace("]", ")")
    return jsonify(id=fid, name=f["name"], img=img,
                   md=f"![](/kb/f/{fid})" if img else f"[📎 {label}](/kb/f/{fid})")


@bp.route("/api/preview", methods=["POST"])
@login_required
def preview():
    if not kb.can_edit(current_user()):
        return jsonify(error="Нет прав"), 403
    html, _toc = md.render(_clean((request.get_json(silent=True) or {}).get("body"), MAX_BODY))
    return jsonify(html=str(html))


# ================================================================ история

@bp.route("/<int:aid>/history")
@login_required
def history(aid):
    a = _article(aid)
    rows = kb.get_db().all("SELECT id, title, length(body) AS size, by_id, note, at FROM versions WHERE article_id = :id "
                           "ORDER BY id DESC", id=aid)
    who = _people([r["by_id"] for r in rows])
    for k, r in enumerate(rows):
        r["who"] = who.get(r["by_id"])
        r["delta"] = r["size"] - rows[k + 1]["size"] if k + 1 < len(rows) else None
    return _page("kb_history.html", a=a, rows=rows, sec={"id": a["section_id"]}, v=None)


@bp.route("/<int:aid>/v/<int:vid>")
@login_required
def version(aid, vid):
    a = _article(aid)
    v = kb.get_db().one("SELECT * FROM versions WHERE id = :v AND article_id = :a", v=vid, a=aid)
    if not v:
        abort(404)
    last = kb.get_db().value("SELECT max(id) FROM versions WHERE article_id = :a", a=aid)
    html, _toc = md.render(v["body"])
    v["who"] = _people([v["by_id"]]).get(v["by_id"])
    return _page("kb_history.html", a=a, v=v, html=html, last=last == vid, sec={"id": a["section_id"]})


@bp.route("/<int:aid>/v/<int:vid>/restore", methods=["POST"])
@login_required
def restore(aid, vid):
    _need_edit()
    a = _article(aid)
    db = kb.get_db()
    v = db.one("SELECT * FROM versions WHERE id = :v AND article_id = :a", v=vid, a=aid)
    if not v:
        abort(404)
    me = current_user()
    sid = v["section_id"] if v["section_id"] and db.value("SELECT 1 FROM sections WHERE id = :s", s=v["section_id"]) \
        else a["section_id"]
    note = f"возвращена редакция от {v['at'].astimezone():%d.%m.%Y %H:%M}"
    with db.tx():
        db.run("UPDATE articles SET title = :t, body = :b, tags = :g, section_id = :s, updated_by = :u, updated_at = now() "
               "WHERE id = :id", t=v["title"], b=v["body"], g=v["tags"], s=sid, u=me["id"], id=aid)
        db.run("INSERT INTO versions(article_id, title, body, tags, section_id, by_id, note) "
               "VALUES(:a, :t, :b, :g, :s, :u, :n)", a=aid, t=v["title"], b=v["body"], g=v["tags"], s=sid, u=me["id"],
               n=note)
    audit.log(core_db(), "kb", "Возвращена прежняя редакция статьи", v["title"], note)
    flash("Прежняя редакция возвращена — она стала текущей", "ok")
    return redirect(url_for("kb.show", aid=aid))


# ================================================================ разделы

@bp.route("/sections", methods=["GET", "POST"])
@login_required
def sections_page():
    _need_edit()
    db = kb.get_db()
    if request.method == "POST":
        f = request.form
        act, sid = f.get("act"), f.get("id", type=int)
        name = " ".join(f.get("name", "").split())[:60]
        descr = " ".join(f.get("descr", "").split())[:200]
        it_only = bool(f.get("it_only"))
        color = f.get("color", 0, type=int) % kb.COLORS
        cur = db.one("SELECT * FROM sections WHERE id = :id", id=sid) if sid else None
        if act in ("add", "save"):
            if not name:
                flash("Напишите название раздела", "error")
                return redirect(url_for("kb.sections_page"))
            other = db.value("SELECT id FROM sections WHERE lower(name) = lower(:n)", n=name)
            if other and other != sid:
                flash(f"Раздел «{name}» уже есть", "error")
                return redirect(url_for("kb.sections_page"))
        if act == "add":
            db.run("INSERT INTO sections(name, descr, it_only, color, sort) "
                   "VALUES(:n, :d, :i, :c, coalesce((SELECT max(sort) + 1 FROM sections), 0))",
                   n=name, d=descr, i=it_only, c=color)
            audit.log(core_db(), "kb", "Добавлен раздел базы знаний", name, "только для ИТ" if it_only else "для всех")
            flash(f"Раздел «{name}» добавлен", "ok")
        elif act == "save" and cur:
            db.run("UPDATE sections SET name = :n, descr = :d, it_only = :i, color = :c WHERE id = :id",
                   n=name, d=descr, i=it_only, c=color, id=sid)
            audit.log(core_db(), "kb", "Изменён раздел базы знаний", name, audit.changes(
                dict(name=cur["name"], it=cur["it_only"]), dict(name=name, it=it_only),
                dict(name="Название", it="Только для ИТ")))
            flash("Раздел сохранён", "ok")
        elif act in ("up", "down") and cur:
            rows = db.all("SELECT id FROM sections ORDER BY sort, id")
            ids = [r["id"] for r in rows]
            k = ids.index(sid)
            j = k - 1 if act == "up" else k + 1
            if 0 <= j < len(ids):
                ids[k], ids[j] = ids[j], ids[k]
                with db.tx():
                    for n_, x in enumerate(ids):
                        db.run("UPDATE sections SET sort = :s WHERE id = :id", s=n_, id=x)
        elif act == "delete" and cur:
            if db.value("SELECT 1 FROM articles WHERE section_id = :id LIMIT 1", id=sid):
                flash(f"В разделе «{cur['name']}» есть статьи — перенесите их в другой раздел или удалите", "error")
            else:
                db.run("DELETE FROM sections WHERE id = :id", id=sid)
                audit.log(core_db(), "kb", "Удалён раздел базы знаний", cur["name"])
                flash(f"Раздел «{cur['name']}» удалён", "ok")
        return redirect(url_for("kb.sections_page"))
    return _page("kb_sections.html", sec=None, colors=range(kb.COLORS))

