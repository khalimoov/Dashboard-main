"""«AD» — управление учётными записями домена из портала: сброс пароля и разблокировка, отключение и
включение (с группами, папкой, компьютерами), перевод сотрудника — учётки и его ПК — в папку другого отдела.

Подключение — то же, что у загрузки сотрудников (portal.ad, core.settings ad_*), для изменений — на запись и только
по шифрованному каналу (LDAPS или StartTLS): иначе AD не примет новый пароль, да и пароли открыто по сети не ходят.
Что можно в AD — решают права служебной учётки (делегирование на OU); портал вдобавок сам не выходит за
«управляемые папки» (adm_bases; не заданы — папки учреждений): там ищет, там меняет, туда переносит.

Компьютер сотрудника — по полю «Описание» компьютера: в домене там Ф.И.О. владельца.
Кто что может в портале — views/adm.py rights.
"""
import json
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from . import ad, ldap
from .ldap import ADError

UAC_DISABLED = 0x2
UAC_PW_NEVER_EXPIRES = 0x10000
NEVER = (0, 9223372036854775807)
EPOCH = datetime(1601, 1, 1, tzinfo=timezone.utc)
MAX_HITS = 60
MAX_PCS = 20

USER_ATTRS = ["sAMAccountName", "description", "displayName", "cn", "sn", "givenName", "middleName", "title",
              "department", "company", "division", "mail", "telephoneNumber", "physicalDeliveryOfficeName", "userAccountControl",
              "lockoutTime", "pwdLastSet", "lastLogonTimestamp", "accountExpires", "memberOf", "adminCount",
              "whenCreated", "objectGUID", "info", "msDS-UserPasswordExpiryTimeComputed", "userPrincipalName",
              "initials", "manager"]
PC_ATTRS = ["cn", "description", "operatingSystem", "operatingSystemVersion", "userAccountControl",
            "lastLogonTimestamp", "objectGUID", "whenCreated", "dNSHostName"]
F_USER = "(&(objectCategory=person)(objectClass=user)"
F_PC = "(&(objectCategory=computer)"
F_DISABLED = "(userAccountControl:1.2.840.113556.1.4.803:=2)"

# понятные причины отказа AD
_AD_MSG = {
    "insufficientAccessRights": "нет прав в AD — служебной учётке это не делегировано на эту папку",
    "entryAlreadyExists": "в папке уже есть объект с таким именем",
    "noSuchObject": "объект не найден в AD — возможно, его уже перенесли или удалили",
    "notAllowedOnNonLeaf": "AD не разрешает это действие",
    "busy": "контроллер домена занят — повторите через минуту",
    "unavailable": "контроллер домена недоступен",
}


# ================================================================ настройки

def settings(db):
    """Подключение AD (portal.ad) + свои настройки: bases — управляемые папки, disabled_ou — куда убирать отключённых."""
    cfg = ad.get_settings(db)
    rows = {r["key"]: r["value"] for r in db.all("SELECT key, value FROM settings WHERE starts_with(key, 'adm_')")}
    own = [ldap.norm_dn(x) for x in (rows.get("adm_bases") or "").splitlines() if ldap.norm_dn(x)]
    cfg["bases_own"] = own
    cfg["bases"] = own or sorted({ldap.norm_dn(r["value"]) for r in
                                  db.all("SELECT value FROM org_settings WHERE key = 'ad_base' AND value <> ''")})
    cfg["disabled_ou"] = ldap.norm_dn(rows.get("adm_disabled_ou") or "")
    # признаки «Athena»: какое слово в карточке AD — какому учреждению (заводит администратор в «Настройках»);
    # пока не заведены — берутся из настроек загрузки учреждений («Active Directory»)
    orgs = {r["id"]: r["name"] for r in db.all("SELECT id, name FROM orgs")}
    org_set = {}
    for r in db.all("SELECT org_id, key, value FROM org_settings WHERE key IN ('asset_mark_attr', 'asset_mark_value') "
                    "AND value <> ''"):
        org_set.setdefault(r["org_id"], {})[r["key"]] = r["value"]
    if rows.get("adm_marks"):
        marks = [m for m in json.loads(rows["adm_marks"]) if m.get("v")]
    else:
        marks = [dict(v=s["asset_mark_value"], org=oid) for oid, s in org_set.items() if s.get("asset_mark_value")]
    for m in marks:
        m["name"] = orgs.get(m.get("org"), "")
    cfg["marks"] = marks
    cfg["mark_attr"] = (rows.get("adm_mark_attr") or next((s["asset_mark_attr"] for s in org_set.values()
                                                            if s.get("asset_mark_attr")), "") or "employeeType")
    return cfg


RE_MARK = re.compile(r"[A-Za-z0-9_.-]{1,32}")
RE_ATTR = re.compile(r"[A-Za-z][A-Za-z0-9-]{1,60}")


def save_settings(db, bases, disabled_ou, marks=None, mark_attr=None):
    vals = [("adm_bases", "\n".join(bases)), ("adm_disabled_ou", disabled_ou)]
    if marks is not None:
        vals.append(("adm_marks", json.dumps([dict(v=m["v"], org=m["org"]) for m in marks], ensure_ascii=False)))
    if mark_attr is not None:
        vals.append(("adm_mark_attr", mark_attr))
    for k, v in vals:
        ad.put_setting(db, k, v)


def mark_label(cfg, v):
    """'udf' -> 'udf · Филиал-1'; слово не из списка — как есть."""
    m = next((m for m in cfg.get("marks", []) if m["v"].lower() == (v or "").lower()), None)
    return f"{m['v']} · {m['name']}" if m and m["name"] else (v or "")


def problems(cfg):
    """Почему раздел не работает (для плашки) или пустой список."""
    out = []
    if not (cfg.get("ad_server") or "").strip():
        out.append("Не настроено подключение к AD — «Администрирование → Active Directory»")
    if not cfg["bases"]:
        out.append("Не заданы папки (OU), с которыми работать — «Настройки» этого раздела")
    if (cfg.get("ad_tls") or "none") == "none":
        out.append("Подключение к AD без шифрования — смотреть можно, менять нельзя: выберите LDAPS или StartTLS "
                   "в «Администрирование → Active Directory»")
    return out


# ================================================================ разбор

def _low(dn):
    return ldap.norm_dn(dn).lower()


def _under(dn, base):
    d, b = _low(dn), _low(base)
    return bool(b) and (d == b or d.endswith("," + b))


def search_bases(cfg):
    """Где искать: управляемые папки и папка отключённых (если она снаружи)."""
    out = list(cfg["bases"])
    if cfg["disabled_ou"] and not any(_under(cfg["disabled_ou"], b) for b in out):
        out.append(cfg["disabled_ou"])
    return out


def in_scope(cfg, dn):
    return any(_under(dn, b) for b in search_bases(cfg))


def parent(dn):
    p = ldap.split_dn(dn)
    return ",".join(p[1:])


