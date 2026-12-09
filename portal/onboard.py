"""Приём на работу — заявка «Приём: Ф.И.О.» в «TO DO» и её шаги во всех разделах (обратная сторона offboard.py).

Заводят в «TO DO»: «Приём сотрудника…» в окне новой заявки или Ctrl+K — Ф.И.О., должность, отдел, первый рабочий день
(он же срок заявки). Заявка: tasks.issues с kind = 'request', onboard = true, данные — tasks.onboard_cases. Группа и
исполнитель — как у увольнений (offboard.team_for / lead_of). Уведомление «новый сотрудник» — тем, у кого есть «AD»,
и ответственным за разделы «Athena».

Сотрудника в AD поначалу нет, поэтому «для кого» (requester_id) появляется позже — link():
  * учётку завели из заявки («Завести в «AD»» → окно «Новая учётка» с заполненными полями) — её guid пишется в заявку
    (attach_ad), а когда загрузка из AD принесёт сотрудника с этим guid, он привязывается сам;
  * учётку завели в обход — сотрудник с тем же Ф.И.О., появившийся после заявки, привязывается сам (если такой один);
  * вручную — «Указать сотрудника…».
Шаги (steps) считаются по живым данным разделов:
  1. учётка AD — есть и включена;
  2. техника — за ним что-то числится в «Athena» (выдать со склада — give) или «не нужна»;
  3. полномочия — в «Mercury» есть заявка на предоставление или действующие полномочия, или «не нужны».
Закрыть заявку («выполнена») можно, только когда шагов не осталось (remaining) — проверяет tasks/issues.change.
"""
import re
import threading
import time
import traceback
from datetime import date

from . import offboard as ob

SKIPS = {"items": "техника", "rights": "полномочия", "ad": "учётка AD"}  # «ad» — сотруднику без компьютера (рация, телефон)
NAME_LINK_DAYS = 1   # сотрудник с тем же Ф.И.О. привязывается сам, если появился не раньше чем за день до заявки


class Error(Exception):
    pass


def norm_name(s):
    return " ".join(str(s or "").lower().replace("ё", "е").split())


def _clean(v, n):
    return " ".join(str(v or "").split())[:n]


# ---------------------------------------------------------------- завести заявку

