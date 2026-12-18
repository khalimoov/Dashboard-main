"""Единый вход: одна cookie на весь сайт, сессии — в core.sessions.

Портал заводит сессию при входе; «Mercury» и «Athena» по той же cookie узнают, кто пришёл (identity), и уже
сами решают, что ему можно (свой профиль пользователя). Выход в любом месте закрывает сессию везде.

В cookie — случайный токен, в базе — только его SHA-256: утечка базы не даёт готовых cookie.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

COOKIE = "itportal_sid"
IDLE = timedelta(hours=12)        # без работы 12 часов — вход заново
ABSOLUTE = timedelta(days=14)     # и не дольше двух недель с момента входа
TOUCH_EVERY = timedelta(minutes=1)
ENV_KEY = "itportal.identity"

_state = {"pool": None, "https": False}

USER_COLS = ("u.id, u.login, u.name, u.source, u.is_admin, u.org_id, u.must_change_password, u.active, "
             "u.links_access, u.links_edit, u.links_acc_view, u.links_acc_add, u.links_acc_edit, u.links_acc_delete, "
             "u.adm_view, u.adm_password, u.adm_enable, u.adm_move, u.adm_create, "
             "u.can_news, u.can_kb, u.can_tasks, u.is_lead, u.is_owner, u.can_health, u.can_reset_owner, u.position, u.avatar_v, u.status_emoji, u.status_text, u.status_until")


def init(pool, https=False):
    """pool — пул подключений к схеме core (portal.db.Pool)."""
    _state.update(pool=pool, https=https)


def org_access(user):
    """{id учреждения портала: 'view' | 'work'} — какие учреждения человеку открыты во всех разделах и как
    (core.user_orgs, карточка пользователя портала). Администратору портала — все, работать. Своё учреждение
    без строки — работать. Считается раз на запрос (кладётся в словарь пользователя)."""
    if not user:
        return {}
    if "_org_access" in user:
        return user["_org_access"]
    with _state["pool"].connection() as db:
        if user.get("is_admin") or user.get("is_lead"):  # администратор и руководитель — все учреждения
            acc = {r["id"]: "work" for r in db.all("SELECT id FROM orgs")}
        else:
            acc = {r["org_id"]: r["level"] for r in db.all("SELECT org_id, level FROM user_orgs WHERE user_id = :u",
                                                           u=user["id"])}
            if user.get("org_id") and user["org_id"] not in acc:
                acc[user["org_id"]] = "work"
    user["_org_access"] = acc
    return acc


APP_ORG_COL = {"zayavki": "zayavki_org_id", "asset": "asset_org_id"}


def app_org_access(user, app_key):
    """То же в номерах учреждений приложения («Mercury», «Athena»): {id в приложении: 'view' | 'work'}."""
    acc = org_access(user)
    if not acc:
        return {}
    key = "_org_access_" + app_key
    if key not in user:
        col = APP_ORG_COL[app_key]
        with _state["pool"].connection() as db:
            rows = db.all(f"SELECT id, {col} AS a FROM orgs WHERE {col} IS NOT NULL")
        user[key] = {r["a"]: acc[r["id"]] for r in rows if r["id"] in acc}
    return user[key]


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