def rdn(dn):
    return ldap.split_dn(dn)[0]


def _rdn_value(part):
    return re.sub(r"\\(.)", r"\1", part.partition("=")[2])


def path(cfg, dn):
    """Папка человеку: «Филиал-1 › Цех 2» — от управляемой папки, без DC."""
    parts = [p for p in ldap.split_dn(dn) if p.upper().startswith("OU=")]
    base = next((b for b in search_bases(cfg) if _under(dn, b)), "")
    if base and len(cfg["bases"]) == 1 and _low(base) == _low(cfg["bases"][0]):
        parts = parts[:len(parts) - len([p for p in ldap.split_dn(base) if p.upper().startswith("OU=")])]
    names = [_rdn_value(p) for p in reversed(parts)]
    return " › ".join(names) or _rdn_value(ldap.split_dn(dn)[0]) if dn else ""


def _int(a, name):
    try:
        return int(ldap.val(a, name) or 0)
    except ValueError:
        return 0


def filetime(n):
    if not n or n in NEVER or n < 0:
        return None
    try:
        return EPOCH + timedelta(microseconds=n // 10)
    except OverflowError:
        return None


def _gentime(v):
    """whenCreated: '20231004101010.0Z' -> datetime"""
    m = re.match(r"(\d{14})", v or "")
    return datetime.strptime(m.group(1), "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc) if m else None


def _iso(d):
    return d.isoformat() if d else None


def _list(a, name):
    v = a.get(name) or []
    return [x.decode("utf-8", "replace") if isinstance(x, bytes) else str(x) for x in
            (v if isinstance(v, (list, tuple)) else [v])]


def guid_filter(g):
    try:
        b = uuid.UUID(str(g)).bytes_le
    except ValueError as e:
        raise ADError("Неверный идентификатор объекта") from e
    return "(objectGUID=" + "".join(f"\\{x:02x}" for x in b) + ")"


def _lockout_minutes(conn, cfg):
    """Через сколько минут AD сам снимает блокировку (None — только администратор)."""
    conn.search(cfg["ad_root"], "(objectClass=*)", search_scope="BASE", attributes=["lockoutDuration"])
    for e in conn.response or []:
        if e.get("type") == "searchResEntry":
            n = abs(_int(e["attributes"], "lockoutDuration"))
            return None if n in (0, 9223372036854775808) else n / 600000000
    return 30


def _locked(lock_n, minutes):
    t = filetime(lock_n)
    if not t:
        return None
    if minutes is None or datetime.now(timezone.utc) < t + timedelta(minutes=minutes):
        return t
    return None


def _user(e, cfg, lock_min):
    a, raw = e["attributes"], e["raw_attributes"]
    uac = _int(a, "userAccountControl")
    full = ldap.fio(a, cfg.get("ad_fio_attr"))
    pls = _int(a, "pwdLastSet")
    lock = _locked(_int(a, "lockoutTime"), lock_min)
    exp = filetime(_int(a, "msDS-UserPasswordExpiryTimeComputed"))
    return dict(kind="user", guid=ldap.guid(raw), dn=e["dn"], login=ldap.val(a, "sAMAccountName"), fio=full,
                name=ldap.short_fio(full) or ldap.val(a, "sAMAccountName"), title=ldap.val(a, "title"),
                department=ldap.val(a, "department"), company=ldap.val(a, "company"), division=ldap.val(a, "division"),
                mail=ldap.val(a, "mail"),
                phone=ldap.val(a, "telephoneNumber"), office=ldap.val(a, "physicalDeliveryOfficeName"),
                upn=ldap.val(a, "userPrincipalName"), info=(_list(a, "info") or [""])[0].strip(),
                given=ldap.val(a, "givenName"), sn=ldap.val(a, "sn"), initials=ldap.val(a, "initials"),
                description=ldap.val(a, "description"), display=ldap.val(a, "displayName"),
                manager=ldap.val(a, "manager"),
                disabled=bool(uac & UAC_DISABLED), locked=_iso(lock), must_change=pls == 0,
                pw_set=_iso(filetime(pls)), pw_never=bool(uac & UAC_PW_NEVER_EXPIRES),
                pw_expires=None if uac & UAC_PW_NEVER_EXPIRES else _iso(exp),
                expires=_iso(filetime(_int(a, "accountExpires"))),
                last_logon=_iso(filetime(_int(a, "lastLogonTimestamp"))),
                created=_iso(_gentime(ldap.val(a, "whenCreated"))), protected=bool(_int(a, "adminCount")),
                mark=ldap.val(a, cfg.get("mark_attr") or "employeeType"),
                groups=[dict(dn=g, name=_rdn_value(rdn(g)), mine=in_scope(cfg, g)) for g in _list(a, "memberOf")],
                ou=parent(e["dn"]), path=path(cfg, parent(e["dn"])))


def _pc(e, cfg):
    a, raw = e["attributes"], e["raw_attributes"]
    return dict(kind="pc", guid=ldap.guid(raw), dn=e["dn"], name=ldap.val(a, "cn"), fio=ldap.val(a, "description"),
                os=" ".join(x for x in (ldap.val(a, "operatingSystem"), ldap.val(a, "operatingSystemVersion")) if x),
                dns=ldap.val(a, "dNSHostName"), disabled=bool(_int(a, "userAccountControl") & UAC_DISABLED),
                last_logon=_iso(filetime(_int(a, "lastLogonTimestamp"))),
                created=_iso(_gentime(ldap.val(a, "whenCreated"))), ou=parent(e["dn"]), path=path(cfg, parent(e["dn"])))


def _entries(conn):
    return [e for e in conn.response or [] if e.get("type") == "searchResEntry"]


def _find(conn, cfg, flt, attrs, limit=MAX_HITS):
    out, seen = [], set()
    if attrs is USER_ATTRS and cfg.get("mark_attr") and cfg["mark_attr"] not in attrs:
        attrs = attrs + [cfg["mark_attr"]]
    for base in search_bases(cfg):
        conn.search(base, flt, search_scope="SUBTREE", attributes=attrs, size_limit=limit)
        for e in _entries(conn):
            if e["dn"].lower() not in seen:
                seen.add(e["dn"].lower())
                out.append(e)
    return out


def _words_filter(attr, q):
    """Ф.И.О. по словам в любом количестве пробелов: (description=*Иванов*Иван*)"""
    words = [ldap.escape(w) for w in q.split() if w]
    return f"({attr}=*{'*'.join(words)}*)" if words else ""


# ================================================================ чтение

def _open(cfg, write=False):
    if not cfg["bases"]:
        raise ADError("Не заданы папки (OU), с которыми работать — «Настройки» раздела")
    if write and (cfg.get("ad_tls") or "none") == "none":
        raise ADError("Для изменений в AD нужно шифрованное подключение — LDAPS или StartTLS "
                      "(«Администрирование → Active Directory»)")
    return ldap.connect(cfg, write=write)[0]


def search(cfg, q="", flag=""):
    """Сотрудники и компьютеры. flag: locked | disabled | mustchange | pcs — отбор без текста."""
    q = re.sub(r"\s+", " ", str(q or "")).strip()
    if len(q) < 2 and not flag:
        return []
    v = ldap.escape(q)
    uq = (f"(|(sAMAccountName={v}*)(sn={v}*){_words_filter('description', q)}{_words_filter('displayName', q)}"
          f"{_words_filter('cn', q)})") if q else ""
    pq = f"(|(cn={v}*){_words_filter('description', q)})" if q else ""
    conn = _open(cfg)
    try:
        lock_min = _lockout_minutes(conn, cfg)
        users, pcs = [], []
        if flag != "pcs":
            extra = {"disabled": F_DISABLED, "mustchange": "(pwdLastSet=0)", "locked": "(lockoutTime>=1)"}.get(flag, "")
            users = [_user(e, cfg, lock_min) for e in _find(conn, cfg, F_USER + uq + extra + ")", USER_ATTRS)]
            if flag == "locked":
                users = [u for u in users if u["locked"]]
        if flag in ("", "pcs", "disabled"):
            extra = F_DISABLED if flag == "disabled" else ""
            if pq or flag:
                pcs = [_pc(e, cfg) for e in _find(conn, cfg, F_PC + pq + extra + ")", PC_ATTRS)]
    finally:
        conn.unbind()
    low = q.lower()
    users.sort(key=lambda u: (not u["login"].lower().startswith(low), u["fio"].lower()))
    pcs.sort(key=lambda p: p["name"].lower())
    return [_brief(x) for x in users + pcs][:MAX_HITS * 2]


def in_ou(cfg, dn):
    """Что лежит прямо в папке dn (без вложенных) — для поиска по дереву AD: учётки, затем компьютеры."""
    if not dn or not in_scope(cfg, dn):
        raise ADError("Эта папка вне папок раздела")
    conn = _open(cfg)
    try:
        lock_min = _lockout_minutes(conn, cfg)
        attrs = USER_ATTRS + ([cfg["mark_attr"]] if cfg.get("mark_attr") and cfg["mark_attr"] not in USER_ATTRS else [])
        conn.search(dn, F_USER + ")", search_scope="LEVEL", attributes=attrs, paged_size=1000)
        users = [_user(e, cfg, lock_min) for e in _entries(conn)]
        conn.search(dn, F_PC + ")", search_scope="LEVEL", attributes=PC_ATTRS, paged_size=1000)
        pcs = [_pc(e, cfg) for e in _entries(conn)]
    finally:
        conn.unbind()
    users.sort(key=lambda u: (u["fio"] or u["login"]).lower())
    pcs.sort(key=lambda p: p["name"].lower())
    return [_brief(x) for x in users + pcs]


def _brief(x):
    keys = ("kind", "guid", "login", "fio", "name", "title", "department", "disabled", "locked", "must_change", "path",
            "os", "last_logon")
    return {k: x[k] for k in keys if k in x}


def _get(conn, cfg, guid, kind):
    flt = (F_USER if kind == "user" else F_PC) + guid_filter(guid) + ")"
    found = _find(conn, cfg, flt, USER_ATTRS if kind == "user" else PC_ATTRS, 2)
    if not found:
        raise ADError("Объект не найден в управляемых папках — обновите поиск")
    return found[0]


def pc_names_of_login(login):
    """Имена ПК по схеме, принятой в ИТ: учётка II.Ivanov → компьютер IVANOV-II (реже II-IVANOV).

    Компьютер, который завели в AD до того, как стали вписывать Ф.И.О. в «Описание», или который сам появился при
    вводе в домен, «Описания» не имеет — найти его можно только по имени. Имя ПК в Windows — не длиннее 15 знаков:
    длинное ищем обрезанным, как его режет suggest() (фамилия короче, инициалы целиком) и как сама Windows (хвост)."""
    pre, dot, sur = str(login or "").strip().upper().partition(".")
    if not dot or not re.fullmatch(r"[A-Z0-9]+", pre) or not re.fullmatch(r"[A-Z0-9][A-Z0-9_-]*", sur):
        return []
    out = []
    for x in (f"{sur}-{pre}", f"{sur[:max(1, 14 - len(pre))]}-{pre}", f"{sur}-{pre}"[:15],
              f"{pre}-{sur}", f"{pre}-{sur}"[:15]):
        if "-" in x.strip("-") and x not in out:
            out.append(x)
    return out


def all_pcs(cfg):
    """Все включённые компьютеры управляемых папок — опросу сети «Athena»: по имени ПК он узнаёт в DNS его адрес."""
    conn = _open(cfg)
    try:
        out = []
        for base in cfg["bases"]:
            for e in conn.extend.standard.paged_search(base, F_PC + "(!" + F_DISABLED + "))", search_scope="SUBTREE",
                                                       attributes=PC_ATTRS, paged_size=500, generator=True):
                if e.get("type") == "searchResEntry":
                    out.append(_pc(e, cfg))
        return out
    finally:
        conn.unbind()


def pcs_of(conn, cfg, fio, login=""):
    """Компьютеры сотрудника — у которых в «Описании» его Ф.И.О.

    С login — ещё и названные по схеме из логина (pc_names_of_login), если «Описание» у них пустое или с его фамилией:
    чужое Ф.И.О. в описании значит, что компьютер уже отдали другому, а имя не поменяли. Найденное по имени — by="login"."""
    words = (fio or "").split()
    by_fio = _words_filter("description", fio) if len(words) >= 2 else ""
    names = pc_names_of_login(login)
    if not by_fio and not names:
        return []
    flt = by_fio + "".join(f"(cn={ldap.escape(n)})" for n in names)
    pcs = [_pc(e, cfg) for e in _find(conn, cfg, F_PC + "(|" + flt + "))", PC_ATTRS, MAX_PCS)]
    if not names:
        return pcs
    rx = re.compile(".*".join(re.escape(w) for w in words), re.I) if by_fio else None
    sur, out = (words[0].lower() if words else ""), []
    for p in pcs:
        desc = p["fio"] or ""
        if p["name"].upper() not in names or (rx and rx.search(desc)):
            p["by"] = "fio"
        elif not desc.strip() or (sur and sur in desc.lower()):
            p["by"] = "login"
        else:
            continue
        out.append(p)
    return out


def pcs_for(cfg, people):
    """Компьютеры для карточек техники «Athena» (характеристика «Имя ПК в AD»): people — [(Ф.И.О., логин)], ответ —
    список списков в том же порядке. Одно подключение к AD на всех; включённые и недавно входившие — первыми."""
    conn = _open(cfg)
    try:
        out = []
        for fio, login in people:
            pcs = pcs_of(conn, cfg, fio, login)
            pcs.sort(key=lambda p: p["last_logon"] or "", reverse=True)
            pcs.sort(key=lambda p: p["disabled"])
            out.append(pcs)
        return out
    finally:
        conn.unbind()


def user_card(cfg, db, guid):
    conn = _open(cfg)
    try:
        u = _user(_get(conn, cfg, guid, "user"), cfg, _lockout_minutes(conn, cfg))
        u["pcs"] = pcs_of(conn, cfg, u["fio"])
        u["manager_info"] = person_at(conn, cfg, u["manager"]) if u["manager"] else None
    finally:
        conn.unbind()
    rec = db.one("SELECT * FROM adm_disabled WHERE guid = :g", g=u["guid"])
    u["saved"] = _saved(rec, cfg) if rec else None
    u["service"] = ldap.login_key(cfg.get("ad_user")) == u["login"].lower()
    return u


def pc_card(cfg, guid):
    conn = _open(cfg)
    try:
        return _pc(_get(conn, cfg, guid, "pc"), cfg)
    finally:
        conn.unbind()


def _saved(rec, cfg):
    return dict(ou=rec["ou_before"], path=path(cfg, rec["ou_before"]) if rec["ou_before"] else "",
                groups=[dict(dn=g, name=_rdn_value(rdn(g))) for g in _json(rec["groups"])],
                pcs=len(_json(rec["pcs"])), reason=rec["reason"], by=rec["disabled_by"],
                at=rec["disabled_at"].isoformat(), info=rec["info_before"] is not None)


def _json(v):
    return json.loads(v) if isinstance(v, str) else (v or [])


def ous(cfg):
    """Папки (OU) для выбора: [{dn, path}] по алфавиту пути."""
    conn = _open(cfg)
    try:
        out, seen = [], set()
        for base in search_bases(cfg):
            conn.search(base, "(objectClass=organizationalUnit)", search_scope="SUBTREE", attributes=["ou"],
                        paged_size=1000)
            for e in _entries(conn):
                if e["dn"].lower() not in seen:
                    seen.add(e["dn"].lower())
                    out.append(dict(dn=e["dn"], path=path(cfg, e["dn"])))
    finally:
        conn.unbind()
    return sorted(out, key=lambda o: o["path"].lower())


# ================================================================ изменения

def _fail(conn, what):
    r = conn.result or {}
    d, msg = r.get("description") or "", r.get("message") or ""
    if "0000052D" in msg.upper():
        why = "пароль не подходит под политику домена: длина, сложность или он уже был недавно"
    else:
        why = _AD_MSG.get(d) or (msg.strip() or d or "неизвестная ошибка")
    return f"{what}: {why}"


def _check(conn, ok, what):
    if not ok:
        raise ADError(_fail(conn, what))


def _guard_user(cfg, u, who_login, action):
    if u["protected"]:
        raise ADError("Это служебная или административная учётка домена (adminCount) — меняйте её в оснастке AD")
    if ldap.login_key(cfg.get("ad_user")) == u["login"].lower():
        raise ADError("Под этой учёткой портал сам подключается к AD — менять её отсюда нельзя")
    if action == "disable" and who_login and ldap.login_key(who_login) == u["login"].lower():
        raise ADError("Себя отключить нельзя")


def _modify(conn, dn, changes, what):
    _check(conn, conn.modify(dn, changes), what)


def gen_password(n=12):
    """Пароль, который легко продиктовать: буквы обоих регистров и цифры, без похожих (0/O, 1/l/I)."""
    up, lo, dg = "ABCDEFGHJKLMNPQRSTUVWXYZ", "abcdefghijkmnpqrstuvwxyz", "23456789"
    while True:
        p = "".join(secrets.choice(up + lo + dg) for _ in range(n))
        if any(c in up for c in p) and any(c in lo for c in p) and sum(c in dg for c in p) >= 2:
            return p


def check_password(pw):
    if not isinstance(pw, str) or not pw:
        raise ADError("Задайте пароль")
    if len(pw) > 128 or any(c in pw for c in "\r\n\t"):
        raise ADError("Пароль — одной строкой, не длиннее 128 знаков")
    return pw


def reset_password(cfg, guid, pw, must_change=True, unlock=True, who_login=""):
    """Новый пароль. Возвращает (учётка, шаги)."""
    check_password(pw)
    conn = _open(cfg, write=True)
    try:
        u = _user(_get(conn, cfg, guid, "user"), cfg, _lockout_minutes(conn, cfg))
        _guard_user(cfg, u, who_login, "password")
        _check(conn, conn.extend.microsoft.modify_password(u["dn"], pw), "Пароль не изменён")
        steps = ["пароль задан"]
        if must_change:
            _modify(conn, u["dn"], {"pwdLastSet": [("MODIFY_REPLACE", ["0"])]}, "Не удалось потребовать смену пароля")
            steps.append("сменить при следующем входе")
        elif u["must_change"]:  # было «сменить при входе», а теперь не нужно
            _modify(conn, u["dn"], {"pwdLastSet": [("MODIFY_REPLACE", ["-1"])]}, "Не удалось снять «сменить при входе»")
        if unlock and u["locked"]:
            _modify(conn, u["dn"], {"lockoutTime": [("MODIFY_REPLACE", ["0"])]}, "Пароль задан, но блокировка не снята")
            steps.append("блокировка снята")
        return u, steps
    finally:
        conn.unbind()


def unlock(cfg, guid):
    conn = _open(cfg, write=True)
    try:
        u = _user(_get(conn, cfg, guid, "user"), cfg, None)
        _modify(conn, u["dn"], {"lockoutTime": [("MODIFY_REPLACE", ["0"])]}, "Блокировка не снята")
        return u
    finally:
        conn.unbind()


def _set_uac(conn, e, on):
    uac = _int(e["attributes"], "userAccountControl")
    new = (uac & ~UAC_DISABLED) if on else (uac | UAC_DISABLED)
    if new != uac:
        _modify(conn, e["dn"], {"userAccountControl": [("MODIFY_REPLACE", [str(new)])]},
                "Не удалось " + ("включить" if on else "отключить"))
    return new != uac


def _move(conn, dn, target):
    """Перенести объект в папку target. Новый DN (или прежний, если он уже там)."""
    if _low(parent(dn)) == _low(target):
        return dn
    _check(conn, conn.modify_dn(dn, rdn(dn), new_superior=target), f"Не перенесён {_rdn_value(rdn(dn))}")
    return rdn(dn) + "," + target


def _target(conn, cfg, target, extra=()):
    target = ldap.norm_dn(target)
    if not target or not (in_scope(cfg, target) or any(_low(target) == _low(x) for x in extra if x)):
        raise ADError("Эта папка вне управляемых — выберите папку из списка")
    conn.search(target, "(objectClass=organizationalUnit)", search_scope="BASE", attributes=["ou"])
    if not _entries(conn):
        raise ADError("Папка не найдена в AD — обновите список папок")
    return target


def _step(steps, fn, *a, ok="", fail=""):
    """Необязательный шаг: ошибка не останавливает остальное, а попадает в отчёт."""
    try:
        r = fn(*a)
        if ok:
            steps.append(dict(ok=True, text=ok))
        return r if r is not None else True
    except ADError as e:
        steps.append(dict(ok=False, text=f"{fail}: {e}" if fail else str(e)))
        return None


def disable(cfg, db, guid, who, who_login="", reason="", groups=(), pcs=(), move=False, note=True):
    """Отключить учётку и (по галочкам) убрать из групп, отключить её ПК, записать причину в «Заметки», убрать
    в папку отключённых. Что сделано — в adm_disabled, чтобы «Включить» вернуло. -> (учётка, шаги)."""
    reason = " ".join(str(reason or "").split())[:300]
    conn = _open(cfg, write=True)
    try:
        e = _get(conn, cfg, guid, "user")
        u = _user(e, cfg, None)
        _guard_user(cfg, u, who_login, "disable")
        prev = db.one("SELECT * FROM adm_disabled WHERE guid = :g", g=u["guid"])
        _set_uac(conn, e, False)
        steps = [dict(ok=True, text="учётка отключена")]
        removed, info_before = list(_json(prev["groups"])) if prev else [], prev["info_before"] if prev else None
        if note:
            line = f"Отключена {datetime.now().strftime('%d.%m.%Y')} ({who})" + (f": {reason}" if reason else "")
            new_info = ((u["info"] + "\r\n") if u["info"] else "") + line
            if _step(steps, _modify, conn, u["dn"], {"info": [("MODIFY_REPLACE", [new_info[-1024:]])]},
                     "«Заметки» не изменены", ok="причина записана в «Заметки»"):
                info_before = info_before if prev and prev["info_before"] is not None else u["info"]
        mine = {g["dn"].lower(): g["dn"] for g in u["groups"]}
        for g in groups:
            dn = mine.get(str(g).lower())
            if dn and _step(steps, _modify, conn, dn, {"member": [("MODIFY_DELETE", [u["dn"]])]},
                            f"не убрана из группы {_rdn_value(rdn(dn))}"):
                removed.append(dn)
        if removed:
            steps.append(dict(ok=True, text=f"убрана из групп: {len(removed)}"))
        off_pcs = list(_json(prev["pcs"])) if prev else []
        for pg in pcs:
            pe = _step(steps, _get, conn, cfg, pg, "pc", fail="компьютер не найден")
            if pe and _step(steps, _set_uac, conn, pe, False, ok=f"компьютер {_rdn_value(rdn(pe['dn']))} отключён",
                            fail=f"компьютер {_rdn_value(rdn(pe['dn']))} не отключён") is not None:
                off_pcs.append(ldap.guid(pe["raw_attributes"]))
        ou_before = prev["ou_before"] if prev else u["ou"]
        if move:
            if not cfg["disabled_ou"]:
                steps.append(dict(ok=False, text="папка для отключённых не задана в «Настройках» — учётка осталась на месте"))
            else:
                _step(steps, lambda: _move(conn, u["dn"], _target(conn, cfg, cfg["disabled_ou"], [cfg["disabled_ou"]])),
                      ok=f"перенесена в «{path(cfg, cfg['disabled_ou'])}»", fail="не перенесена")
        db.run("INSERT INTO adm_disabled(guid, login, name, ou_before, groups, pcs, info_before, reason, disabled_by) "
               "VALUES(:g, :l, :n, :ou, CAST(:gr AS jsonb), CAST(:pc AS jsonb), :ib, :r, :by) "
               "ON CONFLICT (guid) DO UPDATE SET groups = EXCLUDED.groups, pcs = EXCLUDED.pcs, reason = EXCLUDED.reason, "
               "disabled_by = EXCLUDED.disabled_by, disabled_at = now(), info_before = EXCLUDED.info_before",
               g=u["guid"], l=u["login"], n=u["fio"], ou=ou_before, gr=json.dumps(sorted(set(removed))),
               pc=json.dumps(sorted(set(off_pcs))), ib=info_before, r=reason, by=who)
        return u, steps
    finally:
        conn.unbind()


def enable(cfg, db, guid, groups=True, pcs=True, move_back=True, info=True):
    """Включить учётку и вернуть то, что сделали при отключении (по галочкам). -> (учётка, шаги)."""
    conn = _open(cfg, write=True)
    try:
        e = _get(conn, cfg, guid, "user")
        u = _user(e, cfg, None)
        _guard_user(cfg, u, "", "enable")
        rec = db.one("SELECT * FROM adm_disabled WHERE guid = :g", g=u["guid"])
        _set_uac(conn, e, True)
        steps = [dict(ok=True, text="учётка включена")]
        if rec:
            dn = u["dn"]
            if move_back and rec["ou_before"] and _low(rec["ou_before"]) != _low(u["ou"]):
                dn = _step(steps, lambda: _move(conn, u["dn"], _target(conn, cfg, rec["ou_before"])),
                           ok=f"возвращена в «{path(cfg, rec['ou_before'])}»", fail="не возвращена в прежнюю папку") or dn
            if groups:
                back = 0
                for g in _json(rec["groups"]):
                    ok = conn.modify(g, {"member": [("MODIFY_ADD", [dn])]})
                    if ok or (conn.result or {}).get("description") in ("attributeOrValueExists", "entryAlreadyExists"):
                        back += 1
                    else:
                        steps.append(dict(ok=False, text=_fail(conn, f"не возвращена в группу {_rdn_value(rdn(g))}")))
                if back:
                    steps.append(dict(ok=True, text=f"возвращена в группы: {back}"))
            if pcs:
                for pg in _json(rec["pcs"]):
                    pe = _step(steps, _get, conn, cfg, pg, "pc", fail="компьютер не найден")
                    if pe:
                        _step(steps, _set_uac, conn, pe, True, ok=f"компьютер {_rdn_value(rdn(pe['dn']))} включён",
                              fail=f"компьютер {_rdn_value(rdn(pe['dn']))} не включён")
            if info and rec["info_before"] is not None:
                ch = {"info": [("MODIFY_REPLACE", [rec["info_before"]] if rec["info_before"] else [])]}
                _step(steps, _modify, conn, dn, ch, "«Заметки» не возвращены", ok="«Заметки» возвращены")
            db.run("DELETE FROM adm_disabled WHERE guid = :g", g=u["guid"])
        return u, steps
    finally:
        conn.unbind()


ATTR_FIELDS = {"department": "Отдел", "title": "Должность", "division": "Подразделение", "company": "Организация"}
# «Организация» (company) у всех одна — ставится новой учётке, если не вписали другую; подразделение — в division
COMPANY_DEFAULT = '"Компания"'


def transfer(cfg, guid, target, pcs=(), attrs=None):
    """Перевод: учётку и выбранные ПК — в папку target; attrs {department, title, division, company} — в карточку AD.
    -> (учётка, шаги, путь новой папки)."""
    conn = _open(cfg, write=True)
    try:
        target = _target(conn, cfg, target)
        e = _get(conn, cfg, guid, "user")
        u = _user(e, cfg, None)
        _guard_user(cfg, u, "", "move")
        steps, dn = [], u["dn"]
        if _low(u["ou"]) != _low(target):
            dn = _move(conn, u["dn"], target)
            steps.append(dict(ok=True, text="учётка перенесена"))
        for pg in pcs:
            pe = _step(steps, _get, conn, cfg, pg, "pc", fail="компьютер не найден")
            if pe:
                name = _rdn_value(rdn(pe["dn"]))
                if _low(parent(pe["dn"])) == _low(target):
                    steps.append(dict(ok=True, text=f"компьютер {name} уже в этой папке"))
                else:
                    _step(steps, _move, conn, pe["dn"], target, ok=f"компьютер {name} перенесён", fail=f"компьютер {name}")
        changed = []
        if attrs is not None and "mark" in attrs:
            v = check_mark(cfg, attrs.get("mark"))
            if v.lower() != u["mark"].lower():
                ch = {cfg["mark_attr"]: [("MODIFY_REPLACE", [v] if v else [])]}
                if _step(steps, _modify, conn, dn, ch, "«Athena» не изменён"):
                    changed.append(f"Athena: {mark_label(cfg, u['mark']) or '—'} → {mark_label(cfg, v) or '—'}")
        for k, label in ATTR_FIELDS.items():
            if attrs is None or k not in attrs:
                continue
            v = " ".join(str(attrs.get(k) or "").split())[:128]
            if v != u[k]:
                ch = {k: [("MODIFY_REPLACE", [v] if v else [])]}
                if _step(steps, _modify, conn, dn, ch, f"«{label}» не изменено"):
                    changed.append(f"{label}: {u[k] or '—'} → {v or '—'}")
        if changed:
            steps.append(dict(ok=True, text="; ".join(changed)))
        if not steps:
            steps.append(dict(ok=True, text="ничего не изменилось — учётка уже в этой папке"))
        return u, steps, path(cfg, target)
    finally:
        conn.unbind()


def pc_enable(cfg, guid, on):
    conn = _open(cfg, write=True)
    try:
        e = _get(conn, cfg, guid, "pc")
        _set_uac(conn, e, on)
        return _pc(e, cfg)
    finally:
        conn.unbind()


def pc_move(cfg, guid, target):
    conn = _open(cfg, write=True)
    try:
        target = _target(conn, cfg, target)
        e = _get(conn, cfg, guid, "pc")
        _move(conn, e["dn"], target)
        return _pc(e, cfg), path(cfg, target)
    finally:
        conn.unbind()


# ================================================================ новые учётки, компьютеры, папки
# Как принято в домене: логин JN.Abdirasulov (первые буквы имени и отчества + фамилия латиницей), cn и «Выводимое
# имя» — логин, «Описание» — Ф.И.О. кириллицей, имя и фамилия — латиницей, «Инициалы» — буква отчества,
# UPN — логин@домен. Компьютер — ABDIRASULOV-JN, в «Описании» — Ф.И.О. владельца (по нему портал находит его ПК).

_TR = {"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "j", "з": "z", "и": "i", "й": "y",
       "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
       "х": "x", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ы": "i", "ь": "", "э": "e", "ю": "yu", "я": "ya",
       "ў": "o", "қ": "q", "ғ": "g", "ҳ": "h", "'": "", "\u2019": "", "\u02bc": "", "\u2018": ""}
RE_LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,19}")
RE_PC = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,14}")
OU_BAD = set(',+"\\<>;=#/')