def start(cdb, tdb, org_id, data, actor):
    """Заявка «Приём на работу». data: fio, position, department, phone, start_date (ГГГГ-ММ-ДД), descr.
    -> {id, ident, created}. Незакрытая заявка на того же человека (по Ф.И.О.) — она."""
    from .tasks import inbox, issues as iss
    fio = _clean(data.get("fio"), 200)
    if len(fio.split()) < 2:
        raise Error("Впишите Ф.И.О. полностью: фамилия, имя, отчество")
    start_date = None
    if data.get("start_date"):
        try:
            start_date = date.fromisoformat(str(data["start_date"])[:10])
        except ValueError:
            raise Error("Первый рабочий день — дата") from None
    have = tdb.one("""SELECT i.id, i.number, t.key FROM issues i JOIN teams t ON t.id = i.team_id
                      JOIN states s ON s.id = i.state_id JOIN onboard_cases oc ON oc.issue_id = i.id
                      WHERE i.onboard AND i.deleted_at IS NULL AND s.type NOT IN ('completed', 'canceled')
                        AND t.org_id = :o AND lower(replace(oc.fio, 'ё', 'е')) = :n ORDER BY i.id DESC LIMIT 1""",
                   o=org_id, n=norm_name(fio))
    if have:
        return dict(id=have["id"], ident=f"{have['key']}-{have['number']}", created=False)
    team = ob.team_for(tdb, org_id)
    if not team:
        raise Error("В учреждении нет ни одной группы «TO DO» — заведите группу заявок")
    pos, dep, phone = _clean(data.get("position"), 128), _clean(data.get("department"), 128), _clean(data.get("phone"), 64)
    lines = [x for x in (pos and f"Должность: {pos}", dep and f"Отдел: {dep}", phone and f"Телефон: {phone}",
                         start_date and f"Первый рабочий день: {start_date:%d.%m.%Y}") if x]
    note = str(data.get("descr") or "").strip()
    descr = ("\n".join(lines) + ("\n\n" + note if note else "") +
             "\n\nЧто сделать:\n- учётку в AD — завести (или указать, если уже есть);\n"
             "- технику — выдать со склада «Athena» (или отметить, что не нужна);\n"
             "- полномочия — заявка в «Mercury» (или отметить, что не нужны).").strip()
    u = dict(actor) if actor else dict(id=None, name="Портал")
    payload = dict(kind="request", onboard=True, title=f"Приём: {fio}", descr=descr, priority=2,
                   due_date=start_date.isoformat() if start_date else None)
    lead = ob.lead_of(tdb, team["id"])
    with tdb.tx():
        try:
            iid = iss.create(tdb, u, team, dict(payload, assignee_id=lead) if lead else payload)
        except iss.Error:  # руководителю не открыт «TO DO» — без исполнителя
            iid = iss.create(tdb, u, team, payload)
        tdb.run("INSERT INTO onboard_cases(issue_id, fio, position, department, phone, start_date) "
                "VALUES(:i, :f, :p, :d, :ph, :sd)", i=iid, f=fio, p=pos, d=dep, ph=phone, sd=start_date)
    who = ob.recipients(cdb)
    try:  # ответственные за разделы «Athena» — им выдавать технику
        tasks_ok = {r["id"] for r in cdb.all("SELECT id FROM users WHERE active AND deleted_at IS NULL "
                                              "AND (is_admin OR is_lead OR can_tasks)")}
        who += [e["core_user_id"] for e in ob.asset_editors() if not e["admin"] and e["edit"] and e["core_user_id"] in tasks_ok]
    except Exception:  # noqa: BLE001 — без «Учёта»
        traceback.print_exc()
    who = ob.of_org(cdb, who, team["org_id"])  # только ответственные за учреждение
    with tdb.tx():
        for uid in who:
            inbox.subscribe(tdb, iid, uid, "manual")
        inbox.notify(tdb, who, "onboard", u.get("id"), issue_id=iid)
    row = iss.get(tdb, iid)
    return dict(id=iid, ident=iss.ident(row), created=True)


def case_of(tdb, issue_id):
    return tdb.one("SELECT oc.*, i.requester_id, i.created_at, i.team_id, i.number, t.key, t.org_id FROM onboard_cases oc "
                   "JOIN issues i ON i.id = oc.issue_id JOIN teams t ON t.id = i.team_id WHERE oc.issue_id = :i", i=issue_id)


# ---------------------------------------------------------------- сотрудник: привязать к заявке

def _set_requester(tdb, case, emp_id, actor_id=None):
    from .tasks import bump, issues as iss
    if case["requester_id"] == emp_id:
        return
    e = tdb.one("SELECT id, name FROM core.employees WHERE id = :id", id=emp_id)
    with tdb.tx():
        tdb.run("UPDATE issues SET requester_id = :e, rev = :r, updated_at = now() WHERE id = :i",
                e=emp_id, r=bump(tdb), i=case["issue_id"])
        iss._event(tdb, case["issue_id"], actor_id, "requester", None, dict(id=emp_id, name=e["name"] if e else ""))
    _cache.pop(case["issue_id"], None)


