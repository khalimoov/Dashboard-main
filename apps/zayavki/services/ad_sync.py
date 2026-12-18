"""Сотрудники из Active Directory: чтение учёток по LDAP и синхронизация со справочником.

Структура в AD: указанная папка (OU) -> подразделения (OU) -> отделы (OU) -> учётки.
Подразделение берётся из первой OU под указанной папкой, отдел — из вложенных OU,
Ф.И.О., должность и телефон — из атрибутов учётки.

Если учётка пропала из папки (удалена или отключена), сотрудник помечается «удалён из AD»,
а программа напоминает сделать заявку на удаление его полномочий.

Подключение к домену одно на всех, а папка (OU) и исключения — свои у каждого учреждения. В портале IT-Portal
всё это настраивается в портале (схема core: core.settings, core.org_settings) — отсюда только читается;
загрузку запускает портал (по кнопке и по расписанию) через run_sync(items=...).
Учётка, переехавшая в папку другого учреждения, переходит туда вместе с карточкой, а не «увольняется».
"""
import json
import re
import ssl
import contextlib
import threading
import uuid

from ..text import norm, short_fio
from . import orgs, persons

DEFAULTS = dict(
    ad_server="",              # контроллер(ы) домена через запятую
    ad_port="",                # пусто — 389 / 636 для LDAPS
    ad_tls="none",             # none | ldaps | starttls
    ad_user="",                # DOMAIN\user или user@domain
    ad_password="",
    ad_base="",                # OU=Филиал-1,DC=corp,DC=local
    ad_fio_attr="description",  # description | displayName | cn | parts (sn + givenName + middleName)
    ad_disabled_removed="1",   # отключённая учётка = сотрудник уволен
    ad_interval="60",          # минут между автосинхронизациями; 0 — только вручную
    ad_exclude_ous="",         # папки (DN), из которых не загружать — по одной в строке
    ad_exclude_logins="",      # учётки (логины), которые не загружать — по одной в строке
    ad_extra_logins="",        # учётки вне папки, которые загружать в учреждение — по одной в строке
    ad_extra_ous="",           # ещё папки (DN), из которых загружать в учреждение — по одной в строке
    ad_last_try="",
)
# свои у каждого учреждения
ORG_KEYS = ("ad_base", "ad_exclude_ous", "ad_exclude_logins", "ad_extra_logins", "ad_extra_ous")
FIO_ATTRS = {"description": "Описание (description)", "displayName": "Отображаемое имя (displayName)", "cn": "Полное имя (cn)",
             "parts": "Фамилия + Имя + Отчество (sn, givenName, middleName)"}
TLS_MODES = {"none": "Без шифрования (389)", "ldaps": "LDAPS (636)", "starttls": "StartTLS (389)"}
ATTRS = ["objectGUID", "sAMAccountName", "description", "displayName", "cn", "sn", "givenName", "middleName", "title",
         "department", "company", "telephoneNumber", "mobile", "userAccountControl", "manager",
         "mail", "physicalDeliveryOfficeName",  # почта и кабинет — для «Athena» (одна загрузка на портал)
         "division", "employeeType"]            # «Athena»: Подразделение и Тип сотрудника
UAC_DISABLED = 2
# Если за раз «пропало» больше этой доли сотрудников — скорее ошибка в папке/фильтре, а не увольнения
MASS_REMOVE_SHARE = 0.3
MASS_REMOVE_MIN = 5

_lock = threading.Lock()


class ADError(Exception):
    pass


BIND_FAILED = "Не удалось войти в AD"


def _core_org(db, org):
    """Учреждение портала (core.orgs.id) по учреждению «Заявок»."""
    return db.value("SELECT id FROM core.orgs WHERE zayavki_org_id = :o", o=org) if org else None


def get_settings(db, org=None):
    """Подключение (общее, из портала) + папка и исключения учреждения org («Заявок»)."""
    cfg = dict(DEFAULTS)
    for r in db.all("SELECT key, value FROM core.settings WHERE starts_with(key, 'ad_')"):
        if r["key"] in cfg:
            cfg[r["key"]] = r["value"]
    core = _core_org(db, org)
    for k in ORG_KEYS:
        v = db.value("SELECT value FROM core.org_settings WHERE org_id = :o AND key = :k", o=core, k=k) if core else ""
        cfg[k] = v or ""
    return cfg