def translit(s):
    """Кириллица (русская и узбекская) -> латиница, как пишут в домене: Холиков -> Xolikov, Жонибек -> Jonibek."""
    out = []
    for ch in str(s or ""):
        lo = ch.lower()
        t = _TR.get(lo, ch if lo.isascii() else "")
        out.append(t.capitalize() if ch != lo and t else t)
    return "".join(out)


def _initial(word):
    t = translit(word)
    return (t[:2] if t[:2].lower() in ("sh", "ch", "yo", "yu", "ya", "ts") else t[:1]).capitalize()


def split_fio(fio):
    """'Маликов Санжар Шавкат угли' -> ('Маликов', 'Санжар', 'Шавкат угли')"""
    w = " ".join(str(fio or "").split()).split(" ")
    if len(w) < 2 or not w[0]:
        return "", "", ""
    return w[0], w[1], " ".join(w[2:])


def suggest(fio):
    """Что подставить по Ф.И.О.: логин, имя и фамилия латиницей, инициал отчества, имя компьютера."""
    sur, name, patr = split_fio(fio)
    if not sur:
        return dict(login="", given="", sn="", initials="", pc="")
    sn, given = translit(sur), translit(name)
    pi = _initial(patr.split(" ")[0]) if patr else ""
    ini = _initial(name) + pi
    login = (f"{ini}.{sn}" if ini else sn)[:20]
    pc_ini = ini.upper()
    pc = f"{sn.upper()[:max(1, 14 - len(pc_ini))]}-{pc_ini}" if pc_ini else sn.upper()[:15]
    return dict(login=login, given=given, sn=sn, initials=pi, pc=pc)


