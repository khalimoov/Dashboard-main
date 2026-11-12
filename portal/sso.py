"""Единый вход: одна cookie на весь сайт, сессии — в core.sessions.

Портал заводит сессию при входе; «Заявки ИТ» и «Учёт ИТ» по той же cookie узнают, кто пришёл (identity), и уже
сами решают, что ему можно (свой профиль пользователя). Выход в любом месте закрывает сессию везде.

В cookie — случайный токен, в базе — только его SHA-256: утечка базы не даёт готовых cookie.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

COOKIE = "itngmk_sid"
IDLE = timedelta(hours=12)        # без работы 12 часов — вход заново
ABSOLUTE = timedelta(days=14)     # и не дольше двух недель с момента входа
TOUCH_EVERY = timedelta(minutes=1)
ENV_KEY = "itngmk.identity"

_state = {"pool": None, "https": False}

USER_COLS = ("u.id, u.login, u.name, u.source, u.is_admin, u.org_id, u.must_change_password, u.active, "
             "u.links_access, u.can_news, u.is_owner, u.position, u.avatar_v, u.status_emoji, u.status_text, u.status_until")


def init(pool, https=False):
    """pool — пул подключений к схеме core (portal.db.Pool)."""
    _state.update(pool=pool, https=https)


def _hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _now():
    return datetime.now(timezone.utc)


def create(db, user_id, ip="", agent=""):
    """Новая сессия пользователя -> токен для cookie. db — подключение к схеме core."""
    token = secrets.token_urlsafe(32)
    now = _now()
    db.run("INSERT INTO sessions(token_hash, user_id, expires_at, ip, agent) VALUES(:h, :u, :e, :ip, :a)",
           h=_hash(token), u=user_id, e=min(now + IDLE, now + ABSOLUTE), ip=ip[:100], a=agent[:300])
    db.run("DELETE FROM sessions WHERE expires_at < now()")  # заодно — просроченные
    return token


def identity(request):
    """Кто вошёл (dict из core.users) или None. Один запрос к базе на HTTP-запрос."""
    env = request.environ
    if ENV_KEY in env:
        return env[ENV_KEY]
    env[ENV_KEY] = None
    token = request.cookies.get(COOKIE)
    if not token or len(token) > 200:
        return None
    with _state["pool"].connection() as db:
        row = db.one(f"SELECT {USER_COLS}, s.created_at AS s_created, s.seen_at AS s_seen, s.expires_at AS s_expires "
                     "FROM sessions s JOIN users u ON u.id = s.user_id "
                     "WHERE s.token_hash = :h AND u.active AND u.deleted_at IS NULL", h=_hash(token))
        if not row:
            return None
        now = _now()
        if row["s_expires"] < now:
            db.run("DELETE FROM sessions WHERE token_hash = :h", h=_hash(token))
            return None
        if now - row["s_seen"] > TOUCH_EVERY:  # продлить «без работы 12 часов», но не чаще раза в минуту
            db.run("UPDATE sessions SET seen_at = now(), expires_at = :e WHERE token_hash = :h",
                   h=_hash(token), e=min(now + IDLE, row["s_created"] + ABSOLUTE))
    user = {k: v for k, v in row.items() if not k.startswith("s_")}
    env[ENV_KEY] = user
    return user


def destroy(db, request):
    """Выход: закрыть сессию этого браузера."""
    token = request.cookies.get(COOKIE)
    if token:
        db.run("DELETE FROM sessions WHERE token_hash = :h", h=_hash(token))


def destroy_user(db, user_id, keep_request=None):
    """Закрыть все сессии пользователя (смена пароля, отключение), кроме текущей, если она указана."""
    keep = keep_request.cookies.get(COOKIE) if keep_request is not None else None
    db.run("DELETE FROM sessions WHERE user_id = :u AND token_hash <> :k", u=user_id, k=_hash(keep) if keep else "")


def set_cookie(resp, token):
    resp.set_cookie(COOKIE, token, httponly=True, samesite="Lax", secure=_state["https"], path="/",
                    max_age=int(ABSOLUTE.total_seconds()))
    return resp


def clear_cookie(resp):
    resp.delete_cookie(COOKIE, path="/", httponly=True, samesite="Lax", secure=_state["https"])
    return resp


def login_url(next_path="/"):
    """Страница входа портала с возвратом туда, где человек был (путь от корня сайта)."""
    return "/login?next=" + quote(next_path or "/", safe="/")


def back_path(request):
    """Полный путь текущего запроса от корня сайта (с префиксом приложения): /zayavki/requests/5?x=1."""
    qs = request.query_string.decode("latin-1")
    return request.script_root + request.path + ("?" + qs if qs else "")
