"""«Ссылки»: разделы и ссылки на разработки (своя схема links: sections, links) и значки сайтов.
Подключение — своё (пул links_pool, свой пользователь базы, если он заведён: manage.py setup-roles);
журнал действий — в core.audit_log через подключение портала.

Значок (favicon) ищется так:
  1. сервер сам открывает сайт: <link rel="icon"> на странице, иначе /favicon.ico. Так берутся значки сайтов
     локальной сети (10.x, *.local) — сервер в той же сети;
  2. на сервере нет интернета, поэтому значок сайта в интернете приносит браузер администратора: страница берёт его
     у сервиса значков Яндекса (у него разрешён CORS) и отправляет сюда (views/links.py, /api/links/<id>/icon).
     Внутренние адреса Яндексу не отправляются — только публичные имена (public_host);
  3. localhost и 127.0.0.1 — это компьютер того, кто смотрит, а не сервер: такой значок браузер показывает напрямую,
     если не вышло — буквы.
"""
import ipaddress
import re
import ssl
import urllib.request
from base64 import b64decode

from flask import current_app, g
from html.parser import HTMLParser
from urllib.parse import unquote_to_bytes, urljoin, urlsplit

MAX_ICON = 256 * 1024      # значок больше — не значок
MAX_PAGE = 512 * 1024      # со страницы читаем только начало: <link rel="icon"> стоит в <head>
TIMEOUT = 4
COLORS = 8                 # цветов разделов на странице (sc-0 … sc-7)
LOCAL_SUFFIXES = (".local", ".lan", ".corp", ".internal", ".intranet", ".home", ".localdomain")


class LinkError(ValueError):
    pass


# ================================================================ подключение к схеме links

def get_db():
    """Подключение к схеме links на время запроса (возвращает release_db)."""
    if "links_db" not in g:
        g.links_db = current_app.extensions["links_pool"].get()
    return g.links_db


def release_db(exc=None):
    db = g.pop("links_db", None)
    if db is not None:
        from .db import InterfaceError
        current_app.extensions["links_pool"].put(db, broken=isinstance(exc, (InterfaceError, OSError)))


# ================================================================ разделы и ссылки

def state(db, admin):
    """Всё для страницы: разделы и ссылки. icon — адрес сохранённого значка или пусто.
    x — есть скрытая заметка: только администратору; сама заметка сюда не попадает никогда
    (её отдельно запрашивает администратор — views/links.py, link_secret)."""
    sections = [dict(id=s["id"], n=s["name"], c=s["color"]) for s in
                db.all("SELECT id, name, color FROM sections ORDER BY sort, id")]
    links = [dict(id=r["id"], s=r["section_id"], t=r["title"], u=r["url"], d=r["descr"], m=r["icon_mode"],
                  i=r["letters"], nw=r["new_tab"],
                  icon=f"/links/icon/{r['id']}?v={int(r['updated_at'].timestamp())}" if r["has_icon"] else "",
                  **(dict(x=r["has_secret"]) if admin else {}))
             for r in db.all("SELECT id, section_id, title, url, descr, icon_mode, letters, new_tab, updated_at, "
                             "icon IS NOT NULL AS has_icon, secret IS NOT NULL AS has_secret FROM links ORDER BY sort, id")]
    return dict(admin=bool(admin), sections=sections, links=links)


def norm_url(raw):
    """Адрес из формы: без схемы — http://; только http и https, с именем сервера."""
    u = (raw or "").strip()
    if u and not re.match(r"^[a-z][a-z0-9+.-]*://", u, re.I):
        u = "http://" + u
    p = urlsplit(u)
    if p.scheme.lower() not in ("http", "https") or not p.hostname:
        raise LinkError("Адрес — вида http://10.0.0.5:8080 или https://site.uz")
    if len(u) > 2000:
        raise LinkError("Слишком длинный адрес")
    return u


def section_name(db, name, sid=None):
    name = " ".join((name or "").split())
    if not name:
        raise LinkError("Укажите название раздела")
    if len(name) > 40:
        raise LinkError("Название раздела — не длиннее 40 знаков")
    other = db.value("SELECT id FROM sections WHERE lower(name) = lower(:n)", n=name)
    if other and other != sid:
        raise LinkError(f"Раздел «{name}» уже есть")
    return name


