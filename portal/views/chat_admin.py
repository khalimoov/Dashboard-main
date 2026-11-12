"""«Администрирование → Переписка» (/admin/chat): контроль над чатом для администратора портала.

Все переписки — группы и личные; любую можно открыть, удалить сообщение, очистить переписку целиком или удалить её
вместе с участниками. Ничего не пропадает бесследно: всё удалённое (кем угодно — автором, администратором группы,
администратором портала) и прежние тексты исправленных сообщений хранятся в архиве (chat.archive, вкладка «Архив»),
файлы удалённых сообщений — на диске обычный срок хранения файлов чата. Действия администратора — ещё и в «Журналах».

Только для главного администратора портала (users.is_owner). Маршруты — в blueprint admin (общее меню
администрирования слева); данные чата — portal/chat/store.py.
"""
import os
from datetime import datetime, timedelta, timezone

from flask import Response, abort, current_app, flash, redirect, render_template, request, send_file, url_for

from .. import audit
from ..auth import current_user, owner_required
from ..chat import store
from ..db import get_db as core_db
from .admin import bp

HOW = {"author": "удалил автор", "group": "удалил администратор группы", "admin": "удалил администратор портала",
       "group_deleted": "удалена группа", "conv_deleted": "администратор удалил переписку",
       "conv_cleared": "администратор очистил переписку", "edited": "исправлено"}
PAGE = 200          # сообщений на странице переписки
ARCH_PAGE = 100     # записей на странице архива


def _cfg():
    return current_app.config["IT_CONFIG"]


def _names():
    return {r["id"]: r["name"] for r in core_db().all("SELECT id, name FROM users")}


def _short(n):
    p = (n or "").split()
    return f"{p[0]} {''.join(w[0] + '.' for w in p[1:])}" if len(p) > 1 else (n or "")


def _conv_name(kind, title, people, names, everyone=False):
    if kind == "channel":
        return title or "Группа без названия"
    who = [_short(names.get(u, f"удалённый пользователь №{u}")) for u in (people or [])]
    return " — ".join(who) or "Личная переписка"


# ---------------------------------------------------------------- список переписок и архив

