"""«Файлы» (/files/): все документы портала в одном месте — сканы и файлы заявок, файлы сотрудников (Lotus, E-Xat),
приходные накладные и накладные по передаче «Учёта», вложения новостей и файлы базы знаний.

Каждое приложение отдаёт свои файлы само и по своим правам (как в общем поиске Ctrl+K): «Заявки» —
/zayavki/api/files, «Учёт» — /asset/api/files, портал — /files/api (новости и база знаний). Страница спрашивает их
одновременно и сводит в одну таблицу. Файлов чата здесь нет и не будет: переписку видят только её участники.
"""
from flask import Blueprint, jsonify, render_template, request, url_for

from .. import apps, kb, shell
from ..auth import current_user, login_required
from ..db import get_db

bp = Blueprint("files", __name__, url_prefix="/files")

LIMIT = 500
IMAGE = ("image/jpeg", "image/png", "image/gif", "image/webp", "image/bmp")

shell.register_tab("files", "Файлы", "/files/", "/static/files.svg", lambda u: bool(u))


def _like(q):
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


@bp.route("/")
@login_required
def index():
    u = current_user()
    # источники, открытые человеку: вкладка приложения есть — спрашиваем его
    have = {a.key for a in apps.all_apps() if a.has_access(u["id"])}
    sources = [dict(key="zreq", app="zayavki", title="Заявки", hint="Сканы и файлы заявок"),
               dict(key="zper", app="zayavki", title="Сотрудники", hint="Lotus, ключи E-Xat"),
               dict(key="adoc", app="asset", title="Приходные накладные", hint="Athena"),
               dict(key="axfer", app="asset", title="Передачи", hint="Накладные по передаче"),
               dict(key="news", app="", title="Новости", hint="Вложения новостей"),
               dict(key="kb", app="", title="База знаний", hint="Файлы статей")]
    sources = [s for s in sources if not s["app"] or s["app"] in have]
    feeds = [dict(app=a, url=f"/{a}/api/files") for a in ("zayavki", "asset") if a in have]
    feeds.append(dict(app="portal", url=url_for(".api")))
    return render_template("files.html", active_app="files", sources=sources, feeds=feeds)


@bp.route("/api")
@login_required
def api():
    """Файлы самого портала: вложения новостей и файлы статей базы знаний (разделы «только для ИТ» — тем,
    кто их видит). Ответ — как у приложений: items [{src, name, kind, size, at, who, ctx, ctx_note, ctx_url, open, dl}]."""
    u = current_user()
    q = " ".join(request.args.get("q", "").split())[:100].lower()
    like, items, more = _like(q), [], False
    rows = get_db().all(
        "SELECT f.id, f.name, f.mime, f.size, f.created_at, n.id AS nid, n.title, u.name AS who, "
        "EXISTS (SELECT 1 FROM news_file_data d WHERE d.file_id = f.id AND d.view IS NOT NULL) AS has_view "
        "FROM news_files f JOIN news n ON n.id = f.news_id LEFT JOIN users u ON u.id = n.author_id "
        "WHERE (:q = '' OR lower(f.name) LIKE :like OR lower(n.title) LIKE :like) "
        "ORDER BY f.created_at DESC, f.id DESC LIMIT :n", q=q, like=like, n=LIMIT + 1)
    more = len(rows) > LIMIT
    for f in rows[:LIMIT]:
        items.append(dict(src="news", name=f["name"], kind="Вложение новости", size=f["size"],
                          at=f["created_at"].isoformat(timespec="seconds"), who=f["who"] or "",
                          ctx=f["title"], ctx_note="новость", ctx_url=url_for("news.show", nid=f["nid"]),
                          open=url_for("news.file", fid=f["id"], kind="view") if f["has_view"] else "",
                          dl=url_for("news.file", fid=f["id"])))
    names = {r["id"]: r["name"] for r in get_db().all("SELECT id, name FROM users")}
    rows = kb.get_db().all(
        "SELECT f.id, f.name, f.mime, f.size, f.w, f.created_at, f.uploader_id, a.id AS aid, a.title, s.name AS section "
        "FROM files f JOIN articles a ON a.id = f.article_id JOIN sections s ON s.id = a.section_id "
        "WHERE (:it OR NOT s.it_only) AND (:q = '' OR lower(f.name) LIKE :like OR lower(a.title) LIKE :like) "
        "ORDER BY f.created_at DESC, f.id DESC LIMIT :n", it=kb.can_it(u), q=q, like=like, n=LIMIT + 1)
    more = more or len(rows) > LIMIT
    for f in rows[:LIMIT]:
        img = f["w"] is not None
        items.append(dict(src="kb", name=f["name"], kind="Картинка статьи" if img else "Файл статьи", size=f["size"],
                          at=f["created_at"].isoformat(timespec="seconds"), who=names.get(f["uploader_id"], ""),
                          ctx=f["title"], ctx_note=f["section"], ctx_url=url_for("kb.show", aid=f["aid"]),
                          open=url_for("kb.file", fid=f["id"], full=1) if img else "",
                          dl=url_for("kb.file", fid=f["id"], full=1, dl=1) if img else url_for("kb.file", fid=f["id"])))
    return jsonify(items=items, more=more)
