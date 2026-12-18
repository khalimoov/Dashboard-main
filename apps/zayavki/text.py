"""Текстовые помощники: нормализация для поиска, сокращение Ф.И.О., даты."""
import re
from datetime import date, datetime


def norm(s):
    """Ключ для поиска и сравнения: нижний регистр, «ё» -> «е», один пробел."""
    return re.sub(r"\s+", " ", str(s or "").lower().replace("ё", "е")).strip()


def norm_loose(s):
    """Как norm(), но без кавычек и знаков препинания — для сравнения названий ресурсов."""
    return re.sub(r"[\s“”«»\"'.,]+", " ", str(s or "").lower()).strip()


def short_fio(fio):
    """«Ахмедов Алишер Анвар угли» -> «Ахмедов А.А.»"""
    parts = [p for p in re.split(r"\s+", (fio or "").strip()) if p]
    if not parts:
        return ""
    initials = "".join(p[0].upper() + "." for p in parts[1:3])
    return f"{parts[0]} {initials}".strip()


def info_full(item):
    """«Информация, связи» целиком: текст и с новой строки — IP-адреса ПК сотрудников, если они добавлены."""
    return "\n".join(x for x in (item.get("info"), item.get("ip")) if x)


def _local(v):
    if isinstance(v, datetime) and v.tzinfo:
        return v.astimezone()
    return v


def fmt_date(v):
    """date / datetime / 'YYYY-MM-DD' -> 'ДД.ММ.ГГГГ'"""
    v = _local(v)
    if isinstance(v, (date, datetime)):
        return v.strftime("%d.%m.%Y")
    try:
        return datetime.strptime(str(v)[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
    except (TypeError, ValueError):
        return v or ""


def fmt_dt(v):
    v = _local(v)
    return v.strftime("%d.%m.%Y %H:%M") if isinstance(v, datetime) else (v or "")


def parse_date(s):
    try:
        return datetime.strptime(str(s or "").strip(), "%Y-%m-%d").date()
    except ValueError:
        return None