@bp.route("/chat")
@owner_required
def chat_list():
    tab = "archive" if request.args.get("tab") == "archive" else "convs"
    q = " ".join(request.args.get("q", "").split())
    names = _names()
    db = store.get_db()
    if tab == "convs":
        kind = request.args.get("kind") if request.args.get("kind") in ("channel", "dm") else ""
        rows = db.all(
            "SELECT c.id, c.kind, c.title, c.everyone, c.created_at, c.last_at, "
            "(SELECT count(*) FROM messages x WHERE x.conv_id = c.id AND x.deleted_at IS NULL) AS n_msgs, "
            "(SELECT count(*) FROM messages x WHERE x.conv_id = c.id AND x.deleted_at IS NOT NULL) AS n_del, "
            "coalesce((SELECT array_agg(m.user_id ORDER BY m.user_id) FROM members m WHERE m.conv_id = c.id), '{}') AS people "
            "FROM convs c WHERE (c.kind = 'channel' OR c.last_msg_id IS NOT NULL) "
            "ORDER BY c.last_at DESC NULLS LAST, c.id DESC")
        items = []
        ql = q.lower()
        for r in rows:
            if kind and r["kind"] != kind:
                continue
            name = _conv_name(r["kind"], r["title"], r["people"], names)
            who = " ".join(names.get(u, "") for u in r["people"])
            if ql and ql not in name.lower() and ql not in who.lower():
                continue
            items.append(dict(r, name=name, n_people=len(r["people"])))
        return render_template("chat_admin.html", tab=tab, q=q, kind=kind, items=items,
                               n_arch=db.value("SELECT count(*) FROM archive"))

    # архив
    how = request.args.get("how") if request.args.get("how") in ("deleted", "edited") else ""
    days = request.args.get("days", 30, type=int)
    cid = request.args.get("conv", type=int)
    page = max(1, request.args.get("page", 1, type=int))
    where, params = ["true"], {}
    if how == "deleted":
        where.append("a.how <> 'edited'")
    elif how == "edited":
        where.append("a.how = 'edited'")
    if days > 0:
        where.append("a.done_at > :since")
        params["since"] = datetime.now(timezone.utc) - timedelta(days=days)
    if cid:
        where.append("a.conv_id = :cid")
        params["cid"] = cid
    if q:
        ql = q.lower()
        ids = [i for i, n in names.items() if ql in (n or "").lower()]
        where.append("(a.body ILIKE :q OR a.conv_title ILIKE :q OR a.author_id = ANY(CAST(:ids AS bigint[])) "
                     "OR a.done_by = ANY(CAST(:ids AS bigint[])) OR a.people && CAST(:ids AS bigint[]))")
        params.update(q=f"%{q}%", ids=ids)
    w = " AND ".join(where)
    total = db.value(f"SELECT count(*) FROM archive a WHERE {w}", **params)
    rows = db.all(f"SELECT a.* FROM archive a WHERE {w} ORDER BY a.done_at DESC, a.id DESC LIMIT :l OFFSET :o",
                  l=ARCH_PAGE, o=(page - 1) * ARCH_PAGE, **params)
    files = _arch_files(db, [r["id"] for r in rows])
    live = {r["id"] for r in db.all("SELECT id FROM convs WHERE id = ANY(CAST(:ids AS bigint[]))",
                                    ids=list({r["conv_id"] for r in rows if r["conv_id"]}))}
    items = [dict(r, conv=_conv_name(r["conv_kind"], r["conv_title"], r["people"], names), conv_live=r["conv_id"] in live,
                  author=names.get(r["author_id"], "—"), by=names.get(r["done_by"], "—"), how_text=HOW[r["how"]],
                  files=files.get(r["id"], [])) for r in rows]
    conv_name = None
    if cid:
        c = db.one("SELECT kind, title, coalesce((SELECT array_agg(user_id ORDER BY user_id) FROM members "
                   "WHERE conv_id = convs.id), '{}') AS people FROM convs WHERE id = :c", c=cid)
        conv_name = _conv_name(c["kind"], c["title"], c["people"], names) if c else (items[0]["conv"] if items else f"№{cid}")
    pages = max(1, (total + ARCH_PAGE - 1) // ARCH_PAGE)
    return render_template("chat_admin.html", tab=tab, q=q, how=how, days=days, cid=cid, conv_name=conv_name,
                           items=items, total=total, page=page, pages=pages,
                           n_arch=db.value("SELECT count(*) FROM archive"))


def _arch_files(db, ids):
    out = {}
    if ids:
        for f in db.all("SELECT id, archive_id, name, size, image, removed_at FROM archive_files "
                        "WHERE archive_id = ANY(CAST(:ids AS bigint[])) ORDER BY id", ids=ids):
            out.setdefault(f["archive_id"], []).append(f)
    return out


# ---------------------------------------------------------------- одна переписка

@bp.route("/chat/<int:cid>")
@owner_required
def chat_conv(cid):
    db = store.get_db()
    c = db.one("SELECT c.*, coalesce((SELECT array_agg(m.user_id ORDER BY m.user_id) FROM members m "
               "WHERE m.conv_id = c.id), '{}') AS people FROM convs c WHERE c.id = :c", c=cid)
    if not c:
        flash("Такой переписки уже нет — удалённые сообщения смотрите в архиве", "error")
        return redirect(url_for("admin.chat_list", tab="archive", conv=cid, days=0))
    names = _names()
    before = request.args.get("before", type=int)
    extra = dict(b=before) if before else {}
    msgs = db.all("SELECT x.id, x.user_id, x.body, x.reply_to, x.created_at, x.edited_at, x.deleted_at FROM messages x "
                  "WHERE x.conv_id = :c" + (" AND x.id < :b" if before else "") + " ORDER BY x.id DESC LIMIT :l",
                  c=cid, l=PAGE + 1, **extra)
    more = len(msgs) > PAGE
    msgs = list(reversed(msgs[:PAGE]))
    ids = [m["id"] for m in msgs]
    files, arch = {}, {}
    if ids:
        for f in db.all("SELECT id, message_id, name, size, image, removed_at FROM files "
                        "WHERE message_id = ANY(CAST(:ids AS bigint[])) ORDER BY id", ids=ids):
            files.setdefault(f["message_id"], []).append(f)
        arows = db.all("SELECT * FROM archive WHERE conv_id = :c AND msg_id = ANY(CAST(:ids AS bigint[])) "
                       "ORDER BY id", c=cid, ids=ids)
        afiles = _arch_files(db, [a["id"] for a in arows])
        for a in arows:
            arch.setdefault(a["msg_id"], []).append(dict(a, by=names.get(a["done_by"], "—"), how_text=HOW[a["how"]],
                                                         files=afiles.get(a["id"], [])))
    roles = {r["user_id"]: r["role"] for r in db.all("SELECT user_id, role FROM members WHERE conv_id = :c", c=cid)}
    items = []
    for m in msgs:
        hist = arch.get(m["id"], [])
        gone = next((a for a in hist if a["how"] != "edited"), None)
        items.append(dict(m, author=names.get(m["user_id"], "удалённый пользователь"),
                          files=files.get(m["id"], []), edits=[a for a in hist if a["how"] == "edited"], gone=gone))
    people = sorted(({"id": u, "name": names.get(u, f"№{u}"), "role": roles.get(u, "member")} for u in c["people"]),
                    key=lambda p: ({"owner": 0, "admin": 1}.get(p["role"], 2), p["name"]))
    return render_template("chat_admin_conv.html", c=c, name=_conv_name(c["kind"], c["title"], c["people"], names),
                           items=items, more=more, first=ids[0] if ids else None, people=people,
                           n_arch=db.value("SELECT count(*) FROM archive WHERE conv_id = :c", c=cid))


# ---------------------------------------------------------------- удаление

def _back(cid):
    """Назад на ту же страницу переписки (с прокруткой к сообщению) — только в пределах /admin/chat/."""
    b = request.form.get("back") or ""
    return redirect(b if b.startswith(f"/admin/chat/{cid}") and "//" not in b else url_for("admin.chat_conv", cid=cid))


@bp.route("/chat/msg/<int:mid>/delete", methods=["POST"])
@owner_required
def chat_msg_delete(mid):
    db = store.get_db()
    m = db.one("SELECT * FROM messages WHERE id = :id", id=mid)
    if not m:
        abort(404)
    if not m["deleted_at"]:
        c = db.one("SELECT kind, title, coalesce((SELECT array_agg(user_id ORDER BY user_id) FROM members "
                   "WHERE conv_id = convs.id), '{}') AS people FROM convs WHERE id = :c", c=m["conv_id"])
        names = _names()
        store.delete(db, _cfg(), m, current_user()["id"], "admin")
        text = (m["body"] or "").replace("\n", " ")
        audit.log(core_db(), "chat", "администратор удалил сообщение", _conv_name(c["kind"], c["title"], c["people"], names),
                  f"автор: {names.get(m['user_id'], '—')}; текст: {text[:200]}{'…' if len(text) > 200 else ''} "
                  f"(сохранено в архиве переписки)")
        flash("Сообщение удалено — его текст сохранён в архиве", "ok")
    return _back(m["conv_id"])


@bp.route("/chat/<int:cid>/clear", methods=["POST"])
@owner_required
def chat_clear(cid):
    db = store.get_db()
    c = db.one("SELECT kind, title, coalesce((SELECT array_agg(user_id ORDER BY user_id) FROM members "
               "WHERE conv_id = convs.id), '{}') AS people FROM convs WHERE id = :c", c=cid)
    if not c:
        abort(404)
    k = store.clear_conv(db, cid, current_user()["id"])
    audit.log(core_db(), "chat", "администратор очистил переписку", _conv_name(c["kind"], c["title"], c["people"], _names()),
              f"удалено сообщений: {k} (сохранены в архиве переписки)")
    flash(f"Удалено сообщений: {k}. Всё сохранено в архиве", "ok")
    return redirect(url_for("admin.chat_conv", cid=cid))


@bp.route("/chat/<int:cid>/delete", methods=["POST"])
@owner_required
def chat_delete(cid):
    db = store.get_db()
    c = db.one("SELECT kind, title, coalesce((SELECT array_agg(user_id ORDER BY user_id) FROM members "
               "WHERE conv_id = convs.id), '{}') AS people FROM convs WHERE id = :c", c=cid)
    if not c:
        abort(404)
    name = _conv_name(c["kind"], c["title"], c["people"], _names())
    k = store.delete_channel(db, _cfg(), cid, current_user()["id"],
                             "group_deleted" if c["kind"] == "channel" else "conv_deleted")
    audit.log(core_db(), "chat", "администратор удалил группу" if c["kind"] == "channel" else "администратор удалил переписку",
              name, f"сообщений: {k} (сохранены в архиве переписки); участников: {len(c['people'])}")
    flash(f"{'Группа' if c['kind'] == 'channel' else 'Переписка'} «{name}» удалена. Сообщения ({k}) сохранены в архиве", "ok")
    return redirect(url_for("admin.chat_list"))


# ---------------------------------------------------------------- файлы (любой переписки и из архива)

def _send(token, name, image, inline):
    path = store.file_path(_cfg(), token)
    if not os.path.exists(path):
        return Response("Файл уже удалён с диска (истёк срок хранения файлов чата)", 410, mimetype="text/plain")
    resp = send_file(path, mimetype="application/octet-stream" if not (image and inline) else None,
                     as_attachment=not (image and inline), download_name=name, conditional=True)
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    resp.headers["Cache-Control"] = "private, no-store"
    return resp


@bp.route("/chat/file/<int:fid>")
@owner_required
def chat_file(fid):
    f = store.get_db().one("SELECT token, name, image FROM files WHERE id = :id", id=fid)
    if not f:
        abort(404)
    return _send(f["token"], f["name"], f["image"], request.args.get("view") == "1")


@bp.route("/chat/afile/<int:afid>")
@owner_required
def chat_afile(afid):
    f = store.get_db().one("SELECT token, name, image FROM archive_files WHERE id = :id", id=afid)
    if not f:
        abort(404)
    return _send(f["token"], f["name"], f["image"], request.args.get("view") == "1")
