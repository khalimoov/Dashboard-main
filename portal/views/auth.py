"""Вход (свой пароль или доменный через AD), выход, смена пароля. Сессия — одна на портал и все приложения."""
from flask import Blueprint, flash, make_response, redirect, render_template, request, url_for

from .. import ad, audit, ldap, passwords, sso
from ..auth import current_user, login_required
from ..db import get_db
from ..security import safe_path

bp = Blueprint("auth", __name__)

# после стольких неверных паролей за FAIL_WINDOW вход приостанавливается: перебором не подобрать пароль
# и не заблокировать доменную учётку политикой AD
FAIL_LIMIT_LOGIN = 5
FAIL_LIMIT_IP = 20
FAIL_WINDOW = "15 minutes"


def _log(db, login, user_id, ok, reason=""):
    db.run("INSERT INTO login_log(login, user_id, ip, ok, reason) VALUES(:l, :u, :ip, :ok, :r)",
           l=login[:200], u=user_id, ip=request.remote_addr or "", ok=ok, r=reason[:300])


def _throttled(db, login):
    fails = db.one("SELECT count(*) FILTER (WHERE lower(login) = lower(:l)) AS by_login, "
                   "count(*) FILTER (WHERE ip = :ip) AS by_ip FROM login_log "
                   f"WHERE NOT ok AND at > now() - interval '{FAIL_WINDOW}'", l=login, ip=request.remote_addr or "")
    return fails["by_login"] >= FAIL_LIMIT_LOGIN or fails["by_ip"] >= FAIL_LIMIT_IP


def _find_user(db, login):
    """Пользователь по логину как ввели или без домена: «NGMK\\ivanov», «ivanov@ngmk.uz» -> ivanov."""
    q = "SELECT * FROM users WHERE lower(login) = lower(:l) AND active AND deleted_at IS NULL"
    return db.one(q, l=login) or db.one(q + " AND source = 'ad'", l=ldap.login_key(login))


def _check_local(db, row, password):
    """Свой пароль. Пароль из второй программы (после объединения) тоже подходит — и становится основным."""
    if passwords.check(password, row["password_hash"]):
        if row["password_hash_alt"]:
            db.run("UPDATE users SET password_hash_alt = '' WHERE id = :id", id=row["id"])
        return True
    if row["password_hash_alt"] and passwords.check(password, row["password_hash_alt"]):
        db.run("UPDATE users SET password_hash = :h, password_hash_alt = '' WHERE id = :id",
               h=passwords.make(password), id=row["id"])
        return True
    return False


@bp.route("/login", methods=["GET", "POST"])
def login():
    nxt = safe_path(request.values.get("next"))
    if request.method == "GET" and current_user():
        return redirect(url_for(".password") if current_user()["must_change_password"] else nxt)
    if request.method == "POST":
        db = get_db()
        login_, password = request.form.get("login", "").strip(), request.form.get("password", "")
        if not login_ or not password:
            flash("Введите логин и пароль", "error")
            return render_template("login.html", login=login_, next=nxt)
        if _throttled(db, login_):
            _log(db, login_, None, False, "пауза после неверных паролей")
            flash("Слишком много неверных попыток — подождите 15 минут", "error")
            return render_template("login.html", login=login_, next=nxt), 429
        row = _find_user(db, login_)
        ok, reason = False, "нет такого пользователя"
        if row and row["source"] == "ad":
            try:
                who = ldap.authenticate(ad.get_settings(db), row["login"], password)
                ok = bool(who)
                reason = "" if ok else "AD: неверный пароль или учётка отключена"
            except ldap.ADError as e:
                _log(db, login_, row["id"], False, f"AD недоступен: {e}")
                flash("Нет связи с Active Directory — попробуйте позже или войдите локальной учёткой", "error")
                return render_template("login.html", login=login_, next=nxt), 503
        elif row:
            ok = _check_local(db, row, password)
            reason = "" if ok else "неверный пароль"
        else:
            passwords.dummy_check(password)
        _log(db, login_, row["id"] if row else None, ok, reason)
        if ok:
            db.run("UPDATE users SET last_login_at = now() WHERE id = :id", id=row["id"])
            token = sso.create(db, row["id"], request.remote_addr or "", request.headers.get("User-Agent", ""))
            if row["must_change_password"]:
                flash("Пароль задан администратором — придумайте свой", "error")
                nxt = url_for(".password")
            return sso.set_cookie(make_response(redirect(nxt)), token)
        flash("Неверный логин или пароль", "error")
        return render_template("login.html", login=login_, next=nxt)
    return render_template("login.html", next=nxt)


@bp.route("/logout", methods=["GET", "POST"])
def logout():
    sso.destroy(get_db(), request)
    return sso.clear_cookie(make_response(redirect(url_for(".login"))))


@bp.route("/password", methods=["GET", "POST"])
@login_required
def password():
    u = current_user()
    if u["source"] == "ad":
        return render_template("password.html", ad=True)
    if request.method == "POST":
        db = get_db()
        row = db.one("SELECT * FROM users WHERE id = :id", id=u["id"])
        old, new = request.form.get("old", ""), request.form.get("new", "")
        if not (passwords.check(old, row["password_hash"]) or
                (row["password_hash_alt"] and passwords.check(old, row["password_hash_alt"]))):
            flash("Текущий пароль неверный", "error")
        elif passwords.weak_reason(new, u["login"]):
            flash(passwords.weak_reason(new, u["login"]), "error")
        elif new == old:
            flash("Новый пароль должен отличаться от старого", "error")
        else:
            db.run("UPDATE users SET password_hash = :h, password_hash_alt = '', must_change_password = false "
                   "WHERE id = :id", h=passwords.make(new), id=u["id"])
            sso.destroy_user(db, u["id"], keep_request=request)  # на других компьютерах — вход заново
            audit.log(db, "account", "Сменил свой пароль", u["login"])
            flash("Пароль изменён", "ok")
            return redirect(url_for("home.index"))
        return render_template("password.html", forced=u["must_change_password"])
    return render_template("password.html", forced=u["must_change_password"])
