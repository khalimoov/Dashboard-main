# -*- coding: utf-8 -*-
"""Active Directory по LDAP: подключение, загрузка сотрудников, вход.

Настройки — две части, как две вкладки раздела «LDAP»:

    подключение LDAP     одно на всё (setting.ldap): сервер, порт, режим, Base DN,
                         где искать пользователей, служебная учётка, таймауты.
                         Оно же — вход: пользователь ИТ с источником LDAP входит
                         доменным паролем, пока подключение включено. Кто входит —
                         решает администратор поимённо в «Пользователях ИТ».
    загрузка сотрудников у каждого учреждения своя (org_setting.ldap): подразделение
                         AD, признак, отключённые, вложенные OU

Загрузка берёт только те учётные записи, у которых в атрибуте-признаке (по умолчанию
employeeType) стоит условленное значение — так администратор домена сам решает,
кто попадает в учёт, не трогая наше приложение.

Что откуда:

    вкладка «Общие»        givenName        Имя
                           initials         Инициалы
                           sn               Фамилия
                           telephoneNumber  Номер телефона
                           mail             Эл. почта

    вкладка «Организация»  title            Должность
                           department       Отдел
                           company          Организация (у всех "Компания")
                           division         Подразделение (с 03.12.2026; раньше — из company)
                           physicalDeliveryOfficeName  Комната -> Кабинет
    атрибут                employeeType     Тип (snp, udf…)

Отделы и подразделения, которых в учёте ещё нет, заводятся сами.
Кабинет новым не заводится: берётся место из справочника (см. _match_place),
не нашлось однозначно — у человека остаётся прежний кабинет.
Ничего не удаляем: человек, пропавший из выборки AD, остаётся в справочнике —
за ним может числиться техника.
"""
import datetime
import json
import re
import secrets

from ldap3 import Server, Connection, ALL, SUBTREE, LEVEL, BASE, SIMPLE
from ldap3.utils.dn import parse_dn

# Атрибуты, которые забираем из домена
ATTRS = ["givenName", "initials", "sn", "telephoneNumber", "mail",
         "title", "department", "company", "division", "employeeType", "displayName", "cn",
         "physicalDeliveryOfficeName",
         "sAMAccountName", "objectGUID", "userAccountControl"]

# Подключение — одно на всю установку
CONN_DEFAULTS = {
    "enabled": True,          # «Использовать конфигурацию LDAP»
    "server": "", "port": 0,
    "mode": "plain",          # plain — без шифрования, ldaps — 636, starttls — 389 + STARTTLS
    "baseDn": "",
    "userBase": "",           # где искать пользователей для входа; пусто — Base DN
    "user": "", "password": "",
    "connectTimeout": 5000, "opTimeout": 10000,   # мс
}
MODES = ("plain", "ldaps", "starttls")

# Загрузка сотрудников — своя у каждого учреждения
LOAD_DEFAULTS = {
    "ou": "",                 # искать только в этом подразделении AD
    "subtree": True,          # вместе с вложенными или только на одном уровне
    "markAttr": "employeeType", "markValue": "ok",
    "skipDisabled": True,
}

ACCOUNT_DISABLED = 0x0002


def _ms(v, default):
    try:
        v = int(v)
    except (TypeError, ValueError):
        return default
    return min(max(v, 500), 120000)


def merge_conn(saved):
    cfg = dict(CONN_DEFAULTS)
    cfg.update({k: v for k, v in (saved or {}).items() if k in CONN_DEFAULTS})
    if cfg["mode"] not in MODES:
        cfg["mode"] = "plain"
    cfg["connectTimeout"] = _ms(cfg["connectTimeout"], CONN_DEFAULTS["connectTimeout"])
    cfg["opTimeout"] = _ms(cfg["opTimeout"], CONN_DEFAULTS["opTimeout"])
    return cfg


def merge_load(saved):
    cfg = dict(LOAD_DEFAULTS)
    cfg.update({k: v for k, v in (saved or {}).items() if k in LOAD_DEFAULTS})
    return cfg


def merge_config(conn, load=None):
    """Рабочие настройки: подключение + загрузка выбранного учреждения."""
    cfg = merge_conn(conn)
    cfg.update(merge_load(load))
    return cfg


def conn_from_legacy(old):
    """Подключение из прежних настроек, когда сервер и пароль жили у учреждения."""
    old = old or {}
    return merge_conn({
        "server": old.get("server") or "", "port": old.get("port") or 0,
        "mode": "ldaps" if old.get("useSsl") else "plain",
        "baseDn": old.get("baseDn") or "", "user": old.get("user") or "",
        "password": old.get("password") or ""})


def public_config(cfg):
    """То, что можно отдать в браузер: пароль наружу не уходит никогда."""
    out = {k: v for k, v in cfg.items() if k != "password"}
    out["hasPassword"] = bool(cfg.get("password"))
    return out