def link(cdb, tdb, case, actor_id=None):
    """Найти сотрудника заявки: по guid учётки, заведённой из заявки, иначе — новый сотрудник с тем же Ф.И.О.
    (один такой). -> id сотрудника или None."""
    if case["requester_id"]:
        return case["requester_id"]
    emp = None
    if case["ad_guid"]:
        emp = cdb.value("SELECT id FROM employees WHERE lower(ad_guid) = lower(:g) ORDER BY active DESC, id DESC LIMIT 1",
                        g=case["ad_guid"])
    if not emp:
        busy = [r["requester_id"] for r in tdb.all("SELECT requester_id FROM issues WHERE onboard AND requester_id IS NOT NULL "
                                                   "AND deleted_at IS NULL")]
        rows = cdb.all("SELECT id FROM employees WHERE active AND lower(replace(name, 'ё', 'е')) = :n "
                       "AND created_at >= CAST(:at AS timestamptz) - make_interval(days => :d) AND NOT (id = ANY(:busy))",
                       n=norm_name(case["fio"]), at=case["created_at"], d=NAME_LINK_DAYS, busy=busy or [0])
        emp = rows[0]["id"] if len(rows) == 1 else None
    if emp:
        _set_requester(tdb, case, emp, actor_id)
    return emp


def link_manual(cdb, tdb, issue_id, emp_id, actor):
    case = case_of(tdb, issue_id)
    if not case:
        raise Error("Это не заявка на приём")
    e = cdb.one("SELECT id, name, ad_guid, login FROM employees WHERE id = :id", id=emp_id)
    if not e:
        raise Error("Сотрудник не найден")
    other = tdb.value("SELECT t.key || '-' || i.number FROM issues i JOIN teams t ON t.id = i.team_id "
                      "WHERE i.onboard AND i.requester_id = :e AND i.id <> :i AND i.deleted_at IS NULL", e=emp_id, i=issue_id)
    if other:
        raise Error(f"{e['name']} уже указан в заявке {other}")
    tdb.run("UPDATE onboard_cases SET ad_guid = coalesce(nullif(:g, ''), ad_guid), "
            "ad_login = coalesce(nullif(:l, ''), ad_login) WHERE issue_id = :i",
            g=e["ad_guid"] or "", l=e["login"] or "", i=issue_id)
    case = dict(case, requester_id=None)
    _set_requester(tdb, case, emp_id, actor.get("id"))


def attach_ad(tdb, issue_id, guid, login, actor=None):
    """Учётку завели из заявки («AD» → «Новая учётка» по ссылке из шага): guid — в заявку, строка в историю
    и загрузка из AD сразу, чтобы сотрудник появился в портале без ожидания расписания."""
    from .tasks import bump, issues as iss
    case = case_of(tdb, issue_id)
    if not case:
        return False
    with tdb.tx():
        tdb.run("UPDATE onboard_cases SET ad_guid = :g, ad_login = :l WHERE issue_id = :i", g=guid, l=login or "", i=issue_id)
        tdb.run("UPDATE issues SET rev = :r, updated_at = now() WHERE id = :i", r=bump(tdb), i=issue_id)
        iss._event(tdb, issue_id, (actor or {}).get("id"), "onboard", None, dict(text=f"учётка AD заведена: {login}"))
    _cache.pop(issue_id, None)
    kick_sync()
    return True


_sync_pool = [None]


def kick_sync():
    """Загрузка из AD в фоне (как по расписанию) — новая учётка попадёт в общий список сотрудников и в разделы."""
    pool = _sync_pool[0]
    if not pool:
        return

    def run():
        time.sleep(5)  # AD успевает применить изменения на контроллере
        try:
            from . import ad
            with pool.connection() as db:
                ad.run_sync(db)
        except Exception:  # noqa: BLE001
            traceback.print_exc()

    threading.Thread(target=run, name="onboard-ad-sync", daemon=True).start()


def process(cdb, tdb):
    """Фоновый поток (offboard.start_loop): открытым заявкам на приём — сотрудник, как только появился."""
    for c in tdb.all("SELECT oc.*, i.requester_id, i.created_at, i.team_id, i.number, t.key, t.org_id "
                     "FROM onboard_cases oc JOIN issues i ON i.id = oc.issue_id JOIN teams t ON t.id = i.team_id "
                     "JOIN states s ON s.id = i.state_id WHERE i.requester_id IS NULL AND i.deleted_at IS NULL "
                     "AND s.type NOT IN ('completed', 'canceled')"):
        try:
            link(cdb, tdb, c)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    for c in tdb.all("SELECT i.id, i.team_id FROM issues i JOIN states s ON s.id = i.state_id WHERE i.onboard "
                     "AND i.assignee_id IS NULL AND i.deleted_at IS NULL AND s.type NOT IN ('completed', 'canceled')"):
        ob.assign_lead(tdb, c["id"], c["team_id"])


