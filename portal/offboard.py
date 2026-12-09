"""Увольнение сотрудника — заявка «Увольнение: Ф.И.О.» в «TO DO» и её шаги во всех разделах.

Откуда берётся:
  * учётка пропала из AD (или отключена, если «Отключённая = уволен») — загрузка из AD ставит core.employees.left_at
    (portal/employees.py), фоновый поток (start) раз в минуту заводит по нему заявку;
  * вручную — «Уволить…» в карточке «Всё о сотруднике» (start с actor).

Заявка: tasks.issues с kind = 'request', offboard = true, «для кого» — уволенный. Группа — отмеченная «сюда — увольнения»,
иначе первая группа заявок учреждения. Уведомление «сотрудник уволился» — во «Входящие» всем, у кого есть «AD»
(и «TO DO»). Шаги (steps) считаются по живым данным разделов:
  1. техника — всё, что числится за ним в «Athena»: переоформить на другого сотрудника или сдать на склад (move);
  2. полномочия — действующие по «Mercury»: заявка на удаление всех полномочий (ссылка на готовый черновик);
  3. учётка AD — отключена или удалена.
Закрыть заявку (статус «выполнена») можно, только когда шагов не осталось (remaining) — проверяет tasks/issues.change.
"""
import threading
import time
import traceback
from datetime import date

from . import apps

SYS = {"id": 0, "is_admin": True, "name": "Портал"}  # для поиска по всем учреждениям (people.find)
RECENT_DAYS = 30   # отметка «ушёл» старше — заявку уже не заводим (давние увольнения до появления функции)


class Error(Exception):
    pass


# ---------------------------------------------------------------- кому, куда

def recipients(cdb):
    """Кому уведомление: у кого есть «AD» (администратор, руководитель или галочки AD) и открыт «TO DO»."""
    return [r["id"] for r in cdb.all(
        "SELECT id FROM users WHERE active AND deleted_at IS NULL "
        "AND (is_admin OR is_lead OR adm_view OR adm_password OR adm_enable OR adm_move OR adm_create) "
        "AND (is_admin OR is_lead OR can_tasks)")]


def of_org(cdb, ids, org_id):
    """Только ответственные за учреждение: в карточке пользователя портала у него «работать» в этом учреждении
    (основное учреждение — всегда «работать»). Уведомления «TO DO» по учреждению — только им."""
    ids = list(dict.fromkeys(i for i in ids if i))
    if not org_id:
        return ids
    ok = {r["user_id"] for r in cdb.all("SELECT user_id FROM user_orgs WHERE org_id = :o AND level = 'work'", o=org_id)}
    return [i for i in ids if i in ok]


def team_for(tdb, org_id):
    """Группа для заявки на увольнение: отмеченная «сюда — увольнения», иначе первая группа заявок, иначе любая."""
    return tdb.one("SELECT * FROM teams WHERE org_id = :o AND archived_at IS NULL "
                   "ORDER BY offboard DESC, requests DESC, sort, id LIMIT 1", o=org_id)


def lead_of(tdb, team_id):
    """Исполнитель заявки «Увольнение» — руководитель группы (их несколько — кто раньше стал руководителем)."""
    return tdb.value("SELECT user_id FROM team_members WHERE team_id = :t AND role = 'lead' ORDER BY user_id LIMIT 1",
                     t=team_id)


def assign_lead(tdb, issue_id, team_id):
    """Заявке без исполнителя — руководитель группы (заведена раньше или руководителя тогда не было)."""
    from .tasks import issues as iss
    lead = lead_of(tdb, team_id)
    if not lead:
        return False
    row = tdb.one("SELECT * FROM issues WHERE id = :i AND assignee_id IS NULL", i=issue_id)
    if not row:
        return False
    try:
        iss.change(tdb, dict(id=None, name="Портал"), row, {"assignee_id": lead})
        return True
    except Exception:  # noqa: BLE001 — руководителю не открыт «TO DO» и т.п.: заявка остаётся без исполнителя
        traceback.print_exc()
        return False


