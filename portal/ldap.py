"""Active Directory по LDAP — для самого портала: вход доменным паролем, подсказки учёток при добавлении
пользователя, проверка подключения и папки учреждения.

Загрузку сотрудников делают приложения своим кодом (у каждого свой разбор: в «Заявках» подразделения — это
папки OU, в «Athena» — поле «Организация» и признак employeeType), а настройки им даёт портал (portal.ad).
"""
import re
import ssl
import uuid

ATTRS_LOOKUP = ["sAMAccountName", "description", "displayName", "cn", "sn", "givenName", "middleName", "title",
                "userAccountControl", "mail"]
UAC_DISABLED = 2
BIND_FAILED = "Не удалось войти в AD"
# коды отказа AD при входе (AcceptSecurityContext error, data …): что сказать человеку
BIND_CODES = {
    "52e": "неверный пароль",
    "525": "учётка не найдена в домене",
    "530": "вход в это время запрещён",
    "531": "вход с этого компьютера запрещён",
    "532": "срок действия пароля истёк — смените пароль в Windows (Ctrl+Alt+Del → «Сменить пароль»)",
    "533": "учётка отключена в AD",
    "701": "срок действия учётки истёк (AD → «Срок действия»)",
    "773": "пароль сброшен с требованием сменить его при входе — смените пароль в Windows (Ctrl+Alt+Del → «Сменить пароль») "
           "или снимите в AD галочку «Требовать смену пароля при следующем входе»",
    "775": "учётка заблокирована после неверных паролей — разблокируйте в «AD» или подождите",
}
TLS_MODES = {"none": "Без шифрования (389)", "ldaps": "LDAPS (636)", "starttls": "StartTLS (389)"}


class ADError(Exception):
    pass


def login_key(login):
    """'CORP\\ivanov', 'ivanov@corp.local', 'Ivanov' -> 'ivanov'"""
    return str(login or "").strip().split("\\")[-1].split("@")[0].lower()


def escape(v):
    """Значение для LDAP-фильтра (RFC 4515): * ( ) \\ NUL не должны менять смысл фильтра."""
    return "".join(f"\\{ord(c):02x}" if c in "*()\\\0" else c for c in str(v))


def split_dn(dn):
    parts, buf, i = [], "", 0
    while i < len(dn):
        c = dn[i]
        if c == "\\" and i + 1 < len(dn):
            buf += c + dn[i + 1]
            i += 2
            continue
        if c in ",;":
            parts.append(buf)
            buf = ""
        else:
            buf += c
        i += 1
    parts.append(buf)
    return [x.strip() for x in parts if x.strip()]


def norm_dn(dn):
    """Адрес папки как его понимает ldap3: без пробелов вокруг «,» и «=» и по краям.
    'OU=Филиал-1, DC=corp , DC = uz' -> 'OU=Филиал-1,DC=corp,DC=local' (иначе «character ' ' not allowed in attribute type»)."""
    out = []
    for p in split_dn(str(dn or "")):
        k, eq, v = p.partition("=")
        out.append(f"{k.strip()}={v.strip()}" if eq else p)
    return ",".join(out)


def dc_root(dn):
    """Корень домена из DN: OU=Филиал-1,DC=corp,DC=local -> DC=corp,DC=local"""
    return ",".join(p for p in split_dn(dn or "") if p.upper().startswith("DC="))


def val(attrs, name):
    v = attrs.get(name)
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()


def guid(raw):
    v = raw.get("objectGUID")
    if isinstance(v, (list, tuple)):
        v = v[0] if v else b""
    if isinstance(v, bytes) and len(v) == 16:
        return str(uuid.UUID(bytes_le=v))
    return str(v or "").strip("{}").lower()


def fio(attrs, fio_attr="description"):
    parts = " ".join(x for x in (val(attrs, "sn"), val(attrs, "givenName"), val(attrs, "middleName")) if x)
    return ((parts if fio_attr == "parts" else val(attrs, fio_attr or "description")) or parts
            or val(attrs, "displayName") or val(attrs, "cn"))


def short_fio(full):
    """Иванов Иван Иванович -> Иванов И.И."""
    p = str(full or "").split()
    if len(p) < 2:
        return full or ""
    return p[0] + " " + "".join(x[0].upper() + "." for x in p[1:3])


