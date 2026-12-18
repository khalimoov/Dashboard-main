"""«Сотрудники учреждений» — один список на весь портал (таблица core.employees, миграция 0021).

Откуда берутся:
  * загрузка из AD — portal/ad.py run_sync: одна загрузка на портал, папка учреждения и её исключения (как у «Заявок»);
    знакомый сотрудник узнаётся по objectGUID (логин и Ф.И.О. могут меняться), отключённая учётка — active = false,
    пропавший из папки — in_ad = false, active = false (в старых заявках и задачах он остаётся);
  * вручную / CSV — сотрудники без учётки AD («TO DO» → «Сотрудники учреждений»).

Кто пользуется: «TO DO» ссылается сюда напрямую (поле «Для кого», за кем числится техника), общая карточка
сотрудника (portal/people.py). Функции принимают любое подключение, которому можно в core.employees
(портал — хозяин таблицы, «TO DO» — по правам из миграции 0021), поэтому имена таблиц — со схемой.
"""
T = "core.employees"
FIELDS = ("login", "name", "position", "department")
MASS_OFF_SHARE = 0.3   # пропало больше этой доли — скорее ошибка папки или фильтра, а не увольнения
MASS_OFF_MIN = 5


class Error(Exception):
    pass


def fix_seq(db):
    """Счётчик id — за самым большим id (после переноса сотрудников «TO DO» с их id). Только хозяин таблицы (портал)."""
    db.run(f"SELECT setval(pg_get_serial_sequence('{T}', 'id'), (SELECT coalesce(max(id), 0) + 1 FROM {T}), false)")


def _clean(v):
    return " ".join(str(v or "").split())