def open_case(tdb, emp_id):
    """Незакрытая заявка на увольнение сотрудника -> {id, ident} или None."""
    r = tdb.one("SELECT i.id, i.number, t.key FROM issues i JOIN teams t ON t.id = i.team_id JOIN states s ON s.id = i.state_id "
                "WHERE i.offboard AND i.requester_id = :e AND i.deleted_at IS NULL "
                "AND s.type NOT IN ('completed', 'canceled') ORDER BY i.id DESC LIMIT 1", e=emp_id)
    return dict(id=r["id"], ident=f"{r['key']}-{r['number']}") if r else None


# ---------------------------------------------------------------- завести заявку

def start(cdb, tdb, emp_id, actor=None, reason=""):
    """Заявка «Увольнение» по сотруднику (есть незакрытая — она). actor — кто (core.users dict) или None — сам портал.
    -> {id, ident, created}"""
    from .tasks import inbox, issues as iss
    have = open_case(tdb, emp_id)
    if have:
        return dict(have, created=False)
    e = cdb.one("SELECT id, org_id, name, login, left_at, left_reason FROM employees WHERE id = :id", id=emp_id)
    if not e:
        raise Error("Сотрудник не найден")
    team = team_for(tdb, e["org_id"])
    if not team:
        raise Error("В учреждении сотрудника нет ни одной группы «TO DO» — заведите группу заявок")
    why = reason or e["left_reason"] or "Отмечен уволенным"
    when = (e["left_at"] or None)
    descr = (f"{why}" + (f" ({when:%d.%m.%Y})" if when else "") +
             "\n\nЧто сделать:\n- технику, которая за ним числится, — переоформить на другого сотрудника или сдать на склад;\n"
             "- полномочия по заявкам — заявка на удаление всех полномочий;\n- учётку в AD — отключить, если ещё не отключена.")
    u = dict(actor) if actor else dict(id=None, name="Портал")
    data = dict(kind="request", offboard=True, requester_id=emp_id, title=f"Увольнение: {e['name']}", descr=descr, priority=2)
    lead = lead_of(tdb, team["id"])  # исполнитель — всегда руководитель группы увольнений
    try:
        iid = iss.create(tdb, u, team, dict(data, assignee_id=lead) if lead else data)
    except iss.Error:  # руководителю не открыт «TO DO» — без исполнителя, уведомления всё равно уйдут
        iid = iss.create(tdb, u, team, data)
    who = recipients(cdb)
    try:  # ответственные за разделы «Athena», где за сотрудником числится техника (по ролям)
        tasks_ok = {r["id"] for r in cdb.all("SELECT id FROM users WHERE active AND deleted_at IS NULL "
                                              "AND (is_admin OR is_lead OR can_tasks)")}
        eds = asset_editors()
        for g in by_section(items(_person(emp_id)), eds):
            who += [e["core_user_id"] for e in eds if not e["admin"] and g["key"] in e["edit"] and e["core_user_id"] in tasks_ok]
    except Exception:  # noqa: BLE001 — без «Учёта» (или без контекста запроса) — только «AD»
        traceback.print_exc()
    who = of_org(cdb, who, team["org_id"])
    with tdb.tx():
        for uid in who:
            inbox.subscribe(tdb, iid, uid, "manual")
        inbox.notify(tdb, who, "offboard", u.get("id"), issue_id=iid)
    case = open_case(tdb, emp_id) or dict(id=iid, ident="")
    return dict(case, created=True)


def process(cdb, tdb):
    """Уволенные из AD за последние RECENT_DAYS дней без заявки — завести (фоновый поток, раз в минуту);
    открытым заявкам без исполнителя — руководитель группы."""
    for c in tdb.all("SELECT i.id, i.team_id FROM issues i JOIN states s ON s.id = i.state_id WHERE i.offboard "
                     "AND i.assignee_id IS NULL AND i.deleted_at IS NULL AND s.type NOT IN ('completed', 'canceled')"):
        assign_lead(tdb, c["id"], c["team_id"])
    rows = cdb.all("SELECT id, left_at FROM employees WHERE left_at IS NOT NULL "
                   "AND left_at > now() - make_interval(days => :d)", d=RECENT_DAYS)
    made = 0
    for r in rows:
        if tdb.value("SELECT 1 FROM issues WHERE offboard AND requester_id = :e AND created_at >= CAST(:at AS timestamptz) - interval '1 day'",
                     e=r["id"], at=r["left_at"]):
            continue
        try:
            if start(cdb, tdb, r["id"]).get("created"):
                made += 1
        except Error as ex:  # нет группы в учреждении — попробуем позже (заведут группу)
            print(f"[увольнение] сотрудник {r['id']}: {ex}")
    return made