def _put_org_setting(db, org, key, value):
    core = _core_org(db, org)
    if core:
        db.run("INSERT INTO core.org_settings(org_id, key, value) VALUES(:o, :k, :v) "
               "ON CONFLICT (org_id, key) DO UPDATE SET value = EXCLUDED.value", o=core, k=key, v=str(value))


# ---------------- LDAP ----------------

def split_dn(dn):
    """DN -> части как есть (с экранированием): 'CN=Иванов,OU=Склад\\, ТМЦ' -> ['CN=Иванов', 'OU=Склад\\, ТМЦ']"""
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
    return [x.strip() for x in parts]


def parse_dn(dn):
    """'CN=Иванов,OU=Склад\\, ТМЦ,DC=x' -> [('CN','Иванов'), ('OU','Склад, ТМЦ'), ('DC','x')]"""
    out = []
    for p in split_dn(dn):
        if "=" not in p:
            continue
        k, v = p.split("=", 1)
        v = re.sub(r"\\([0-9a-fA-F]{2})", lambda m: chr(int(m.group(1), 16)), v.strip())
        out.append((k.strip().upper(), re.sub(r"\\(.)", r"\1", v)))
    return out


def ou_path(dn, base):
    """OU между указанной папкой и учёткой, сверху вниз: ['ЦРГО', 'Отдел снабжения']."""
    rdn, b = parse_dn(dn), parse_dn(base)
    low = lambda xs: [(k, v.lower()) for k, v in xs]  # noqa: E731
    if not b or low(rdn[-len(b):]) != low(b):
        return []
    return [v for k, v in reversed(rdn[1:-len(b)]) if k == "OU"]


def _low(rdns):
    return [(k, v.lower()) for k, v in rdns]


def is_under(dn, ou):
    """Учётка dn лежит в папке ou (на любой глубине)."""
    a, b = parse_dn(dn), parse_dn(ou)
    return bool(b) and len(a) > len(b) and _low(a[-len(b):]) == _low(b)


def lines(text):
    return [x.strip() for x in str(text or "").splitlines() if x.strip()]


def login_key(login):
    """'CORP\\ivanov', 'ivanov@corp.local', 'Ivanov' -> 'ivanov'"""
    return login.strip().split("\\")[-1].split("@")[0].lower()


def excluded(cfg, dn="", login=""):
    """Учётка исключена настройками (её папка или логин в списке исключений)."""
    if login and login_key(login) in {login_key(x) for x in lines(cfg.get("ad_exclude_logins"))}:
        return True
    return bool(dn) and any(is_under(dn, ou) for ou in lines(cfg.get("ad_exclude_ous")))


def add_exclusion(db, org, key, value):
    """Добавить папку (ad_exclude_ous) или логин (ad_exclude_logins) в исключения учреждения (настройки — в портале)."""
    cur = lines(get_settings(db, org)[key])
    norm_ = login_key if key == "ad_exclude_logins" else (lambda x: str(_low(parse_dn(x))))
    if norm_(value) not in {norm_(x) for x in cur}:
        _put_org_setting(db, org, key, "\n".join(cur + [value.strip()]))


def add_exclusions(db, org, key, values):
    """То же, что add_exclusion, для многих сразу — одной записью настроек. Возвращает, сколько добавлено."""
    cur = lines(get_settings(db, org)[key])
    norm_ = login_key if key == "ad_exclude_logins" else (lambda x: str(_low(parse_dn(x))))
    have, add = {norm_(x) for x in cur}, []
    for v in values:
        v = str(v or "").strip()
        if v and norm_(v) not in have:
            have.add(norm_(v))
            add.append(v)
    if add:
        _put_org_setting(db, org, key, "\n".join(cur + add))
    return len(add)


def detach(db, p):
    """Убрать сотрудника из синхронизации: карточку без заявок и файлов — удалить, иначе — оставить как «вручную»."""
    if db.value("SELECT 1 FROM request_employees WHERE person_id = :id UNION ALL "
                "SELECT 1 FROM person_files WHERE person_id = :id LIMIT 1", id=p["id"]):
        db.run("UPDATE persons SET ad_guid = NULL, ad_state = 'manual', removed_at = NULL, revoke_ack = false, "
               "updated_at = now() WHERE id = :id", id=p["id"])
        return "kept"
    db.run("DELETE FROM persons WHERE id = :id", id=p["id"])
    return "deleted"