def sync(db, org_id, accounts, force=False, disabled_left=True, partial=False):
    """Загрузка из AD в учреждение org_id. accounts — записи zayavki.services.ad_sync.fetch (уже без исключённых).
    -> dict(found, added, updated, off, blocked): blocked — пропавших слишком много, их не трогали (нужно force).
    Увольнение (portal/offboard.py): пропал из папки — left_at; отключён (disabled_left — «Отключённая = уволен») — тоже;
    снова включён и в папке — left_at снимается.
    partial — accounts не вся папка, а отдельные учётки (portal/ad.py sync_one): пропавших не ищем."""
    res = dict(found=len(accounts), added=0, updated=0, off=0, blocked=0, moved=0)
    seen, moves = [], []
    with db.tx():
        for a in accounts:
            login, name = _clean(a.get("login")), _clean(a.get("fio") or a.get("name"))
            if not name:
                continue
            row = db.one(f"SELECT {ROW} FROM {T} WHERE ad_guid = :g", g=a["guid"]) if a.get("guid") else None
            if not row and login:  # заведён вручную до появления в AD — по логину (только без objectGUID)
                row = db.one(f"SELECT {ROW} FROM {T} WHERE org_id = :o AND lower(login) = lower(:l) AND ad_guid IS NULL",
                             o=org_id, l=login)
            if login:  # тот же логин у другого (старая учётка, логин отдали новому человеку) — у старой он снимается
                db.run(f"UPDATE {T} SET login = '' WHERE org_id = :o AND lower(login) = lower(:l) "
                       "AND id IS DISTINCT FROM CAST(:id AS bigint)", o=org_id, l=login, id=row["id"] if row else None)
            dept = _clean(a.get("department")) or _clean(a.get("subdivision"))
            vals = dict(g=a.get("guid") or None, l=login, n=name, p=_clean(a.get("position")), d=dept,
                        sd=_clean(a.get("subdivision")), ph=_clean(a.get("phone")), dn=a.get("dn") or "",
                        mn=_clean(a.get("manager_name")), mp=_clean(a.get("manager_position")),
                        dis=bool(a.get("disabled")), em=_clean(a.get("email")), mk=_clean(a.get("mark")),
                        mkd=bool(a.get("marked")))
            if row:
                db.run(f"UPDATE {T} SET org_id = :o, ad_guid = coalesce(:g, ad_guid), login = :l, name = :n, "
                       "position = :p, department = :d, subdivision = :sd, phone = :ph, dn = :dn, manager_name = :mn, "
                       "manager_position = :mp, disabled = :dis, email = :em, mark = :mk, marked = :mkd, in_ad = true, "
                       "active = NOT :dis, seen_at = now(), "
                       "updated_at = now() WHERE id = :id", o=org_id, id=row["id"], **vals)
                res["updated"] += 1
                seen.append(row["id"])
                # загрузка видит его впервые (был в общем списке из «Mercury»/«Athena», а в папку или под признак
                # учреждения попал только сейчас) — это не перевод и не увольнение: учётка могла быть отключена давно
                known = row["seen_at"] is not None
                mv = _move_of(row, vals) if known else None
                if mv:
                    moves.append(mv)
                if vals["dis"] and disabled_left and known and not row["disabled"] and not row["left_at"]:
                    db.run(f"UPDATE {T} SET left_at = now(), left_reason = 'Учётка отключена в AD' WHERE id = :id", id=row["id"])
                elif not vals["dis"] and row["left_at"]:  # снова включили — не уволен
                    db.run(f"UPDATE {T} SET left_at = NULL, left_reason = '' WHERE id = :id", id=row["id"])
            else:
                seen.append(db.insert(
                    f"INSERT INTO {T}(org_id, ad_guid, login, name, position, department, subdivision, phone, dn, "
                    "manager_name, manager_position, disabled, email, mark, marked, in_ad, active, seen_at) "
                    "VALUES(:o, :g, :l, :n, :p, :d, :sd, :ph, :dn, :mn, :mp, :dis, :em, :mk, :mkd, true, NOT :dis, now()) "
                    "RETURNING id",
                    o=org_id, **vals))
                res["added"] += 1
        # переводы — в историю; поменялось сразу у многих — скорее сменили папку или правила загрузки, а не перевели
        if moves and not (len(moves) >= MASS_OFF_MIN and len(moves) > len(seen) * MASS_OFF_SHARE):
            for mv in moves:
                _add_move(db, **mv)
            res["moved"] = len(moves)
        if partial:
            return res
        gone = f"FROM {T} WHERE org_id = :o AND in_ad AND ad_guid IS NOT NULL AND NOT (id = ANY(:seen))"
        n = db.value(f"SELECT count(*) {gone}", o=org_id, seen=seen or [0]) or 0
        total = db.value(f"SELECT count(*) FROM {T} WHERE org_id = :o AND in_ad", o=org_id) or 0
        if n and not force and n >= MASS_OFF_MIN and n > total * MASS_OFF_SHARE:
            res["blocked"] = n
        elif n:
            res["off"] = db.run(f"UPDATE {T} SET in_ad = false, active = false, updated_at = now(), "
                                f"left_reason = CASE WHEN left_at IS NULL THEN 'Учётка удалена из AD' ELSE left_reason END, "
                                f"left_at = coalesce(left_at, now()) WHERE id IN (SELECT id {gone})", o=org_id, seen=seen or [0])
    return res


ROW = "id, disabled, left_at, seen_at, subdivision, department, position, move_case, move_by"
MOVE_FIELDS = ("subdivision", "department", "position")


def _move_of(row, vals):
    """Перевод по загрузке из AD: у знакомого сотрудника поменялись подразделение, отдел или должность.
    Первое заполнение (было пусто) — не перевод. -> аргументы _add_move или None."""
    new = dict(subdivision=vals["sd"], department=vals["d"], position=vals["p"])
    old = {k: row.get(k) or "" for k in MOVE_FIELDS}
    if old == new or not any(old.values()):
        return None
    return dict(eid=row["id"], old=old, new=new, case=row.get("move_case") or "", who=row.get("move_by") or "",
                source="transfer" if row.get("move_case") else "ad")


def _add_move(db, eid, old, new, case="", who="", source="ad"):
    db.run("INSERT INTO core.employee_moves(employee_id, from_subdivision, from_department, from_position, "
           "to_subdivision, to_department, to_position, source, case_ident, who) "
           "VALUES(:e, :fs, :fd, :fp, :ts, :td, :tp, :src, :c, :w)",
           e=eid, fs=old["subdivision"], fd=old["department"], fp=old["position"], ts=new["subdivision"],
           td=new["department"], tp=new["position"], src=source, c=case, w=who)
    if case:
        db.run(f"UPDATE {T} SET move_case = '', move_by = '' WHERE id = :id", id=eid)