def _domain_suffix(cfg):
    return ".".join(_rdn_value(p) for p in ldap.split_dn(cfg["ad_root"]) if p.upper().startswith("DC="))


def _taken(conn, cfg, login="", pc=""):
    out = {}
    for key, v, flt in (("login", login, "(|(sAMAccountName={v})(userPrincipalName={v}@*))"),
                        ("pc", pc, "(sAMAccountName={v}$)")):
        if not v:
            continue
        conn.search(cfg["ad_root"], flt.format(v=ldap.escape(v)), search_scope="SUBTREE", attributes=["cn"],
                    size_limit=1)
        hits = _entries(conn)
        out[key] = (path(cfg, parent(hits[0]["dn"])) + " › " + _rdn_value(rdn(hits[0]["dn"]))) if hits else ""
    return out


def taken(cfg, login="", pc=""):
    """Занято ли имя во всём домене (не только в управляемых папках): {'login': где | '', 'pc': где | ''}."""
    conn = _open(cfg)
    try:
        return _taken(conn, cfg, login, pc)
    finally:
        conn.unbind()


def _dn_value(v):
    """Значение для DN: спецсимволы экранируются (RFC 4514)."""
    v = "".join("\\" + c if c in ',+"\\<>;=' else c for c in v)
    return "\\" + v if v[:1] in "# " else v


