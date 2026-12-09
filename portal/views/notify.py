"""Уведомления о сообщениях чата на компьютер — программа для Windows (исходник и сборка — portal/tools/notify/).

Программа одна для всех; файл, сборка и инструкция — в «Администрирование → Программы» (portal/tools/notify).
Сотрудники скачивают её сами здесь (/notify/ — «Уведомления на компьютер»), администратор может раздать политикой.
При первом запуске она открывает в браузере /notify/link?code=…: человек уже вошёл в портал и нажимает «Подключить»;
программа забирает свой ключ (claim) — только с того же компьютера (тот же адрес), с которого нажали «Подключить».
Дальше программа ждёт «есть новое» у доставки чата (events.py, /chat/events/wait) и спрашивает state — счётчик и самое
новое непрочитанное — и показывает уведомление Windows. Пока программа на связи, страницы портала молчат (device_active),
чтобы одно сообщение не звенело дважды. Подключённые компьютеры видно здесь же, любой можно отключить.
"""
import hashlib
import os
import re
import secrets

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for

from .. import audit
from ..auth import current_user, login_required
from ..db import get_db

bp = Blueprint("notify", __name__, url_prefix="/notify")

from ..tools import NOTIFY_EXE as EXE   # сама программа и её инструкция — «Администрирование → Программы»
PAIR_MINUTES = 15
ACTIVE_SECONDS = 90                      # программа спрашивает state хотя бы раз в ~30 с — значит, на связи
RE_CODE = re.compile(r"[A-Za-z0-9]{24,64}")


