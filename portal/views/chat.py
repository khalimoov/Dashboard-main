"""Чат — /chat/: страница и API. Писать может каждый, кто входит в портал; каналы заводит администратор портала.

Данные — схема chat (portal/chat/store.py, своё подключение); люди (ФИО, должность, фото, статус) — core.users;
доставка «есть новое» — portal/chat/events.py. Сами сообщения и файлы принимает и отдаёт только этот код:
здесь же проверяется, что человек — участник переписки.
"""
import os
from urllib.parse import urlsplit

from flask import Blueprint, Response, current_app, jsonify, render_template, request, send_file

from .. import audit, profile, shell
from ..auth import current_user, is_owner
from ..chat import store
from ..db import get_db as core_db
from ..security import CSP

bp = Blueprint("chat", __name__, url_prefix="/chat")


def can_use(u):
    return bool(u and not u.get("must_change_password"))


shell.register_tab("chat", "Чат", "/chat/", "/static/chat.svg", can_use)


@bp.teardown_app_request
def _release(exc=None):
    store.release_db(exc)


def _cfg():
    return current_app.config["IT_CONFIG"]


def _err(text, code=400):
    return jsonify(error=text), code


def _me():
    u = current_user()
    return u if can_use(u) else None


def _need_me(fn):
    from functools import wraps

    @wraps(fn)
    def wrapper(*a, **kw):
        if not _me():
            return _err("Нужно войти в портал", 401)
        return fn(*a, **kw)
    return wrapper


def events_url():
    """Куда браузеру подключаться за доставкой: за nginx — тот же сайт, без него — тот же сервер, порт events_port."""
    cfg = _cfg()
    if cfg.chat_events_url:
        return cfg.chat_events_url
    if not cfg.chat_events_port:
        return ""
    if cfg.proxies and request.headers.get("X-Forwarded-For"):
        return store_path()   # пришли через прокси — он же ведёт /chat/events на доставку; по IP:порту — напрямую
    host = urlsplit("//" + request.host).hostname or "localhost"
    if ":" in host:
        host = f"[{host}]"
    return f"{request.scheme}://{host}:{cfg.chat_events_port}{store_path()}"


def store_path():
    from ..chat.events import PATH
    return PATH


def _page_csp(url):
    o = urlsplit(url)
    if o.scheme and o.netloc:
        return CSP.replace("connect-src 'self'", f"connect-src 'self' {o.scheme}://{o.netloc}")
    return CSP


def directory():
    """Все люди портала (и отключённые — их старые сообщения подписаны): id, ФИО, должность, фото, статус."""
    rows = core_db().all("SELECT id, name, position, avatar_v, status_emoji, status_text, status_until, active, "
                         "deleted_at IS NOT NULL AS gone FROM users ORDER BY name")
    return [dict(profile.public(r), off=not r["active"] or r["gone"]) for r in rows]


def _state(u):
    db = store.get_db()
    store.join_everyone(db, u["id"])
    cfg = _cfg()
    from .notify import device_active
    return dict(me=u["id"], admin=bool(u["is_admin"]), owner=is_owner(u), walls=store.walls(db), users=directory(), rev=store.cursor(db), device=device_active(core_db(), u["id"]),
                convs=store.convs(db, u["id"]), events=events_url(), max_mb=cfg.chat_max_mb,
                max_files=store.MAX_FILES, max_body=store.MAX_BODY, days=cfg.chat_files_days)


# ================================================================ страница

@bp.route("/")
def page():
    u = current_user()
    if not u:
        from .. import sso
        from flask import redirect
        return redirect(sso.login_url(sso.back_path(request)))
    if not can_use(u):
        from flask import redirect, url_for
        return redirect(url_for("auth.password"))
    st = _state(u)
    resp = Response(render_template("chat.html", state=st, active_app="chat"))
    resp.headers["Content-Security-Policy"] = _page_csp(st["events"])
    return resp


@bp.route("/api/state")
@_need_me
def api_state():
    return jsonify(_state(_me()))


@bp.route("/api/users")
@_need_me
def api_users():
    return jsonify(users=directory())