def _check_ou_name(name):
    name = " ".join(str(name or "").split())
    if not name or len(name) > 64 or any(c in OU_BAD for c in name):
        raise ADError("Название папки — до 64 знаков, без , + \" \\ < > ; = # /")
    return name


def _guid_of(conn, dn):
    conn.search(dn, "(objectClass=*)", search_scope="BASE", attributes=["objectGUID"])
    hits = _entries(conn)
    return ldap.guid(hits[0]["raw_attributes"]) if hits else ""


def _clean(f, k, n):
    return " ".join(str(f.get(k) or "").split())[:n]


def check_mark(cfg, v):
    """Признак «Athena» из списка в «Настройках» (или пусто — не отмечать)."""
    v = str(v or "").strip()
    if v and not any(m["v"].lower() == v.lower() for m in cfg.get("marks", [])):
        raise ADError(f"Признака «{v}» нет в списке — его заводят в «Настройках» раздела")
    return next((m["v"] for m in cfg.get("marks", []) if m["v"].lower() == v.lower()), "") if v else ""


def create_user(cfg, f, groups=()):
    """Новая учётка. f: fio, login, given, sn, initials, ou, title, department, division (подразделение),
    company (организация; пусто — COMPANY_DEFAULT), phone, office, password,
    must_change, pc (имя компьютера — завести сразу), mark — признак «Athena» из списка (или пусто).
    -> (guid, логин, шаги)."""
    fio = _clean(f, "fio", 200)
    if len(fio.split()) < 2:
        raise ADError("Впишите Ф.И.О. полностью: фамилия, имя, отчество")
    login = str(f.get("login") or "").strip()
    if not RE_LOGIN.fullmatch(login) or login.endswith("."):
        raise ADError("Логин — латиница, цифры, точка, дефис; до 20 знаков")
    pc = str(f.get("pc") or "").strip().upper()
    if pc and (not RE_PC.fullmatch(pc) or pc.isdigit()):
        raise ADError("Имя компьютера — латиница, цифры и дефис, до 15 знаков")
    pw = check_password(f.get("password"))
    conn = _open(cfg, write=True)
    try:
        ou = _target(conn, cfg, f.get("ou", ""))
        busy = _taken(conn, cfg, login, pc)
        if busy.get("login"):
            raise ADError(f"Логин {login} уже занят: {busy['login']}")
        if busy.get("pc"):
            raise ADError(f"Компьютер {pc} уже есть в домене: {busy['pc']}")
        dn = f"CN={_dn_value(login)},{ou}"
        attrs = {"sAMAccountName": login, "userPrincipalName": f"{login}@{_domain_suffix(cfg)}", "displayName": login,
                 "description": fio, "userAccountControl": "514"}
        for k, key, n in (("given", "givenName", 64), ("sn", "sn", 64), ("initials", "initials", 6),
                          ("title", "title", 128), ("department", "department", 64), ("division", "division", 256),
                          ("company", "company", 64),
                          ("phone", "telephoneNumber", 64), ("office", "physicalDeliveryOfficeName", 128)):
            if _clean(f, k, n):
                attrs[key] = _clean(f, k, n)
        attrs.setdefault("company", COMPANY_DEFAULT)
        mark = check_mark(cfg, f.get("mark"))
        if mark:
            attrs[cfg["mark_attr"]] = mark
        mgr = _check_manager(conn, cfg, f.get("manager"))
        if mgr:
            attrs["manager"] = mgr
        _check(conn, conn.add(dn, ["top", "person", "organizationalPerson", "user"], attrs), "Учётка не заведена")
        if not conn.extend.microsoft.modify_password(dn, pw):
            why = _fail(conn, "Пароль не принят")
            conn.delete(dn)   # без пароля учётка не нужна — убираем, чтобы завести заново
            raise ADError(why + " — учётка не заведена")
        steps = [dict(ok=True, text=f"учётка {login} заведена в «{path(cfg, ou)}»"), dict(ok=True, text="пароль задан")]
        _step(steps, _modify, conn, dn, {"userAccountControl": [("MODIFY_REPLACE", ["512"])]}, "Учётка не включена",
              ok="учётка включена")
        if f.get("must_change", True):
            _step(steps, _modify, conn, dn, {"pwdLastSet": [("MODIFY_REPLACE", ["0"])]},
                  "Не удалось потребовать смену пароля", ok="сменить пароль при первом входе")
        added = 0
        for g in groups:
            g = ldap.norm_dn(g)
            if g and _step(steps, _modify, conn, g, {"member": [("MODIFY_ADD", [dn])]},
                           f"не добавлена в группу {_rdn_value(rdn(g))}"):
                added += 1
        if added:
            steps.append(dict(ok=True, text=f"добавлена в группы: {added}"))
        if pc:
            _step(steps, _add_pc, conn, cfg, pc, ou, fio, ok=f"компьютер {pc} заведён", fail=f"компьютер {pc} не заведён")
        return _guid_of(conn, dn), login, steps
    finally:
        conn.unbind()


