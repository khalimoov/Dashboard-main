"""Настройки всей системы: файл config.ini в корне it-portal; переменные окружения IT_* важнее файла.

Одна база PostgreSQL, в ней схемы: core (портал: пользователи, учреждения, AD, сессии), zayavki («Mercury»),
asset («Athena-отдела»), links («Ссылки»), chat (чат), kb (база знаний). У каждой схемы может быть свой пользователь базы (manage.py setup-roles):
[database] user_<схема> / password_<схема>; без них все работают под общим [database] user.
"""
import configparser
import os

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

TRUE = ("1", "true", "yes", "on", "да")
SCHEMAS = ("core", "zayavki", "asset", "links", "chat", "kb", "tasks")  # схемы приложений; новое приложение — сюда же


class Config:
    def __init__(self, path=None):
        self.path = path or os.environ.get("IT_CONFIG") or os.path.join(ROOT_DIR, "config.ini")
        ini = configparser.ConfigParser(interpolation=None)
        ini.read(self.path, encoding="utf-8")

        def get(section, key, env, default=""):
            return os.environ.get(env) or ini.get(section, key, fallback=default)

        def path_(v):
            return v if os.path.isabs(v) else os.path.join(ROOT_DIR, v)

        self.data_dir = path_(get("app", "data_dir", "IT_DATA", "data"))
        # 0.0.0.0 — открыт в сети; за nginx — 127.0.0.1, чтобы в обход прокси не зайти
        self.host = get("app", "host", "IT_HOST", "0.0.0.0")
        self.port = int(get("app", "port", "IT_PORT", "8000"))
        # сколько прокси стоит перед программой: им доверяются X-Forwarded-For / -Proto / -Host; 0 — прокси нет
        self.proxies = int(get("app", "proxies", "IT_PROXIES", "0") or 0)
        # сайт открывают по https:// (через nginx): cookie только по HTTPS, http:// перенаправляется, HSTS
        self.https = get("app", "https", "IT_HTTPS", "0").strip().lower() in TRUE
        self.secret = get("app", "secret", "IT_SECRET")
        self.threads = int(get("app", "threads", "IT_THREADS", "16") or 16)
        self.database = dict(
            host=get("database", "host", "IT_DB_HOST", "127.0.0.1"),
            port=int(get("database", "port", "IT_DB_PORT", "5432")),
            database=get("database", "name", "IT_DB_NAME", "it_portal"),
            user=get("database", "user", "IT_DB_USER", "it_portal"),
            password=get("database", "password", "IT_DB_PASSWORD"),
        )
        # свой пользователь базы у каждого приложения (manage.py setup-roles): пишет только в свою схему
        self.schema_users = {s: (ini.get("database", f"user_{s}", fallback=""), ini.get("database", f"password_{s}", fallback=""))
                             for s in SCHEMAS}
        # «Mercury»: как делать PDF — auto | word | libreoffice | off
        self.pdf = get("zayavki", "pdf", "IT_PDF", "auto")
        # «Athena»: архив накладных (сканы); пусто — data/asset-docs
        self.asset_docs = path_(get("asset", "docs_path", "IT_ASSET_DOCS", os.path.join("data", "asset-docs")))
        # «Athena»: опрос адресов сети в фоне (на тестовом компьютере можно выключить)
        self.netscan = get("asset", "netscan", "IT_NETSCAN", "1").strip().lower() in TRUE
        # резервные копии (manage.py backup): куда и сколько последних хранить
        self.backup_dir = path_(get("backup", "dir", "IT_BACKUP_DIR", "backup"))
        self.backup_keep = int(get("backup", "keep", "IT_BACKUP_KEEP", "14") or 14)
        # предупреждать ли на главном экране, что копии давно не было (на тестовом компьютере можно выключить)
        self.backup_warn = get("backup", "warn", "IT_BACKUP_WARN", "1").strip().lower() in TRUE
        # отчёт второго сервера, который забирает копии (deploy/offsite) — показывается в «Обслуживании»
        self.offsite_report = get("backup", "offsite_report", "IT_OFFSITE_REPORT", "/var/lib/itportal-pull/report.json")
        # чат: файлы до max_mb за одно сообщение, хранятся files_days дней (0 — всегда);
        # доставка сообщений — свой маленький сервер на events_port (portal/chat/events.py)
        self.chat_max_mb = int(get("chat", "max_mb", "IT_CHAT_MAX_MB", "50") or 50)
        self.chat_files_days = int(get("chat", "files_days", "IT_CHAT_FILES_DAYS", "180") or 0)
        self.chat_events_port = int(get("chat", "events_port", "IT_CHAT_EVENTS_PORT", "8101") or 0)
        # доставку запускает сам портал (no — отдельно: python -m portal.chat.events)
        self.chat_events_inline = get("chat", "events_inline", "IT_CHAT_EVENTS_INLINE", "1").strip().lower() in TRUE
        # где браузер берёт доставку: пусто — сам (за nginx — /chat/events, без него — тот же адрес, порт events_port)
        self.chat_events_url = get("chat", "events_url", "IT_CHAT_EVENTS_URL", "")
        # что считать медленным (запись в data/logs/slow.log, страница «Обслуживание»), мс
        self.slow_page_ms = int(get("app", "slow_page_ms", "IT_SLOW_PAGE_MS", "1000") or 1000)
        self.slow_sql_ms = int(get("app", "slow_sql_ms", "IT_SLOW_SQL_MS", "300") or 300)

    def describe_db(self):
        d = self.database
        return f"{d['user']}@{d['host']}:{d['port']}/{d['database']}"

    def db_params(self, schema):
        """Подключение приложения со схемой schema: свой пользователь базы, если он заведён (setup-roles)."""
        d = dict(self.database)
        user, password = self.schema_users.get(schema, ("", ""))
        if user:
            d.update(user=user, password=password)
        return d

    def dsn(self, schema):
        """Строка подключения libpq (для psycopg в «Athena») с нужной схемой."""
        d = self.db_params(schema)

        def q(v):
            return "'" + str(v).replace("\\", "\\\\").replace("'", "\\'") + "'"
        return (f"host={q(d['host'])} port={d['port']} dbname={q(d['database'])} user={q(d['user'])} "
                f"password={q(d['password'])} options={q('-c search_path=' + schema)} "
                f"application_name={q('it-portal ' + schema)}")
