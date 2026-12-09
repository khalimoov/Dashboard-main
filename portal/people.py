"""Сотрудники учреждений — один список и одна карточка для всех разделов портала.

Человек — запись общего списка core.employees (portal/employees.py). «TO DO» ссылается на неё напрямую,
у «Mercury» (persons) и «Athena» (person) — своя запись со своими полями (паспорт, кабинет…) и ссылкой
employee_id на общую. Ещё не связанную запись раздела (только что заведённую) карточка сводит по objectGUID,
без AD — по Ф.И.О. в учреждении. Видно только учреждения, открытые пользователю портала (sso.org_access); вкладки
карточки — только разделов, куда у него есть доступ (техника — «Athena», полномочия — «Mercury», заявки —
«TO DO», учётка — «AD»).

Ключ сотрудника в адресе: e<id> — общий список; старые ссылки g<objectGUID>, a<id> / z<id> / t<id> тоже открываются.
"""
import re

from flask import current_app

from . import apps, employees, sso

LIMIT = 80        # строк за раз: остальные — «Показать ещё»
FOUND_MAX = 1000  # при поиске — не больше стольких из каждого раздела


def _guid(v):
    return str(v or "").strip().strip("{}").lower() or None


def _nk(name):
    return re.sub(r"\s+", " ", str(name or "").lower().replace("ё", "е")).strip()


def _like(q):
    q = " ".join(str(q or "").lower().replace("ё", "е").split())
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%", q


def rights(user):
    """Какие разделы человеку открыты — от этого зависят вкладки карточки."""
    from . import tasks
    from .views import adm
    za, aa = apps.get("zayavki"), apps.get("asset")
    return dict(
        zayavki=bool(za and za.has_access(user["id"])),
        asset=bool(aa and aa.has_access(user["id"])),
        tasks=bool(tasks.can_use(user)),
        adm=adm.rights(user)["v"],
    )


def can_view(user):
    r = rights(user) if user else {}
    return bool(user and (r.get("zayavki") or r.get("asset") or r.get("tasks")))


def _orgs(user):
    """Учреждения пользователя: {id портала: название} и номера тех же учреждений в разделах."""
    acc = sso.org_access(user)
    from .db import get_db
    rows = get_db().all("SELECT id, name, zayavki_org_id, asset_org_id FROM orgs WHERE id = ANY(:i) ORDER BY sort, name",
                        i=list(acc) or [0])
    return dict(names={r["id"]: r["name"] for r in rows}, order=[r["id"] for r in rows],
                z={r["zayavki_org_id"]: r["id"] for r in rows if r["zayavki_org_id"]},
                a={r["asset_org_id"]: r["id"] for r in rows if r["asset_org_id"]})


# ---------------------------------------------------------------- чтение: общий список и разделы
# by — досбор: dict(eids=[id общего списка], guids=[objectGUID], z=[id «Заявок»], a=[id «Учёта»]);
# без него — поиск по q

def _by(by, key, empty):
    return list((by or {}).get(key) or []) or [empty]


def _emp_rows(orgs, like, q, by=None, n=FOUND_MAX, offset=0):
    from .db import get_db
    if not orgs["names"]:
        return []
    cols = ("SELECT id, org_id, ad_guid, login, name, position, department, phone, in_ad, active "
            "FROM core.employees WHERE org_id = ANY(:o) ")
    if by:
        return get_db().all(cols + "AND (id = ANY(:i) OR lower(ad_guid) = ANY(:g))", o=list(orgs["names"]),
                            i=_by(by, "eids", 0), g=_by(by, "guids", ""))
    # по учреждениям (в порядке портала), внутри — по алфавиту
    return get_db().all(cols + "AND active AND (:q = '' OR translate(lower(name), 'ё', 'е') LIKE :l "
                        "OR lower(login) LIKE :l OR lower(department) LIKE :l OR lower(position) LIKE :l "
                        "OR lower(phone) LIKE :l) ORDER BY array_position(CAST(:ord AS int[]), org_id), "
                        "lower(name) !~ '^[а-яё]', translate(lower(name), 'ё', 'е'), id "
                        "LIMIT :n OFFSET :off", o=list(orgs["names"]), ord=orgs["order"] or [0], q=q, l=like, n=n,
                        off=offset)