def _val(attrs, name):
    v = attrs.get(name)
    if isinstance(v, (list, tuple)):
        v = v[0] if v else ""
    if isinstance(v, bytes):
        v = v.decode("utf-8", "replace")
    return re.sub(r"\s+", " ", str(v if v is not None else "")).strip()


def _guid(raw):
    v = raw.get("objectGUID")
    if isinstance(v, (list, tuple)):
        v = v[0] if v else b""
    if isinstance(v, bytes) and len(v) == 16:
        return str(uuid.UUID(bytes_le=v))
    return str(v or "").strip("{}").lower()


def _fio(attrs, cfg):
    parts = " ".join(x for x in (_val(attrs, "sn"), _val(attrs, "givenName"), _val(attrs, "middleName")) if x)
    attr = cfg.get("ad_fio_attr") or "description"
    # выбранный атрибут пуст (напр. не заполнено «Описание») -> Фамилия Имя Отчество -> displayName -> cn
    return (parts if attr == "parts" else _val(attrs, attr)) or parts or _val(attrs, "displayName") or _val(attrs, "cn")


def _uac(attrs):
    try:
        return int(_val(attrs, "userAccountControl") or 0)
    except ValueError:
        return 0


def parse_entry(dn, attrs, raw, cfg):
    """Учётка AD -> сотрудник для справочника."""
    ous = ou_path(dn, cfg["ad_base"])
    rdns = split_dn(dn)
    nbase = len(split_dn(cfg["ad_base"]))
    fio, uac = _fio(attrs, cfg), _uac(attrs)
    return dict(
        guid=_guid(raw), login=_val(attrs, "sAMAccountName"), fio=fio, short_fio=short_fio(fio),
        position=_val(attrs, "title"),
        subdivision=ous[0] if ous else (_val(attrs, "company") or _val(attrs, "department")),
        department=" / ".join(ous[1:]) if len(ous) > 1 else (_val(attrs, "department") if ous else ""),
        phone=_val(attrs, "telephoneNumber") or _val(attrs, "mobile"),
        dn=dn, disabled=bool(uac & UAC_DISABLED),
        ad_title=_val(attrs, "title"), ad_department=_val(attrs, "department"),  # как вписано в AD — для руководителя
        manager_dn=_val(attrs, "manager"),  # «Организация» -> «Руководитель»; должность и Ф.И.О. — resolve_managers
        manager_position="", manager_name="",
        email=_val(attrs, "mail"), office=_val(attrs, "physicalDeliveryOfficeName"), company=_val(attrs, "company"),
        ad_division=_val(attrs, "division"), emp_type=_val(attrs, "employeeType"),  # «Athena»: Подразделение, Тип
        mark=_val(attrs, cfg["ad_mark_attr"]) if cfg.get("ad_mark_attr") else "",  # признак (employeeType и т. п.)
        ou_dn=",".join(rdns[1:]),                                        # папка, где лежит учётка
        sub_dn=",".join(rdns[-(nbase + 1):]) if ous else "",             # папка подразделения
    )


def _connect(cfg):
    try:
        import ldap3
        from ldap3.core.exceptions import LDAPException
    except ImportError as e:
        raise ADError("Не установлена библиотека ldap3. Удалите папку lib и запустите программу заново "
                      "(библиотеки поставятся из папки wheels).") from e
    hosts = [h for h in re.split(r"[,;\s]+", cfg["ad_server"].strip()) if h]
    if not hosts:
        raise ADError("Не указан сервер (контроллер домена)")
    mode = cfg.get("ad_tls") or "none"
    port = int(cfg.get("ad_port") or 0) or (636 if mode == "ldaps" else 389)
    # Внутренний УЦ домена обычно не в списке доверенных — сертификат не проверяем
    tls = ldap3.Tls(validate=ssl.CERT_NONE) if mode != "none" else None
    servers = [ldap3.Server(h, port=port, use_ssl=mode == "ldaps", tls=tls, get_info=ldap3.NONE, connect_timeout=10)
               for h in hosts]
    pool = ldap3.ServerPool(servers, ldap3.FIRST, active=1, exhaust=True) if len(servers) > 1 else servers[0]
    user = cfg["ad_user"].strip()
    conn = ldap3.Connection(pool, user=user or None, password=cfg["ad_password"] or None,
                            authentication=ldap3.SIMPLE if user else ldap3.ANONYMOUS,
                            read_only=True, receive_timeout=60, auto_referrals=False)
    try:
        conn.open()
        if mode == "starttls":
            conn.start_tls()
        if not conn.bind():
            msg = conn.result.get("message") or conn.result.get("description") or ""
            if "data 52e" in msg:
                msg = "неверный логин или пароль"
            elif re.search(r"data (530|531|532|533|701|773|775)", msg):
                msg = "вход учётке запрещён (отключена, заблокирована, истёк пароль или срок действия)"
            elif conn.result.get("description") == "strongerAuthRequired":
                msg = "контроллер требует шифрование — выберите LDAPS или StartTLS"
            raise ADError(f"{BIND_FAILED}: {msg}")
    except LDAPException as e:
        raise ADError(f"Нет связи с {', '.join(hosts)}:{port} — {e}") from e
    return conn, ldap3


