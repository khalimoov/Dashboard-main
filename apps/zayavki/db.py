"""PostgreSQL: пул подключений, запросы с именованными параметрами (:name), транзакции, миграции.

    db = get_db()
    rows = db.all("SELECT * FROM persons WHERE fio_key = :k", k=key)
    with db.tx():
        db.run("UPDATE ...", ...)
"""
import glob
import os
import threading
import time
from contextlib import contextmanager

import pg8000.native
from flask import current_app, g
from portal import slowlog

from .config import PKG_DIR, SCHEMA

MIGRATIONS_DIR = os.path.join(PKG_DIR, "migrations")
MIGRATION_LOCK = 7_351_001  # ключ pg_advisory_lock: две копии программы не накатывают миграции одновременно

DatabaseError = pg8000.native.DatabaseError
InterfaceError = pg8000.native.InterfaceError


class Database:
    """Одно подключение к PostgreSQL. Вне with db.tx() каждый запрос фиксируется сразу."""

    def __init__(self, con):
        self.con = con
        self.schema = SCHEMA
        self._in_tx = False

    def _q(self, sql, params):
        """Запрос с замером: дольше порога — в журнал медленного (portal/slowlog.py)."""
        t = time.perf_counter()
        try:
            return self.con.run(sql, **params)
        finally:
            slowlog.sql((time.perf_counter() - t) * 1000, self.schema, sql)

    def all(self, sql, **params):
        rows = self._q(sql, params)
        if not self.con.columns:
            return []
        names = [c["name"] for c in self.con.columns]
        return [dict(zip(names, r)) for r in rows]

    def one(self, sql, **params):
        rows = self.all(sql, **params)
        return rows[0] if rows else None

    def value(self, sql, **params):
        rows = self._q(sql, params)
        return rows[0][0] if rows else None

    def run(self, sql, **params):
        self._q(sql, params)
        return self.con.row_count

    def insert(self, sql, **params):
        """INSERT ... RETURNING id -> id"""
        return self.value(sql, **params)

    @contextmanager
    def tx(self):
        if self._in_tx:  # вложенная транзакция — часть внешней
            yield self
            return
        self.con.run("START TRANSACTION")
        self._in_tx = True
        try:
            yield self
        except BaseException:
            self._in_tx = False
            try:
                self.con.run("ROLLBACK")
            except (DatabaseError, InterfaceError):
                pass
            raise
        self._in_tx = False
        self.con.run("COMMIT")

    def close(self):
        try:
            self.con.close()
        except (DatabaseError, InterfaceError, OSError):
            pass


class Pool:
    """Простой пул: подключение по SCRAM на чистом Python небыстрое, поэтому переиспользуем."""

    def __init__(self, params, size=8):
        self.params = params
        self.size = size
        self._idle = []
        self._lock = threading.Lock()

    def connect(self):
        # своя схема в общей базе портала: таблицы пишутся без схемы, core.* — с ней
        return Database(pg8000.native.Connection(application_name="it-portal zayavki", timeout=30,
                                                 startup_params={"search_path": SCHEMA}, **self.params))

    def get(self):
        while True:
            with self._lock:
                item = self._idle.pop() if self._idle else None
            if item is None:
                return self.connect()
            db, since = item
            if time.monotonic() - since < 30:
                return db
            try:  # давно лежало — проверить, что сервер не закрыл соединение
                db.value("SELECT 1")
                return db
            except (DatabaseError, InterfaceError, OSError):
                db.close()

    def put(self, db, broken=False):
        if db._in_tx:
            broken = True
        with self._lock:
            if not broken and len(self._idle) < self.size:
                self._idle.append((db, time.monotonic()))
                return
        db.close()

    @contextmanager
    def connection(self):
        db = self.get()
        broken = False
        try:
            yield db
        except (InterfaceError, OSError):
            broken = True
            raise
        finally:
            self.put(db, broken)


def get_db():
    if "db" not in g:
        g.db = current_app.extensions["db_pool"].get()
    return g.db


def release_db(exc=None):
    db = g.pop("db", None)
    if db is not None:
        current_app.extensions["db_pool"].put(db, broken=isinstance(exc, (InterfaceError, OSError)))


def migrate(db):
    """Накатить новые файлы migrations/NNNN_*.sql по порядку."""
    db.run("SELECT pg_advisory_lock(:k)", k=MIGRATION_LOCK)
    try:
        if not db.value("SELECT 1 FROM pg_namespace WHERE nspname = :s", s=SCHEMA):  # нет права создавать схемы
            db.run(f"CREATE SCHEMA {SCHEMA}")
        db.run(f"SET search_path TO {SCHEMA}")
        db.run("CREATE TABLE IF NOT EXISTS schema_migrations (version integer PRIMARY KEY, name text NOT NULL, "
               "applied_at timestamptz NOT NULL DEFAULT now())")
        done = {r["version"] for r in db.all("SELECT version FROM schema_migrations")}
        applied = []
        for path in sorted(glob.glob(os.path.join(MIGRATIONS_DIR, "*.sql"))):
            name = os.path.basename(path)
            version = int(name.split("_", 1)[0])
            if version in done:
                continue
            with open(path, encoding="utf-8") as f:
                sql = f.read()
            with db.tx():
                db.con.run(sql)  # без параметров — простой протокол, можно несколько команд
                db.run("INSERT INTO schema_migrations(version, name) VALUES(:v, :n)", v=version, n=name)
            applied.append(name)
        return applied
    finally:
        db.run("SELECT pg_advisory_unlock(:k)", k=MIGRATION_LOCK)


def reset_sequences(db):
    """После вставки строк с явными id (перенос из SQLite) — сдвинуть счётчики."""
    for r in db.all("SELECT table_name FROM information_schema.columns WHERE table_schema = :s "
                    "AND column_name='id' AND is_identity='YES'", s=SCHEMA):
        t = r["table_name"]
        db.run(f"SELECT setval(pg_get_serial_sequence('{t}', 'id'), COALESCE((SELECT max(id) FROM {t}), 0) + 1, false)")