# ---------------------------------------------------------------- шаги

def adm_create_url(case):
    from urllib.parse import urlencode
    q = urlencode({k: v for k, v in (("fio", case["fio"]), ("title", case["position"]), ("dep", case["department"]),
                                     ("phone", case["phone"]), ("onboard", case["issue_id"])) if v})
    return f"/adm/#new/user?{q}"


def steps(cdb, tdb, issue_id, browser_host=""):
    """Всё для карточки заявки: сотрудник, учётка AD, техника, полномочия и что осталось сделать."""
    case = case_of(tdb, issue_id)
    if not case:
        raise Error("Это не заявка на приём")
    emp_id = link(cdb, tdb, case)
    emp = cdb.one("SELECT * FROM employees WHERE id = :id", id=emp_id) if emp_id else None
    p = ob._person(emp_id) if emp_id else None
    skip = set(case["skip"] or [])
    # учётка AD
    if emp:
        ad = ob.ad_state(cdb, emp)
        ad_ok = ad["exists"] and not ad["disabled"]
    elif case["ad_guid"]:
        ad = dict(guid=case["ad_guid"], exists=True, disabled=False, login=case["ad_login"], url=f"/adm/#user/{case['ad_guid']}",
                  note="заведена — сотрудник появится в портале после загрузки из AD (обычно минута-две)")
        ad_ok = True
    else:
        ad = dict(guid="", exists=False, disabled=False, login="", url="", note="")
        ad_ok = False
    ad["create_url"] = adm_create_url(case)
    # техника
    its, in_asset = [], bool(p and p.get("ids", {}).get("a"))
    if in_asset:
        try:
            its = ob.items(p)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
    # полномочия
    rg = dict(found=False, list=[], requests=[], url="", new_url="", error="")
    zid = (p or {}).get("ids", {}).get("z")
    if p:
        from . import people
        r = people._safe(people._rights, p, browser_host) or {}
        rg.update(found=bool(r.get("found")), error=r.get("error") or "", url=r.get("url") or "",
                  list=[x for x in r.get("rights") or [] if x.get("keep")],
                  requests=[dict(number=x.get("number"), status=x.get("statusName") or x.get("status"), url=x.get("url"),
                                 action=x.get("actionName") or x.get("action"))
                            for x in r.get("requests") or [] if (x.get("action") or "grant") != "revoke"][:5])
        rg["new_url"] = f"/zayavki/requests/new?person={zid}" if zid else ""
    rights_ok = bool(rg["list"] or rg["requests"])
    left = []
    if not ad_ok and "ad" not in skip:
        left.append("учётка AD не заведена")
    if "items" not in skip and not its:
        left.append("техника не выдана")
    if "rights" not in skip and not rights_ok:
        left.append("нет заявки на полномочия")
    out = dict(case=dict(fio=case["fio"], position=case["position"], department=case["department"], phone=case["phone"],
                         start_date=case["start_date"].isoformat() if case["start_date"] else None, skip=sorted(skip)),
               employee=dict(id=emp["id"], name=emp["name"], login=emp["login"], key=f"e{emp['id']}") if emp else None,
               ad=ad, ad_ok=ad_ok, items=its, in_asset=in_asset, items_ok=bool(its), rights=rg, rights_ok=rights_ok,
               zid=zid, left=left)
    _cache[issue_id] = (time.monotonic(), out)
    return out


def remaining(cdb, tdb, issue_id):
    """Что ещё не сделано (для запрета закрыть заявку): [текст]."""
    try:
        return steps(cdb, tdb, issue_id)["left"]
    except Exception:  # noqa: BLE001 — разделы недоступны: не держим заявку из-за сбоя проверки
        traceback.print_exc()
        return []