def _one(entry, attr):
    """Значение атрибута строкой. ldap3 отдаёт то список, то одиночное значение."""
    v = entry.get(attr)
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    if isinstance(v, bytes):
        try:
            v = v.decode("utf-8", "replace")
        except Exception:
            v = ""
    return str(v).strip()


def _guid(entry):
    """objectGUID: ldap3 отдаёт то строку вида {...}, то сырые 16 байт."""
    v = entry.get("objectGUID")
    if isinstance(v, (list, tuple)):
        v = v[0] if v else None
    if v is None:
        return ""
    if isinstance(v, bytes):
        if len(v) != 16:
            return ""
        import uuid
        return str(uuid.UUID(bytes_le=v))
    return str(v).strip().strip("{}").lower()


def full_name(entry):
    """Фамилия Имя Инициалы — как принято в русских документах.

    Если в домене имя не разложено по полям, берём отображаемое имя целиком.
    """
    parts = [_one(entry, "sn"), _one(entry, "givenName"), _one(entry, "initials")]
    name = " ".join(p for p in parts if p).strip()
    return name or _one(entry, "displayName") or _one(entry, "cn") or _one(entry, "sAMAccountName")


def escape_filter(v):
    """Экранирование по RFC 4515 — иначе значение с * или ( сломает запрос."""
    out = []
    for ch in str(v):
        if ch in "\\*()\0":
            out.append("\\%02x" % ord(ch))
        else:
            out.append(ch)
    return "".join(out)


def build_filter(cfg):
    attr = (cfg.get("markAttr") or "employeeType").strip()
    val = escape_filter((cfg.get("markValue") or "ok").strip())
    return "(&(objectCategory=person)(objectClass=user)(%s=%s))" % (attr, val)


def ou_parts(ou):
    """«Заводы/Завод-1» или «Заводы\Завод-1» -> ["Заводы", "Завод-1"] (сверху вниз)."""
    return [x.strip() for x in str(ou or "").replace("\\", "/").split("/") if x.strip()]


def search_base(cfg):
    """Откуда искать — без обращения к домену.

    Годится, когда указан полный DN («OU=PLANT1,DC=company,DC=local») или когда OU
    не задан вовсе. Если написано просто название подразделения, настоящий DN
    знает только сам домен — его находит resolve_base(). Склеивать
    «OU=ГИТ» + база вслепую нельзя: в домене подразделение обычно лежит глубоко
    (OU=ГИТ,OU=Завод-1,OU=Площадка Северная,OU=Severnoye,DC=...), и такой DN просто
    не существует — поиск молча не находит никого.
    """
    base = (cfg.get("baseDn") or "").strip()
    ou = (cfg.get("ou") or "").strip()
    if not ou:
        return base
    if "=" in ou:
        return ou
    return base


def _ou_chain(dn):
    """Названия OU из DN сверху вниз: OU=ГИТ,OU=Завод-1,DC=... -> ["гит", "завод-1"]."""
    try:
        parts = parse_dn(dn)
    except Exception:
        return []
    return [v.strip().lower() for a, v, _ in parts if a.lower() == "ou"]


def resolve_base(conn, cfg):
    """Настоящий DN подразделения: название ищем по каталогу, а не склеиваем.

    Администратор пишет в настройках просто «ГИТ», а домен хранит его как
    OU=ГИТ,OU=Завод-1,OU=Площадка Северная,OU=Severnoye,DC=company,DC=local. Поэтому
    спрашиваем у домена, где это подразделение лежит. Если одноимённых
    несколько (в каждом заводе своё «ИТ»), выбрать за администратора нельзя —
    показываем найденные пути, чтобы он уточнил: «Завод-1/ГИТ» или полный DN.
    """
    base = (cfg.get("baseDn") or "").strip()
    ou = (cfg.get("ou") or "").strip()
    if not ou or "=" in ou:
        return search_base(cfg)

    parts = ou_parts(ou)
    conn.search(search_base=base,
                search_filter="(&(objectClass=organizationalUnit)(ou=%s))" % escape_filter(parts[-1]),
                search_scope=SUBTREE, attributes=["ou"], paged_size=500)
    found = [e.get("dn") for e in (conn.response or [])
             if e.get("type") == "searchResEntry" and e.get("dn")]

    if len(parts) > 1:
        # путь «Площадка Северная/Завод-1/ГИТ»: все его звенья должны идти по DN
        # снизу вверх подряд по порядку, но между ними могут быть и другие OU
        need = [p.strip().lower() for p in reversed(parts)]
        keep = []
        for dn in found:
            i = 0
            for name in _ou_chain(dn):
                if i < len(need) and name == need[i]:
                    i += 1
            if i == len(need):
                keep.append(dn)
        found = keep

    if not found:
        raise RuntimeError(
            "подразделение «%s» не найдено в домене (искали внутри %s). Проверьте "
            "написание или впишите полный путь: «Завод-1/ГИТ» либо DN целиком"
            % (ou, base or "всего каталога"))
    if len(found) > 1:
        show = ", ".join(found[:5]) + (" и ещё %d" % (len(found) - 5) if len(found) > 5 else "")
        raise RuntimeError(
            "подразделений с названием «%s» в домене несколько: %s. Уточните путь "
            "(«Завод-1/ГИТ») или впишите нужный DN целиком" % (ou, show))
    return found[0]