def _emp_counts(orgs):
    """{учреждение: сколько действующих сотрудников} — для списка учреждений слева."""
    from .db import get_db
    return {r["org_id"]: r["n"] for r in get_db().all(
        "SELECT org_id, count(*) AS n FROM core.employees WHERE org_id = ANY(:o) AND active GROUP BY org_id",
        o=list(orgs["names"]) or [0])}


def _only(orgs, org):
    """Те же учреждения, но только одно (выбрано в списке слева); не открытое пользователю — пусто."""
    keep = {org} & set(orgs["names"])
    return dict(names={k: v for k, v in orgs["names"].items() if k in keep}, order=[k for k in orgs["order"] if k in keep],
                z={k: v for k, v in orgs["z"].items() if v in keep}, a={k: v for k, v in orgs["a"].items() if v in keep})


def _zayavki_rows(orgs, like, q, by=None):
    za = apps.get("zayavki")
    if not za or not orgs["z"]:
        return []
    base = ("SELECT p.id, p.employee_id, p.org_id, p.ad_guid::text AS ad_guid, p.login, p.fio AS name, p.position, "
            "p.phone, coalesce(d.name, s.name, '') AS department FROM persons p "
            "LEFT JOIN departments d ON d.id = p.department_id LEFT JOIN subdivisions s ON s.id = p.subdivision_id ")
    with za.pool.connection() as db:
        if by:
            return db.all(base + "WHERE p.org_id = ANY(:o) AND (p.id = ANY(:i) OR p.employee_id = ANY(:e) "
                          "OR lower(p.ad_guid::text) = ANY(:g))", o=list(orgs["z"]), i=_by(by, "z", 0),
                          e=_by(by, "eids", 0), g=_by(by, "guids", ""))
        return db.all(base + "WHERE p.org_id = ANY(:o) AND p.ad_state <> 'removed' AND (:q = '' "
                      "OR translate(lower(p.fio), 'ё', 'е') LIKE :l OR lower(p.login) LIKE :l OR lower(p.phone) LIKE :l "
                      "OR lower(p.position) LIKE :l) ORDER BY lower(p.fio) !~ '^[а-яё]', p.fio LIMIT :n",
                      o=list(orgs["z"]), q=q, l=like, n=FOUND_MAX)


def _asset_rows(orgs, like, q, by=None):
    """Сотрудники «Athena» (с кабинетом и числом закреплённой техники); поиск — и по инв. номеру / IP их техники."""
    aa = apps.get("asset")
    if not aa or not orgs["a"]:
        return []
    sql = ("select p.id, p.employee_id, p.org_id, p.ad_guid, p.name, p.position, p.phone, p.email, "
           "coalesce(dp.name, dv.name, '') as department, coalesce(pl.name, '') as place, "
           "(select count(*) from item i where i.owner_id = p.id and i.status <> 'Списано') as items "
           "from person p left join department dp on dp.id = p.department_id left join division dv on dv.id = p.division_id "
           "left join place pl on pl.id = p.place_id ")
    with aa.m.db() as conn, conn.cursor() as cur:
        if by:
            cur.execute(sql + "where p.org_id = any(%s) and (p.id = any(%s) or p.employee_id = any(%s) "
                        "or lower(p.ad_guid) = any(%s))",
                        (list(orgs["a"]), _by(by, "a", ""), _by(by, "eids", 0), _by(by, "guids", "")))
        else:
            cur.execute(sql + "where p.org_id = any(%s) and (%s = '' or translate(lower(p.name), 'ё', 'е') like %s "
                        "or lower(p.phone) like %s or lower(p.email) like %s or lower(p.position) like %s "
                        "or exists (select 1 from item i where i.owner_id = p.id and (lower(i.inv) like %s "
                        "or i.specs::text like %s))) order by lower(p.name) !~ '^[а-яё]', p.name limit %s",
                        (list(orgs["a"]), q, like, like, like, like, like, like, FOUND_MAX))
        return cur.fetchall()