def _add_pc(conn, cfg, name, ou, descr):
    attrs = {"sAMAccountName": name + "$", "userAccountControl": "4128",
             "dNSHostName": f"{name}.{_domain_suffix(cfg)}".lower()}
    if descr:
        attrs["description"] = descr
    dn = f"CN={_dn_value(name)},{ou}"
    _check(conn, conn.add(dn, ["top", "person", "organizationalPerson", "user", "computer"], attrs), "Компьютер не заведён")
    return dn


def create_pc(cfg, name, ou, descr=""):
    """Заранее завести компьютер (потом его вводят в домен под этим именем). -> (guid, путь папки)."""
    name = str(name or "").strip().upper()
    if not RE_PC.fullmatch(name) or name.isdigit():
        raise ADError("Имя компьютера — латиница, цифры и дефис, до 15 знаков")
    descr = " ".join(str(descr or "").split())[:200]
    conn = _open(cfg, write=True)
    try:
        ou = _target(conn, cfg, ou)
        busy = _taken(conn, cfg, pc=name).get("pc")
        if busy:
            raise ADError(f"Компьютер {name} уже есть в домене: {busy}")
        dn = _add_pc(conn, cfg, name, ou, descr)
        return _guid_of(conn, dn), path(cfg, ou)
    finally:
        conn.unbind()


