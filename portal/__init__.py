"""Портал IT-Portal: единый вход, дашборд приложений, пользователи, учреждения, Active Directory.

Структура:
  config.py     настройки (config.ini / переменные окружения IT_*)
  db.py         PostgreSQL (схема core): пул, транзакции, миграции (migrations/*.sql)
  sso.py        единый вход — сессии и cookie, общие для портала и приложений
  ldap.py       вход доменным паролем, поиск учёток
  ad.py         настройки AD, загрузка сотрудников во все приложения, расписание
  apps.py       связь с приложениями: учреждения, профили пользователей, загрузка из AD, дашборд
  orgs.py       учреждения
  views/        страницы
"""
import os
import uuid

from flask import Flask, jsonify, redirect, render_template, request

from . import apps, auth, db as dbm, notfound, security, shell, sso
from .config import Config


def secret_key(cfg):
    """Постоянный секретный ключ в data/, чтобы подписи (flash-сообщения) не слетали при перезапуске."""
    if cfg.secret:
        return cfg.secret
    os.makedirs(cfg.data_dir, exist_ok=True)
    path = os.path.join(cfg.data_dir, "secret.key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(uuid.uuid4().hex + uuid.uuid4().hex)
    with open(path) as f:
        return f.read().strip()


def create_app(cfg, pool):
    app = Flask(__name__)
    app.config.update(SECRET_KEY=secret_key(cfg), SESSION_COOKIE_NAME="itportal_flash", IT_CONFIG=cfg)
    security.init(app, cfg)
    app.extensions["db_pool"] = pool
    app.teardown_appcontext(dbm.release_db)

    from .views import register
    register(app)

    @app.before_request
    def first_run():
        """Первый запуск: пока нет ни одного учреждения — администратора ведём на /setup, остальным — «настраивается».
        Вход, выход, смена пароля и статика — без проверки."""
        from .views import setup
        ep = request.endpoint or ""
        if setup._ready["yes"] or ep in ("static", "favicon") or ep.startswith(("auth.", "setup.")):
            return None
        u = auth.current_user()
        if not u or u["must_change_password"] or setup.ready(dbm.get_db()):
            return None
        if u["is_admin"]:
            return redirect("/setup") if not request.path.startswith("/api/") else (
                jsonify(error="Портал ещё не настроен: заведите учреждения (/setup)"), 409)
        msg = "Портал ещё настраивается: администратор заводит учреждения. Загляните чуть позже."
        if request.path.startswith("/api/"):
            return jsonify(error=msg), 409
        return render_template("error.html", title="Портал ещё настраивается", text=msg), 503

    @app.context_processor
    def inject():
        u = auth.current_user()

        def admin_menu():
            from .views.home import admin_items
            items = admin_items(u) if u["is_admin"] else []
            if auth.is_owner(u):  # только главному администратору
                items.append(dict(title="Вид главного экрана", url="/admin/icons"))
            if auth.can_health(u):  # главному и тем, кому он открыл
                items.append(dict(title="Обслуживание", url="/admin/health"))
            return items
        # в шапке — только приложения, открытые пользователю
        return dict(user=u, APPS=[a for a in apps.all_apps() if u and a.has_access(u["id"])],
                    apps_all=apps.all_apps(), portal_top=lambda slot="", active="": shell.header(u, active, slot),
                    admin_menu=admin_menu() if u else [])

    @app.route("/favicon.ico")
    def favicon():
        return app.send_static_file("favicon.ico")

    from .text import fmt_dt
    app.add_template_filter(fmt_dt, "dt")

    @app.errorhandler(dbm.InterfaceError)
    def db_down(e):
        app.logger.error("PostgreSQL недоступен: %s", e)
        return render_template("error.html", title="Нет связи с базой данных",
                               text=f"Не удаётся подключиться к PostgreSQL ({cfg.describe_db()})."), 503

    @app.errorhandler(500)
    def server_error(e):
        """Необработанная ошибка: она уже записана (errlog) — человеку её номер, администратору и суть."""
        from flask import g
        eid = getattr(g, "error_id", "")
        orig = getattr(e, "original_exception", None)
        u = auth.current_user() if request else None
        text = "На сервере произошла ошибка" + (f" (номер {eid})" if eid else "") + ". Повторите позже; если не проходит — "                "сообщите администратору номер ошибки."
        if u and (u.get("is_admin") or auth.can_health(u)) and orig is not None:
            text = (f"{orig.__class__.__name__}: {orig}"[:500] + (f" — номер {eid}" if eid else "") +
                    ". Подробности — «Администрирование → Обслуживание», раздел «Ошибки сервера».")
        return render_template("error.html", title="Ошибка на сервере", text=text), 500

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("error.html", title="Нет прав", text=getattr(e, "description", "")), 403

    @app.errorhandler(404)
    def not_found(e):
        return notfound.page() or (render_template("error.html", title="Страница не найдена",
                               text="Такой страницы нет. Вернитесь на главную."), 404)
    return app


__all__ = ["Config", "create_app", "sso"]