def _hash(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def device_active(db, uid):
    """Программа уведомлений этого человека сейчас на связи (тогда страницы портала не звенят сами)."""
    return bool(db.value("SELECT 1 FROM notify_devices WHERE user_id = :u AND seen_at > now() - make_interval(secs => :s) "
                         "LIMIT 1", u=uid, s=ACTIVE_SECONDS))


def _base():
    return request.host_url.rstrip("/")


# ---------------------------------------------------------------- страница «Уведомления на компьютере»

@bp.route("/")
@login_required
def page():
    u = current_user()
    db = get_db()
    devices = db.all("SELECT id, pc, ip, created_at, seen_at, seen_at > now() - make_interval(secs => :s) AS online "
                     "FROM notify_devices WHERE user_id = :u ORDER BY seen_at DESC", u=u["id"], s=ACTIVE_SECONDS)
    return render_template("notify.html", devices=devices, have_exe=os.path.exists(EXE), active_app="")


@bp.route("/download")
@login_required
def download():
    """Тот же файл, что в «Программах» (portal/tools): с адресом портала в конце — программа сама знает, куда подключаться."""
    from .admin import tool_file
    return tool_file("notify")


@bp.route("/link", methods=["GET", "POST"])
@login_required
def link():
    """Подтверждение в браузере: «подключить этот компьютер к моей учётке»."""
    code = request.values.get("code", "")
    pc = " ".join(request.values.get("pc", "").split())[:120]
    if not RE_CODE.fullmatch(code):
        return render_template("notify_link.html", bad=True, pc=pc, code="")
    u = current_user()
    if request.method == "POST":
        db = get_db()
        with db.tx():
            db.run("DELETE FROM notify_pairs WHERE created_at < now() - make_interval(mins => :m)", m=PAIR_MINUTES)
            db.run("INSERT INTO notify_pairs(code_hash, user_id, pc, ip) VALUES(:h, :u, :pc, :ip) "
                   "ON CONFLICT (code_hash) DO UPDATE SET user_id = EXCLUDED.user_id, pc = EXCLUDED.pc, ip = EXCLUDED.ip, "
                   "created_at = now()", h=_hash(code), u=u["id"], pc=pc, ip=request.remote_addr or "")
        return render_template("notify_link.html", done=True, pc=pc, code="")
    return render_template("notify_link.html", pc=pc, code=code)


@bp.route("/<int:did>/delete", methods=["POST"])
@login_required
def delete(did):
    u = current_user()
    db = get_db()
    d = db.one("SELECT pc FROM notify_devices WHERE id = :id AND user_id = :u", id=did, u=u["id"])
    if d:
        db.run("DELETE FROM notify_devices WHERE id = :id", id=did)
        audit.log(db, "account", "Отключён компьютер от уведомлений", d["pc"])
        flash(f"Компьютер «{d['pc'] or 'без имени'}» отключён — уведомления на него больше не придут", "ok")
    return redirect(url_for("notify.page"))


# ---------------------------------------------------------------- для программы (без cookie: ключ в Authorization)

def _device():
    """Подключённый компьютер по ключу из Authorization: Bearer … -> (строка notify_devices + user) или None."""
    auth = request.headers.get("Authorization", "")
    tok = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
    if not tok or len(tok) > 200:
        return None
    return get_db().one("SELECT d.id, d.user_id, d.seen_at, u.name FROM notify_devices d JOIN users u ON u.id = d.user_id "
                        "WHERE d.token_hash = :h AND u.active AND u.deleted_at IS NULL", h=_hash(tok))


@bp.route("/api/device/claim", methods=["POST"])
def api_claim():
    """Программа забирает ключ после «Подключить» в браузере. Пока не подтвердили — 202 (спросит ещё раз)."""
    code = (request.get_json(silent=True) or {}).get("code", "")
    if not RE_CODE.fullmatch(str(code)):
        return jsonify(error="Неверный код"), 400
    db = get_db()
    p = db.one("SELECT * FROM notify_pairs WHERE code_hash = :h AND created_at > now() - make_interval(mins => :m)",
               h=_hash(code), m=PAIR_MINUTES)
    if not p:
        return jsonify(wait=True), 202
    if p["ip"] != (request.remote_addr or ""):  # «Подключить» нажали на другом компьютере — ключ не отдаём
        return jsonify(error="Подтвердить подключение нужно в браузере на этом же компьютере"), 403
    token = secrets.token_urlsafe(32)
    with db.tx():
        db.run("DELETE FROM notify_pairs WHERE code_hash = :h", h=_hash(code))
        db.run("INSERT INTO notify_devices(token_hash, user_id, pc, ip) VALUES(:t, :u, :pc, :ip)",
               t=_hash(token), u=p["user_id"], pc=p["pc"], ip=p["ip"])
        name = db.value("SELECT name FROM users WHERE id = :u", u=p["user_id"])
        audit.log(db, "account", "Подключён компьютер к уведомлениям", p["pc"], f"адрес {p['ip']}",
                  user=dict(id=p["user_id"], name=name))
    return jsonify(token=token, name=name)


@bp.route("/api/device/state")
def api_state():
    """Счётчик непрочитанного, самое новое непрочитанное и куда ждать «есть новое» (events.py /chat/events/wait)."""
    d = _device()
    if not d:
        return jsonify(error="Компьютер не подключён"), 401
    db = get_db()
    db.run("UPDATE notify_devices SET seen_at = now(), ip = :ip WHERE id = :id AND seen_at < now() - interval '20 seconds'",
           id=d["id"], ip=request.remote_addr or "")
    from ..chat import store
    from .chat import events_url
    cdb = store.get_db()
    store.join_everyone(cdb, d["user_id"])
    last = store.last_unread(cdb, d["user_id"])
    if last:
        who = db.value("SELECT name FROM users WHERE id = :id", id=last["user_id"]) or ""
        last = dict(id=last["id"], c=last["conv_id"], k=last["kind"], t=last["title"], a=who,
                    b=(last["body"] or "")[:200], f=last["file"] or "", at=last["created_at"].isoformat())
    ev = events_url()
    wait = (ev if ev.startswith("http") else _base() + ev) + "/wait" if ev else ""
    return jsonify(n=store.unread_total(cdb, d["user_id"]), last=last, wait=wait, name=d["name"],
                   tasks=_tasks_state(db, d["user_id"]))


def _tasks_state(db, user_id):
    """«TO DO» для программы: непрочитанное во «Входящих» и самое новое — {n, last: {id, at, title, body, url}}.
    Раздел не открыт — None (программа о «TO DO» молчит)."""
    from .. import tasks
    from ..tasks import inbox as tinbox
    u = db.one("SELECT id, is_admin, is_lead, can_tasks FROM users WHERE id = :id", id=user_id)
    if not tasks.can_use(u):
        return None
    try:
        tdb = tasks.get_db()
        n = tinbox.count(tdb, user_id)
        return dict(n=n, last=tinbox.last_unread(tdb, user_id) if n else None)
    except Exception:  # noqa: BLE001 — сбой «TO DO» не должен ломать уведомления чата
        return None


@bp.route("/api/device/forget", methods=["POST"])
def api_forget():
    """«Отключить этот компьютер» в самой программе."""
    d = _device()
    if d:
        db = get_db()
        db.run("DELETE FROM notify_devices WHERE id = :id", id=d["id"])
    return jsonify(ok=True)