def color(v):
    try:
        return int(v) % COLORS
    except (TypeError, ValueError):
        return 0


def create_section(db, name, col):
    name = section_name(db, name)
    return db.insert("INSERT INTO sections(name, color, sort) "
                     "VALUES(:n, :c, COALESCE((SELECT max(sort) + 1 FROM sections), 0)) RETURNING id",
                     n=name, c=color(col))


# ================================================================ значки

def host_of(url):
    return (urlsplit(url).hostname or "").lower()


def is_local_host(host):
    """Адрес компьютера того, кто смотрит: сервер его не видит (для сервера это он сам)."""
    if host in ("localhost", "::1") or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def public_host(host):
    """Имя сайта в интернете — его значок можно спросить у внешнего сервиса. Внутренние адреса — нет."""
    if not host or is_local_host(host) or "." not in host or host.endswith(LOCAL_SUFFIXES):
        return False
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        return True


def sniff(data):
    """Тип картинки по первым байтам или None (не картинка)."""
    if not data:
        return None
    head = data[:512]
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    if head.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if b"<svg" in head.lower():
        return "image/svg+xml"
    return None


def tiny_png(data):
    """PNG 1×1 — так сервис значков отвечает «значка нет»."""
    return data.startswith(b"\x89PNG") and len(data) > 24 and data[16:24] == b"\x00\x00\x00\x01\x00\x00\x00\x01"


def check_icon(data):
    """(данные, тип) годного значка или LinkError."""
    if len(data) > MAX_ICON:
        raise LinkError("Файл значка больше 256 КБ — возьмите поменьше")
    mime = sniff(data)
    if not mime:
        raise LinkError("Значок — картинка PNG, ICO, SVG, GIF, JPEG или WEBP")
    if tiny_png(data):
        raise LinkError("Пустой значок")
    return data, mime


class _IconTags(HTMLParser):
    """Ссылки на значок из <head>: <link rel="icon" href="…">."""

    def __init__(self):
        super().__init__()
        self.found = []

    def handle_starttag(self, tag, attrs):
        if tag != "link":
            return
        a = {k.lower(): (v or "") for k, v in attrs}
        rel = a.get("rel", "").lower().split()
        if a.get("href") and ("icon" in rel or "apple-touch-icon" in rel):
            self.found.append(a["href"])


_SSL = ssl._create_unverified_context()  # noqa: S323 — внутренние сайты часто с самоподписанным сертификатом; это только значок


def _get(url, limit):
    req = urllib.request.Request(url, headers={"User-Agent": "IT-NGMK links", "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=TIMEOUT, context=_SSL) as r:  # noqa: S310 — только http(s), см. norm_url
        return r.read(limit + 1), r.headers.get_content_type()


def _data_uri(href):
    m = re.match(r"data:[^,]*?(;base64)?,(.*)$", href, re.S)
    if not m:
        return None
    return b64decode(m.group(2)) if m.group(1) else unquote_to_bytes(m.group(2))


def fetch_icon(url):
    """Значок сайта силами сервера: (данные, тип) или None. Сайт на компьютере пользователя (localhost) — None."""
    if is_local_host(host_of(url)):
        return None
    candidates = []
    try:
        page, ctype = _get(url, MAX_PAGE)
        if "html" in ctype:
            p = _IconTags()
            p.feed(page[:MAX_PAGE].decode("utf-8", "replace"))
            candidates = p.found
    except Exception:  # noqa: BLE001 — сайт не открылся: попробуем хотя бы /favicon.ico
        pass
    candidates = candidates[:3] + ["/favicon.ico"]  # не больше четырёх попыток: страница ждёт ответа
    seen = set()
    for href in candidates:
        try:
            if href.startswith("data:"):
                data = _data_uri(href)
            else:
                full = urljoin(url, href)
                if full in seen or urlsplit(full).scheme not in ("http", "https"):
                    continue
                seen.add(full)
                data, _ = _get(full, MAX_ICON)
            return check_icon(data or b"")
        except Exception:  # noqa: BLE001 — следующий вариант
            continue
    return None