def disabled(attrs):
    try:
        return bool(int(val(attrs, "userAccountControl") or 0) & UAC_DISABLED)
    except ValueError:
        return False


def connect(cfg, user=None, password=None, write=False):
    """Подключение и вход: под служебной учёткой из настроек или под user/password.
    write — подключение для изменений («AD», portal/adm.py); обычное — только чтение."""
    try:
        import ldap3
        from ldap3.core.exceptions import LDAPException
    except ImportError as e:
        raise ADError("Не установлена библиотека ldap3") from e
    hosts = [h for h in re.split(r"[,;\s]+", (cfg.get("ad_server") or "").strip()) if h]
    if not hosts:
        raise ADError("Не указан сервер (контроллер домена) — страница «Active Directory»")
    mode = cfg.get("ad_tls") or "none"
    port = int(cfg.get("ad_port") or 0) or (636 if mode == "ldaps" else 389)
    timeout = int(cfg.get("ad_timeout") or 10)
    # внутренний УЦ домена обычно не в списке доверенных — сертификат не проверяем
    tls = ldap3.Tls(validate=ssl.CERT_NONE) if mode != "none" else None
    servers = [ldap3.Server(h, port=port, use_ssl=mode == "ldaps", tls=tls, get_info=ldap3.NONE,
                            connect_timeout=timeout) for h in hosts]
    pool = ldap3.ServerPool(servers, ldap3.FIRST, active=1, exhaust=True) if len(servers) > 1 else servers[0]
    if user is None:
        user, password = (cfg.get("ad_user") or "").strip(), cfg.get("ad_password") or ""
    if "=" in (user or "") and not re.search(r"[\\@]", user.split("=", 1)[0]):
        user = norm_dn(user)  # учётка в виде CN=…,OU=…
    conn = ldap3.Connection(pool, user=user or None, password=password or None,
                            authentication=ldap3.SIMPLE if user else ldap3.ANONYMOUS,
                            read_only=not write, receive_timeout=60, auto_referrals=False)
    try:
        conn.open()
        if mode == "starttls":
            conn.start_tls()
        if not conn.bind():
            msg = conn.result.get("message") or conn.result.get("description") or ""
            code = re.search(r"data ([0-9a-f]{3})", msg)
            if code and code.group(1) in BIND_CODES:  # код отказа AD — в начале текста, чтобы его разобрал authenticate
                msg = f"[{code.group(1)}] {BIND_CODES[code.group(1)]}"
            elif "data 52e" in msg:
                msg = "неверный логин или пароль"
            elif re.search(r"data (530|531|532|533|701|773|775)", msg):
                msg = "вход учётке запрещён (отключена, заблокирована, истёк пароль или срок действия)"
            elif conn.result.get("description") == "strongerAuthRequired":
                msg = "контроллер требует шифрование — выберите LDAPS или StartTLS"
            raise ADError(f"{BIND_FAILED}: {msg}")
    except LDAPException as e:
        raise ADError(f"Нет связи с {', '.join(hosts)}:{port} — {e}") from e
    return conn, ldap3


def _root(cfg):
    root = norm_dn(cfg.get("ad_root"))
    if not root:
        raise ADError("Не указан корень домена (например, DC=corp,DC=local) — страница «Active Directory»")
    return root


def _search(cfg, flt, attrs, limit):
    conn, ldap3 = connect(cfg)
    try:
        conn.search(_root(cfg), f"(&(objectCategory=person)(objectClass=user){flt})", search_scope=ldap3.SUBTREE,
                    attributes=attrs, size_limit=limit)
        return [e for e in conn.response or [] if e.get("type") == "searchResEntry"]
    finally:
        conn.unbind()