def start_loop(pool, tasks_pool, every=60):
    from flask import Flask
    ctx_app = Flask("offboard")  # контекст для поиска сотрудника по разделам (people.find → get_db)
    ctx_app.extensions.update(db_pool=pool, tasks_pool=tasks_pool)
    from .db import release_db
    ctx_app.teardown_appcontext(release_db)  # соединение, взятое people.find, — обратно в пул

    from . import onboard, transfer
    from .tasks import sla
    onboard._sync_pool[0] = pool  # приём: заведённая из заявки учётка — загрузка из AD сразу

    def loop():
        while True:
            time.sleep(every)
            # увольнения, приёмы на работу, переводы и нормы сроков заявок — каждое отдельно: сбой одного не мешает другим
            for name, fn in (("увольнение", process), ("приём", onboard.process), ("перевод", transfer.process), ("нормы сроков", lambda c, t: sla.process(t, c))):
                try:
                    with ctx_app.app_context(), pool.connection() as cdb, tasks_pool.connection() as tdb:
                        fn(cdb, tdb)
                except Exception:  # noqa: BLE001 — фоновый поток не должен падать
                    print(f"[{name}] сбой фоновой проверки")
                    traceback.print_exc()

    threading.Thread(target=loop, name="offboard", daemon=True).start()


# ---------------------------------------------------------------- шаги

def _person(emp_id):
    from . import people
    return people.find(dict(SYS), f"e{int(emp_id)}")  # копия: учреждения кешируются в словаре пользователя


def _asset():
    a = apps.get("asset")
    return a.m if a else None


def items(p):
    """Техника, которая числится за сотрудником в «Athena» (кроме списанной): [{id, inv, what, registry, url}]."""
    m = _asset()
    aid = (p or {}).get("ids", {}).get("a")
    if not m or not aid:
        return []
    with m.db() as conn, conn.cursor() as cur:
        cur.execute("""select i.id, i.registry_id, i.inv, i.status, coalesce(t.name, '') as type, coalesce(c.name, '') as category,
                              coalesce(md.name, '') as model, r.name as registry
                         from item i join registry r on r.id = i.registry_id
                         left join item_type t on t.id = i.type_id left join category c on c.id = t.category_id
                         left join model md on md.id = i.model_id
                        where i.owner_id = %s and i.status <> 'Списано' and coalesce(i.holder, 'person') <> 'item'
                        order by r.sort, c.name, i.inv""", (aid,))
        rows = cur.fetchall()
    return [dict(id=x["id"], inv=x["inv"], status=x["status"], registry=x["registry"], registry_id=x["registry_id"],
                 what=" · ".join(v for v in (x["category"] or x["type"], x["model"]) if v) or x["registry"],
                 url=f"/asset/reg/{x['registry_id']}?item={x['id']}") for x in rows]


def warehouses(cdb, org_id):
    """Склады «Athena» учреждения сотрудника: [{id, name}]."""
    m = _asset()
    aorg = cdb.value("SELECT asset_org_id FROM orgs WHERE id = :o", o=org_id)
    if not m or not aorg:
        return []
    with m.db() as conn, conn.cursor() as cur:
        cur.execute("select id, code, name from warehouse where org_id = %s order by code, name", (aorg,))
        return [dict(id=w["id"], name=" · ".join(v for v in (w["code"], w["name"]) if v)) for w in cur.fetchall()]