def moves(db, eid, limit=30):
    """История переводов сотрудника, новые сверху: [{at, from, to, source, case, who}]."""
    rows = db.all("SELECT * FROM core.employee_moves WHERE employee_id = :e ORDER BY at DESC, id DESC LIMIT :n", e=eid, n=limit)
    return [dict(at=r["at"].isoformat(), source=r["source"], case=r["case_ident"], who=r["who"],
                 **{"from": dict(subdivision=r["from_subdivision"], department=r["from_department"], position=r["from_position"]),
                    "to": dict(subdivision=r["to_subdivision"], department=r["to_department"], position=r["to_position"])})
            for r in rows]


def summary(name, res):
    s = f"{name}: найдено {res['found']}, новых {res['added']}, обновлено {res['updated']}"
    if res.get("off"):
        s += f", нет в AD — {res['off']}"
    if res.get("moved"):
        s += f", переведено — {res['moved']}"
    if res.get("blocked"):
        s += f", пропали сразу {res['blocked']} — не тронуты, проверьте папку («Загрузить всё равно»)"
    return s


def get(db, eid, org_ids=None):
    e = db.one(f"SELECT * FROM {T} WHERE id = :id", id=eid)
    return e if e and (org_ids is None or e["org_id"] in org_ids) else None


def save(db, org_id, data, eid=None):
    """Сотрудник без AD (или правка такого). У сотрудника из AD поля перепишет следующая загрузка."""
    vals = {k: _clean(data.get(k)) for k in FIELDS}
    if not vals["name"]:
        raise Error("Укажите Ф.И.О.")
    if vals["login"] and db.value(f"SELECT 1 FROM {T} WHERE org_id = :o AND lower(login) = lower(:l) "
                                  "AND id IS DISTINCT FROM CAST(:id AS bigint)", o=org_id, l=vals["login"], id=eid):
        raise Error(f"Сотрудник с логином {vals['login']} уже есть")
    active = bool(data.get("active", True))
    if eid:
        was = db.one(f"SELECT {ROW} FROM {T} WHERE id = :id AND org_id = :o", id=eid, o=org_id)
        if was and (was["department"], was["position"]) != (vals["department"], vals["position"])                 and (was["department"] or was["position"]):
            _add_move(db, eid, {k: was[k] or "" for k in MOVE_FIELDS},
                      dict(subdivision=was["subdivision"] or "", department=vals["department"], position=vals["position"]),
                      case=was["move_case"] or "", who=data.get("who") or was["move_by"] or "",
                      source="transfer" if was["move_case"] else "manual")
        db.run(f"UPDATE {T} SET login = :login, name = :name, position = :position, department = :department, "
               "active = :active, updated_at = now() WHERE id = :id AND org_id = :o", id=eid, o=org_id, active=active, **vals)
        return eid
    return db.insert(f"INSERT INTO {T}(org_id, login, name, position, department, active) "
                     "VALUES(:o, :login, :name, :position, :department, :active) RETURNING id",
                     o=org_id, active=active, **vals)


def push_apps(db, eid):
    """Сотрудник без AD, заведённый или исправленный в портале, — во все разделы сразу: «Athena» и «Mercury»
    получают свою карточку на него, связанную с общим списком (employee_id). Один сотрудник — везде, а не в одном
    разделе. Сбой раздела не мешает остальным."""
    import traceback
    from . import apps, orgs
    e = db.one(f"SELECT * FROM {T} WHERE id = :id", id=eid)
    if not e or e["ad_guid"]:
        return
    for a in apps.all_apps():
        fn = getattr(a, "ensure_employee", None)
        aid = orgs.app_org_id(db, e["org_id"], a.key) if fn else None
        if not aid:
            continue
        try:
            fn(e, aid)
        except Exception:  # noqa: BLE001
            traceback.print_exc()


