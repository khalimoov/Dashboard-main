"""Mercury (заявки ИТ) — создание и ведение заявок на доступ к информационным ресурсам, ключи E-Xat и удаление полномочий;
хранение заявок на доступ к камерам.

Структура пакета:
  config.py      настройки (config.ini / переменные окружения)
  db.py          PostgreSQL: пул, транзакции, миграции (migrations/*.sql)
  seed.py        начальные данные
  services/      логика: заявки, сотрудники, полномочия, AD, Word, справочники
  views/         страницы (Flask blueprints)
  templates/, static/, docx_templates/

Внутри портала IT-Portal приложение открывается по /zayavki/: вход, пароли, пользователи, учреждения и загрузка
сотрудников из AD — в портале (пакет portal), здесь — профиль пользователя (роль, страницы) и сами заявки.
"""
import os
import uuid

from flask import Flask, g, render_template, request
from portal import notfound, shell

from . import constants, db as dbm, security, seed as seed_mod
from .auth import can, categories, current_category, current_org, current_user, default_category, identity
from .config import URL_PREFIX, Config
from .services import ad_sync, categories as cats_service, files, glpi, orgs, pdf, persons
from .text import fmt_date, fmt_dt, info_full


def _secret_key(cfg):
    """Постоянный секретный ключ в data/, чтобы сессии не слетали при перезапуске."""
    if cfg.secret:
        return cfg.secret
    path = os.path.join(cfg.data_dir, "secret.key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(uuid.uuid4().hex + uuid.uuid4().hex)
    with open(path) as f:
        return f.read().strip()


def init_database(pool, upload_dir=None):
    with pool.connection() as db:
        applied = dbm.migrate(db)
        seed_mod.seed(db)
        seed_mod.seed_settings(db)
        if upload_dir:
            move_files(db, upload_dir)
    return applied


def move_files(db, upload_dir):
    """Сканы и файлы сотрудников, загруженные раньше в data/uploads, — в базу."""
    if not os.path.isdir(upload_dir):
        return
    moved, missing = files.move_from_disk(db, upload_dir)
    if moved:
        print(f"Файлы из {upload_dir} перенесены в базу: {moved}")
    if missing:
        print(f"[ВНИМАНИЕ] Не найдены в {upload_dir} ({len(missing)}): {', '.join(missing[:10])}"
              + (" …" if len(missing) > 10 else ""))


def create_app(cfg=None, scheduler=False):
    cfg = cfg or Config()
    os.makedirs(cfg.data_dir, exist_ok=True)
    app = Flask(__name__)
    # своя cookie (выбранное учреждение и категория, сообщения) — только под /zayavki/; вход — общая cookie портала
    app.config.update(SECRET_KEY=_secret_key(cfg), MAX_CONTENT_LENGTH=200 * 1024 * 1024, ZAYAVKI=cfg,
                      APPLICATION_ROOT=URL_PREFIX, SESSION_COOKIE_NAME="zayavki_session",
                      SESSION_COOKIE_PATH=URL_PREFIX + "/")
    pool = dbm.Pool(cfg.database)
    security.init(app, cfg)
    app.extensions["db_pool"] = pool
    app.extensions["pdf"] = pdf.Converter(cfg.data_dir, cfg.pdf)
    app.teardown_appcontext(dbm.release_db)
    init_database(pool, cfg.upload_dir)

    from .views import register
    register(app)

    @app.after_request
    def _portal_org(resp):
        """Переключили учреждение — общий выбор портала (portal/orgpref.py), в номерах портала."""
        if g.get("portal_org"):
            try:
                from portal import orgpref
                orgpref.put(resp, orgpref.core_of("zayavki", g.portal_org))
            except ImportError:
                pass
        return resp

    @app.context_processor
    def inject():
        u = current_user()
        org = current_org() if u else None
        # категории заявок в шапке; current — открытая сейчас (на общих страницах — последняя открытая)
        acc = (u or {}).get("org_access") or {}
        orgs_all = [dict(o, name=o["name"] + (" — просмотр" if acc[o["id"]] == "view" else ""))
                    for o in orgs.all_orgs(dbm.get_db()) if o["id"] in acc] if u else []
        return dict(org=org, orgs_all=orgs_all if len(orgs_all) > 1 else [],
                    KINDS=constants.KINDS, STATUSES=constants.STATUSES, FILE_KINDS=constants.FILE_KINDS,
                    OUTCOMES=constants.OUTCOMES, REFUSALS=constants.REFUSALS,
                    PERSON_FILE_KINDS=constants.PERSON_FILE_KINDS, PERSON_FILE_EXT=constants.PERSON_FILE_EXT,
                    ACTIONS=constants.ACTIONS, STORE_ACTIONS=constants.STORE_ACTIONS, AD_STATES=constants.AD_STATES,
                    CATEGORY_TYPES=constants.CATEGORY_TYPES, STORE_TYPES=constants.STORE_TYPES, user=u, can=can, ROLES=constants.ROLES,
                    PAGES=constants.PAGES, fmt_date=fmt_date, ad_alert=_ad_alert(org) if org else None,
                    cats=categories() if org else [], current_cat=current_category() if org else None,
                    cat_open=g.get("cat_id"), cat_page=cats_service.page, default_category=default_category,
                    B=request.script_root, ident=identity(),
                    portal_top=lambda slot="": shell.header(identity(), "zayavki", slot))

    @app.route("/favicon.ico")
    def favicon():  # браузеры запрашивают значок вкладки из корня сайта
        return app.send_static_file("favicon.ico")

    app.add_template_filter(fmt_dt, "dt")
    app.add_template_filter(fmt_date, "date")
    app.add_template_filter(info_full, "info_full")

    @app.errorhandler(dbm.InterfaceError)
    def db_down(e):
        app.logger.error("PostgreSQL недоступен: %s", e)
        return render_template("error.html", title="Нет связи с базой данных",
                               text=f"Не удаётся подключиться к PostgreSQL ({cfg.describe_db()}). "
                                    f"Проверьте, что сервер базы запущен."), 503

    @app.errorhandler(404)
    def not_found(e):
        return notfound.page() or e

    if scheduler:  # загрузку из AD по расписанию ведёт портал
        app.extensions["pdf"].warm()  # Word запускается долго — заранее
        glpi.start_poller(pool, cfg)  # статусы заявок, отправленных в GLPI
    return app


def _ad_alert(org):
    """Уведомления в шапке: удалённые из AD без заявки на удаление — по учреждению; итог синхронизации — общий."""
    db = dbm.get_db()
    last = ad_sync.last_log(db)
    blocked = (last["details"] or {}).get("blocked", 0) if last and last["ok"] else 0
    return dict(pending=persons.pending_count(db, org["id"]), blocked=blocked, failed=bool(last and not last["ok"]))