def _escape(v):
    """Значение для LDAP-фильтра (RFC 4515): * ( ) \\ NUL не должны менять смысл фильтра."""
    return "".join(f"\\{ord(c):02x}" if c in "*()\\\0" else c for c in v)


def domain_root(db):
    """Корень домена (DC=corp,DC=local): из настроек портала или из папки любого учреждения."""
    root = db.value("SELECT value FROM core.settings WHERE key = 'ad_root'") or ""
    # «DC=corp, DC=local» -> «DC=corp,DC=local»: пробелы вокруг «,» и «=» ldap3 не принимает
    root = ",".join("=".join(x.strip() for x in p.split("=", 1)) for p in split_dn(root) if p)
    if root:
        return root
    for r in db.all("SELECT value FROM core.org_settings WHERE key = 'ad_base' AND value <> ''"):
        dc = [p for p in split_dn(r["value"]) if p.upper().startswith("DC=")]
        if dc:
            return ",".join(dc)
    return ""


def authenticate(db, login, password):
    """Проверить доменный логин и пароль. Возвращает данные учётки или None (неверный пароль, учётка отключена).
    ADError — домен недоступен или подключение не настроено."""
    cfg = get_settings(db)
    if not password or not cfg["ad_server"]:
        return None  # пустой пароль в AD — «анонимный вход», он всегда «успешен»: не пускаем
    base = domain_root(db)
    if not base:
        raise ADError("Не указана папка AD ни у одного учреждения")
    conn, ldap3 = _connect(cfg)
    try:
        conn.search(base, f"(&(objectCategory=person)(objectClass=user)(sAMAccountName={_escape(login_key(login))}))",
                    search_scope=ldap3.SUBTREE, attributes=["sAMAccountName", "displayName", "userAccountControl"],
                    size_limit=2)
        found = [e for e in conn.response or [] if e.get("type") == "searchResEntry"]
    finally:
        conn.unbind()
    if len(found) != 1:
        return None
    e = found[0]
    if int(_val(e["attributes"], "userAccountControl") or 0) & UAC_DISABLED:
        return None
    user_cfg = dict(cfg, ad_user=e["dn"], ad_password=password)
    try:
        _connect(user_cfg)[0].unbind()  # вход под самим пользователем: пароль верный, если bind прошёл
    except ADError as ex:
        if str(ex).startswith(BIND_FAILED):  # контроллер ответил отказом: пароль неверный, учётка заблокирована…
            return None
        raise  # нет связи с контроллером
    return dict(dn=e["dn"], login=_val(e["attributes"], "sAMAccountName"), name=_val(e["attributes"], "displayName"))


LOOKUP_ATTRS = ["sAMAccountName", "description", "displayName", "cn", "sn", "givenName", "middleName", "title",
                "department", "userAccountControl"]