@bp.route("/api/unread")
def api_unread():
    """Для шапки портала на любой странице (static/shell.js): счётчик непрочитанного на вкладке «Чат», самое новое
    непрочитанное (звук и уведомление Windows) и адрес доставки (events.py) — чтобы узнавать о новом сразу."""
    u = _me()
    if not u:
        return jsonify(n=0)
    db = store.get_db()
    store.join_everyone(db, u["id"])
    last = store.last_unread(db, u["id"])
    if last:
        who = core_db().value("SELECT name FROM users WHERE id = :id", id=last["user_id"]) or ""
        last = dict(id=last["id"], c=last["conv_id"], k=last["kind"], t=last["title"], a=who,
                    b=(last["body"] or "")[:160], f=last["file"] or "", at=last["created_at"].isoformat())
    from .notify import device_active
    return jsonify(n=store.unread_total(db, u["id"]), last=last, events=events_url(), device=device_active(core_db(), u["id"]))


@bp.route("/api/sync")
@_need_me
def api_sync():
    u = _me()
    db = store.get_db()
    store.join_everyone(db, u["id"])
    from .notify import device_active
    r = store.sync(db, u["id"], request.args.get("rev", 0, type=int), request.args.get("open", type=int),
                   full=bool(request.args.get("full")))
    r["device"] = device_active(core_db(), u["id"])  # программа уведомлений на связи — окно чата не звенит само
    return jsonify(r)


# ================================================================ переписка

def _conv(cid):
    c = store.member(store.get_db(), _me()["id"], cid)
    return c


@bp.route("/api/conv/<int:cid>/history")
@_need_me
def api_history(cid):
    if not _conv(cid):
        return _err("Нет такой переписки", 404)
    msgs, older, newer = store.history(store.get_db(), cid, before=request.args.get("before", type=int),
                                       around=request.args.get("around", type=int),
                                       after=request.args.get("after", type=int))
    return jsonify(msgs=msgs, older=older, newer=newer)


@bp.route("/api/conv/<int:cid>/send", methods=["POST"])
@_need_me
def api_send(cid):
    u, cfg = _me(), _cfg()
    conv = _conv(cid)
    if not conv:
        return _err("Нет такой переписки", 404)
    limit = cfg.chat_max_mb * 1024 * 1024
    if (request.content_length or 0) > limit + 1024 * 1024:
        return _err(f"Слишком много за один раз: можно до {cfg.chat_max_mb} МБ в одном сообщении", 413)
    body = store.body_of(request.form.get("body"))
    ups = [f for f in request.files.getlist("files") if f and f.filename]
    if len(ups) > store.MAX_FILES:
        return _err(f"Не больше {store.MAX_FILES} файлов в одном сообщении")
    if not body and not ups:
        return _err("Пустое сообщение")
    saved = []
    try:
        left = limit
        for f in ups:
            info = store.save_upload(cfg, f, left)
            left -= info["size"]
            saved.append(info)
        mid = store.send(store.get_db(), u["id"], cid, body, request.form.get("reply_to", type=int), saved)
    except ValueError:
        for s in saved:
            store.remove_file(cfg, s["token"])
        return _err(f"Слишком много за один раз: можно до {cfg.chat_max_mb} МБ в одном сообщении", 413)
    except Exception:
        for s in saved:
            store.remove_file(cfg, s["token"])
        raise
    return jsonify(id=mid)


def _msg(mid):
    db = store.get_db()
    m = db.one("SELECT * FROM messages WHERE id = :id", id=mid)
    if not m or not store.member(db, _me()["id"], m["conv_id"]):
        return None
    return m


@bp.route("/api/msg/<int:mid>/edit", methods=["POST"])
@_need_me
def api_edit(mid):
    m = _msg(mid)
    if not m or m["deleted_at"]:
        return _err("Нет такого сообщения", 404)
    if m["user_id"] != _me()["id"]:
        return _err("Исправить можно только своё сообщение", 403)
    body = store.body_of((request.get_json(silent=True) or {}).get("body"))
    has_files = store.get_db().value("SELECT 1 FROM files WHERE message_id = :m LIMIT 1", m=mid)
    if not body and not has_files:
        return _err("Пустое сообщение — удалите его")
    store.edit(store.get_db(), m, body)
    return jsonify(ok=True)