def authenticate(cfg, login, password, why=None):
    """Проверить доменный логин и пароль -> dict(login, name, dn) или None (неверный пароль, учётка отключена).
    why — словарь: при отказе в него кладутся code (код AD: 52e, 773…, или not_found / many / disabled) и text.
    ADError — домен недоступен или подключение не настроено."""
    why = why if why is not None else {}
    if not password or not (cfg.get("ad_server") or "").strip():
        why.update(code="no_password", text="пустой пароль")
        return None  # пустой пароль в AD — «анонимный вход», он всегда «успешен»: не пускаем
    key = login_key(login)
    found = _search(cfg, f"(sAMAccountName={escape(key)})",
                    ["sAMAccountName", "displayName", "userAccountControl", "description", "sn", "givenName",
                     "middleName", "cn"], 2)
    if not found:
        why.update(code="not_found", text=f"в AD нет учётки с логином (sAMAccountName) «{key}»")
        return None
    if len(found) > 1:
        why.update(code="many", text=f"в AD несколько учёток с логином «{key}»")
        return None
    if disabled(found[0]["attributes"]):
        why.update(code="533", text=BIND_CODES["533"])
        return None
    e = found[0]
    try:
        connect(cfg, e["dn"], password)[0].unbind()  # вход под самим пользователем: пароль верный, если bind прошёл
    except ADError as ex:
        if not str(ex).startswith(BIND_FAILED):
            raise
        m = re.search(r"\[([0-9a-f]{3})\] (.*)", str(ex))
        why.update(code=m.group(1), text=m.group(2)) if m else why.update(code="", text=str(ex)[len(BIND_FAILED) + 2:])
        # 531 — учётке в AD разрешён вход только на перечисленные компьютеры («Вход на…», userWorkstations), а сервера
        # портала в списке нет. AD отвечает так только на ВЕРНЫЙ пароль, а ограничение — для входа в Windows: в портал
        # пускаем (why.note — для журнала входов)
        if why.get("code") != "531":
            return None
        why.update(note="ограничение AD «Вход на компьютеры» не учитывается")
    a = e["attributes"]
    return dict(dn=e["dn"], login=val(a, "sAMAccountName"),
                name=short_fio(fio(a, cfg.get("ad_fio_attr"))) or val(a, "displayName"))


def _account(e, cfg):
    a = e["attributes"]
    full = fio(a, cfg.get("ad_fio_attr"))
    return dict(login=val(a, "sAMAccountName"), fio=full, name=short_fio(full) or val(a, "sAMAccountName"),
                position=val(a, "title"), mail=val(a, "mail"), disabled=disabled(a), dn=e["dn"])


def search_accounts(cfg, q, limit=12):
    """Подсказки при добавлении пользователя: логин с начала, Ф.И.О. — по любой части."""
    q = re.sub(r"\s+", " ", str(q or "")).strip()
    if len(q) < 2:
        return []
    v = escape(q)
    found = _search(cfg, f"(|(sAMAccountName={v}*)(displayName=*{v}*)(description=*{v}*)(cn=*{v}*)(sn={v}*))",
                    ATTRS_LOOKUP, limit)
    res = [_account(e, cfg) for e in found]
    low = q.lower()
    return sorted(res, key=lambda a: (a["disabled"], not a["login"].lower().startswith(low), a["login"].lower()))


def find_account(cfg, login):
    """Учётка с этим логином или None. ADError — домен недоступен."""
    found = _search(cfg, f"(sAMAccountName={escape(login_key(login))})", ATTRS_LOOKUP, 2)
    return _account(found[0], cfg) if len(found) == 1 else None


def test(cfg, bases=()):
    """Проверка подключения: вход служебной учёткой, корень домена и папки учреждений читаются.
    Возвращает список (папка, сколько учёток) — для папок."""
    conn, ldap3 = connect(cfg)
    try:
        out = []
        bases = [norm_dn(b) for b in bases if norm_dn(b)]
        for dn in [_root(cfg)] + bases:
            ok = conn.search(dn, "(objectClass=*)", search_scope=ldap3.BASE, attributes=["objectClass"])
            if not ok and (conn.result or {}).get("description") == "noSuchObject":
                raise ADError(f"Папка не найдена в домене: {dn}")
        for dn in bases:
            n = 0
            for e in conn.extend.standard.paged_search(dn, "(&(objectCategory=person)(objectClass=user))",
                                                       search_scope=ldap3.SUBTREE, attributes=["sAMAccountName"],
                                                       paged_size=500, generator=True):
                if e.get("type") == "searchResEntry":
                    n += 1
            out.append((dn, n))
        return out
    finally:
        conn.unbind()