def create_ou(cfg, parent_dn, name, descr=""):
    """Новая папка внутри управляемых. -> (dn, путь)."""
    name = _check_ou_name(name)
    descr = " ".join(str(descr or "").split())[:200]
    conn = _open(cfg, write=True)
    try:
        parent_dn = _target(conn, cfg, parent_dn)
        dn = f"OU={_dn_value(name)},{parent_dn}"
        attrs = {"description": descr} if descr else {}
        _check(conn, conn.add(dn, ["top", "organizationalUnit"], attrs), "Папка не создана")
        return dn, path(cfg, dn)
    finally:
        conn.unbind()


def groups_of(cfg, guid):
    """Группы сотрудника — чтобы новому дать такие же («как у коллеги»)."""
    conn = _open(cfg)
    try:
        u = _user(_get(conn, cfg, guid, "user"), cfg, None)
        return dict(login=u["login"], fio=u["fio"], groups=u["groups"])
    finally:
        conn.unbind()


# ================================================================ руководитель и правка данных учётки

PERSON_ATTRS = ["sAMAccountName", "description", "displayName", "cn", "sn", "givenName", "middleName", "title",
                "department", "userAccountControl", "objectGUID"]


def _person(e, cfg):
    a = e["attributes"]
    full = ldap.fio(a, cfg.get("ad_fio_attr"))
    return dict(dn=e["dn"], login=ldap.val(a, "sAMAccountName"), fio=full, title=ldap.val(a, "title"),
                department=ldap.val(a, "department"), disabled=bool(_int(a, "userAccountControl") & UAC_DISABLED),
                path=path(cfg, parent(e["dn"])))


