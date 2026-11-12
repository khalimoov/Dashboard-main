"""Запуск IT-NGMK: портал + «Заявки ИТ» (/zayavki/) + «Учёт ИТ» (/asset/) — один процесс, один порт (waitress).

    python run.py            адрес и порт — из config.ini (по умолчанию http://0.0.0.0:8000)

На Linux-сервере — служба systemd (deploy/it-ngmk.service), перед ней nginx с HTTPS (deploy/nginx-*.conf).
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


def ensure_admin(db, log=print):
    """Пустая установка: администратор портала admin / admin (при первом входе попросит сменить пароль)
    с полным доступом в оба приложения."""
    from portal import apps, orgs, passwords
    if db.value("SELECT count(*) FROM users WHERE deleted_at IS NULL"):
        return
    org = db.one("SELECT * FROM orgs ORDER BY sort, id LIMIT 1")
    uid = db.insert("INSERT INTO users(login, name, source, password_hash, is_admin, is_owner, org_id, "
                    "must_change_password) VALUES('admin', 'Администратор', 'local', :h, true, true, :o, true) RETURNING id",
                    h=passwords.make("admin"), o=org["id"] if org else None)
    u = db.one("SELECT * FROM users WHERE id = :id", id=uid)
    for a in apps.all_apps():
        aid = orgs.app_org_id(db, u["org_id"], a.key) if u["org_id"] else None
        form = dict(on=True, role="admin" if a.key == "zayavki" else "role_admin", pages=[], all_orgs=True)
        a.save_profile(u, aid, form)
    log("  Создан администратор портала: admin / admin — при первом входе задайте свой пароль")


def build(cfg=None, background=True, log=print, first_admin=True):
    """Собрать сайт: миграции всех схем, учреждения, приложения. background — фоновые задачи (AD, опрос сети)."""
    from werkzeug.middleware.dispatcher import DispatcherMiddleware

    from portal import ad, apps, create_app, orgs, security, sso
    from portal import db as pdb
    from portal.config import Config

    cfg = cfg or Config()
    os.makedirs(cfg.data_dir, exist_ok=True)
    from portal import slowlog
    slowlog.init(cfg)  # медленные страницы и запросы — data/logs/slow.log
    # «Учёт ИТ» читает подключение при импорте
    os.environ["ASSET_DSN"] = cfg.dsn("asset")
    os.environ.setdefault("DOCS_PATH", cfg.asset_docs)

    pool = pdb.Pool(cfg.db_params("core"), schema="core", app_name="it-ngmk core")
    with pool.connection() as db:
        for name in pdb.migrate(db):
            log(f"  портал: миграция {name}")
    # «Ссылки» — своя схема links и своё подключение (portal/links.py)
    links_pool = pdb.Pool(cfg.db_params("links"), schema="links", app_name="it-ngmk links")
    with links_pool.connection() as db:
        for name in pdb.migrate(db, schema="links", folder=pdb.LINKS_MIGRATIONS_DIR):
            log(f"  «Ссылки»: миграция {name}")
    # чат — своя схема chat и своё подключение (portal/chat)
    chat_pool = pdb.Pool(cfg.db_params("chat"), schema="chat", app_name="it-ngmk chat")
    with chat_pool.connection() as db:
        for name in pdb.migrate(db, schema="chat", folder=pdb.CHAT_MIGRATIONS_DIR):
            log(f"  чат: миграция {name}")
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
    if first_admin:  # при переносе данных — после него (manage.py import), иначе admin займёт чужие профили
        with pool.connection() as db:
            ensure_admin(db, log=log)

    portal_app = create_app(cfg, pool)
    portal_app.extensions["links_pool"] = links_pool
    portal_app.extensions["chat_pool"] = chat_pool
    site = DispatcherMiddleware(portal_app, {"/zayavki": zapp, "/asset": asset_app.app})
    site = slowlog.wsgi(security.wrap_site(_slash(site), cfg))  # время ответа каждой страницы
    if background:
        ad.start_scheduler(pool)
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
    print("  IT-NGMK — портал ИТ: «Заявки ИТ», «Учёт ИТ-отдела», «Ссылки», чат")
    print(f"  адрес:   http://{shown}:{cfg.port}" + ("   (сайт — по HTTPS через nginx)" if cfg.https else ""))
    print(f"  база:    {cfg.describe_db()}" + ("   (у приложений — свои пользователи)" if cfg.schema_users["core"][0] else ""))
    if cfg.chat_events_port and cfg.chat_events_inline:
        print(f"  чат:     доставка сообщений — порт {cfg.chat_events_port}")
    print("  остановить: Ctrl+C")
    print()
    serve(site, host=cfg.host, port=cfg.port, threads=cfg.threads, ident="IT-NGMK",
          max_request_body_size=200 * 1024 * 1024)


if __name__ == "__main__":
    main()