def host_port(cfg):
    """Адрес и порт сервера с учётом режима и приставок ldap:// / ldaps://."""
    host = (cfg.get("server") or "").strip()
    if not host:
        raise ValueError("не указан адрес LDAP-сервера")
    mode = cfg.get("mode") or "plain"
    if host.startswith("ldap://"):
        host = host[7:]
    elif host.startswith("ldaps://"):
        host, mode = host[8:], "ldaps"
    host = host.rstrip("/")
    port = int(cfg.get("port") or 0) or (636 if mode == "ldaps" else 389)
    if ":" in host and not host.startswith("["):
        host, _, p = host.partition(":")
        port = int(p or port)
    return host, port, mode


def make_server(cfg):
    """Сервер домена из настроек: адрес, порт, режим, таймаут подключения."""
    host, port, mode = host_port(cfg)
    return Server(host, port=port, use_ssl=(mode == "ldaps"), get_info=ALL,
                  connect_timeout=max(1, int(cfg.get("connectTimeout") or 5000) / 1000.0))


def _why(conn):
    r = conn.result or {}
    desc = r.get("description") or ""
    msg = (r.get("message") or "").strip()
    if desc == "invalidCredentials":
        return "неверная учётная запись или пароль"
    return (desc + (" — " + msg if msg else "")) or "нет ответа"


