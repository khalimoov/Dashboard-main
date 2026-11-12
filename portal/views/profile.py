"""«Мой профиль» — /profile: фото, ФИО, должность, статус. Меняет сам человек (любой — и с учёткой AD,
и с паролем портала); логин, вход и учреждение — администратор. Логика — portal/profile.py.

Фото отдаёт /avatar/<id>?v=<номер> — всем вошедшим (его видят коллеги в чате и в шапке)."""
from flask import Blueprint, Response, jsonify, render_template, request

from .. import audit, profile as pf
from ..auth import current_user, login_required
from ..db import get_db

bp = Blueprint("profile", __name__)


def _err(text, code=400):
    return jsonify(error=text), code


def _me():
    u = current_user()
    return u if u and not u.get("must_change_password") else None


def _fresh(uid):
    return get_db().one("SELECT id, login, name, source, position, avatar_v, status_emoji, status_text, status_until "
                        "FROM users WHERE id = :id", id=uid)


def _chat_refresh(db):
    """Открытые окна чата обновят людей (ФИО, фото, статус) — событие для portal/chat/events.py."""
    from ..chat import store
    store.notify(db, all=1, k="users")


def _view(u):
    db = get_db()
    e, s = pf.status_of(u)
    return dict(id=u["id"], name=u["name"], position=u["position"], avatar=u["avatar_v"], emoji=e, text=s,
                until=u["status_until"].isoformat() if (e or s) and u["status_until"] else None,
                presets=pf.presets(db, u["id"]), initials=pf.initials(u["name"]))


@bp.route("/profile")
@login_required
def page():
    u = _fresh(current_user()["id"])
    from ..orgs import get as org_get
    org = org_get(get_db(), current_user()["org_id"])
    return render_template("profile.html", me=_view(u), login=u["login"], source=u["source"],
                           org=org["name"] if org else "", until_opts=pf.UNTIL, active_app="")


@bp.route("/profile/api/info", methods=["POST"])
def api_info():
    me = _me()
    if not me:
        return _err("Нужно войти", 401)
    f = request.get_json(silent=True) or {}
    name = pf.clean_text(f.get("name"), pf.MAX_NAME)
    position = pf.clean_text(f.get("position"), pf.MAX_POSITION)
    if len(name) < 2:
        return _err("Укажите ФИО")
    db = get_db()
    old = _fresh(me["id"])
    with db.tx():
        db.run("UPDATE users SET name = :n, position = :p WHERE id = :id", n=name, p=position, id=me["id"])
        _chat_refresh(db)
    ch = audit.changes(dict(n=old["name"], p=old["position"]), dict(n=name, p=position), dict(n="ФИО", p="Должность"))
    if ch:
        audit.log(db, "account", "профиль изменён", old["login"], ch)
    return jsonify(me=_view(_fresh(me["id"])))


@bp.route("/profile/api/status", methods=["POST"])
def api_status():
    me = _me()
    if not me:
        return _err("Нужно войти", 401)
    f = request.get_json(silent=True) or {}
    emoji = pf.clean_emoji(f.get("emoji"))
    text = pf.clean_text(f.get("text"), pf.MAX_STATUS)
    code = f.get("until") if f.get("until") in pf.UNTIL else ""
    end = pf.until(code) if (emoji or text) else None
    db = get_db()
    with db.tx():
        db.run("UPDATE users SET status_emoji = :e, status_text = :t, status_until = :u WHERE id = :id",
               e=emoji, t=text, u=end, id=me["id"])
        _chat_refresh(db)
    return jsonify(me=_view(_fresh(me["id"])))


@bp.route("/profile/api/presets", methods=["POST"])
def api_preset_add():
    me = _me()
    if not me:
        return _err("Нужно войти", 401)
    f = request.get_json(silent=True) or {}
    emoji, text = pf.clean_emoji(f.get("emoji")), pf.clean_text(f.get("text"), pf.MAX_STATUS)
    if not text:
        return _err("Напишите текст статуса")
    db = get_db()
    if any(p["t"].lower() == text.lower() and p["e"] == emoji for p in pf.presets(db, me["id"])):
        return _err("Такой статус уже есть в списке")
    if db.value("SELECT count(*) FROM status_presets WHERE user_id = :u", u=me["id"]) >= pf.MAX_PRESETS:
        return _err(f"Своих статусов — не больше {pf.MAX_PRESETS}; удалите ненужный")
    db.run("INSERT INTO status_presets(user_id, emoji, text) VALUES(:u, :e, :t)", u=me["id"], e=emoji, t=text)
    return jsonify(presets=pf.presets(db, me["id"]))


@bp.route("/profile/api/presets/<int:pid>/delete", methods=["POST"])
def api_preset_delete(pid):
    me = _me()
    if not me:
        return _err("Нужно войти", 401)
    db = get_db()
    db.run("DELETE FROM status_presets WHERE id = :id AND user_id = :u", id=pid, u=me["id"])
    return jsonify(presets=pf.presets(db, me["id"]))


@bp.route("/profile/api/avatar", methods=["POST"])
def api_avatar():
    me = _me()
    if not me:
        return _err("Нужно войти", 401)
    f = request.files.get("photo")
    if not f:
        return _err("Выберите фото")
    try:
        data = pf.avatar_jpeg(f.read(pf.MAX_PHOTO + 1))
    except ValueError as e:
        return _err(str(e))
    db = get_db()
    with db.tx():
        db.run("INSERT INTO avatars(user_id, data) VALUES(:u, :d) ON CONFLICT (user_id) DO UPDATE "
               "SET data = EXCLUDED.data, updated_at = now()", u=me["id"], d=data)
        db.run("UPDATE users SET avatar_v = avatar_v + 1 WHERE id = :id", id=me["id"])
        _chat_refresh(db)
    return jsonify(me=_view(_fresh(me["id"])))


@bp.route("/profile/api/avatar/delete", methods=["POST"])
def api_avatar_delete():
    me = _me()
    if not me:
        return _err("Нужно войти", 401)
    db = get_db()
    with db.tx():
        db.run("DELETE FROM avatars WHERE user_id = :u", u=me["id"])
        db.run("UPDATE users SET avatar_v = 0 WHERE id = :id", id=me["id"])
        _chat_refresh(db)
    return jsonify(me=_view(_fresh(me["id"])))


@bp.route("/avatar/<int:uid>")
def avatar(uid):
    if not current_user():
        return Response(status=401)
    data = get_db().value("SELECT data FROM avatars WHERE user_id = :u", u=uid)
    if data is None:
        return Response(status=404)
    resp = Response(bytes(data), mimetype="image/jpeg")
    resp.headers["Cache-Control"] = "private, max-age=31536000"  # адрес меняется с каждым новым фото (?v=)
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return resp