@bp.route("/api/msg/<int:mid>/delete", methods=["POST"])
@_need_me
def api_delete(mid):
    u = _me()
    m = _msg(mid)
    if not m or m["deleted_at"]:
        return _err("Нет такого сообщения", 404)
    conv = store.member(store.get_db(), u["id"], m["conv_id"])
    own = m["user_id"] == u["id"]
    if not own and not store.rights(conv, u["is_admin"])["manage"]:
        return _err("Чужое сообщение может удалить владелец или администратор группы", 403)
    store.delete(store.get_db(), _cfg(), m)
    if not own:
        audit.log(core_db(), "chat", "удалено чужое сообщение", f"группа «{conv['title']}»", f"сообщение №{mid}")
    return jsonify(ok=True)


@bp.route("/api/conv/<int:cid>/read", methods=["POST"])
@_need_me
def api_read(cid):
    conv = _conv(cid)
    if not conv:
        return _err("Нет такой переписки", 404)
    store.mark_read(store.get_db(), _me()["id"], conv, (request.get_json(silent=True) or {}).get("id") or 0)
    return jsonify(ok=True)


@bp.route("/api/dm", methods=["POST"])
@_need_me
def api_dm():
    u = _me()
    other = (request.get_json(silent=True) or {}).get("user")
    try:
        other = int(other)
    except (TypeError, ValueError):
        return _err("Кому писать?")
    if not core_db().value("SELECT 1 FROM users WHERE id = :id AND active AND deleted_at IS NULL", id=other):
        return _err("Этого пользователя нет или он отключён", 404)
    if other == u["id"]:
        return _err("Нельзя написать самому себе")
    return jsonify(id=store.open_dm(store.get_db(), u["id"], other))


@bp.route("/api/search")
@_need_me
def api_search():
    q = " ".join(request.args.get("q", "").split())[:100]
    if len(q) < 2:
        return jsonify(found=[])
    return jsonify(found=store.search(store.get_db(), _me()["id"], q))


# ================================================================ каналы (администратор портала)

def _channel_form():
    f = request.get_json(silent=True) or {}
    title = " ".join(str(f.get("title", "")).split())[:60]
    descr = " ".join(str(f.get("descr", "")).split())[:200]
    try:
        color = int(f.get("color") or 0) % store.COLORS
        people = [int(x) for x in f.get("people") or []][:2000]
    except (TypeError, ValueError):
        return None, "Неверные данные"
    if not title:
        return None, "Назовите группу, например «ОИТ» или «КИПиА»"
    return dict(title=title, descr=descr, color=color, everyone=bool(f.get("everyone")), people=people), None


def _group(cid):
    """Группа, в которой я участник, и мои права в ней — или (None, None)."""
    u = _me()
    c = store.member(store.get_db(), u["id"], cid)
    if not c or c["kind"] != "channel":
        return None, None
    return c, store.rights(c, u["is_admin"])


@bp.route("/api/channels", methods=["POST"])
@bp.route("/api/channels/<int:cid>", methods=["GET", "POST"])
@_need_me
def api_channel(cid=None):
    """Группа: GET — смотреть (участникам), POST без id — создать (любому), POST с id — изменить (владельцу и
    администраторам группы). «Для всех» включает и выключает только администратор портала."""
    db, u = store.get_db(), _me()
    old, r = _group(cid) if cid else (None, None)
    if cid and not old:
        return _err("Нет такой группы", 404)
    if request.method == "GET":
        owner, admins = store.channel_roles(db, cid)
        return jsonify(id=old["id"], title=old["title"], descr=old["descr"], color=old["color"], everyone=old["everyone"],
                       ph=old["photo_v"], people=store.channel_people(db, cid), owner=owner, admins=admins,
                       can=dict(manage=r["manage"], owner=r["owner"], leave=r["role"] != "owner" and not old["everyone"]))
    if old and not r["manage"]:
        return _err("Менять группу может её владелец или администратор", 403)
    form, err = _channel_form()
    if err:
        return _err(err)
    if not u["is_admin"]:
        form["everyone"] = bool(old and old["everyone"])  # «для всех» — только администратор портала
    if old:
        owner, admins = store.channel_roles(db, cid)
        # владельца и администраторов группы убрать может только владелец; владельца — никто
        keep = {owner} if r["owner"] else {owner, *admins}
        form["people"] = list(set(form["people"]) | {x for x in keep if x})
    new = store.save_channel(db, u["id"], cid, **form)
    who = "для всех" if form["everyone"] else f"участников: {len(set(form['people']) | {u['id']})}"
    if old:
        audit.log(core_db(), "chat", "группа изменена", form["title"],
                  audit.changes(dict(t=old["title"], e=old["everyone"]), dict(t=form["title"], e=form["everyone"]),
                                dict(t="Название", e="Для всех")) or who)
    else:
        audit.log(core_db(), "chat", "группа создана", form["title"], who)
    return jsonify(id=new)