def set_skip(tdb, issue_id, step, on, actor):
    from .tasks import bump, issues as iss
    if step not in SKIPS:
        raise Error("Неизвестный шаг")
    with tdb.tx():
        tdb.run("UPDATE onboard_cases SET skip = CASE WHEN :on THEN array(SELECT DISTINCT unnest(skip || ARRAY[CAST(:s AS text)])) "
                "ELSE array_remove(skip, CAST(:s AS text)) END WHERE issue_id = :i", on=bool(on), s=step, i=issue_id)
        tdb.run("UPDATE issues SET rev = :r, updated_at = now() WHERE id = :i", r=bump(tdb), i=issue_id)
        iss._event(tdb, issue_id, actor.get("id"), "onboard", None,
                   dict(text=f"{SKIPS[step]} — {'не нужны' if step == 'rights' else 'не нужна'}" if on
                        else f"{SKIPS[step]} — снова нужно оформить"))
    _cache.pop(issue_id, None)


# ---------------------------------------------------------------- техника: выдать со склада

def stock(cdb, org_id, q="", limit=60):
    """Техника на складах «Athena» учреждения (ни за кем не числится): [{id, inv, what, warehouse}]."""
    m = ob._asset()
    aorg = cdb.value("SELECT asset_org_id FROM orgs WHERE id = :o", o=org_id)
    if not m or not aorg:
        return []
    words = [w for w in re.split(r"\s+", (q or "").strip().lower()) if w][:5]
    cond, args = "", [aorg]
    for w in words:
        cond += (" and (lower(i.inv) like %s or lower(coalesce(t.name, '')) like %s or lower(coalesce(c.name, '')) like %s"
                 " or lower(coalesce(md.name, '')) like %s)")
        args += [f"%{w}%"] * 4
    with m.db() as conn, conn.cursor() as cur:
        cur.execute(f"""select i.id, i.inv, coalesce(t.name, '') as type, coalesce(c.name, '') as category,
                               coalesce(md.name, '') as model, w.code as wcode, w.name as wname
                          from item i join warehouse w on w.id = i.warehouse_id
                          left join item_type t on t.id = i.type_id left join category c on c.id = t.category_id
                          left join model md on md.id = i.model_id
                         where w.org_id = %s and i.owner_id is null and i.status = 'На складе'
                           and coalesce(i.holder, 'person') <> 'item' {cond}
                         order by c.name, t.name, i.inv limit {int(limit)}""", args)
        rows = cur.fetchall()
    return [dict(id=x["id"], inv=x["inv"], what=" · ".join(v for v in (x["category"] or x["type"], x["model"]) if v),
                 warehouse=" · ".join(v for v in (x["wcode"], x["wname"]) if v)) for x in rows]


def give(cdb, tdb, issue_id, item_ids, actor):
    """Выдать сотруднику заявки технику со склада. -> [строки «что сделано»]"""
    m = ob._asset()
    if not m:
        raise Error("«Athena» не подключён")
    case = case_of(tdb, issue_id)
    if not case or not case["requester_id"]:
        raise Error("Сначала учётка AD: сотрудник должен появиться в портале")
    p = ob._person(case["requester_id"])
    aid = (p or {}).get("ids", {}).get("a")
    if not aid:
        raise Error("Сотрудника ещё нет в «Athena» — он загрузится из AD вместе с папкой учреждения "
                    "(у учётки должен быть признак «Athena»)")
    aorg = cdb.value("SELECT asset_org_id FROM orgs WHERE id = :o", o=case["org_id"])
    note = f"Приём {case['fio']} (заявка {case['key']}-{case['number']})"
    who = actor.get("name") or ""
    done = []
    with m.db() as conn, conn.cursor() as cur:
        cur.execute("select id from staff where core_user_id = %s", (actor.get("id"),))
        st = cur.fetchone()
        staff_id = st["id"] if st else None
        cur.execute("select division_id, department_id from person where id = %s", (aid,))
        pr = cur.fetchone() or {}
        for item_id in item_ids:
            cur.execute("""select i.* from item i join warehouse w on w.id = i.warehouse_id
                            where i.id = %s and w.org_id = %s and i.owner_id is null""", (str(item_id), aorg))
            it = cur.fetchone()
            if not it:
                raise Error("Этой техники уже нет на складе — обновите список")
            cur.execute("""update item set owner_id = %s, division_id = %s, department_id = %s, status = 'В эксплуатации',
                               status_date = current_date, status_note = %s, warehouse_id = null,
                               updated_at = now(), updated_by_name = %s where id = %s""",
                        (aid, pr.get("division_id"), pr.get("department_id"), note[:500], who, it["id"]))
            cur.execute("insert into item_history (item_id, d, t, staff_id, who) values (%s, %s, %s, %s, %s)",
                        (it["id"], date.today().strftime("%d.%m.%Y"), f"{note}: выдано со склада", staff_id, who))
            try:  # прикреплённое (диск, монитор к системному блоку) — вслед за основным
                m._follow_parent(cur, it["id"], dict(id=staff_id, name=who))
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            done.append(f"{it['inv'] or 'без номера'} — выдано")
        conn.commit()
    _cache.pop(issue_id, None)
    return done


