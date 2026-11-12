"""Форматирование для страниц."""
from datetime import datetime, timezone

try:
    from zoneinfo import ZoneInfo
    LOCAL = ZoneInfo("Asia/Tashkent")
except Exception:  # noqa: BLE001 — нет базы часовых поясов (Windows без tzdata)
    LOCAL = None


def fmt_dt(v):
    if not v:
        return ""
    if isinstance(v, datetime):
        if v.tzinfo:
            v = v.astimezone(LOCAL) if LOCAL else v.astimezone()
        return v.strftime("%d.%m.%Y %H:%M")
    return str(v)


def now():
    return datetime.now(timezone.utc)