@bp.route("/api/channels/<int:cid>/role", methods=["POST"])
@_need_me
def api_channel_role(cid):
    """Назначить или снять администратора группы — только владелец."""
    c, r = _group(cid)
    if not c:
        return _err("Нет такой группы", 404)
    if not r["owner"]:
        return _err("Администраторов назначает владелец группы", 403)
    f = request.get_json(silent=True) or {}
    try:
        uid = int(f.get("user"))
    except (TypeError, ValueError):
        return _err("Неверные данные")
    db = store.get_db()
    target = db.one("SELECT role FROM members WHERE conv_id = :c AND user_id = :u", c=cid, u=uid)
    if not target:
        return _err("Этот человек не в группе — сначала добавьте и сохраните")
    if target["role"] == "owner":
        return _err("Это владелец группы")
    admin = bool(f.get("admin"))
    if store.set_role(db, cid, uid, admin):
        name = core_db().value("SELECT name FROM users WHERE id = :u", u=uid) or f"№{uid}"
        audit.log(core_db(), "chat", "назначен администратор группы" if admin else "снят администратор группы",
                  c["title"], name)
    owner, admins = store.channel_roles(db, cid)
    return jsonify(owner=owner, admins=admins)


@bp.route("/api/channels/<int:cid>/leave", methods=["POST"])
@_need_me
def api_channel_leave(cid):
    c, r = _group(cid)
    if not c:
        return _err("Нет такой группы", 404)
    if r["role"] == "owner":
        return _err("Владелец не может выйти — можно только удалить группу")
    if c["everyone"]:
        return _err("Из группы «для всех» выйти нельзя — в ней все пользователи портала")
    store.leave(store.get_db(), cid, _me()["id"])
    return jsonify(ok=True)


@bp.route("/api/channels/<int:cid>/delete", methods=["POST"])
@_need_me
def api_channel_delete(cid):
    c, r = _group(cid)
    if not c:
        return _err("Нет такой группы", 404)
    if not r["owner"]:
        return _err("Удалить группу может только её владелец", 403)
    db = store.get_db()
    n = db.value("SELECT count(*) FROM messages WHERE conv_id = :c", c=cid)
    store.delete_channel(db, _cfg(), cid)
    audit.log(core_db(), "chat", "группа удалена", c["title"], f"сообщений: {n}")
    return jsonify(ok=True)


@bp.route("/api/channels/<int:cid>/photo", methods=["POST"])
@bp.route("/api/channels/<int:cid>/photo/delete", methods=["POST"])
@_need_me
def api_channel_photo(cid):
    c, r = _group(cid)
    if not c:
        return _err("Нет такой группы", 404)
    if not r["manage"]:
        return _err("Фото меняет владелец или администратор группы", 403)
    db = store.get_db()
    if request.path.endswith("/delete"):
        store.set_photo(db, cid, None)
        audit.log(core_db(), "chat", "фото группы убрано", c["title"], "")
        return jsonify(ph=0)
    f = request.files.get("photo")
    if not f:
        return _err("Выберите фото")
    try:
        data = profile.avatar_jpeg(f.read(profile.MAX_PHOTO + 1))
    except ValueError as e:
        return _err(str(e))
    store.set_photo(db, cid, data)
    audit.log(core_db(), "chat", "фото группы изменено", c["title"], "")
    return jsonify(ph=db.value("SELECT photo_v FROM convs WHERE id = :c", c=cid))