def rights(p, browser_host=""):
    """Действующие полномочия по «Mercury»: {found, list, url (сотрудник), revoke_url (черновик на удаление всех)}."""
    from . import people
    r = people._safe(people._rights, p, browser_host) or {}
    keep = [x for x in r.get("rights") or [] if x.get("keep")]
    zid = (p or {}).get("ids", {}).get("z")
    return dict(found=bool(r.get("found")), error=r.get("error") or "", list=keep, url=r.get("url") or "",
                revoke_url=f"/zayavki/requests/new?revoke={zid}" if zid else "",
                revoking=sum(1 for x in r.get("rights") or [] if x.get("state") == "revoking"))


def ad_state(cdb, emp):
    """Учётка AD: {guid, exists, disabled, login, url}. Спрашиваем AD; не вышло — по последней загрузке."""
    guid = (emp.get("ad_guid") or "").strip()
    if not guid:
        return dict(guid="", exists=False, disabled=True, login=emp.get("login") or "", url="", note="учётки AD нет")
    out = dict(guid=guid, exists=bool(emp.get("in_ad")), disabled=bool(emp.get("disabled")), login=emp.get("login") or "",
               url=f"/adm/#user/{guid}", note="по последней загрузке из AD")
    try:
        from . import adm
        u = adm.user_card(adm.settings(cdb), cdb, guid) or {}
        out.update(exists=True, disabled=bool(u.get("disabled")), login=u.get("login") or out["login"], note="")
    except Exception:  # noqa: BLE001 — нет такой учётки или AD недоступен: по последней загрузке (удалённой in_ad = false)
        if not out["exists"]:
            out.update(disabled=True, note="в AD учётки уже нет")
    return out


def steps(cdb, emp_id, browser_host=""):
    """Всё для карточки заявки: сотрудник, техника, склады, полномочия, учётка AD и что осталось сделать."""
    emp = cdb.one("SELECT * FROM employees WHERE id = :id", id=emp_id)
    if not emp:
        raise Error("Сотрудник не найден")
    p = _person(emp_id)
    its = items(p)
    rg = rights(p, browser_host)
    ad = ad_state(cdb, emp)
    left = []
    if its:
        left.append(f"техника: {len(its)} ед. ещё числится за сотрудником")
    if rg["list"]:
        left.append(f"полномочия: {len(rg['list'])} действующих — нужна заявка на удаление")
    if ad["exists"] and not ad["disabled"]:
        left.append("учётка AD ещё включена")
    out = dict(employee=dict(id=emp["id"], name=emp["name"], login=emp["login"], position=emp["position"],
                              department=emp["department"], left_at=emp["left_at"].isoformat() if emp["left_at"] else None,
                              left_reason=emp["left_reason"], key=f"e{emp['id']}"),
                items=its, sections=by_section(its), warehouses=warehouses(cdb, emp["org_id"]), rights=rg, ad=ad, left=left)
    _steps_cache[emp_id] = (time.monotonic(), out)  # напоминания в разделах — сразу по свежей проверке
    return out


def remaining(cdb, emp_id):
    """Что ещё не сделано (для запрета закрыть заявку): [текст]."""
    try:
        return steps(cdb, emp_id)["left"]
    except Exception:  # noqa: BLE001 — разделы недоступны: не держим заявку из-за сбоя проверки
        traceback.print_exc()
        return []


# ---------------------------------------------------------------- техника: переоформить или на склад