def _merge(e_rows, z_rows, a_rows, orgs):
    """Один человек: запись общего списка и записи разделов со ссылкой на неё; не связанные — по objectGUID,
    без AD — по Ф.И.О. в учреждении."""
    out, by, seen, alias = [], {}, set(), {}

    def key_of(src, r, org, guid):
        eid = r["id"] if src == "e" else r.get("employee_id")
        if eid:
            return ("e", eid), eid
        if guid:
            return alias.get(("g", guid), ("g", guid)), None
        nk = ("n", _nk(r.get("name")), org)
        return alias.get(nk, nk), None

    def add(src, r, org):
        if (src, r["id"]) in seen:  # та же запись пришла дважды (поиск + досбор)
            return
        seen.add((src, r["id"]))
        guid = _guid(r.get("ad_guid"))
        k, eid = key_of(src, r, org, guid)
        p = by.get(k)
        if not p:
            p = by[k] = dict(eid=eid, guid=guid, name=r.get("name") or "", login="", position="", department="",
                             phone="", email="", place="", org_id=org, org=orgs["names"].get(org, ""), ids={}, items=0,
                             in_ad=None)
            out.append(p)
        if guid:
            alias.setdefault(("g", guid), k)
            p["guid"] = p["guid"] or guid
        if src == "e":
            alias.setdefault(("n", _nk(r.get("name")), org), k)
            p["name"], p["in_ad"] = r["name"] or p["name"], bool(r["in_ad"])
        p["ids"].setdefault(src, r["id"])
        for f in ("login", "position", "department", "phone", "email", "place"):
            if not p[f] and r.get(f):
                p[f] = r[f]
        if src == "a":
            p["items"] += int(r.get("items") or 0)

    for r in e_rows:  # сначала общий список: записи разделов приклеиваются к нему
        add("e", r, r["org_id"])
    for r in z_rows:
        add("z", r, orgs["z"].get(r["org_id"]))
    for r in a_rows:
        add("a", r, orgs["a"].get(r["org_id"]))
    for p in out:
        if p["eid"]:
            p["key"] = f"e{p['eid']}"
        elif p["guid"]:
            p["key"] = "g" + p["guid"]
        else:
            p["key"] = next(f"{s}{p['ids'][s]}" for s in ("a", "z") if s in p["ids"])
    return out


def _collect(orgs, like, q, e_rows, z_rows, a_rows):
    """Досбор: по найденным людям — их записи во всех разделах (нашли по инв. номеру только в «Учёте» — заявки
    и полномочия того же человека тоже)."""
    eids = {r["id"] for r in e_rows} | {r["employee_id"] for r in list(z_rows) + list(a_rows) if r.get("employee_id")}
    guids = {_guid(r.get("ad_guid")) for r in list(e_rows) + list(z_rows) + list(a_rows)} - {None}
    by = dict(eids=sorted(eids), guids=sorted(guids), z=[r["id"] for r in z_rows], a=[r["id"] for r in a_rows])
    if not (eids or guids or by["z"] or by["a"]):
        return e_rows, z_rows, a_rows
    e2 = list(e_rows) + _safe(_emp_rows, orgs, like, q, by=by)
    # у записей общего списка мог найтись objectGUID — по нему досбираются ещё не связанные записи разделов
    by["eids"] = sorted(eids | {r["id"] for r in e2})
    by["guids"] = sorted(guids | ({_guid(r.get("ad_guid")) for r in e2} - {None}))
    return (e2, list(z_rows) + _safe(_zayavki_rows, orgs, like, q, by=by),
            list(a_rows) + _safe(_asset_rows, orgs, like, q, by=by))


def search(user, q="", limit=LIMIT):
    """Первые limit сотрудников (поиск в Ctrl+K и т. п.)."""
    return page(user, q, 0, limit, by_org=False)[0]