def _lookup(db, flt, limit):
    """Учётки пользователей во всём домене (не только в папках учреждений) по LDAP-фильтру."""
    cfg = get_settings(db)
    if not cfg["ad_server"]:
        raise ADError("подключение к AD не настроено (страница AD)")
    base = domain_root(db)
    if not base:
        raise ADError("не указана папка AD ни у одного учреждения")
    conn, ldap3 = _connect(cfg)
    try:
        conn.search(base, f"(&(objectCategory=person)(objectClass=user){flt})", search_scope=ldap3.SUBTREE,
                    attributes=LOOKUP_ATTRS, size_limit=limit)
        found = [e for e in conn.response or [] if e.get("type") == "searchResEntry"]
    finally:
        conn.unbind()
    out = []
    for e in found:
        a = e["attributes"]
        fio = _fio(a, cfg)
        out.append(dict(login=_val(a, "sAMAccountName"), fio=fio, name=short_fio(fio) or _val(a, "sAMAccountName"),
                        position=_val(a, "title"), place=" / ".join(ou_path(e["dn"], base)),
                        disabled=bool(_uac(a) & UAC_DISABLED)))
    return out


def search_accounts(db, q, limit=12):
    """Подсказки при добавлении пользователя: логин с начала, Ф.И.О. — по любой части."""
    q = re.sub(r"\s+", " ", str(q or "")).strip()
    if len(q) < 2:
        return []
    v = _escape(q)
    res = _lookup(db, f"(|(sAMAccountName={v}*)(displayName=*{v}*)(description=*{v}*)(cn=*{v}*)(sn={v}*))", limit)
    low = q.lower()
    return sorted(res, key=lambda a: (a["disabled"], not a["login"].lower().startswith(low), a["login"].lower()))


def find_account(db, login):
    """Учётка с этим логином или None. ADError — домен недоступен."""
    res = _lookup(db, f"(sAMAccountName={_escape(login_key(login))})", 2)
    return res[0] if len(res) == 1 else None


# Одна загрузка из AD на весь портал (portal/ad.py run_sync): внутри shared_fetch() папка читается один раз —
# общий список сотрудников портала и «Заявки» получают один и тот же ответ.
_SHARED = dict(owner=None, cache={})


@contextlib.contextmanager
def shared_fetch():
    _SHARED.update(owner=threading.get_ident(), cache={})
    try:
        yield
    finally:
        _SHARED.update(owner=None, cache={})


def fetch(cfg, guid=""):
    """Все учётки пользователей из папки учреждения (со всеми вложенными) + «Кого ещё загрузить» учреждения:
    его дополнительные папки (по тем же правилам, с признаком) и отдельные логины вне папки (как есть — их
    выбрали поимённо, признак у них не проверяется). Одна учётка — один раз.
    guid — прочитать только эту учётку (её только что завели или поправили), по тем же правилам."""
    base = cfg["ad_base"].strip()
    if not base:
        raise ADError("Не указана папка (OU) с сотрудниками")
    if guid:
        one = "".join(f"\\{b:02x}" for b in uuid.UUID(guid).bytes_le)
        flt = f"(&(objectCategory=person)(objectClass=user)(objectGUID={one}))"
        read = lambda ou: _fetch(cfg, ou.strip(), flt)  # noqa: E731
    else:
        read = lambda ou: _fetch_cached(cfg, ou)  # noqa: E731
    out = marked_only(cfg, read(base))
    for ou in lines(cfg.get("ad_extra_ous")):
        out += marked_only(cfg, read(ou))
    logins = lines(cfg.get("ad_extra_logins"))
    if logins and not (guid and out):
        out += [r for r in _fetch_logins(cfg, logins) if not guid or r["guid"] == guid.lower()]
    seen, uniq = set(), []
    for r in out:
        if r["guid"] not in seen:
            seen.add(r["guid"])
            uniq.append(r)
    return uniq


def _fetch_cached(cfg, base):
    if _SHARED["owner"] == threading.get_ident():
        key = tuple(str(cfg.get(k, "")) for k in ("ad_server", "ad_port", "ad_tls", "ad_user", "ad_fio_attr",
                                                  "ad_mark_attr")) + (base.strip().lower(),)
        if key not in _SHARED["cache"]:
            _SHARED["cache"][key] = _fetch(cfg, base.strip())
        return [dict(r) for r in _SHARED["cache"][key]]
    return _fetch(cfg, base.strip())


def _fetch_logins(cfg, logins):
    """Учётки по логинам — по всему домену (корень — ad_root или DC= из папки учреждения)."""
    root = (cfg.get("ad_root") or "").strip() or ",".join(p for p in split_dn(cfg["ad_base"]) if p.upper().startswith("DC="))
    if not root:
        return []
    esc = lambda v: "".join(f"\\{ord(c):02x}" if c in "*()\\\0" else c for c in v)  # noqa: E731 — RFC 4515
    keys = sorted({login_key(x) for x in logins if login_key(x)})
    out = []
    for i in range(0, len(keys), 50):
        part = "".join(f"(sAMAccountName={esc(k)})" for k in keys[i:i + 50])
        out += _fetch(cfg, root, f"(&(objectCategory=person)(objectClass=user)(|{part}))")
    return out