def _open(cfg, user, password, server=None, strategy=None):
    """Соединение, уже вошедшее под user. Не вошло — RuntimeError с причиной."""
    srv = server or make_server(cfg)
    kw = {"client_strategy": strategy} if strategy else {}
    # Таймаут операции — ЦЕЛЫЕ секунды. Под Linux ldap3 кладёт его в SO_RCVTIMEO
    # через pack('LL', …), и дробное 10.0 падает «required argument is not an
    # integer» — под Windows он сам умножает на 1000, поэтому здесь не ловилось.
    op = int(cfg.get("opTimeout") or 10000)
    conn = Connection(srv, user=user or None, password=password or None,
                      authentication=SIMPLE if user else None, auto_bind=False,
                      raise_exceptions=False, receive_timeout=max(1, -(-op // 1000)), **kw)
    try:
        if cfg.get("mode") == "starttls" and not strategy:
            conn.open()
            if not conn.start_tls():
                raise RuntimeError("сервер не принял STARTTLS: " + _why(conn))
        if not conn.bind():
            raise RuntimeError("вход не принят: " + _why(conn))
    except RuntimeError:
        raise
    except Exception as e:
        host, port, _ = host_port(cfg)
        raise RuntimeError("не удалось подключиться к %s:%s — %s" % (host, port, e))
    return conn


def connect(cfg, server=None, strategy=None):
    """Подключение и вход под служебной учётной записью."""
    if not cfg.get("enabled", True):
        raise RuntimeError("подключение к LDAP выключено: включите его на вкладке «Подключение LDAP»")
    return _open(cfg, (cfg.get("user") or "").strip(), cfg.get("password") or "",
                 server, strategy)


def _close(conn):
    try:
        conn.unbind()
    except Exception:
        pass


def test_connection(cfg):
    """Проверка вкладки «Подключение»: подключиться, войти, прочитать Base DN."""
    base = (cfg.get("baseDn") or "").strip()
    if not base:
        raise ValueError("не указан Base DN")
    host, port, mode = host_port(cfg)
    conn = connect(cfg)
    try:
        out = {"server": "%s:%s" % (host, port), "mode": mode, "base": base,
               "bindAs": (cfg.get("user") or "").strip() or "анонимно"}
        for key, dn in (("base", base), ("userBase", (cfg.get("userBase") or "").strip())):
            if not dn:
                continue
            conn.search(search_base=dn, search_filter="(objectClass=*)", search_scope=BASE,
                        attributes=["objectClass"])
            r = conn.result or {}
            if r.get("result") not in (0, None):
                what = "Base DN" if key == "base" else "User Search Base"
                if r.get("description") == "noSuchObject":
                    raise RuntimeError("%s «%s» в домене не найден" % (what, dn))
                raise RuntimeError("%s «%s» не читается: %s" % (what, dn, _why(conn)))
        out["userBase"] = (cfg.get("userBase") or "").strip() or base
        return out
    finally:
        _close(conn)

def fetch(cfg, limit=0, info=None):
    """Возвращает список словарей с уже разобранными полями.

    info — необязательный словарь, куда складываем, где именно искали: это
    показывается в «Проверке подключения», иначе администратору не видно,
    во что развернулось название подразделения.
    """
    conn = connect(cfg)
    try:
        base = resolve_base(conn, cfg)
        if not base:
            raise ValueError("не указан Base DN — задайте его на вкладке «Подключение LDAP»")
        if info is not None:
            info["base"] = base
        ok = conn.search(search_base=base, search_filter=build_filter(cfg),
                         search_scope=(SUBTREE if cfg.get("subtree", True) else LEVEL),
                         attributes=ATTRS, paged_size=500, size_limit=limit or 0)
        # без raise_exceptions ldap3 о неудаче сообщает только False: раньше
        # несуществующая база поиска выглядела как «никого не нашлось».
        # Но False бывает и при успехе: ldap3 так отвечает, когда домен вернул
        # success и ни одной записи — это пустая выборка, а не отказ.
        if not ok:
            r = conn.result or {}
            desc = r.get("description") or ""
            if desc in ("success", "sizeLimitExceeded") or r.get("result") == 0:
                pass
            elif desc == "noSuchObject":
                raise RuntimeError("домен не знает такой базы поиска: %s" % base)
            else:
                raise RuntimeError("домен отклонил запрос: %s %s"
                                   % (desc or r.get("result"), r.get("message") or ""))
        out = []
        for e in conn.response or []:
            if e.get("type") != "searchResEntry":
                continue
            a = e.get("attributes") or {}
            # Отключённые учётки отсеиваем здесь, а не в фильтре LDAP: битовая
            # проверка userAccountControl есть не в каждом каталоге, а перенос
            # десятка лишних записей по сети ничего не стоит.
            if cfg.get("skipDisabled", True):
                try:
                    if int(_one(a, "userAccountControl") or 0) & ACCOUNT_DISABLED:
                        continue
                except ValueError:
                    pass
            guid = _guid(a)
            out.append({
                "guid": guid,
                "login": _one(a, "sAMAccountName"),
                "name": full_name(a),
                "position": _one(a, "title"),
                "department": _one(a, "department"),
                "company": _one(a, "company"),
                "division": _one(a, "division"),
                "emp_type": _one(a, "employeeType"),
                "phone": _one(a, "telephoneNumber"),
                "email": _one(a, "mail"),
                "office": _one(a, "physicalDeliveryOfficeName"),
            })
            if limit and len(out) >= limit:
                break
        return out
    finally:
        try:
            conn.unbind()
        except Exception:
            pass


def probe(cfg, limit=5):
    """Проверка настроек: где искали, каким запросом и кто нашёлся."""
    info = {}
    sample = fetch(cfg, limit=limit, info=info)
    return {"base": info.get("base") or search_base(cfg),
            "filter": build_filter(cfg), "sample": sample}


# ------------------------------------------------------------------ вход через домен

def domain_root(dn):
    """Корень домена из DN — только части DC=.

    «OU=Завод-1,OU=Площадка Северная,DC=company,DC=local» → «DC=company,DC=local».
    """
    dcs = [x.strip() for x in (dn or "").split(",") if x.strip().lower().startswith("dc=")]
    return ",".join(dcs)


def user_base(cfg):
    """Где искать пользователей: User Search Base, а без него — Base DN."""
    return (cfg.get("userBase") or "").strip() or (cfg.get("baseDn") or "").strip()


def _names(login):
    """sAMAccountName и UPN из того, что набрал человек."""
    login = (login or "").strip()
    sam = login.split("@")[0].split("\\")[-1]
    return sam, (login if "@" in login else "")


def _find_user(conn, cfg, sam, upn, attrs):
    """Запись человека по логину: (dn, атрибуты) или (None, None).

    Ищем от корня домена, а не от User Search Base: человек мог переехать в
    другое подразделение, а доступ ему уже выдан поимённо.
    """
    base = domain_root((cfg.get("baseDn") or "").strip()) or user_base(cfg)
    flt = "(sAMAccountName=%s)" % escape_filter(sam)
    if upn:
        flt = "(|%s(userPrincipalName=%s))" % (flt, escape_filter(upn))
    conn.search(search_base=base, search_filter="(&(objectClass=user)%s)" % flt,
                search_scope=SUBTREE, attributes=attrs, size_limit=2)
    for e in conn.response or []:
        if e.get("type") == "searchResEntry":
            return e.get("dn") or "", (e.get("attributes") or {})
    return None, None


def _disabled(entry):
    try:
        return bool(int(_one(entry, "userAccountControl") or 0) & ACCOUNT_DISABLED)
    except ValueError:
        return False


def _person(entry, dn=""):
    return {"login": _one(entry, "sAMAccountName"), "name": full_name(entry),
            "email": _one(entry, "mail"), "position": _one(entry, "title"),
            "upn": _one(entry, "userPrincipalName"), "guid": _guid(entry),
            "disabled": _disabled(entry), "dn": dn}


def search_users(cfg, q, limit=20):
    """Подсказки при добавлении пользователя: ищем по логину, ФИО и почте."""
    q = (q or "").strip()
    if len(q) < 2:
        return []
    base = user_base(cfg)
    if not base:
        raise ValueError("не указан Base DN")
    v = escape_filter(q)
    flt = ("(&(objectCategory=person)(objectClass=user)(|(sAMAccountName=*%s*)"
           "(displayName=*%s*)(cn=*%s*)(sn=*%s*)(givenName=*%s*)(mail=*%s*)"
           "(userPrincipalName=*%s*)))" % ((v,) * 7))
    conn = connect(cfg)
    try:
        conn.search(search_base=base, search_filter=flt, search_scope=SUBTREE,
                    attributes=ATTRS + ["userPrincipalName"], size_limit=limit)
        r = conn.result or {}
        if r.get("description") == "noSuchObject":
            raise RuntimeError("домен не знает такой базы поиска: %s" % base)
        out = [_person(e.get("attributes") or {}, e.get("dn") or "")
               for e in (conn.response or []) if e.get("type") == "searchResEntry"]
        out = [p for p in out if p["login"]]
        ql = q.lower()
        # сначала те, у кого совпало начало логина — их и ищут чаще всего
        out.sort(key=lambda p: (not p["login"].lower().startswith(ql), p["name"].lower()))
        return out
    finally:
        _close(conn)


def authenticate(cfg, login, password, server=None, strategy=None):
    """Проверяет логин и пароль в домене и возвращает сведения о человеке.

    Служебная учётка находит человека по логину, затем входим **им самим** по его
    DN — пароль проверяет домен (и отключённые учётки, и истёкшие пароли), у нас
    он не хранится. Без служебной учётки входим тем, что набрано (UPN или
    ДОМЕН\логин), и читаем свою же запись.
    Возвращает dict(login, name, guid, email, position) или None.
    server/strategy — для проверки без настоящего домена.
    """
    sam, upn = _names(login)
    if not sam or not password:
        return None
    attrs = ATTRS + ["userPrincipalName"]
    dn = entry = None
    if (cfg.get("user") or "").strip():
        conn = connect(cfg, server, strategy)
        try:
            dn, entry = _find_user(conn, cfg, sam, upn, attrs)
        finally:
            _close(conn)
        if entry is None or _disabled(entry):
            return None
    elif not cfg.get("enabled", True):
        return None
    try:
        uconn = _open(cfg, dn or upn or login.strip(), password, server, strategy)
    except RuntimeError:
        return None
    try:
        if entry is None:
            dn, entry = _find_user(uconn, cfg, sam, upn, attrs)
            if entry is None or _disabled(entry):
                return None
    finally:
        _close(uconn)
    p = _person(entry, dn)
    p["login"] = p["login"] or sam
    return p

# ------------------------------------------------------------------ перенос в учёт

def _new_id(prefix):
    return prefix + secrets.token_hex(6)


# кавычки любого вида: в AD одно и то же подразделение пишут и «Рудник "Северный"», и «Рудник Северный»
_QUOTES = re.compile("[\"'`\u00ab\u00bb\u201c\u201d\u201e\u201f\u2018\u2019\u201a]")


def name_key(s):
    """Название для сравнения: без кавычек, регистра, лишних пробелов и точки в конце."""
    return " ".join(_QUOTES.sub(" ", s or "").split()).lower().rstrip(" .")


def _find_ref(cur, table, name, org_id):
    """Ищет справочник учреждения по названию — без учёта кавычек, регистра и лишних пробелов.
    У подразделения ещё и по вторым именам (aliases): названиям, слитым в него (merge_division)."""
    key = name_key(name)
    if not key:
        return None
    div = table == "division"
    cur.execute("select id, name%s from %s where org_id = %%s order by id" % (", aliases" if div else "", table),
                (org_id,))
    rows = cur.fetchall()
    for r in rows:
        if name_key(r["name"]) == key:
            return r["id"]
    for r in rows if div else ():
        if any(name_key(a) == key for a in (r["aliases"] or [])):
            return r["id"]
    return None


def _ref_tables(cur, col):
    """Таблицы с колонкой col (division_id, department_id), кроме самих справочников."""
    cur.execute("""select c.table_name from information_schema.columns c
                     join information_schema.tables t on t.table_schema = c.table_schema and t.table_name = c.table_name
                    where c.table_schema = current_schema() and c.column_name = %s and t.table_type = 'BASE TABLE'
                      and c.table_name not in ('division', 'department')""", (col,))
    return [r["table_name"] for r in cur.fetchall()]


def merge_department(cur, src, dst):
    """Отдел src -> dst: всё, что было записано на src, переходит на dst; src удаляется."""
    if src == dst:
        return
    for t in _ref_tables(cur, "department_id"):
        cur.execute('update "%s" set department_id = %%s where department_id = %%s' % t, (dst, src))
    cur.execute("""update ip_reserved set data = jsonb_set(data, '{departmentId}', to_jsonb(%s::text))
                    where data->>'departmentId' = %s""", (dst, src))
    cur.execute("delete from department where id = %s", (src,))


def merge_division(cur, src, dst):
    """Подразделение src -> dst (одно учреждение): сотрудники, техника, здания, списания, резерв IP.
    Отделы src переходят к dst, одноимённые там — сливаются. Название src (и его вторые имена) становится
    вторым именем dst: загрузка из AD с такой «Организацией» попадёт в dst, а не заведёт src снова."""
    if src == dst:
        return
    cur.execute("select id, name, aliases, org_id from division where id = any(%s)", ([src, dst],))
    rows = {r["id"]: r for r in cur.fetchall()}
    if src not in rows or dst not in rows or rows[src]["org_id"] != rows[dst]["org_id"]:
        raise ValueError("Подразделение не найдено")
    for t in _ref_tables(cur, "division_id"):
        cur.execute('update "%s" set division_id = %%s where division_id = %%s' % t, (dst, src))
    cur.execute("""update ip_reserved set data = jsonb_set(data, '{divisionId}', to_jsonb(%s::text))
                    where data->>'divisionId' = %s""", (dst, src))
    cur.execute("select id, name from department where division_id = %s", (dst,))
    have = {name_key(r["name"]): r["id"] for r in cur.fetchall()}
    cur.execute("select id, name from department where division_id = %s order by id", (src,))
    for d in cur.fetchall():
        k = name_key(d["name"])
        if k in have:
            merge_department(cur, d["id"], have[k])
        else:
            cur.execute("update department set division_id = %s where id = %s", (dst, d["id"]))
            have[k] = d["id"]
    seen, keep = {name_key(rows[dst]["name"])}, []
    for n in [rows[src]["name"]] + list(rows[src]["aliases"] or []) + list(rows[dst]["aliases"] or []):
        k = name_key(n)
        if k and k not in seen:
            seen.add(k)
            keep.append(" ".join(str(n).split()))
    cur.execute("update division set aliases = %s where id = %s", (json.dumps(keep, ensure_ascii=False), dst))
    cur.execute("delete from division where id = %s", (src,))


def dedupe(cur, org_id):
    """Сливает одинаковые подразделения учреждения («Рудник Северный» и «Рудник "Северный"»; и то, что совпало
    со вторым именем другого) и одинаковые отделы внутри подразделения. Остаётся то, на чём больше людей и
    техники. -> строки для журнала."""
    log = []
    cur.execute("""select d.id, d.name, d.aliases,
                          (select count(*) from person p where p.division_id = d.id)
                        + (select count(*) from item i where i.division_id = d.id) as n
                     from division d where d.org_id = %s order by d.id""", (org_id,))
    divs = cur.fetchall()
    owner = {}                                   # второе имя -> подразделение, которому оно принадлежит
    for r in divs:
        for a in r["aliases"] or []:
            owner.setdefault(name_key(a), r)
    groups = {}
    for r in divs:
        k = name_key(r["name"])
        if k:
            groups.setdefault(k, []).append(r)
    gone = {}                                    # слитое -> куда слили (цепочкой)
    for k, g in groups.items():
        if k in owner and owner[k] not in g:     # «Компания» уже слили в другое — туда же и воскресшее
            g = [owner[k]] + g
        elif len(g) > 1:
            g = sorted(g, key=lambda r: -r["n"])
        else:
            continue
        dst = g[0]["id"]
        while dst in gone:
            dst = gone[dst]
        for r in g[1:]:
            if r["id"] == dst or r["id"] in gone:
                continue
            merge_division(cur, r["id"], dst)
            gone[r["id"]] = dst
            log.append("подразделение «%s» объединено с «%s»" % (r["name"], g[0]["name"]))
    cur.execute("""select d.id, d.name, coalesce(d.division_id, '') as div,
                          (select count(*) from person p where p.department_id = d.id)
                        + (select count(*) from item i where i.department_id = d.id) as n
                     from department d where d.org_id = %s order by d.id""", (org_id,))
    groups = {}
    for r in cur.fetchall():
        k = name_key(r["name"])
        if k:
            groups.setdefault((r["div"], k), []).append(r)
    for g in groups.values():
        if len(g) > 1:
            g.sort(key=lambda r: -r["n"])
            for r in g[1:]:
                merge_department(cur, r["id"], g[0]["id"])
                log.append("отдел «%s» объединён с «%s»" % (r["name"], g[0]["name"]))
    return log


def _norm(s):
    return " ".join((s or "").split()).lower()


# «Цех № 1, Каб. 101», «Филиал-1 › Цех № 1 › Каб. 101», «Каб. 101; 2 этаж».
# Косую черту не берём: «101/2» — это номер
_PLACE_SEP = re.compile(r"\s*[›>,;]\s*")


def _place_index(cur, org_id):
    """Места учреждения для подбора кабинета — один раз на загрузку: у каждого
    названия зданий вверх по цепочке и этажа и подразделение здания (своё или
    ближайшего здания выше)."""
    cur.execute("select id, parent_id, name, division_id from building where org_id = %s", (org_id,))
    blds = {r["id"]: r for r in cur.fetchall()}
    cur.execute("""select f.id, f.name from floor f join building b on b.id = f.building_id
                    where b.org_id = %s""", (org_id,))
    floors = {r["id"]: r["name"] for r in cur.fetchall()}
    cur.execute("select id, name, building_id, floor_id from place where org_id = %s", (org_id,))
    out = []
    for p in cur.fetchall():
        tags, div, b, seen = set(), None, p["building_id"], set()
        while b in blds and b not in seen:
            seen.add(b)
            tags.add(_norm(blds[b]["name"]))
            div = div or blds[b]["division_id"]
            b = blds[b]["parent_id"]
        if p["floor_id"] in floors:
            tags.add(_norm(floors[p["floor_id"]]))
        out.append({"id": p["id"], "name": _norm(p["name"]), "tags": tags, "div": div})
    return out


def _match_place(idx, office, div_id):
    """Кабинет по полю «Комната» -> (id места, почему не нашли).

    «Каб. 101» бывает в каждом корпусе, а в домене здания нет — чужой кабинет
    наугад не берём. Сужаем так:
      1. «Комната» целиком — название места; одно такое — оно;
      2. иначе «Цех № 1, Каб. 101» (через «,», «;», «›»): одна часть — название,
         остальные — здания или этаж этого места;
      3. осталось несколько — те, что в зданиях подразделения человека.
    """
    want = _norm(office)
    if not want:
        return None, None
    found = [p for p in idx if p["name"] == want]
    if not found:
        parts = [x for x in (_norm(s) for s in _PLACE_SEP.split(office)) if x]
        if len(parts) > 1:
            for i in (len(parts) - 1, 0):
                hints = parts[:i] + parts[i + 1:]
                found = [p for p in idx if p["name"] == parts[i] and all(h in p["tags"] for h in hints)]
                if found:
                    break
    if len(found) > 1 and div_id:
        mine = [p for p in found if p["div"] == div_id]
        if mine:
            found = mine
    if len(found) == 1:
        return found[0]["id"], None
    return None, ("нет в справочнике «Место»" if not found
                  else "таких мест %d — в разных зданиях" % len(found))


def _find_dep(cur, name, div_id, org_id):
    """Отдел ищем внутри подразделения: ООТиЗ бывает и в Филиал-1, и в Филиал-2.

    Сначала — отдел с этим названием в этом подразделении. Нет — ещё не
    размеченный (без подразделения): его и берём, приписав к подразделению,
    чтобы следующий человек из другого подразделения получил свой отдел.
    Подразделения у человека нет — неразмеченный или единственный одноимённый;
    если их несколько в разных подразделениях, чужой наугад не берём.
    """
    key = name_key(name)
    cur.execute("""select id, name, division_id from department where org_id = %s
                    order by division_id nulls first, id""", (org_id,))
    found = [r for r in cur.fetchall() if name_key(r["name"]) == key]
    if not div_id:
        free = [r for r in found if not r["division_id"]]
        if free:
            return free[0]["id"]
        return found[0]["id"] if len(found) == 1 else None
    for r in found:
        if r["division_id"] == div_id:
            return r["id"]
    for r in found:
        if not r["division_id"]:
            cur.execute("update department set division_id = %s where id = %s", (div_id, r["id"]))
            return r["id"]
    return None


def sync(cur, cfg, org_id, people=None):
    """Переносит выборку AD в справочник пользователей учреждения.

    people — уже прочитанные учётки (в портале — одна загрузка AD на все разделы, portal/apps.py AssetApp.ad_sync);
    без них — своё чтение по настройкам cfg.
    """
    if people is None:
        people = fetch(cfg)
    log = []
    stats = {"found": len(people), "added": 0, "updated": 0, "skipped": 0,
             "divisions": 0, "departments": 0, "places": 0}
    # одинаковые подразделения — в одно; сбой слияния не должен останавливать саму загрузку
    cur.execute("savepoint dedupe")
    try:
        log.extend(dedupe(cur, org_id))
        cur.execute("release savepoint dedupe")
    except Exception as e:  # noqa: BLE001
        cur.execute("rollback to savepoint dedupe")
        log.append("объединение одинаковых подразделений не удалось: %s" % e)
    rooms = _place_index(cur, org_id)
    missed = {}   # (комната, почему) -> сколько человек: в журнал одной строкой
    elsewhere = {}  # учреждение -> имена: учётка уже числится там (папки AD учреждений пересекаются)
    stats["elsewhere"] = 0

    for p in people:
        if not p["name"]:
            stats["skipped"] += 1
            log.append("пропущен: у записи нет ни имени, ни фамилии")
            continue
        # objectGUID у человека один на всю базу (person_ad_guid_idx): если он уже в другом учреждении —
        # второй раз не заводим (раньше загрузка падала на этом целиком), а говорим, где он
        if p["guid"]:
            cur.execute("select org_id from person where ad_guid = %s", (p["guid"],))
            r = cur.fetchone()
            if r and r["org_id"] != org_id:
                elsewhere.setdefault(r["org_id"], []).append(p["name"])
                stats["elsewhere"] += 1
                continue

        # ищем, кого обновляем: сначала по GUID, потом по почте, потом по ФИО
        pid = None
        if p["guid"]:
            cur.execute("select id from person where org_id = %s and ad_guid = %s",
                        (org_id, p["guid"]))
            r = cur.fetchone()
            pid = r["id"] if r else None
        if not pid and p["email"]:
            cur.execute("select id from person where org_id = %s and lower(email) = lower(%s)",
                        (org_id, p["email"]))
            r = cur.fetchone()
            pid = r["id"] if r else None
        if not pid:
            cur.execute("""select id from person where org_id = %s
                            and lower(btrim(name)) = lower(btrim(%s))""", (org_id, p["name"]))
            r = cur.fetchone()
            pid = r["id"] if r else None

        div_id = dep_id = None
        # Подразделение — атрибут division (с 03.12.2026). company — «Организация», у всех "Компания",
        # подразделений не заводит. division в AD пуст — у человека остаётся прежнее подразделение.
        div_name = (p.get("division") or "").strip()
        if not div_name and pid:
            cur.execute("select p.division_id, d.name from person p left join division d on d.id = p.division_id "
                        "where p.id = %s", (pid,))
            r = cur.fetchone()
            if r and r["division_id"]:
                div_id, div_name = r["division_id"], r["name"] or ""
        elif div_name:
            div_id = _find_ref(cur, "division", div_name, org_id)
            if not div_id:
                div_id = _new_id("d")
                cur.execute("insert into division (id, name, org_id) values (%s,%s,%s)",
                            (div_id, div_name, org_id))
                stats["divisions"] += 1
                log.append("новое подразделение: " + div_name)
        if p["department"]:
            dep_id = _find_dep(cur, p["department"], div_id, org_id)
            if not dep_id:
                dep_id = _new_id("p")
                cur.execute("insert into department (id, name, org_id, division_id) values (%s,%s,%s,%s)",
                            (dep_id, p["department"].strip(), org_id, div_id))
                stats["departments"] += 1
                log.append("новый отдел: " + p["department"].strip() +
                           (" (" + div_name + ")" if div_id else ""))

        # кабинет — только из уже заведённых мест: опечатка в домене не должна
        # плодить на плане помещения
        place_id, why = _match_place(rooms, p.get("office"), div_id)
        if place_id:
            stats["places"] += 1
        elif why:
            k = (p["office"].strip(), why)
            missed[k] = missed.get(k, 0) + 1

        company, emp_type = (p.get("company") or "").strip(), (p.get("emp_type") or "").strip()
        if pid:
            cur.execute("""update person set name = %s, position = %s, division_id = %s,
                                  department_id = %s, phone = %s, email = %s,
                                  place_id = coalesce(%s, place_id), company = %s, emp_type = %s,
                                  ad_guid = coalesce(%s, ad_guid), ad_synced_at = now()
                            where id = %s""",
                        (p["name"], p["position"], div_id, dep_id, p["phone"], p["email"],
                         place_id, company, emp_type, p["guid"] or None, pid))
            stats["updated"] += 1
        else:
            cur.execute("""insert into person (id, name, position, division_id, department_id,
                                               phone, email, place_id, company, emp_type, ad_guid, ad_synced_at, org_id)
                           values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now(), %s)""",
                        (_new_id("u"), p["name"], p["position"], div_id, dep_id,
                         p["phone"], p["email"], place_id, company, emp_type, p["guid"] or None, org_id))
            stats["added"] += 1
            log.append("добавлен: " + p["name"])

    for oid, names in elsewhere.items():
        cur.execute("select name from org where id = %s", (oid,))
        o = cur.fetchone()
        log.append("уже числятся в учреждении «%s» — не добавлены второй раз: %d чел. (%s%s)"
                   % (o["name"] if o else oid, len(names), ", ".join(names[:5]), " и др." if len(names) > 5 else ""))
    for (office, why), n in sorted(missed.items()):
        log.append("кабинет «%s»: %s — у %d чел. остался прежний" % (office, why, n))
    if any(why != "нет в справочнике «Место»" for _, why in missed):
        log.append("подсказка: привяжите здания к подразделениям в «Плане зданий» "
                   "или впишите в AD «Комната» вместе со зданием: «Цех № 1, Каб. 101»")
    stats["at"] = datetime.datetime.now().isoformat(timespec="seconds")
    return stats, log