def page(user, q="", offset=0, limit=LIMIT, org=None, by_org=True):
    """Сотрудники учреждений пользователя: Ф.И.О., логин, должность, отдел, телефон, инв. номер или IP техники.
    org — только это учреждение (None — все; by_org — по учреждениям). Без поиска — по алфавиту, страницами.
    -> (люди с offset, сколько всего в выбранном, [{id, name, n}] — учреждения пользователя и сколько в каждом)."""
    employees.link_apps(every=30)  # заведённые вручную в разделах — в общем списке
    like, q = _like(q)
    every = _orgs(user)
    orgs = _only(every, org) if org else every
    offset, limit = max(0, int(offset or 0)), max(1, min(int(limit or LIMIT), 500))
    if not q:
        counts = _safe(_emp_counts, every) or {}
        e_rows = _safe(_emp_rows, orgs, like, q, n=limit, offset=offset)
        order = {r["id"]: i for i, r in enumerate(e_rows)}
        people = [p for p in _merge(*_collect(orgs, like, q, e_rows, [], []), orgs) if p["eid"] in order]
        people.sort(key=lambda p: order[p["eid"]])
        total = sum(n for o, n in counts.items() if o in orgs["names"])
    else:
        # ищем во всех учреждениях — слева видно, сколько нашлось в каждом
        rows = (_safe(_emp_rows, every, like, q), _safe(_zayavki_rows, every, like, q), _safe(_asset_rows, every, like, q))
        hit = {("e", r["id"]) for r in rows[0]} | {("z", r["id"]) for r in rows[1]} | {("a", r["id"]) for r in rows[2]}
        people = _merge(*_collect(every, like, q, *rows), every)
        people = [p for p in people if any((s, i) in hit for s, i in p["ids"].items())]  # досбор — без новых людей
        counts = {}
        for p in people:
            counts[p["org_id"]] = counts.get(p["org_id"], 0) + 1
        people = [p for p in people if p["org_id"] in orgs["names"]]
        # по учреждениям; в них — сначала совпавшие с начала, люди (кириллица) — раньше служебных учёток «1.avto»
        pos = {o: i for i, o in enumerate(every["order"])}
        people.sort(key=lambda p: (pos.get(p["org_id"], len(pos)) if by_org else 0, not _nk(p["name"]).startswith(q),
                                   not re.match(r"[а-я]", _nk(p["name"])), _nk(p["name"])))
        total = len(people)
        people = people[offset:offset + limit]
    return people, total, [dict(id=o, name=every["names"][o], n=counts.get(o, 0)) for o in every["order"]]


