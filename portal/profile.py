"""Профиль пользователя: фото, ФИО, должность, статус (смайлик + надпись, на какое время).

Меняет сам человек на странице «Мой профиль» (views/profile.py); ФИО и должность — ещё и администратор (карточка
пользователя). Логин, способ входа, учреждение — только администратор.

Фото: браузер присылает уже обрезанный квадрат, сервер всё равно открывает его заново (Pillow) и пересохраняет
JPEG 256×256 — так в базу не попадёт ни «картинка со скриптом», ни 20-мегабайтная фотография. Хранится в core.avatars,
адрес — /avatar/<id>?v=<номер фото> (номер меняется с каждым новым фото, поэтому кешировать можно надолго).
"""
import io
import re
from datetime import datetime, timedelta

MAX_NAME = 120
MAX_POSITION = 120
MAX_STATUS = 80
MAX_EMOJI = 16          # смайлик бывает из нескольких символов (флаги, профессии, цвет кожи)
MAX_PRESETS = 20        # своих статусов у человека
MAX_PHOTO = 10 * 1024 * 1024
AVATAR_SIZE = 256

# стандартные статусы — у всех; свои человек добавляет на странице профиля
STANDARD = [
    ("📅", "На совещании"), ("🍽️", "Обед"), ("🔧", "На выезде в цехе"), ("🚗", "В дороге"),
    ("🏠", "Работаю удалённо"), ("🎧", "Занят, пишите"), ("🤒", "Болею"), ("🏖️", "В отпуске"), ("🎓", "На обучении"),
]

# «убрать статус»: код -> подпись (время считает until())
UNTIL = {"": "Не убирать", "30m": "Через 30 минут", "1h": "Через 1 час", "4h": "Через 4 часа",
         "today": "Сегодня в конце дня", "week": "Через неделю"}


def until(code, now=None):
    """Когда убрать статус (время сервера) или None — не убирать."""
    now = now or datetime.now().astimezone()
    if code == "30m":
        return now + timedelta(minutes=30)
    if code == "1h":
        return now + timedelta(hours=1)
    if code == "4h":
        return now + timedelta(hours=4)
    if code == "today":
        return now.replace(hour=23, minute=59, second=59, microsecond=0)
    if code == "week":
        return now + timedelta(days=7)
    return None


def status_of(u, now=None):
    """Действующий статус (emoji, text) или ('', ''), если не задан или уже истёк."""
    if not u or not (u.get("status_emoji") or u.get("status_text")):
        return "", ""
    end = u.get("status_until")
    if end and end <= (now or datetime.now().astimezone()):
        return "", ""
    return u.get("status_emoji") or "", u.get("status_text") or ""


def clean_text(v, n):
    return " ".join(str(v or "").split())[:n]


def clean_emoji(v):
    """Смайлик: только не-латиница и без пробелов/тегов, не длиннее MAX_EMOJI символов."""
    s = str(v or "").strip()[:MAX_EMOJI]
    if not s or re.search(r"[\x00-\x7f\s]", s.replace("‍", "").replace("️", "")):
        return ""
    return s


def initials(name):
    words = re.findall(r"[A-Za-zА-Яа-яЁё0-9]+", name or "")
    return "".join(w[0] for w in words[:2]).upper() or "?"


def public(u, now=None):
    """Что о человеке видят коллеги (чат, шапка): id, ФИО, должность, фото, статус."""
    e, s = status_of(u, now)
    return dict(id=u["id"], n=u["name"], p=u.get("position") or "", a=u.get("avatar_v") or 0, e=e, s=s,
                i=initials(u["name"]))


def avatar_jpeg(data):
    """Картинка из браузера -> JPEG AVATAR_SIZE×AVATAR_SIZE (по центру квадратом). ValueError — не картинка."""
    if not data or len(data) > MAX_PHOTO:
        raise ValueError("Фото — JPG, PNG или WebP до 10 МБ")
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 40_000_000  # «бомба» из огромной картинки не развернётся в память
    try:
        im = Image.open(io.BytesIO(data))
        if im.format not in ("JPEG", "PNG", "WEBP", "GIF", "BMP"):
            raise ValueError
        im.load()
    except Exception as e:  # noqa: BLE001 — любой сбой разбора = «не картинка»
        raise ValueError("Это не похоже на фото — нужен JPG, PNG или WebP") from e
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    im = ImageOps.fit(im, (AVATAR_SIZE, AVATAR_SIZE), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=86, optimize=True)
    return out.getvalue()


def presets(db, user_id):
    """Стандартные и свои статусы: [dict(id|None, e, t)]."""
    own = db.all("SELECT id, emoji, text FROM status_presets WHERE user_id = :u ORDER BY id", u=user_id)
    return ([dict(id=None, e=e, t=t) for e, t in STANDARD] +
            [dict(id=r["id"], e=r["emoji"], t=r["text"]) for r in own])