@bp.route("/photo/<int:cid>")
def channel_photo(cid):
    u = _me()
    if not u:
        return Response(status=401)
    db = store.get_db()
    if not store.member(db, u["id"], cid):
        return Response(status=404)
    data = db.value("SELECT data FROM conv_photos WHERE conv_id = :c", c=cid)
    if data is None:
        return Response(status=404)
    resp = Response(bytes(data), mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "private, max-age=31536000"  # адрес меняется с каждым новым фото (?v=)
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return resp


# ================================================================ общие фоны (добавляет главный администратор)

@bp.route("/api/walls")
@_need_me
def api_walls():
    return jsonify(walls=store.walls(store.get_db()))


@bp.route("/api/walls", methods=["POST"])
@_need_me
def api_walls_add():
    u = _me()
    if not is_owner(u):
        return _err("Общие фоны добавляет главный администратор", 403)
    files = [f for f in request.files.getlist("files") if f and f.filename][:20]
    if not files:
        return _err("Выберите картинки")
    db, added, bad = store.get_db(), 0, []
    for f in files:
        try:
            store.add_wall(db, f.read(store.WALL_MAX + 1), u["id"])
            added += 1
        except ValueError as e:
            bad.append(f"{f.filename}: {e}")
            if "уже" in str(e):
                break
    if added:
        audit.log(core_db(), "chat", "общие фоны добавлены", f"{added} шт.", "")
    return jsonify(walls=store.walls(db), added=added, bad=bad)


@bp.route("/api/walls/<int:wid>/delete", methods=["POST"])
@_need_me
def api_walls_delete(wid):
    if not is_owner(_me()):
        return _err("Общие фоны убирает главный администратор", 403)
    db = store.get_db()
    if store.delete_wall(db, wid):
        audit.log(core_db(), "chat", "общий фон убран", f"№ {wid}", "")
    return jsonify(walls=store.walls(db))


@bp.route("/wall/<int:wid>")
@bp.route("/wall/<int:wid>/thumb")
def wall(wid):
    if not _me():
        return Response(status=401)
    thumb = request.path.endswith("/thumb")
    r = store.get_db().one(f"SELECT w.mime, d.{'thumb' if thumb else 'data'} AS b FROM walls w "
                           "JOIN wall_data d ON d.wall_id = w.id WHERE w.id = :i", i=wid)
    if not r or r["b"] is None:
        return Response(status=404)
    resp = Response(bytes(r["b"]), mimetype="image/jpeg" if thumb else r["mime"])
    resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"  # фон не меняется: новый — новый номер
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return resp


# ================================================================ файлы

@bp.route("/f/<int:fid>")
@bp.route("/f/<int:fid>/<kind>")
def file(fid, kind=""):
    u = _me()
    if not u:
        return Response("Нужно войти в портал", 401, mimetype="text/plain")
    db = store.get_db()
    f = db.one("SELECT * FROM files WHERE id = :id", id=fid)
    if not f or not store.member(db, u["id"], f["conv_id"]):
        return Response("Нет такого файла", 404, mimetype="text/plain")
    if f["removed_at"]:
        return Response(f"Файл удалён по сроку хранения ({_cfg().chat_files_days} дней)", 410, mimetype="text/plain")
    cfg = _cfg()
    thumb = kind == "thumb" and f["image"]
    path = store.file_path(cfg, f["token"], thumb=thumb)
    if not os.path.exists(path):
        return Response("Файл не найден на диске", 404, mimetype="text/plain")
    inline = f["image"] and (thumb or kind == "view")
    resp = send_file(path, mimetype="image/jpeg" if thumb else (f["mime"] if inline else "application/octet-stream"),
                     as_attachment=not inline, download_name=f["name"], conditional=True, max_age=86400)
    resp.headers["Content-Security-Policy"] = "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; sandbox"
    resp.headers["Cache-Control"] = "private, max-age=86400"
    return resp