def has_mark(cfg, r):
    """У учётки признак учреждения (ad_mark_attr = ad_mark_value, без учёта регистра)."""
    want = str(cfg.get("ad_mark_value") or "").strip().lower()
    return bool(cfg.get("ad_mark_attr") and want) and str(r.get("mark") or "").strip().lower() == want


def marked_only(cfg, records):
    """Раздел берёт только учётки с признаком (ad_mark_only = 1 — так настроено в портале), иначе всех."""
    if cfg.get("ad_mark_only") == "1":
        return [r for r in records if has_mark(cfg, r)]
    return records


def _fetch(cfg, base, flt="(&(objectCategory=person)(objectClass=user))"):
    conn, ldap3 = _connect(cfg)
    try:
        out = []
        from ldap3.core.exceptions import LDAPException
        try:
            for e in conn.extend.standard.paged_search(base, flt, search_scope=ldap3.SUBTREE,
                                                       attributes=ATTRS + ([cfg["ad_mark_attr"]] if cfg.get("ad_mark_attr")
                                                                           and cfg["ad_mark_attr"] not in ATTRS else []),
                                                       paged_size=500, generator=True):
                if e.get("type") == "searchResEntry":
                    out.append(parse_entry(e["dn"], e["attributes"], e["raw_attributes"], cfg))
        except LDAPException as ex:
            raise ADError(f"Ошибка поиска: {ex}") from ex
        res = conn.result or {}
        if res.get("result") not in (0, None):
            if res.get("result") == 32:
                raise ADError(f"Папка не найдена: {base}")
            raise ADError(f"Ошибка поиска: {res.get('description')} {res.get('message', '')}".strip())
        resolve_managers(conn, ldap3, cfg, out)
        return out
    finally:
        conn.unbind()


MANAGER_LOOKUPS = 500  # руководителей вне папки учреждения — не больше стольких запросов за синхронизацию


def head_title(title, department):
    """Должность руководителя для бланка: «Должность» + «Отдел» из AD («Начальник цеха» + «Сорбция»), чтобы было
    понятно, какого цеха. Отдел уже есть в должности — не повторяется; без должности — пусто."""
    t, d = " ".join((title or "").split()), " ".join((department or "").split())
    if not t:
        return ""
    return f"{t} {d}" if d and d.lower() not in t.lower() else t


def resolve_managers(conn, ldap3, cfg, records):
    """У кого заполнен «Руководитель» — его должность с отделом (head_title) и Ф.И.О. («Фамилия И.О.»). Руководитель из той же папки —
    из уже прочитанного, из другой — отдельным запросом. Отключённая учётка руководителя не подставляется."""
    from ldap3.core.exceptions import LDAPException
    known = {r["dn"].lower(): (head_title(r["ad_title"], r["ad_department"]), r["short_fio"], r["disabled"]) for r in records}
    for dn in {r["manager_dn"].lower(): r["manager_dn"] for r in records if r["manager_dn"]}.values():
        if dn.lower() in known or len(known) > len(records) + MANAGER_LOOKUPS:
            continue
        try:
            conn.search(dn, "(objectClass=user)", search_scope=ldap3.BASE, attributes=LOOKUP_ATTRS)
            e = next((x for x in conn.response or [] if x.get("type") == "searchResEntry"), None)
        except LDAPException:
            e = None
        if e:
            a = e["attributes"]
            known[dn.lower()] = (head_title(_val(a, "title"), _val(a, "department")), short_fio(_fio(a, cfg)),
                                 bool(_uac(a) & UAC_DISABLED))
        else:
            known[dn.lower()] = ("", "", True)  # нет такой учётки (удалена) — не подставлять
    for r in records:
        pos, name, off = known.get(r["manager_dn"].lower(), ("", "", True)) if r["manager_dn"] else ("", "", True)
        r["manager_position"], r["manager_name"] = ("", "") if off else (pos, name)


# ---------------- синхронизация ----------------