def person_at(conn, cfg, dn):
    """Кто это по DN (руководитель). Читается где бы ни лежал: руководитель, записанный раньше в оснастке AD,
    может быть и вне папок раздела — его всё равно показываем. None — такого нет."""
    try:
        conn.search(dn, F_USER + ")", search_scope="BASE", attributes=PERSON_ATTRS)
    except Exception:  # noqa: BLE001 — кривой DN в атрибуте не должен ронять карточку
        return None
    hits = _entries(conn)
    return _person(hits[0], cfg) if hits else None


def people(cfg, q, limit=15):
    """Выбрать руководителя: сотрудники в папках раздела (настройки — как у поиска), логин, фамилия, Ф.И.О."""
    q = re.sub(r"\s+", " ", str(q or "")).strip()
    if len(q) < 2:
        return []
    v = ldap.escape(q)
    flt = (F_USER + f"(|(sAMAccountName={v}*)(sn={v}*){_words_filter('description', q)}"
           f"{_words_filter('displayName', q)}{_words_filter('cn', q)}))")
    conn = _open(cfg)
    try:
        out = [_person(e, cfg) for e in _find(conn, cfg, flt, PERSON_ATTRS, limit)]
    finally:
        conn.unbind()
    low = q.lower()
    return sorted(out, key=lambda p: (p["disabled"], not p["login"].lower().startswith(low), p["fio"].lower()))[:limit]


def _check_manager(conn, cfg, dn, self_dn=""):
    dn = ldap.norm_dn(dn)
    if not dn:
        return ""
    if self_dn and _low(dn) == _low(self_dn):
        raise ADError("Сотрудник не может быть руководителем сам себе")
    if not person_at(conn, cfg, dn):
        raise ADError("Руководитель не найден в AD — выберите его из списка заново")
    if not in_scope(cfg, dn):
        raise ADError("Руководитель — вне папок раздела (Настройки). Выберите из списка")
    return dn


# поля карточки AD, которые можно поправить: ключ формы -> (атрибут, подпись, длина)
EDIT_FIELDS = {"given": ("givenName", "Имя (латиница)", 64), "sn": ("sn", "Фамилия (латиница)", 64),
               "initials": ("initials", "Инициалы", 6), "title": ("title", "Должность", 128),
               "department": ("department", "Отдел", 64), "division": ("division", "Подразделение", 256),
               "company": ("company", "Организация", 64),
               "phone": ("telephoneNumber", "Телефон", 64), "office": ("physicalDeliveryOfficeName", "Кабинет", 128),
               "mail": ("mail", "Почта", 256)}


def fio_attr(cfg):
    """Где в домене Ф.И.О. (как читает загрузка сотрудников): правим только описание или выводимое имя."""
    a = cfg.get("ad_fio_attr") or "description"
    return a if a in ("description", "displayName") else ""


def update_user(cfg, guid, f, pcs=()):
    """Поправить данные учётки: Ф.И.О., латиница, должность, отдел, организация, телефон, кабинет, почта,
    руководитель, признак «Athena». Меняется только то, что изменилось. pcs — компьютеры, в «Описании»
    которых заменить Ф.И.О. на новое (иначе портал перестанет их узнавать). -> (учётка, шаги)."""
    conn = _open(cfg, write=True)
    try:
        u = _user(_get(conn, cfg, guid, "user"), cfg, None)
        _guard_user(cfg, u, "", "edit")
        ch, said = {}, []
        fa = fio_attr(cfg)
        if fa and "fio" in f:
            new = " ".join(str(f.get("fio") or "").split())[:200]
            if len(new.split()) < 2:
                raise ADError("Ф.И.О. — полностью: фамилия, имя, отчество")
            old = u["description"] if fa == "description" else u["display"]
            if new != old:
                ch[fa] = [("MODIFY_REPLACE", [new])]
                said.append(f"Ф.И.О.: {old or '—'} → {new}")
        for k, (attr, label, n) in EDIT_FIELDS.items():
            if k not in f:
                continue
            new = " ".join(str(f.get(k) or "").split())[:n]
            old = u.get(k, "")          # given, sn, initials, title, department, division, company, phone, office, mail
            if new != (old or ""):
                ch[attr] = [("MODIFY_REPLACE", [new] if new else [])]
                said.append(f"{label}: {old or '—'} → {new or '—'}")
        if "manager" in f and _low(ldap.norm_dn(f.get("manager") or "")) != _low(u["manager"]):
            m = _check_manager(conn, cfg, f.get("manager"), u["dn"])
            if _low(m) != _low(u["manager"]):
                ch["manager"] = [("MODIFY_REPLACE", [m] if m else [])]
                was = person_at(conn, cfg, u["manager"]) if u["manager"] else None
                now = person_at(conn, cfg, m) if m else None
                said.append(f"Руководитель: {(was or {}).get('fio') or '—'} → {(now or {}).get('fio') or '—'}")
        if "mark" in f and cfg.get("marks") is not None:
            v = check_mark(cfg, f.get("mark"))
            if v.lower() != (u.get("mark") or "").lower():
                ch[cfg["mark_attr"]] = [("MODIFY_REPLACE", [v] if v else [])]
                said.append(f"Athena: {mark_label(cfg, u.get('mark')) or '—'} → {mark_label(cfg, v) or '—'}")
        if not ch:
            return u, [dict(ok=True, text="ничего не изменилось")]
        _modify(conn, u["dn"], ch, "Данные не сохранены")
        steps = [dict(ok=True, text=x) for x in said]
        if fa and fa in ch and pcs:
            new = ch[fa][0][1][0]
            for pg in pcs:
                pe = _step(steps, _get, conn, cfg, pg, "pc", fail="компьютер не найден")
                if pe:
                    nm = _rdn_value(rdn(pe["dn"]))
                    _step(steps, _modify, conn, pe["dn"], {"description": [("MODIFY_REPLACE", [new])]},
                          f"у компьютера {nm} Ф.И.О. не заменено", ok=f"компьютер {nm}: Ф.И.О. в описании заменено")
        return u, steps
    finally:
        conn.unbind()