def move(cdb, emp_id, moves, actor, case_ident="", label="Увольнение"):
    """moves — [{item, to}]: to = 'e<id сотрудника>' (переоформить) или 'w<id склада>' (на склад).
    Только техника, которая числится за сотрудником (уволенным; label — «Перевод» из portal/transfer.py).
    -> [строки «что сделано»]"""
    m = _asset()
    if not m:
        raise Error("«Athena» не подключён")
    emp = cdb.one("SELECT id, org_id, name FROM employees WHERE id = :id", id=emp_id)
    p = _person(emp_id)
    aid = (p or {}).get("ids", {}).get("a")
    if not emp or not aid:
        raise Error("Сотрудник не найден в «Athena»")
    note = f"{label} {emp['name']}" + (f" (заявка {case_ident})" if case_ident else "")
    _steps_cache.pop(emp_id, None)
    done = []
    with m.db() as conn, conn.cursor() as cur:
        cur.execute("select id from staff where core_user_id = %s", (actor.get("id"),))
        st = cur.fetchone()
        staff_id = st["id"] if st else None
        who = actor.get("name") or ""
        for mv in moves:
            item_id, to = str(mv.get("item") or ""), str(mv.get("to") or "")
            cur.execute("select * from item where id = %s and owner_id = %s", (item_id, aid))
            it = cur.fetchone()
            if not it:
                raise Error("Эта техника уже не числится за сотрудником — обновите карточку")
            if to.startswith("e") and to[1:].isdigit():
                ne = cdb.one("SELECT id, name, ad_guid, active FROM employees WHERE id = :id", id=int(to[1:]))
                if not ne or not ne["active"]:
                    raise Error("Новый сотрудник не найден")
                if int(to[1:]) == emp["id"]:
                    raise Error("Переоформить на того же сотрудника нельзя")
                np_ = _person(ne["id"])
                nid = (np_ or {}).get("ids", {}).get("a")
                if not nid:
                    raise Error(f"{ne['name']} нет в «Athena» (нет его учётки AD в папке учреждения) — "
                                "заведите его там или сдайте технику на склад")
                cur.execute("select division_id, department_id from person where id = %s", (nid,))
                pr = cur.fetchone() or {}
                cur.execute("""update item set owner_id = %s, division_id = %s, department_id = %s,
                                   status = case when status in ('На складе', 'На списание') then 'В эксплуатации' else status end,
                                   updated_at = now(), updated_by_name = %s where id = %s""",
                            (nid, pr.get("division_id"), pr.get("department_id"), who, item_id))
                text = f"{note}: переоформлено на {ne['name']}"
                done.append(f"{it['inv'] or 'без номера'} → {ne['name']}")
            elif to.startswith("w"):
                wid = to[1:]
                cur.execute("select code, name from warehouse where id = %s", (wid,))
                w = cur.fetchone()
                if not w:
                    raise Error("Склад не найден")
                wname = " · ".join(v for v in (w["code"], w["name"]) if v)
                cur.execute("""update item set owner_id = null, division_id = null, department_id = null, status = 'На складе',
                                   status_date = current_date, status_note = %s, warehouse_id = %s,
                                   updated_at = now(), updated_by_name = %s where id = %s""",
                            (note[:500], wid, who, item_id))
                text = f"{note}: сдано на склад {wname}"
                done.append(f"{it['inv'] or 'без номера'} → склад {wname}")
            else:
                raise Error("Укажите, кому переоформить или на какой склад сдать")
            cur.execute("insert into item_history (item_id, d, t, staff_id, who) values (%s, %s, %s, %s, %s)",
                        (item_id, date.today().strftime("%d.%m.%Y"), text, staff_id, who))
            try:  # прикреплённое (диск, монитор к системному блоку) — вслед за основным
                m._follow_parent(cur, item_id, dict(id=staff_id, name=who))
            except Exception:  # noqa: BLE001
                traceback.print_exc()
        conn.commit()
    return done


# ---------------------------------------------------------------- разделы «Учёта» и напоминания в разделах

def _base(reg_id, keys):
    """Раздел другого учреждения («org_…_radio») -> его заводской ключ («radio»), как в таблице доступа ролей."""
    for k in keys:
        if reg_id == k or reg_id.endswith("_" + k):
            return k
    return reg_id


def asset_editors():
    """Кто правит какой раздел «Athena» по своей роли: [{core_user_id, name, admin, edit: {ключ раздела}}]."""
    m = _asset()
    if not m:
        return []
    with m.db() as conn, conn.cursor() as cur:
        cur.execute("""select s.core_user_id, s.full_name, r.perms, r.reg_access from staff s join role r on r.id = s.role_id
                        where s.active and s.core_user_id is not null""")
        rows = cur.fetchall()
    return [dict(core_user_id=r["core_user_id"], name=r["full_name"], admin="admin" in (r["perms"] or []),
                 edit={k for k, v in (r["reg_access"] or {}).items() if v == "edit" and not k.startswith("@")}) for r in rows]