def apply(db, cfg, records, org, elsewhere=frozenset(), force=False, partial=False):
    """Записать учётки папки учреждения org в его справочник (внутри транзакции). Возвращает сводку.
    elsewhere — учётки, найденные в папках других учреждений: их карточки не «увольняются», а переезжают.
    partial — records не вся папка, а отдельные учётки: остальных сотрудников не трогаем."""
    res = dict(found=len(records), added=0, updated=0, removed=0, returned=0, skipped_disabled=0,
               blocked=0, excluded=0, detached=0, added_names=[], removed_names=[], returned_names=[],
               detached_names=[])
    records = [r for r in records if r["guid"] and r["fio"]]
    skip = {r["guid"] for r in records if excluded(cfg, r["dn"], r["login"])}
    res["excluded"] = len(skip)
    if not records:
        raise ADError("В папке не найдено ни одной учётной записи — проверьте путь к папке и фильтр. "
                      "Сотрудники не помечены удалёнными.")
    disabled_gone = cfg.get("ad_disabled_removed", "1") == "1"
    everyone = {str(p["ad_guid"]): p for p in db.all("SELECT * FROM persons_v WHERE ad_guid IS NOT NULL")}
    by_guid = {g: p for g, p in everyone.items() if p["org_id"] == org}  # карточки этого учреждения
    present, touched = set(), []
    for r in records:
        if r["guid"] in skip:
            continue  # исключена настройками
        if r["disabled"] and disabled_gone:
            res["skipped_disabled"] += 1
            continue  # не попадёт в present: если был активен — станет «удалён из AD»
        present.add(r["guid"])
        old = everyone.get(r["guid"])  # учётка могла переехать из папки другого учреждения
        if old is None:
            # сотрудник уже вписан вручную в прошлые заявки — привязываем его к учётке, а не дублируем
            m = db.all("SELECT * FROM persons_v WHERE org_id = :o AND ad_state = 'manual' AND fio_key = :k",
                       o=org, k=norm(r["fio"]))
            old = m[0] if len(m) == 1 else None
        sid = persons.subdivision_id(db, org, r["subdivision"])
        vals = dict(fio=r["fio"], fio_key=norm(r["fio"]), short_fio=r["short_fio"], login=r["login"],
                    position=r["position"], ad_dn=r["dn"], subdivision_id=sid,
                    department_id=persons.department_id(db, sid, r["department"]), org_id=org,
                    manager_dn=r.get("manager_dn", ""), manager_position=r.get("manager_position", ""),
                    manager_name=r.get("manager_name", ""))
        if old is None:
            pid = db.insert("INSERT INTO persons(org_id, fio, fio_key, short_fio, login, position, ad_dn, subdivision_id, "
                            "department_id, phone, ad_guid, ad_state, ad_seen_at, manager_dn, manager_position, manager_name) "
                            "VALUES(:org_id, :fio, :fio_key, :short_fio, :login, :position, :ad_dn, :subdivision_id, "
                            ":department_id, :phone, CAST(:g AS uuid), 'active', now(), :manager_dn, :manager_position, "
                            ":manager_name) RETURNING id", phone=r["phone"], g=r["guid"], **vals)
            touched.append(pid)
            res["added"] += 1
            res["added_names"].append(r["fio"])
            continue
        if old["ad_state"] == "removed":
            res["returned"] += 1
            res["returned_names"].append(r["fio"])
        phone = r["phone"] or old["phone"]
        if any(old[k] != v for k, v in vals.items()) or phone != old["phone"] or old["ad_state"] != "active":
            res["updated"] += 1
            touched.append(old["id"])
        db.run("UPDATE persons SET fio = :fio, fio_key = :fio_key, short_fio = :short_fio, login = :login, "
               "position = :position, ad_dn = :ad_dn, subdivision_id = :subdivision_id, department_id = :department_id, "
               "manager_dn = :manager_dn, manager_position = :manager_position, manager_name = :manager_name, "
               "org_id = :org_id, phone = :phone, ad_guid = CAST(:g AS uuid), ad_state = 'active', removed_at = NULL, ad_seen_at = now(), "
               "updated_at = now() WHERE id = :id", id=old["id"], phone=phone, g=r["guid"], **vals)

    if partial:
        persons.refresh_search(db, touched)
        persons.relink(db)
        return res

    # переехавшие в папку другого учреждения — их заберёт синхронизация того учреждения
    present |= set(by_guid) & set(elsewhere)
    # исключённые настройками — не «уволены», а просто убираются из синхронизации
    for g, p in by_guid.items():
        if g not in present and (g in skip or excluded(cfg, p["ad_dn"], p["login"])):
            detach(db, p)
            res["detached"] += 1
            res["detached_names"].append(p["fio"])
            present.add(g)
    gone = [p for g, p in by_guid.items() if g not in present and p["ad_state"] == "active"]
    active = sum(1 for g, p in by_guid.items() if p["ad_state"] == "active" and g not in skip)
    res["removed_names"] = [p["fio"] for p in gone]
    if gone and not force and len(gone) >= MASS_REMOVE_MIN and len(gone) > active * MASS_REMOVE_SHARE:
        res["blocked"] = len(gone)
    elif gone:
        db.run("UPDATE persons SET ad_state = 'removed', removed_at = now(), revoke_ack = false, updated_at = now() "
               "WHERE id = ANY(:ids)", ids=[p["id"] for p in gone])
        res["removed"] = len(gone)
    persons.refresh_search(db, touched)
    persons.relink(db)
    return res


