"""Портал IT-NGMK: единый вход, дашборд приложений, пользователи, учреждения, Active Directory.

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

from flask import Flask, render_template

from . import apps, auth, db as dbm, security, shell, sso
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
    app.config.update(SECRET_KEY=secret_key(cfg), SESSION_COOKIE_NAME="itngmk_flash", IT_CONFIG=cfg)
    security.init(app, cfg)
    app.extensions["db_pool"] = pool
    app.teardown_appcontext(dbm.release_db)

    from .views import register
    register(app)

    @app.context_processor
    def inject():
        u = auth.current_user()

        def admin_menu():
            from .views.home import admin_items
            extra = [dict(title="Вид главного экрана", url="/admin/icons"), dict(title="Обслуживание", url="/admin/health")]
            return admin_items(u) + (extra if auth.is_owner(u) else [])  # эти — только главному администратору
        # в шапке — только приложения, открытые пользователю
        return dict(user=u, APPS=[a for a in apps.all_apps() if u and a.has_access(u["id"])],
                    apps_all=apps.all_apps(), portal_top=lambda slot="", active="": shell.header(u, active, slot),
                    admin_menu=admin_menu() if u and u["is_admin"] else [])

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

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("error.html", title="Нет прав", text=getattr(e, "description", "")), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", title="Страница не найдена",
                               text="Такой страницы нет. Вернитесь на главную."), 404
    return app


__all__ = ["Config", "create_app", "sso"]