def by_section(its, editors=None):
    """Техника по разделам «Учёта» с ответственными (кто правит раздел): [{registry, key, items, who}]."""
    editors = asset_editors() if editors is None else editors
    keys = {k for e in editors for k in e["edit"]} | {"equipment", "orgtech", "network", "server", "ipphone", "radio", "supplies"}
    out = {}
    for x in its:
        key = _base(x["registry_id"], keys)
        g = out.setdefault(key, dict(registry=x["registry"], key=key, items=[], who=[]))
        g["items"].append(x)
    for g in out.values():
        g["who"] = sorted({e["name"] for e in editors if not e["admin"] and g["key"] in e["edit"]})
    return list(out.values())


_steps_cache = {}
CACHE_SECONDS = 60


def _cached_steps(cdb, emp_id, browser_host):
    hit = _steps_cache.get(emp_id)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    st = steps(cdb, emp_id, browser_host)
    _steps_cache[emp_id] = (time.monotonic(), st)
    return st


def reminders(cdb, tdb, user, app, browser_host=""):
    """Напоминания раздела app ('asset' | 'zayavki' | 'adm') тому, кто в нём работает: по каждому незакрытому
    увольнению — что осталось сделать именно здесь. Пока не сделают — напоминает при каждом заходе.
    -> [{name, ident, url, text, action, label}]"""
    from . import sso
    orgs = list(sso.org_access(user))
    if not orgs:
        return []
    cases = tdb.all("""SELECT i.id, i.number, t.key, t.org_id, i.requester_id FROM issues i JOIN teams t ON t.id = i.team_id
                       JOIN states s ON s.id = i.state_id
                       WHERE i.offboard AND i.deleted_at IS NULL AND s.type NOT IN ('completed', 'canceled')
                         AND t.org_id = ANY(:o) ORDER BY i.id""", o=orgs)
    if not cases:
        return []
    mine = None
    if app == "asset":
        mine = next((e for e in asset_editors() if e["core_user_id"] == user["id"]), None)
        if not mine and not (user.get("is_admin") or user.get("is_lead")):
            return []
    if app == "zayavki":
        za = apps.get("zayavki")
        prof = za.profile(user["id"]) if za else None
        if not (user.get("is_admin") or user.get("is_lead")) and not (prof and prof["active"] and prof["role"] in ("admin", "operator")):
            return []
    if app == "adm":
        from .views import adm as adm_view
        if not adm_view.rights(user)["e"]:
            return []
    out = []
    for c in cases:
        ident = f"{c['key']}-{c['number']}"
        try:
            st = _cached_steps(cdb, c["requester_id"], browser_host)
        except Exception:  # noqa: BLE001 — сбой одного увольнения не прячет остальные
            traceback.print_exc()
            continue
        base = dict(name=st["employee"]["name"], ident=ident, url=f"/tasks/issue/{ident}", org_id=c["org_id"])
        if app == "asset":
            for g in by_section(st["items"]):
                if mine is None or mine["admin"] or g["key"] in mine["edit"]:
                    out.append(dict(base, text=f"{g['registry']}: за ним числится {len(g['items'])} ед. — "
                                               "переоформите на другого сотрудника или сдайте на склад",
                                    action=base["url"], label="Открыть увольнение"))
        elif app == "zayavki" and st["rights"]["list"]:
            out.append(dict(base, text=f"действующих полномочий: {len(st['rights']['list'])} — сформируйте заявку на удаление",
                            action=st["rights"]["revoke_url"] or base["url"], label="Сформировать заявку"))
        elif app == "adm" and st["ad"]["exists"] and not st["ad"]["disabled"]:
            out.append(dict(base, text=f"учётка {st['ad']['login']} ещё включена — отключите её",
                            action=st["ad"]["url"], label="Открыть учётку"))
    return out