def _safe(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Exception:  # noqa: BLE001 — раздел недоступен — остальные показываются
        current_app.logger.exception("сотрудники: раздел не ответил")
        return []


def find(user, key):
    """Один сотрудник по ключу (e<id>; старые g<guid> / a<id> / z<id> / t<id>) со всеми его записями в разделах."""
    orgs = _orgs(user)
    like, q = _like("")
    src, rid = key[:1], key[1:]
    if not rid:
        return None
    if src == "g":
        by, want = dict(guids=[_guid(rid)]), lambda p: p["guid"] == _guid(rid)
    elif src in ("e", "t") and rid.isdigit():
        by, want = dict(eids=[int(rid)]), lambda p: str(p["eid"]) == rid
    elif src == "z" and rid.isdigit():
        by, want = dict(z=[int(rid)]), lambda p: str(p["ids"].get("z")) == rid
    elif src == "a":
        by, want = dict(a=[rid]), lambda p: str(p["ids"].get("a")) == rid
    else:
        return None
    rows = (_safe(_emp_rows, orgs, like, q, by=by), _safe(_zayavki_rows, orgs, like, q, by=by),
            _safe(_asset_rows, orgs, like, q, by=by))
    people = _merge(*_collect(orgs, like, q, *rows), orgs)
    return next((p for p in people if want(p)), None)


# ---------------------------------------------------------------- карточка: вкладки разделов

def card(user, key, browser_host=""):
    p = find(user, key)
    if not p:
        return None
    r = rights(user)
    out = dict(person={k: p[k] for k in ("key", "guid", "name", "login", "position", "department", "phone", "email",
                                          "place", "org", "in_ad")}, tabs={}, rights=r)
    if r["asset"]:
        out["tabs"]["items"] = _safe(_items, p) if "a" in p["ids"] else []
    if r["tasks"]:
        out["tabs"]["tasks"] = _safe(_tasks_of, user, p) if p["eid"] or p["guid"] else []
    if r["zayavki"]:
        out["tabs"]["rights"] = _safe(_rights, p, browser_host) or {}
    if r["tasks"] and p["eid"]:  # увольнение (portal/offboard.py): заявка, если заведена, и кнопка «Уволить…»
        out["offboard"] = _safe(_offboard_of, p) or {}
        out["transfer"] = _safe(_transfer_of, p) or {}  # перевод (portal/transfer.py) — так же
    if p["eid"]:  # история переводов «откуда → куда» (core.employee_moves)
        from . import employees
        from .db import get_db
        out["moves"] = _safe(employees.moves, get_db(), p["eid"]) or []
    return out


def _transfer_of(p):
    from . import transfer
    pool = current_app.extensions.get("tasks_pool")
    with pool.connection() as tdb:
        case = transfer.open_case(tdb, p["eid"])
    return dict(eid=p["eid"], case=dict(case, url=f"/tasks/issue/{case['ident']}") if case else None)


def _offboard_of(p):
    from . import offboard
    from .db import get_db
    pool = current_app.extensions.get("tasks_pool")
    with pool.connection() as tdb:
        case = offboard.open_case(tdb, p["eid"])
    e = get_db().one("SELECT left_at, left_reason FROM employees WHERE id = :id", id=p["eid"]) or {}
    return dict(eid=p["eid"], case=dict(case, url=f"/tasks/issue/{case['ident']}") if case else None,
                left=e.get("left_reason") or "" if e.get("left_at") else "")


def _items(p):
    aa = apps.get("asset")
    with aa.m.db() as conn, conn.cursor() as cur:
        cur.execute("""select i.id, i.registry_id, i.inv, i.status, coalesce(t.name, '') as type, coalesce(c.name, '') as category,
                              coalesce(m.name, '') as model, coalesce(pl.name, '') as place, r.name as registry,
                              coalesce((select i.specs ->> s.id from spec s where s.kind = 'ip' and i.specs ? s.id
                                        and i.specs ->> s.id <> '' limit 1), '') as ip
                         from item i join registry r on r.id = i.registry_id
                         left join item_type t on t.id = i.type_id left join category c on c.id = t.category_id
                         left join model m on m.id = i.model_id left join place pl on pl.id = i.place_id
                        where i.owner_id = %s and i.status <> 'Списано' order by r.sort, c.name, i.inv""", (p["ids"]["a"],))
        rows = cur.fetchall()
    return [dict(inv=x["inv"], status=x["status"], category=x["category"], type=x["type"], model=x["model"],
                 place=x["place"], ip=x["ip"], registry=x["registry"],
                 url=f"/asset/reg/{x['registry_id']}?item={x['id']}") for x in rows]


def _tasks_of(user, p):
    pool = current_app.extensions.get("tasks_pool")
    orgs = list(sso.org_access(user))
    with pool.connection() as db:
        ids = [r["id"] for r in db.all("SELECT id FROM core.employees WHERE org_id = ANY(:o) AND (id = :i OR "
                                       "(CAST(:g AS text) IS NOT NULL AND lower(ad_guid) = :g))",
                                       o=orgs, i=p["eid"] or 0, g=p["guid"])]
        if not ids:
            return []
        rows = db.all("""SELECT i.id, i.kind, i.number, t.key AS team_key, i.title, s.name AS state, s.type AS state_type,
                                i.created_at, i.completed_at
                         FROM issues i JOIN teams t ON t.id = i.team_id JOIN states s ON s.id = i.state_id
                         WHERE i.requester_id = ANY(:p) AND i.deleted_at IS NULL
                         ORDER BY (s.type IN ('completed', 'canceled')), i.created_at DESC LIMIT 100""", p=ids)
    return [dict(ident=f"{r['team_key']}-{r['number']}", kind=r["kind"], title=r["title"], state=r["state"],
                 closed=r["state_type"] in ("completed", "canceled"), date=r["created_at"].date().isoformat(),
                 url=f"/tasks/issue/{r['team_key']}-{r['number']}") for r in rows]


def _rights(p, browser_host):
    import zayavki_link
    try:
        d = zayavki_link.person_info(dict(name=p["name"], email=p["email"], ad_guid=p["guid"] or ""), browser_host)
    except zayavki_link.Error as e:
        return dict(error=str(e))
    if not d.get("found"):
        return dict(found=False)
    return dict(found=True, url=d.get("url"), rights=d.get("rights") or [], requests=(d.get("requests") or [])[:30])
