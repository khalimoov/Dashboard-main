"""Запуск IT-Portal: портал + «Mercury» (/zayavki/) + «Athena» (/asset/) — один процесс, один порт (waitress).

    python run.py            адрес и порт — из config.ini (по умолчанию http://0.0.0.0:8000)

На Linux-сервере — служба systemd (deploy/it-portal.service), перед ней nginx с HTTPS (deploy/nginx-*.conf).
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
for p in (os.path.join(ROOT, "apps", "asset", "server"), os.path.join(ROOT, "apps"), ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

# консоль Windows живёт в cp866: непечатаемое — вопросом, а не падением
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:  # noqa: BLE001
        pass

APPS_AT = {"/zayavki": "zayavki", "/asset": "asset"}


def _slash(app):
    """/zayavki и /asset без косой черты — на /zayavki/ и /asset/."""
    def wsgi(environ, start_response):
        path = environ.get("PATH_INFO", "")
        if path in APPS_AT:
            qs = environ.get("QUERY_STRING")
            start_response("301 Moved Permanently", [("Location", path + "/" + ("?" + qs if qs else "")),
                                                     ("Content-Length", "0")])
            return [b""]
        return app(environ, start_response)
    return wsgi


def _first_run(app, pool):
    """Пока в портале нет ни одного учреждения, «Заявки» и «Учёт» не открываются — ведём на /setup (первый запуск,
    portal/views/setup.py). Как только учреждение есть — больше не проверяется."""
    from portal.views import setup

    def wsgi(environ, start_response):
        if not setup._ready["yes"] and environ.get("PATH_INFO", "").startswith(("/zayavki", "/asset")):
            with pool.connection() as db:
                ok = setup.ready(db)
            if not ok:
                start_response("302 Found", [("Location", "/setup"), ("Content-Length", "0")])
                return [b""]
        return app(environ, start_response)
    return wsgi


def ensure_admin(db, log=print):
    """Пустая установка: администратор портала admin / admin (при первом входе попросит сменить пароль).
    Главному администратору — полный доступ во все приложения (orgs.ensure_owner)."""
    from portal import orgs, passwords
    if not db.value("SELECT count(*) FROM users WHERE deleted_at IS NULL"):
        org = db.one("SELECT * FROM orgs ORDER BY sort, id LIMIT 1")
        db.insert("INSERT INTO users(login, name, source, password_hash, is_admin, is_owner, org_id, "
                  "must_change_password) VALUES('admin', 'Администратор', 'local', :h, true, true, :o, true) RETURNING id",
                  h=passwords.make("admin"), o=org["id"] if org else None)
        log("  Создан администратор портала: admin / admin — при первом входе задайте свой пароль")
    # главный администратор — полный доступ во все приложения (и после переноса данных, и если раньше не вышло)
    orgs.ensure_owner(db, log=log)


def build(cfg=None, background=True, log=print, first_admin=True):
    """Собрать сайт: миграции всех схем, учреждения, приложения. background — фоновые задачи (AD, опрос сети)."""
    from werkzeug.middleware.dispatcher import DispatcherMiddleware

    from portal import ad, apps, create_app, employees, orgs, security, sso
    from portal import db as pdb
    from portal.config import Config

    cfg = cfg or Config()
    os.makedirs(cfg.data_dir, exist_ok=True)
    from portal import slowlog
    slowlog.init(cfg)  # медленные страницы и запросы — data/logs/slow.log
    from portal import errlog
    errlog.init(cfg)   # ошибки сервера всех приложений — data/logs/errors.log, «Обслуживание»
    # «Athena» читает подключение при импорте
    os.environ["ASSET_DSN"] = cfg.dsn("asset")
    os.environ.setdefault("DOCS_PATH", cfg.asset_docs)

    pool = pdb.Pool(cfg.db_params("core"), schema="core", app_name="it-portal core")
    with pool.connection() as db:
        for name in pdb.migrate(db):
            log(f"  портал: миграция {name}")
    # «Ссылки» — своя схема links и своё подключение (portal/links.py)
    links_pool = pdb.Pool(cfg.db_params("links"), schema="links", app_name="it-portal links")
    with links_pool.connection() as db:
        for name in pdb.migrate(db, schema="links", folder=pdb.LINKS_MIGRATIONS_DIR):
            log(f"  «Ссылки»: миграция {name}")
    # чат — своя схема chat и своё подключение (portal/chat)
    chat_pool = pdb.Pool(cfg.db_params("chat"), schema="chat", app_name="it-portal chat")
    with chat_pool.connection() as db:
        for name in pdb.migrate(db, schema="chat", folder=pdb.CHAT_MIGRATIONS_DIR):
            log(f"  чат: миграция {name}")
    # база знаний — своя схема kb и своё подключение (portal/kb)
    kb_pool = pdb.Pool(cfg.db_params("kb"), schema="kb", app_name="it-portal kb")
    with kb_pool.connection() as db:
        for name in pdb.migrate(db, schema="kb", folder=pdb.KB_MIGRATIONS_DIR):
            log(f"  база знаний: миграция {name}")
    # «TO DO» — своя схема tasks и своё подключение (portal/tasks)
    tasks_pool = pdb.Pool(cfg.db_params("tasks"), schema="tasks", app_name="it-portal tasks")
    with tasks_pool.connection() as db:
        for name in pdb.migrate(db, schema="tasks", folder=pdb.TASKS_MIGRATIONS_DIR):
            log(f"  «TO DO»: миграция {name}")
    with pool.connection() as db:
        employees.fix_seq(db)  # сотрудники «TO DO» переехали в общий список со своими id
    sso.init(pool, https=cfg.https)

    import zayavki
    from zayavki.config import Config as ZayavkiConfig
    zapp = zayavki.create_app(ZayavkiConfig(cfg), scheduler=background)

    import asset_app
    import zayavki_link
    asset_app.apply_migrations()
    zayavki_link.APP = zapp  # «Учёт» спрашивает заявки сотрудника у «Заявок» прямо в этом процессе

    apps.register(apps.ZayavkiApp(zapp))
    apps.register(apps.AssetApp(asset_app))
    with pool.connection() as db:
        orgs.reconcile(db, log=log)
    asset_app.seed()
    with pool.connection() as db, tasks_pool.connection() as tdb:
        orgs.seed_access(db, tdb, log=log)  # один раз: «все учреждения» из разделов — в общие права
    employees.link_apps(log=log)  # сотрудники «Заявок» и «Учёта» — записи общего списка портала
    if first_admin:  # при переносе данных — после него (manage.py import), иначе admin займёт чужие профили
        with pool.connection() as db:
            ensure_admin(db, log=log)

    portal_app = create_app(cfg, pool)
    portal_app.extensions["links_pool"] = links_pool
    portal_app.extensions["chat_pool"] = chat_pool
    portal_app.extensions["kb_pool"] = kb_pool
    portal_app.extensions["tasks_pool"] = tasks_pool
    from portal import tasks
    tasks.register(portal_app)
    site = DispatcherMiddleware(portal_app, {"/zayavki": zapp, "/asset": asset_app.app})
    site = slowlog.wsgi(security.wrap_site(_first_run(_slash(site), pool), cfg))  # время ответа каждой страницы
    if background:
        ad.start_scheduler(pool)
        from portal import offboard
        offboard.start_loop(pool, tasks_pool)  # увольнения из AD, приёмы на работу, нормы сроков заявок «TO DO»
        if cfg.netscan:
            asset_app.start_netscan()
        from portal.chat import events, store as chat_store
        chat_store.start_cleanup(cfg, chat_pool, log=log)  # файлы чата старше [chat] files_days дней
        if cfg.chat_events_inline:
            events.start(cfg, log_=log)  # доставка сообщений чата (asyncio) — свой порт [chat] events_port
    return site, cfg


def main():
    from waitress import serve

    from portal.config import Config
    from portal.db import DatabaseError, InterfaceError

    cfg = Config()
    try:
        site, cfg = build(cfg)
    except (InterfaceError, DatabaseError) as e:
        print(f"[ОШИБКА] Не удалось подключиться к PostgreSQL {cfg.describe_db()}:\n  {e}\n"
              f"Проверьте раздел [database] в {cfg.path}", file=sys.stderr)
        sys.exit(1)
    shown = "localhost" if cfg.host in ("0.0.0.0", "") else cfg.host
    print()
    print("  IT-Portal — портал ИТ: «Mercury», «Athena-отдела», «Ссылки», чат, база знаний")
    print(f"  адрес:   http://{shown}:{cfg.port}" + ("   (сайт — по HTTPS через nginx)" if cfg.https else ""))
    print(f"  база:    {cfg.describe_db()}" + ("   (у приложений — свои пользователи)" if cfg.schema_users["core"][0] else ""))
    if cfg.chat_events_port and cfg.chat_events_inline:
        print(f"  чат:     доставка сообщений — порт {cfg.chat_events_port}")
    print("  остановить: Ctrl+C")
    print()
    # за прокси X-Forwarded-* разбирает ProxyFix (security.wrap_site, ровно cfg.proxies прокси); сам waitress
    # по умолчанию эти заголовки вычищает — тогда сайт за https-прокси считал бы себя http и отклонял вход как CSRF
    serve(site, host=cfg.host, port=cfg.port, threads=cfg.threads, ident="IT-Portal",
          max_request_body_size=200 * 1024 * 1024, clear_untrusted_proxy_headers=not cfg.proxies)


if __name__ == "__main__":
    main()