def import_rows(db, org_id, rows):
    """Строки CSV [логин, Ф.И.О., должность, отдел, место работы, телефон] -> {added, updated, skipped}.
    Без должности, отдела или места работы строка пропускается (как и в форме); логин и телефон — по желанию."""
    res = dict(added=0, updated=0, skipped=0)
    with db.tx():
        for r in rows:
            r = [c.strip() for c in r] + [""] * 6
            login, name, position, dept, office, phone = (_clean(x) for x in r[:6])
            if not (name and position and dept and office):
                res["skipped"] += 1
                continue
            old = db.one(f"SELECT id FROM {T} WHERE org_id = :o AND "
                         + ("lower(login) = lower(:l)" if login else "login = '' AND lower(name) = lower(:n)"),
                         o=org_id, l=login, n=name)
            vals = dict(n=name, p=position, d=dept, of=office[:128], ph=phone[:64])
            if old:
                db.run(f"UPDATE {T} SET name = :n, position = :p, department = :d, office = :of, "
                       "phone = CASE WHEN :ph = '' THEN phone ELSE :ph END, active = true, updated_at = now() "
                       "WHERE id = :id", id=old["id"], **vals)
                res["updated"] += 1
            else:
                db.run(f"INSERT INTO {T}(org_id, login, name, position, department, office, phone) "
                       "VALUES(:o, :l, :n, :p, :d, :of, :ph)", o=org_id, l=login, **vals)
                res["added"] += 1
    return res


def move_org(db, src, dst):
    """Слияние учреждений (portal/orgmerge.py): сотрудники src — в dst. Тот же человек (objectGUID или логин) уже
    есть в dst — ссылки «TO DO» на него, дубль удаляется. -> сколько перенесено."""
    dup = (f"FROM {T} s JOIN {T} d ON d.org_id = :d AND s.login <> '' AND lower(d.login) = lower(s.login) "
           "WHERE s.org_id = :s")
    if db.value("SELECT 1 FROM pg_namespace WHERE nspname = 'tasks'"):
        db.run(f"UPDATE tasks.issues i SET requester_id = x.did FROM (SELECT s.id sid, d.id did {dup}) x "
               "WHERE i.requester_id = x.sid", s=src, d=dst)
        db.run(f"UPDATE tasks.devices v SET owner_id = x.did FROM (SELECT s.id sid, d.id did {dup}) x "
               "WHERE v.owner_id = x.sid", s=src, d=dst)
    db.run(f"DELETE FROM {T} WHERE id IN (SELECT s.id {dup})", s=src, d=dst)
    return db.value(f"WITH u AS (UPDATE {T} SET org_id = :d WHERE org_id = :s RETURNING 1) SELECT count(*) FROM u",
                    s=src, d=dst) or 0


# ---------------------------------------------------------------- «Mercury» и «Athena» -> общий список

class _Psy:
    """Курсор psycopg («Athena») с тем же видом запросов, что у портала: :имя вместо %(имя)s."""

    def __init__(self, cur):
        self.cur = cur

    def _q(self, sql):
        import re
        return re.sub(r"(?<!:):([a-z_]\w*)", r"%(\1)s", sql)

    def all(self, sql, **p):
        self.cur.execute(self._q(sql), p)
        return self.cur.fetchall()

    def one(self, sql, **p):
        rows = self.all(sql, **p)
        return rows[0] if rows else None

    def value(self, sql, **p):
        r = self.one(sql, **p)
        return next(iter(r.values())) if r else None

    def run(self, sql, **p):
        self.cur.execute(self._q(sql), p)
        return self.cur.rowcount


