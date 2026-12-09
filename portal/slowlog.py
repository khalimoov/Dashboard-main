"""Запись медленного — чтобы о нагрузке судить по цифрам, а не гадать.

Пишется в data/logs/slow.log (по 1 МБ, хранятся 5 файлов), строка — через табуляцию:
    время  вид  мс  что  подробности
виды:
    page   страница дольше [app] slow_page_ms (1000 мс): метод и путь (без параметров), код ответа, кто
    sql    запрос к базе дольше [app] slow_sql_ms (300 мс): схема и начало текста запроса (без значений)
    queue  все потоки сервера заняты, запросы ждут в очереди (сообщение waitress «Task queue depth»)
Смотреть: «Администрирование → Обслуживание» (read()).
"""
import logging
import logging.handlers
import os
import re
import threading
import time
from datetime import datetime

FILE = os.path.join("logs", "slow.log")
_log = logging.getLogger("it-portal.slow")
_log.propagate = False
_state = {"page": 1000, "sql": 300, "path": None}
_lock = threading.Lock()


def init(cfg):
    """Включить запись (один раз при запуске сайта)."""
    with _lock:
        _state.update(page=cfg.slow_page_ms, sql=cfg.slow_sql_ms, path=os.path.join(cfg.data_dir, FILE))
        if _log.handlers:
            return
        os.makedirs(os.path.dirname(_state["path"]), exist_ok=True)
        h = logging.handlers.RotatingFileHandler(_state["path"], maxBytes=1024 * 1024, backupCount=5, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(message)s"))
        _log.addHandler(h)
        _log.setLevel(logging.INFO)
        logging.getLogger("waitress.queue").addHandler(_QueueHandler())


class _QueueHandler(logging.Handler):
    """waitress: «Task queue depth is N» — запросов больше, чем потоков."""

    def emit(self, record):
        msg = record.getMessage()
        m = re.search(r"(\d+)", msg)
        _write("queue", 0, f"в очереди {m.group(1)}" if m else "очередь", msg)


def _clean(v, n):
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n]


def _write(kind, ms, what, extra=""):
    if not _log.handlers:
        return
    _log.info("\t".join((datetime.now().isoformat(timespec="seconds"), kind, str(int(ms)), _clean(what, 300),
                         _clean(extra, 400))))


def page(ms, method, path, status, who=""):
    if ms >= _state["page"]:
        _write("page", ms, f"{method} {path}", f"{status} {who}".strip())


def sql(ms, schema, text):
    if ms >= _state["sql"]:
        _write("sql", ms, schema, text)


class timed:
    """with slowlog.timed(schema, sql): ... — запрос к базе дольше порога попадёт в журнал."""

    def __init__(self, schema, text):
        self.schema, self.text = schema, text

    def __enter__(self):
        self.t = time.perf_counter()
        return self

    def __exit__(self, *exc):
        sql((time.perf_counter() - self.t) * 1000, self.schema, self.text)
        return False


def wsgi(app):
    """Прослойка вокруг всего сайта: время ответа каждой страницы (до конца отдачи)."""
    from . import sso

    def middleware(environ, start_response):
        t = time.perf_counter()
        status = {}

        def sr(st, headers, exc_info=None):
            status["s"] = st.split(" ", 1)[0]
            return start_response(st, headers, exc_info)

        result = app(environ, sr)
        return _Timed(result, lambda: page((time.perf_counter() - t) * 1000, environ.get("REQUEST_METHOD", ""),
                                           (environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", "")),
                                           status.get("s", ""), (environ.get(sso.ENV_KEY) or {}).get("login", "")))
    return middleware


class _Timed:
    def __init__(self, result, done):
        self.result, self.done = result, done

    def __iter__(self):
        return iter(self.result)

    def close(self):
        try:
            if hasattr(self.result, "close"):
                self.result.close()
        finally:
            self.done()


def read(cfg, limit=500):
    """Последние записи (новые сверху): [dict(at, kind, ms, what, extra)]."""
    path = os.path.join(cfg.data_dir, FILE)
    rows = []
    for p in [path] + [f"{path}.{i}" for i in range(1, 6)]:
        try:
            with open(p, encoding="utf-8") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        for line in reversed(lines):
            parts = line.split("\t")
            if len(parts) < 4:
                continue
            try:
                rows.append(dict(at=datetime.fromisoformat(parts[0]), kind=parts[1], ms=int(parts[2]), what=parts[3],
                                 extra=parts[4] if len(parts) > 4 else ""))
            except ValueError:
                continue
            if len(rows) >= limit:
                return rows
    return rows
