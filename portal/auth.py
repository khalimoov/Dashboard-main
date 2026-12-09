"""Кто вошёл в портал и что ему можно: администратор портала (is_admin) управляет пользователями, учреждениями
и подключением к AD; остальные видят дашборд с приложениями, открытыми им."""
from functools import wraps

from flask import abort, jsonify, redirect, render_template, request, url_for

from . import sso


def current_user():
    return sso.identity(request)


def is_lead(u):
    """Общая роль «Руководитель»: права администратора во всех разделах и учреждениях, кроме настроек и «Прочего»."""
    return bool(u and u.get("is_lead") and not u.get("is_admin"))


def full_access(u):
    """Администратор портала или руководитель — всё в разделах (без настроек у руководителя)."""
    return bool(u and (u.get("is_admin") or u.get("is_lead")))


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        u = current_user()
        if not u:
            if request.path.startswith("/api/"):
                return jsonify(error="Нужно войти"), 401
            return redirect(sso.login_url(sso.back_path(request)))
        if u["must_change_password"] and request.endpoint not in ("auth.password", "auth.logout"):
            if request.path.startswith("/api/"):
                return jsonify(error="Смените пароль"), 403
            return redirect(url_for("auth.password"))
        return fn(*a, **kw)
    return wrapper


def is_owner(u):
    """Главный администратор портала (users.is_owner) — один; только ему «Вид главного экрана», выдача прав
    «Обслуживание» и «сброс пароля главного администратора», и его учётку меняет только он сам."""
    return bool(u and u.get("is_admin") and u.get("is_owner"))


def owner_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*a, **kw):
        if not is_owner(current_user()):
            if request.path.startswith("/api/"):
                return jsonify(error="Только для главного администратора портала"), 403
            return render_template("error.html", title="Нет прав",
                                   text="Этот раздел — только для главного администратора портала"), 403
        return fn(*a, **kw)
    return wrapper


def can_health(u):
    """«Обслуживание»: главному администратору и тем, кому он его открыл (users.can_health)."""
    return bool(u and u.get("active", True) and (is_owner(u) or u.get("can_health")))


def health_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*a, **kw):
        if not can_health(current_user()):
            if request.path.startswith("/api/"):
                return jsonify(error="«Обслуживание» вам не открыто"), 403
            return render_template("error.html", title="Нет прав",
                                   text="«Обслуживание» открывает главный администратор портала"), 403
        return fn(*a, **kw)
    return wrapper


def admin_required(fn):
    @wraps(fn)
    @login_required
    def wrapper(*a, **kw):
        if not current_user()["is_admin"]:
            if request.path.startswith("/api/"):
                return jsonify(error="Только для администратора портала"), 403
            return render_template("error.html", title="Нет прав",
                                   text="Эта страница — для администратора портала"), 403
        return fn(*a, **kw)
    return wrapper


def forbid(text="Нет прав"):
    abort(403, text)