def summary(res):
    """Итог синхронизации: по каждому учреждению — своя строка."""
    if res.get("error"):
        return res["error"]
    if "orgs" in res:
        parts = [f"{o['name']}: {summary(o['res'])}" for o in res["orgs"]]
        return "; ".join(parts) or "Ни у одного учреждения не указана папка AD"
    return _summary_one(res)


def _summary_one(res):
    if res.get("error"):
        return res["error"]
    s = (f"Найдено учёток: {res['found']}, новых: {res['added']}, изменено: {res['updated']}, "
         f"удалены из AD: {res['removed']}")
    if res["returned"]:
        s += f", вернулись: {res['returned']}"
    if res.get("excluded"):
        s += f", исключено настройками: {res['excluded']}"
    if res.get("detached"):
        s += f", убрано из списка: {res['detached']}"
    if res["blocked"]:
        s += f". Пропало сразу {res['blocked']} — похоже на ошибку в настройках, удаление НЕ применено"
    return s


def run_sync(db, user_id=None, force=False, items=None):
    """Синхронизировать учреждения с указанной папкой. Сначала читаются все папки, потом записываются:
    так видно, что учётка переехала в другое учреждение, а не пропала.
    items — [(id учреждения «Заявок», название, настройки)] от портала; None — собрать из настроек портала."""
    if not _lock.acquire(blocking=False):
        return dict(error="Синхронизация уже идёт")
    try:
        if items is None:
            items = [(o["id"], o["name"], get_settings(db, o["id"])) for o in orgs.all_orgs(db)]
        res, fetched = dict(orgs=[], blocked=0), []
        for oid, name, cfg in items:
            if not cfg["ad_base"].strip():
                continue
            o = dict(id=oid, name=name)
            try:
                fetched.append((o, cfg, fetch(cfg)))
            except ADError as e:
                res["orgs"].append(dict(id=oid, name=name, res=dict(error=str(e))))
        found = {o["id"]: {r["guid"] for r in recs} for o, _, recs in fetched}
        for o, cfg, recs in fetched:
            elsewhere = set().union(*[g for oid, g in found.items() if oid != o["id"]])
            try:
                with db.tx():
                    one = apply(db, cfg, recs, o["id"], elsewhere, force=force)
            except ADError as e:
                one = dict(error=str(e))
            res["blocked"] += one.get("blocked", 0)
            res["orgs"].append(dict(id=o["id"], name=o["name"], res=one))
        ok = bool(res["orgs"]) and not any(o["res"].get("error") for o in res["orgs"])
        db.run("INSERT INTO ad_sync_log(user_id, ok, summary, details) VALUES(:u, :ok, :s, CAST(:d AS jsonb))",
               u=user_id, ok=ok, s=summary(res), d=json.dumps(res, ensure_ascii=False))
        return res
    finally:
        _lock.release()


def last_log(db):
    return db.one("SELECT * FROM ad_sync_log ORDER BY id DESC LIMIT 1")


def log(db, limit=10):
    return db.all("SELECT l.*, u.name AS who FROM ad_sync_log l LEFT JOIN users u ON u.id = l.user_id "
                  "ORDER BY l.id DESC LIMIT :n", n=limit)