# ---------------------------------------------------------------- напоминания в разделах

_cache = {}
CACHE_SECONDS = 60


def _cached(cdb, tdb, issue_id, browser_host):
    hit = _cache.get(issue_id)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    return steps(cdb, tdb, issue_id, browser_host)


def reminders(cdb, tdb, user, app, browser_host=""):
    """Напоминания раздела app ('asset' | 'zayavki' | 'adm') по незакрытым приёмам: что осталось сделать здесь.
    -> [{name, ident, url, text, action, label, kind: 'on'}]"""
    from . import apps, sso
    orgs = list(sso.org_access(user))
    if not orgs:
        return []
    cases = tdb.all("""SELECT i.id, i.number, t.key, t.org_id FROM issues i JOIN teams t ON t.id = i.team_id
                       JOIN states s ON s.id = i.state_id
                       WHERE i.onboard AND i.deleted_at IS NULL AND s.type NOT IN ('completed', 'canceled')
                         AND t.org_id = ANY(:o) ORDER BY i.id""", o=orgs)
    if not cases:
        return []
    if app == "asset":
        mine = next((e for e in ob.asset_editors() if e["core_user_id"] == user["id"]), None)
        if not (mine and (mine["admin"] or mine["edit"])) and not (user.get("is_admin") or user.get("is_lead")):
            return []
    if app == "zayavki":
        za = apps.get("zayavki")
        prof = za.profile(user["id"]) if za else None
        if not (user.get("is_admin") or user.get("is_lead")) and not (prof and prof["active"] and prof["role"] in ("admin", "operator")):
            return []
    if app == "adm":
        from .views import adm as adm_view
        if not adm_view.rights(user)["c"]:
            return []
    out = []
    for c in cases:
        ident = f"{c['key']}-{c['number']}"
        try:
            st = _cached(cdb, tdb, c["id"], browser_host)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            continue
        skip = set(st["case"]["skip"])
        base = dict(name=st["case"]["fio"], ident=ident, url=f"/tasks/issue/{ident}", kind="on", org_id=c["org_id"])
        if app == "adm" and not st["ad_ok"]:
            out.append(dict(base, text="новый сотрудник — заведите учётку AD", action=st["ad"]["create_url"],
                            label="Завести учётку"))
        elif app == "asset" and st["in_asset"] and "items" not in skip and not st["items_ok"]:
            out.append(dict(base, text="новый сотрудник — выдайте технику со склада (или отметьте в заявке, что не нужна)",
                            action=base["url"], label="Открыть приём"))
        elif app == "zayavki" and st["zid"] and "rights" not in skip and not st["rights_ok"]:
            out.append(dict(base, text="новый сотрудник — сформируйте заявку на полномочия", action=st["rights"]["new_url"],
                            label="Новая заявка"))
    return out
