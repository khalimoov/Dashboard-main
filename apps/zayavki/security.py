"""Защита на уровне всего приложения: CSRF, заголовки безопасности, HTTPS за обратным прокси, безопасные переходы.

CSRF: изменяющий запрос (POST, PUT, DELETE…) принимается, только если он пришёл со страниц самой программы —
браузер сам ставит заголовок Origin (или Referer), подделать его чужая страница не может. Плюс cookie сессии
SameSite=Lax: на запросы с чужих сайтов браузер её не отправляет.
"""
from datetime import timedelta
from urllib.parse import unquote, urlsplit

from flask import abort, jsonify, request
from werkzeug.middleware.proxy_fix import ProxyFix

from portal.security import CSP  # noqa: F401 — общая для всего сайта (portal/security.py)

SESSION_LIFETIME = timedelta(hours=12)  # без работы 12 часов — вход заново
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def safe_path(url, default="/"):
    """Куда вернуться после входа / действия: только путь внутри программы. Отсекает «//сайт», «/\\сайт»,
    «http://…», управляющие символы — иначе ссылкой ?next= уводят на чужой сайт."""
    url, plain = str(url or ""), unquote(str(url or ""))  # и закодированные «%5C», «%2F%2F»
    if (not url.startswith("/") or plain.startswith("//") or "\\" in plain
            or any(ord(c) < 32 for c in plain) or urlsplit(url).netloc or urlsplit(url).scheme):
        return default
    return url


def app_path(url, default):
    """Куда вернуться (?next=, поле back): путь внутри «Заявок» (без /zayavki) — с префиксом приложения;
    чужое или кривое — default (уже готовый адрес, например из url_for)."""
    url = safe_path(url, "")
    return request.script_root + url if url else default


def json_body():
    """Тело JSON-запроса. Только с Content-Type: application/json — такой запрос чужая страница
    не может отправить без разрешения (CORS), в отличие от формы с text/plain."""
    if not request.is_json:
        _fail(415, "Нужен Content-Type: application/json")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        _fail(400, "Неверный JSON")
    return data


def _fail(code, msg):
    resp = jsonify(error=msg)
    resp.status_code = code
    abort(resp)


def _same_origin():
    """Запрос пришёл со страницы этой же программы: Origin, а если его нет — Referer, совпадают с адресом сайта."""
    src = request.headers.get("Origin") or request.headers.get("Referer") or ""
    if not src or src == "null":
        return False
    u = urlsplit(src)
    return u.scheme == request.scheme and u.netloc.lower() == request.host.lower()


def init(app, cfg):
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=cfg.https,
        PERMANENT_SESSION_LIFETIME=SESSION_LIFETIME,
        PREFERRED_URL_SCHEME="https" if cfg.https else "http",
    )
    if cfg.proxies:
        # за nginx / IIS: настоящие адрес клиента, схема (https) и имя сайта — из заголовков прокси.
        # Доверяем ровно cfg.proxies прокси: иначе заголовки X-Forwarded-* мог бы подставить кто угодно
        n = cfg.proxies
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=n, x_proto=n, x_host=n, x_port=n)

    @app.before_request
    def csrf_check():
        if request.method in UNSAFE_METHODS and not _same_origin():
            app.logger.warning("CSRF: отклонён %s %s, Origin=%r Referer=%r", request.method, request.path,
                               request.headers.get("Origin"), request.headers.get("Referer"))
            msg = "Запрос отклонён: он пришёл не со страницы программы. Обновите страницу и повторите."
            if request.path.startswith("/api/") or request.is_json:
                return jsonify(error=msg), 403
            return msg, 403, {"Content-Type": "text/plain; charset=utf-8"}

    @app.before_request
    def https_only():
        if cfg.https and not request.is_secure and request.method in ("GET", "HEAD"):
            return app.redirect(request.url.replace("http://", "https://", 1), 301)

    @app.after_request
    def headers(resp):
        h = resp.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "SAMEORIGIN")
        h.setdefault("Referrer-Policy", "same-origin")
        if resp.mimetype == "text/html":  # PDF и картинкам CSP не нужна (и мешает встроенному просмотрщику PDF)
            h.setdefault("Content-Security-Policy", CSP)
        if cfg.https:
            h.setdefault("Strict-Transport-Security", "max-age=31536000")
        return resp
