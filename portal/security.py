"""Защита на уровне всего сайта: HTTPS за обратным прокси, CSRF, заголовки безопасности, безопасные переходы.

CSRF: изменяющий запрос (POST, PUT, DELETE…) принимается, только если он пришёл со страниц самого сайта — браузер
сам ставит заголовок Origin (или Referer), подделать его чужая страница не может. Плюс cookie SameSite=Lax.
"""
from urllib.parse import unquote, urlsplit

from flask import jsonify, request
from werkzeug.middleware.proxy_fix import ProxyFix

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
# Одна CSP на весь сайт — её берут и «Mercury», и «Athena». Скрипты и стили — только свои (inline разрешён:
# обработчики и тема в самих страницах); фреймы — только свои и blob: (предпросмотр бланков PDF в «Заявках»).
CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; object-src 'none'; "
       "frame-src 'self' blob:; frame-ancestors 'self'; base-uri 'self'; form-action 'self'")


def safe_path(url, default="/"):
    """Куда вернуться после входа: только путь внутри сайта. Отсекает «//сайт», «/\\сайт», «http://…» и
    управляющие символы — иначе ссылкой ?next= уводят на чужой сайт."""
    url, plain = str(url or ""), unquote(str(url or ""))
    if (not url.startswith("/") or plain.startswith("//") or "\\" in plain
            or any(ord(c) < 32 for c in plain) or urlsplit(url).netloc or urlsplit(url).scheme):
        return default
    return url


def same_origin():
    src = request.headers.get("Origin") or request.headers.get("Referer") or ""
    if not src or src == "null":
        return False
    u = urlsplit(src)
    return u.scheme == request.scheme and u.netloc.lower() == request.host.lower()


def init(app, cfg):
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=cfg.https,
                      PREFERRED_URL_SCHEME="https" if cfg.https else "http")

    @app.before_request
    def csrf_check():
        # программа уведомлений (views/notify.py) входит не по cookie, а своим ключом — CSRF ей не грозит
        if request.path.startswith("/notify/api/device/"):
            return None
        if request.method in UNSAFE_METHODS and not same_origin():
            app.logger.warning("CSRF: отклонён %s %s, Origin=%r Referer=%r, сайт видит себя как %s://%s "
                               "(Host=%r X-Forwarded-Proto=%r X-Forwarded-Host=%r)", request.method, request.path,
                               request.headers.get("Origin"), request.headers.get("Referer"), request.scheme,
                               request.host, request.headers.get("Host"), request.headers.get("X-Forwarded-Proto"),
                               request.headers.get("X-Forwarded-Host"))
            msg = "Запрос отклонён: он пришёл не со страницы сайта. Обновите страницу и повторите."
            if request.path.startswith("/api/") or request.is_json:
                return jsonify(error=msg), 403
            return msg, 403, {"Content-Type": "text/plain; charset=utf-8"}

    @app.after_request
    def headers(resp):
        h = resp.headers
        h.setdefault("X-Content-Type-Options", "nosniff")
        h.setdefault("X-Frame-Options", "SAMEORIGIN")
        h.setdefault("Referrer-Policy", "same-origin")
        if resp.mimetype == "text/html":
            h.setdefault("Content-Security-Policy", CSP)
        return resp


def _events_csp(app, cfg):
    """Доставка чата (portal/chat/events.py) без nginx живёт на своём порту — это другой «источник», и CSP
    (connect-src 'self') не дала бы к ней подключиться. Шапка портала на любой странице — и в «Заявках», и в «Учёте» —
    слушает новые сообщения (static/shell.js), поэтому во все CSP сайта добавляется адрес доставки."""
    fixed = ""
    if cfg.chat_events_url:
        o = urlsplit(cfg.chat_events_url)
        if not (o.scheme and o.netloc):
            return app  # относительный адрес — тот же сайт, 'self' хватает
        fixed = f"{o.scheme}://{o.netloc}"
    elif not cfg.chat_events_port:
        return app

    def wsgi(environ, start_response):
        if cfg.proxies and not fixed and environ.get("HTTP_X_FORWARDED_FOR"):
            return app(environ, start_response)  # через прокси доставка — по адресу самого сайта, 'self' хватает
        origin = fixed
        if not origin:
            host = urlsplit("//" + (environ.get("HTTP_HOST") or environ.get("SERVER_NAME") or "")).hostname or "localhost"
            origin = f"{environ.get('wsgi.url_scheme', 'http')}://{f'[{host}]' if ':' in host else host}:{cfg.chat_events_port}"

        def sr(status, headers, exc_info=None):
            out = []
            for k, v in headers:
                if k.lower() == "content-security-policy" and "connect-src 'self'" in v and origin not in v:
                    v = v.replace("connect-src 'self'", f"connect-src 'self' {origin}", 1)
                out.append((k, v))
            return start_response(status, out, exc_info)
        return app(environ, sr)
    return wsgi


def wrap_site(wsgi_app, cfg):
    """Весь сайт (портал + приложения): за прокси — настоящие адрес, схема и имя сайта из X-Forwarded-*;
    при https=1 — http:// перенаправляется на https://, и всем ответам — HSTS. В CSP — адрес доставки чата."""
    wsgi_app = _events_csp(wsgi_app, cfg)
    if cfg.proxies:
        n = cfg.proxies  # доверяем ровно стольким прокси: иначе X-Forwarded-* подставил бы кто угодно
        wsgi_app = ProxyFix(wsgi_app, x_for=n, x_proto=n, x_host=n, x_port=n, x_prefix=n)
    if not cfg.https:
        return wsgi_app
    inner = wsgi_app

    def https_only(environ, start_response):
        if environ.get("wsgi.url_scheme") != "https" and environ.get("REQUEST_METHOD") in ("GET", "HEAD"):
            host = environ.get("HTTP_HOST") or environ.get("SERVER_NAME", "")
            path = environ.get("SCRIPT_NAME", "") + environ.get("PATH_INFO", "")
            qs = environ.get("QUERY_STRING")
            start_response("301 Moved Permanently", [("Location", f"https://{host}{path}" + (f"?{qs}" if qs else "")),
                                                     ("Content-Length", "0")])
            return [b""]

        def sr(status, headers, exc_info=None):
            if not any(k.lower() == "strict-transport-security" for k, _ in headers):
                headers = list(headers) + [("Strict-Transport-Security", "max-age=31536000")]
            return start_response(status, headers, exc_info)
        return inner(environ, sr)
    return https_only