# что берётся из записи раздела для нового сотрудника общего списка
_APP_SQL = {
    "zayavki": dict(
        table="persons",
        by_guid="UPDATE persons p SET employee_id = e.id FROM core.employees e WHERE p.employee_id IS NULL "
                "AND p.ad_guid IS NOT NULL AND lower(e.ad_guid) = lower(p.ad_guid::text)",
        rest="SELECT p.id, o.id AS org, p.fio AS name, p.login, p.position, p.phone, p.ad_guid::text AS guid, "
             "coalesce(d.name, '') AS department, coalesce(s.name, '') AS subdivision, p.ad_state <> 'removed' AS active "
             "FROM persons p JOIN core.orgs o ON o.zayavki_org_id = p.org_id "
             "LEFT JOIN departments d ON d.id = p.department_id LEFT JOIN subdivisions s ON s.id = p.subdivision_id "
             "WHERE p.employee_id IS NULL AND btrim(p.fio) <> '' ORDER BY p.id"),
    "asset": dict(
        table="person",
        by_guid="update person p set employee_id = e.id from core.employees e where p.employee_id is null "
                "and p.ad_guid is not null and lower(e.ad_guid) = lower(p.ad_guid)",
        rest="select p.id, o.id as org, p.name, '' as login, p.position, p.phone, p.ad_guid as guid, "
             "coalesce(dp.name, '') as department, coalesce(dv.name, '') as subdivision, true as active "
             "from person p join core.orgs o on o.asset_org_id = p.org_id "
             "left join department dp on dp.id = p.department_id left join division dv on dv.id = p.division_id "
             "where p.employee_id is null and btrim(p.name) <> '' order by p.id"),
}


def link_app(db, key):
    """Связать сотрудников раздела key с общим списком: по objectGUID; без AD — с сотрудником без AD того же
    учреждения с тем же Ф.И.О. (ещё не связанным); иначе — завести в общем списке («без AD» / нет в папке AD).
    db — подключение раздела. -> dict(guid, name, added)"""
    s = _APP_SQL[key]
    res = dict(guid=db.run(s["by_guid"]), name=0, added=0)
    for r in db.all(s["rest"]):
        name = _clean(r["name"])
        eid = None
        if not r["guid"]:
            eid = db.value(f"SELECT e.id FROM {T} e WHERE e.org_id = :o AND e.ad_guid IS NULL "
                           "AND lower(e.name) = lower(:n) AND NOT EXISTS (SELECT 1 FROM " + s["table"] +
                           " x WHERE x.employee_id = e.id) ORDER BY e.id LIMIT 1", o=r["org"], n=name)
            res["name"] += bool(eid)
        if not eid:
            login = _clean(r["login"])
            if login and db.value(f"SELECT 1 FROM {T} WHERE org_id = :o AND lower(login) = lower(:l)", o=r["org"], l=login):
                login = ""
            eid = db.value(f"INSERT INTO {T}(org_id, ad_guid, login, name, position, department, subdivision, phone, "
                           "in_ad, active) VALUES(:o, :g, :l, :n, :p, :d, :sd, :ph, false, :a) RETURNING id",
                           o=r["org"], g=(r["guid"] or "").lower() or None, l=login, n=name,
                           p=_clean(r["position"]), d=_clean(r["department"]) or _clean(r["subdivision"]),
                           sd=_clean(r["subdivision"]), ph=_clean(r["phone"]), a=bool(r["active"]))
            res["added"] += 1
        db.run(f"UPDATE {s['table']} SET employee_id = :e WHERE id = :id", e=eid, id=r["id"])
    return res


_last_link = [0.0]


def link_apps(log=None, every=0):
    """Связать «Заявки» и «Учёт» с общим списком (при запуске, после загрузки из AD, перед поиском — не чаще every
    секунд: так заведённый вручную в разделе появляется в общем списке). Сбой раздела не мешает остальным."""
    import time
    import traceback
    from . import apps
    if every and time.monotonic() - _last_link[0] < every:
        return {}
    _last_link[0] = time.monotonic()
    out = {}
    za, aa = apps.get("zayavki"), apps.get("asset")
    try:
        if za:
            with za.pool.connection() as db, db.tx():
                out["zayavki"] = link_app(db, "zayavki")
        if aa:
            with aa.m.db() as conn, conn.cursor() as cur:
                out["asset"] = link_app(_Psy(cur), "asset")
    except Exception:  # noqa: BLE001 — связь допишется в следующий раз; список и разделы работают и без неё
        traceback.print_exc()
    if log:
        for k, r in out.items():
            if r["name"] or r["added"]:
                log(f"  сотрудники «{k}»: связано с общим списком по Ф.И.О. {r['name']}, добавлено в него {r['added']}")
    return out
