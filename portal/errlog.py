"""Ошибки сервера (500) — в файл data/logs/errors.log и в «Администрирование → Обслуживание».

На сервере без интернета журнал контейнера смотрят редко и он теряется при пересоздании; поэтому любая
необработанная ошибка любого приложения портала (портал, «Заявки», «Учёт» — сигнал Flask got_request_exception)
записывается сюда с полным текстом, а человеку на странице ошибки — её номер (администратору — и суть).
Файл — по 1 МБ, хранятся 3; запись — блок «=== номер время метод путь логин» + traceback.
"""
import os
import secrets
import threading
import traceback
from datetime import datetime

FILE = os.path.join("logs", "errors.log")
MAX = 1024 * 1024
_state = {"path": None}
_lock = threading.Lock()


def init(cfg):
    """Включить запись и подписаться на ошибки всех Flask-приложений процесса."""
    _state["path"] = os.path.join(cfg.data_dir, FILE)
    os.makedirs(os.path.dirname(_state["path"]), exist_ok=True)
    from flask import got_request_exception
    got_request_exception.connect(_on_error)


def _on_error(sender, exception, **_):
    from flask import g, request
    try:
        from . import sso
        who = (sso.identity(request) or {}).get("login", "")
    except Exception:
        who = ""
    g.error_id = record(f"{request.method} {request.script_root}{request.path}", who, exception)


def record(where, who, exc):
    """Записать ошибку -> её номер (показывается человеку, по нему ищут в «Обслуживании»)."""
    eid = secrets.token_hex(3)
    text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    block = f"=== {eid}\t{datetime.now().isoformat(timespec='seconds')}\t{where}\t{who}\n{text.rstrip()}\n"
    path = _state["path"]
    if not path:
        return eid
    with _lock:
        try:
            if os.path.exists(path) and os.path.getsize(path) > MAX:
                for i in (2, 1):  # errors.log.2 <- .1 <- errors.log
                    if os.path.exists(f"{path}.{i}"):
                        os.replace(f"{path}.{i}", f"{path}.{i + 1}")
                os.replace(path, f"{path}.1")
            with open(path, "a", encoding="utf-8") as f:
                f.write(block)
        except OSError:
            pass
    return eid


def read(cfg, limit=30):
    """Последние ошибки (новые сверху): [dict(id, at, where, who, text, title)]."""
    path = os.path.join(cfg.data_dir, FILE)
    out = []
    for p in (path, f"{path}.1", f"{path}.2", f"{path}.3"):
        try:
            with open(p, encoding="utf-8") as f:
                blocks = f.read().split("=== ")[1:]
        except OSError:
            continue
        for b in reversed(blocks):
            head, _, text = b.partition("\n")
            parts = head.split("\t")
            if len(parts) < 3:
                continue
            try:
                at = datetime.fromisoformat(parts[1])
            except ValueError:
                continue
            lines = [x for x in text.strip().splitlines() if x.strip()]
            out.append(dict(id=parts[0], at=at, where=parts[2], who=parts[3] if len(parts) > 3 else "",
                            text=text.strip(), title=lines[-1] if lines else ""))
            if len(out) >= limit:
                return out
    return out
