"""Колокольчик в шапке портала (_shell_top.html, static/shell.js): системные уведомления тому, кому они нужны —
резервные копии («Обслуживание»: главный и кому он открыл), сбои загрузки из AD (администраторы портала).
Список — по запросу /notices/api (views/home.py), а не в каждой странице. id меняется вместе с состоянием
(«копия не удалась 17.11» ≠ «копии нет с 15.11»): просмотренное браузер помнит по id, новое — снова со счётчиком."""
from datetime import datetime

from flask import current_app, url_for

from . import apps, backup
from .auth import can_health


def wanted(u):
    """Кому вообще есть что показать — у остальных колокольчика нет."""
    return bool(u and (u.get("is_admin") or can_health(u)))


def for_user(db, u):
    out = []
    if can_health(u):
        b = _backup()
        if b:
            out.append(dict(id="backup:" + b[0], text=b[1], url=url_for("admin.health")))
    if u.get("is_admin"):
        from . import ad
        za = apps.get("zayavki")
        if za and za.ad_blocked():
            out.append(dict(id="ad:blocked", text="Пропало много учёток в AD — нужна проверка", url=url_for("admin.ad_page")))
        elif ad.alert_needed(db):
            last = db.value("SELECT max(id) FROM ad_sync_log WHERE NOT ok")
            out.append(dict(id=f"ad:fail:{last}", text="Ошибка загрузки из AD", url=url_for("admin.ad_page")))
    return out


def _backup():
    """(ключ состояния, текст) — если резервной копии нет, она не удалась, старше полутора суток или не дошла
    до второго сервера; иначе None."""
    cfg = current_app.config["IT_CONFIG"]
    if not cfg.backup_warn:  # [backup] warn = no — тестовый компьютер, копии не нужны
        return None
    st = backup.last_status(cfg)
    if not st:
        return "none", "Резервных копий ещё не было"
    day = st["at"].strftime("%Y%m%d")
    if not st["ok"]:
        return "fail:" + day, "Последняя резервная копия не удалась"
    if (datetime.now() - st["at"]).total_seconds() > 36 * 3600:
        return "old:" + day, f"Резервной копии не было с {st['at'].strftime('%d.%m.%Y')}"
    off = backup.offsite_alert(cfg)  # копия на втором сервере
    return ("offsite:" + day, off) if off else None
