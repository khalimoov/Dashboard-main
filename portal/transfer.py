"""Перевод сотрудника в другой отдел — заявка «Перевод: Ф.И.О. → отдел» в «TO DO» и её шаги во всех разделах
(рядом с приёмом — onboard.py — и увольнением — offboard.py).

Заводят в «TO DO»: «Перевод сотрудника…» в окне новой заявки, Ctrl+K или «Перевести…» в карточке «Всё о сотруднике».
Указывают папку AD нового отдела, отдел и должность (пусто — та же), с какого дня (он же срок заявки).
Заявка: tasks.issues с kind = 'request', transfer = true, «для кого» — переводимый; данные — tasks.transfer_cases
(там же «откуда» — как было, когда завели). Группа и исполнитель — как у увольнений (offboard.team_for / lead_of).

Шаги (steps) — по живым данным разделов:
  1. учётка AD — «Перевести в AD» прямо из заявки: учётка и её компьютеры — в папку нового отдела, «Отдел» и
     «Должность» — в карточку AD (adm.transfer), сразу загрузка из AD — и отдел меняется везде: общий список
     сотрудников, «Mercury» (отдел — по папке), «Athena» (отдел — по полю «Отдел»). Сотрудник без AD — отдел и
     должность правятся в общем списке;
  2. техника «Athena» — что числится за ним: с ним в новый отдел, на склад или другому сотруднику (или «оставить как есть»);
  3. полномочия «Mercury» — новая заявка после перевода (выдать новые, снять старые) или «не менять».
Закрыть заявку («выполнена») можно, только когда шагов не осталось (remaining) — проверяет tasks/issues.change.

История «откуда → куда» пишется при загрузке из AD (employees.sync → core.employee_moves) — у любого перевода,
и по заявке (с её номером и исполнителем), и сделанного в обход (в «AD» или прямо в домене).
"""
import time
import traceback
from datetime import date

from . import offboard as ob

SKIPS = {"items": "техника", "rights": "полномочия"}


class Error(Exception):
    pass


def _clean(v, n):
    return " ".join(str(v or "").split())[:n]


def _adm():
    from . import adm
    return adm


def _cfg(cdb):
    return _adm().settings(cdb)


def open_case(tdb, emp_id):
    """Незакрытая заявка на перевод сотрудника -> {id, ident} или None."""
    r = tdb.one("SELECT i.id, i.number, t.key FROM issues i JOIN teams t ON t.id = i.team_id JOIN states s ON s.id = i.state_id "
                "WHERE i.transfer AND i.requester_id = :e AND i.deleted_at IS NULL "
                "AND s.type NOT IN ('completed', 'canceled') ORDER BY i.id DESC LIMIT 1", e=emp_id)
    return dict(id=r["id"], ident=f"{r['key']}-{r['number']}") if r else None


def case_of(tdb, issue_id):
    return tdb.one("SELECT tc.*, i.requester_id, i.created_at, i.team_id, i.number, t.key, t.org_id FROM transfer_cases tc "
                   "JOIN issues i ON i.id = tc.issue_id JOIN teams t ON t.id = i.team_id WHERE tc.issue_id = :i", i=issue_id)


def _ident(case):
    return f"{case['key']}-{case['number']}"


def ous(cdb):
    """Папки AD для выбора нового отдела: [{dn, path}]."""
    try:
        return _adm().ous(_cfg(cdb))
    except Exception as e:  # noqa: BLE001 — AD недоступен или не настроен
        raise Error(f"AD: {e}") from None


def _last(path):
    return (path or "").split(" › ")[-1].strip()


# ---------------------------------------------------------------- завести заявку

def start(cdb, tdb, data, actor, org_ids):
    """Заявка «Перевод». data: employee_id, to_ou (DN папки AD), to_department, to_position, move_date (ГГГГ-ММ-ДД), descr.
    -> {id, ident, created}. Незакрытая заявка на того же сотрудника — она."""
    from .tasks import inbox, issues as iss
    eid = data.get("employee_id")
    if not str(eid or "").isdigit():
        raise Error("Выберите сотрудника")
    e = cdb.one("SELECT * FROM employees WHERE id = :id", id=int(eid))
    if not e or e["org_id"] not in org_ids:
        raise Error("Сотрудник не найден или его учреждение вам не открыто")
    have = open_case(tdb, e["id"])
    if have:
        return dict(have, created=False)
    move_date = None
    if data.get("move_date"):
        try:
            move_date = date.fromisoformat(str(data["move_date"])[:10])
        except ValueError:
            raise Error("С какого дня — дата") from None
    adm = _adm()
    has_ad = bool(e["ad_guid"] and e["in_ad"] and e["dn"])
    to_ou = to_path = from_ou = from_path = ""
    if has_ad:
        cfg = _cfg(cdb)
        to_ou = str(data.get("to_ou") or "").strip()
        if not to_ou:
            raise Error("Выберите папку AD нового отдела")
        if not adm.in_scope(cfg, to_ou):
            raise Error("Эта папка — вне папок, которыми управляет портал (настройки раздела «AD»)")
        from_ou = adm.parent(e["dn"])
        if from_ou.lower() == to_ou.lower():
            raise Error("Сотрудник уже в этой папке — выберите папку нового отдела")
        to_path, from_path = adm.path(cfg, to_ou), adm.path(cfg, from_ou)
    to_dep = _clean(data.get("to_department"), 128) or _last(to_path)
    if not to_dep:
        raise Error("Впишите новый отдел")
    to_pos = _clean(data.get("to_position"), 128)
    if to_pos == e["position"]:
        to_pos = ""
    team = ob.team_for(tdb, e["org_id"])
    if not team:
        raise Error("В учреждении сотрудника нет ни одной группы «TO DO» — заведите группу заявок")
    was = " · ".join(x for x in (from_path or e["department"], e["position"]) if x) or "—"
    will = " · ".join(x for x in (to_path or to_dep, to_pos or e["position"]) if x)
    lines = [f"Откуда: {was}", f"Куда: {will}"]
    if to_path and to_dep != _last(to_path):
        lines.append(f"Отдел в карточке AD: {to_dep}")
    if move_date:
        lines.append(f"С какого дня: {move_date:%d.%m.%Y}")
    note = str(data.get("descr") or "").strip()
    descr = ("\n".join(lines) + ("\n\n" + note if note else "") +
             "\n\nЧто сделать:\n" +
             ("- учётку AD и компьютеры — перевести в папку нового отдела (кнопка в заявке);\n" if has_ad
              else "- отдел и должность — поправить в общем списке сотрудников (кнопка в заявке);\n") +
             "- технику «Athena» — с ним в новый отдел, на склад или другому;\n"
             "- полномочия «Mercury» — новая заявка (выдать нужные в новом отделе, снять ненужные) или отметить, что не меняются.")
    u = dict(actor) if actor else dict(id=None, name="Портал")
    payload = dict(kind="request", transfer=True, requester_id=e["id"], title=f"Перевод: {e['name']} → {to_dep}",
                   descr=descr, priority=2, due_date=move_date.isoformat() if move_date else None)
    lead = ob.lead_of(tdb, team["id"])
    with tdb.tx():
        try:
            iid = iss.create(tdb, u, team, dict(payload, assignee_id=lead) if lead else payload)
        except iss.Error:  # руководителю не открыт «TO DO» — без исполнителя
            iid = iss.create(tdb, u, team, payload)
        tdb.run("""INSERT INTO transfer_cases(issue_id, employee_id, from_ou, from_path, from_subdivision, from_department,
                       from_position, to_ou, to_path, to_department, to_position, move_date)
                   VALUES(:i, :e, :fo, :fp, :fs, :fd, :fpos, :to, :tp, :td, :tpos, :md)""",
                i=iid, e=e["id"], fo=from_ou, fp=from_path, fs=e["subdivision"], fd=e["department"], fpos=e["position"],
                to=to_ou, tp=to_path, td=to_dep, tpos=to_pos, md=move_date)
    who = ob.recipients(cdb)
    try:  # ответственные за разделы «Athena», где за сотрудником числится техника
        tasks_ok = {r["id"] for r in cdb.all("SELECT id FROM users WHERE active AND deleted_at IS NULL "
                                              "AND (is_admin OR is_lead OR can_tasks)")}
        eds = ob.asset_editors()
        for g in ob.by_section(ob.items(ob._person(e["id"])), eds):
            who += [x["core_user_id"] for x in eds if not x["admin"] and g["key"] in x["edit"] and x["core_user_id"] in tasks_ok]
    except Exception:  # noqa: BLE001 — без «Athena»
        traceback.print_exc()
    who = ob.of_org(cdb, who, team["org_id"])  # только ответственные за учреждение
    with tdb.tx():
        for uid in who:
            inbox.subscribe(tdb, iid, uid, "manual")
        inbox.notify(tdb, who, "transfer", u.get("id"), issue_id=iid)
    row = iss.get(tdb, iid)
    return dict(id=iid, ident=iss.ident(row), created=True)


def process(cdb, tdb):
    """Фоновый поток (offboard.start_loop): открытым переводам без исполнителя — руководитель группы."""
    for c in tdb.all("SELECT i.id, i.team_id FROM issues i JOIN states s ON s.id = i.state_id WHERE i.transfer "
                     "AND i.assignee_id IS NULL AND i.deleted_at IS NULL AND s.type NOT IN ('completed', 'canceled')"):
        ob.assign_lead(tdb, c["id"], c["team_id"])


# ---------------------------------------------------------------- шаги

def _items(p):
    """Техника за сотрудником и в каком она отделе «Athena» по сравнению с ним самим.
    -> (техника [{id, inv, what, registry, url, dept, here}], отдел сотрудника в «Athena» или None)"""
    m = ob._asset()
    aid = (p or {}).get("ids", {}).get("a")
    if not m or not aid:
        return [], None
    with m.db() as conn, conn.cursor() as cur:
        cur.execute("""select p.division_id, p.department_id, coalesce(d.name, '') as dep, coalesce(v.name, '') as div
                         from person p left join department d on d.id = p.department_id
                         left join division v on v.id = p.division_id where p.id = %s""", (aid,))
        me = cur.fetchone() or {}
        cur.execute("""select i.id, i.registry_id, i.inv, i.division_id, i.department_id, coalesce(t.name, '') as type,
                              coalesce(c.name, '') as category, coalesce(md.name, '') as model, r.name as registry,
                              coalesce(d.name, '') as dep
                         from item i join registry r on r.id = i.registry_id
                         left join item_type t on t.id = i.type_id left join category c on c.id = t.category_id
                         left join model md on md.id = i.model_id left join department d on d.id = i.department_id
                        where i.owner_id = %s and i.status <> 'Списано' and coalesce(i.holder, 'person') <> 'item'
                        order by r.sort, c.name, i.inv""", (aid,))
        rows = cur.fetchall()
    out = [dict(id=x["id"], inv=x["inv"], registry=x["registry"], registry_id=x["registry_id"],
                what=" · ".join(v for v in (x["category"] or x["type"], x["model"]) if v) or x["registry"],
                url=f"/asset/reg/{x['registry_id']}?item={x['id']}", dept=x["dep"],
                here=(x["department_id"] or None) == (me.get("department_id") or None)
                and (x["division_id"] or None) == (me.get("division_id") or None)) for x in rows]
    return out, dict(department=me.get("dep") or "", division=me.get("div") or "")


def steps(cdb, tdb, issue_id, browser_host=""):
    """Всё для карточки заявки: откуда и куда, учётка AD, техника, полномочия, история и что осталось сделать."""
    from . import employees
    case = case_of(tdb, issue_id)
    if not case:
        raise Error("Это не заявка на перевод")
    emp = cdb.one("SELECT * FROM employees WHERE id = :id", id=case["employee_id"])
    if not emp:
        raise Error("Сотрудник не найден")
    adm = _adm()
    skip = set(case["skip"] or [])
    # учётка AD (или запись в общем списке у сотрудника без AD)
    if case["to_ou"]:
        cur_ou = adm.parent(emp["dn"]) if emp["dn"] else ""
        in_place = bool(cur_ou) and cur_ou.lower() == case["to_ou"].lower()
        ad = dict(guid=emp["ad_guid"] or "", login=emp["login"], url=f"/adm/#user/{emp['ad_guid']}" if emp["ad_guid"] else "",
                  in_place=in_place, moved_at=case["moved_at"].isoformat() if case["moved_at"] else None,
                  moved_by=case["moved_by"], pcs=[], note="")
        if case["moved_at"] and not in_place:
            ad["note"] = "перенесена — отдел в разделах обновится после загрузки из AD (обычно минута-две)"
        try:
            ad["cur_path"] = adm.path(_cfg(cdb), cur_ou) if cur_ou else ""
        except Exception:  # noqa: BLE001
            ad["cur_path"] = ""
        if not (in_place or case["moved_at"]) and emp["ad_guid"]:
            try:  # компьютеры — перенести вместе с учёткой (выбор в окне «Перевести в AD»)
                u = adm.user_card(_cfg(cdb), cdb, emp["ad_guid"])
                ad["pcs"] = [dict(guid=x["guid"], name=x["name"], path=x.get("path") or "") for x in u.get("pcs") or []]
                ad["title"], ad["department"] = u.get("title") or "", u.get("department") or ""
            except Exception as ex:  # noqa: BLE001 — AD недоступен: перевести можно и позже
                ad["note"] = f"AD: {ex}"
        ad_ok = in_place or bool(case["moved_at"])
    else:
        ad = dict(guid="", login="", url="", in_place=False, moved_at=None, moved_by="", pcs=[], no_ad=True,
                  note="учётки AD нет — отдел и должность правятся в общем списке сотрудников")
        ad_ok = emp["department"] == case["to_department"] and (not case["to_position"] or emp["position"] == case["to_position"])
    # техника
    p = ob._person(emp["id"])
    its, me = [], None
    try:
        its, me = _items(p)
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    pending = [x for x in its if not x["here"]]
    items_ok = "items" in skip or not its or (ad_ok and not pending)
    # полномочия: заявка в «Mercury» после того, как завели перевод
    rg = dict(found=False, list=[], requests=[], url="", new_url="", revoke_url="", error="")
    zid = (p or {}).get("ids", {}).get("z")
    if p:
        from . import people
        r = people._safe(people._rights, p, browser_host) or {}
        since = case["created_at"].date().isoformat()
        rg.update(found=bool(r.get("found")), error=r.get("error") or "", url=r.get("url") or "",
                  list=[x for x in r.get("rights") or [] if x.get("keep")],
                  requests=[dict(number=x.get("number"), status=x.get("statusName") or x.get("status"), url=x.get("url"),
                                 action=x.get("actionName") or x.get("action"))
                            for x in r.get("requests") or [] if (x.get("date") or "") >= since][:5])
        if zid:
            rg.update(new_url=f"/zayavki/requests/new?person={zid}", revoke_url=f"/zayavki/requests/new?revoke={zid}")
    rights_ok = "rights" in skip or bool(rg["requests"])
    left = []
    if not ad_ok:
        left.append("учётка AD ещё в старом отделе" if case["to_ou"] else "отдел в общем списке ещё старый")
    if not items_ok:
        left.append(f"техника: {len(pending)} ед. ещё в старом отделе" if ad_ok else "техника — после перевода учётки")
    if not rights_ok:
        left.append("полномочия не пересмотрены")
    fmt = lambda d, pos: " · ".join(x for x in (d, pos) if x)  # noqa: E731
    out = dict(case=dict(skip=sorted(skip), move_date=case["move_date"].isoformat() if case["move_date"] else None,
                         was=dict(path=case["from_path"], department=case["from_department"], position=case["from_position"],
                                  text=fmt(case["from_path"] or case["from_department"], case["from_position"])),
                         will=dict(path=case["to_path"], department=case["to_department"], position=case["to_position"],
                                   text=fmt(case["to_path"] or case["to_department"], case["to_position"] or case["from_position"]))),
               employee=dict(id=emp["id"], name=emp["name"], login=emp["login"], department=emp["department"],
                             position=emp["position"], key=f"e{emp['id']}"),
               ad=ad, ad_ok=ad_ok, items=its, pending=len(pending), items_ok=items_ok, asset_dept=me,
               in_asset=bool((p or {}).get("ids", {}).get("a")), warehouses=ob.warehouses(cdb, emp["org_id"]),
               rights=rg, rights_ok=rights_ok, zid=zid, moves=employees.moves(cdb, emp["id"], 10), left=left)
    _cache[issue_id] = (time.monotonic(), out)
    return out


def remaining(cdb, tdb, issue_id):
    """Что ещё не сделано (для запрета закрыть заявку): [текст]."""
    try:
        return steps(cdb, tdb, issue_id)["left"]
    except Exception:  # noqa: BLE001 — разделы недоступны: не держим заявку из-за сбоя проверки
        traceback.print_exc()
        return []


def _touch(tdb, issue_id, actor_id, text):
    from .tasks import bump, issues as iss
    with tdb.tx():
        tdb.run("UPDATE issues SET rev = :r, updated_at = now() WHERE id = :i", r=bump(tdb), i=issue_id)
        iss._event(tdb, issue_id, actor_id, "transfer", None, dict(text=text))
    _cache.pop(issue_id, None)


# ---------------------------------------------------------------- 1. учётка AD

def do_ad(cdb, tdb, issue_id, actor, pcs=()):
    """«Перевести в AD»: учётку и выбранные компьютеры — в папку нового отдела, «Отдел» и «Должность» — в карточку AD;
    сразу загрузка из AD (отдел меняется в общем списке, «Mercury» и «Athena»). -> [строки «что сделано»]"""
    from . import audit, onboard
    from .views import adm as adm_view
    case = case_of(tdb, issue_id)
    if not case:
        raise Error("Это не заявка на перевод")
    if not adm_view.rights(actor)["m"]:
        raise Error("Переводить сотрудников в «AD» вам не разрешено — права выдаёт администратор портала")
    emp = cdb.one("SELECT * FROM employees WHERE id = :id", id=case["employee_id"])
    if not case["to_ou"] or not emp or not emp["ad_guid"]:
        raise Error("У сотрудника нет учётки AD")
    adm = _adm()
    attrs = {"department": case["to_department"]}
    if case["to_position"]:
        attrs["title"] = case["to_position"]
    try:
        u, st, where = adm.transfer(_cfg(cdb), emp["ad_guid"], case["to_ou"], [str(x) for x in pcs or []], attrs)
    except adm.ADError as e:
        raise Error(str(e)) from None
    ident, who = _ident(case), actor.get("name") or ""
    failed = [s["text"] for s in st if not s.get("ok")]
    audit.log(cdb, "adm", "Переведён сотрудник", f"{u['login']} ({u['fio'] or u['name']})",
              f"в «{where}» (было «{u['path']}»), заявка {ident}; " + "; ".join(s["text"] for s in st))
    with cdb.tx():  # следующая загрузка из AD запишет перевод в историю с номером заявки
        cdb.run("UPDATE employees SET move_case = :c, move_by = :w WHERE id = :id", c=ident, w=who, id=emp["id"])
    tdb.run("UPDATE transfer_cases SET moved_at = now(), moved_by = :w WHERE issue_id = :i", w=who, i=issue_id)
    done = [f"учётка AD переведена в «{where}»"] + [s["text"] for s in st if s.get("ok") and s["text"] != "учётка перенесена"]
    done += [f"не вышло: {t}" for t in failed]
    _touch(tdb, issue_id, actor.get("id"), "; ".join(done))
    onboard.kick_sync()
    return done


def apply_manual(cdb, tdb, issue_id, actor):
    """Сотрудник без AD: новый отдел и должность — в общий список сотрудников (с записью в историю переводов)."""
    from . import employees
    case = case_of(tdb, issue_id)
    if not case:
        raise Error("Это не заявка на перевод")
    emp = cdb.one("SELECT * FROM employees WHERE id = :id", id=case["employee_id"])
    if not emp:
        raise Error("Сотрудник не найден")
    if emp["in_ad"] and emp["ad_guid"]:
        raise Error("Сотрудник из AD — отдел меняется переводом учётки")
    ident, who = _ident(case), actor.get("name") or ""
    with cdb.tx():
        cdb.run("UPDATE employees SET move_case = :c, move_by = :w WHERE id = :id", c=ident, w=who, id=emp["id"])
        employees.save(cdb, emp["org_id"], dict(login=emp["login"], name=emp["name"], department=case["to_department"],
                                                position=case["to_position"] or emp["position"], active=emp["active"], who=who),
                       emp["id"])
    tdb.run("UPDATE transfer_cases SET moved_at = now(), moved_by = :w WHERE issue_id = :i", w=who, i=issue_id)
    text = f"в общем списке: отдел «{case['to_department']}»" + (f", должность «{case['to_position']}»" if case["to_position"] else "")
    _touch(tdb, issue_id, actor.get("id"), text)
    return [text]


# ---------------------------------------------------------------- 2. техника

def move_items(cdb, tdb, issue_id, moves, actor):
    """moves — [{item, to}]: to = 'keep' (с ним — в его новый отдел «Athena»), 'e<сотрудник>' (другому) или
    'w<склад>' (на склад). -> [строки «что сделано»]"""
    case = case_of(tdb, issue_id)
    if not case:
        raise Error("Это не заявка на перевод")
    ident = _ident(case)
    keep = [str(m.get("item")) for m in moves if m.get("to") == "keep"]
    other = [m for m in moves if m.get("to") != "keep"]
    done = []
    if other:
        try:
            done += ob.move(cdb, case["employee_id"], other, actor, ident, label="Перевод")
        except ob.Error as e:
            raise Error(str(e)) from None
    if keep:
        m = ob._asset()
        p = ob._person(case["employee_id"])
        aid = (p or {}).get("ids", {}).get("a")
        if not m or not aid:
            raise Error("Сотрудника нет в «Athena»")
        emp = cdb.one("SELECT name FROM employees WHERE id = :id", id=case["employee_id"])
        who = actor.get("name") or ""
        with m.db() as conn, conn.cursor() as cur:
            cur.execute("select id from staff where core_user_id = %s", (actor.get("id"),))
            st = cur.fetchone()
            staff_id = st["id"] if st else None
            cur.execute("""select p.division_id, p.department_id, coalesce(d.name, '') as dep from person p
                             left join department d on d.id = p.department_id where p.id = %s""", (aid,))
            pr = cur.fetchone() or {}
            dep = pr.get("dep") or "—"
            for item_id in keep:
                cur.execute("select * from item where id = %s and owner_id = %s", (item_id, aid))
                it = cur.fetchone()
                if not it:
                    raise Error("Эта техника уже не числится за сотрудником — обновите карточку")
                cur.execute("update item set division_id = %s, department_id = %s, updated_at = now(), updated_by_name = %s "
                            "where id = %s", (pr.get("division_id"), pr.get("department_id"), who, item_id))
                cur.execute("insert into item_history (item_id, d, t, staff_id, who) values (%s, %s, %s, %s, %s)",
                            (item_id, date.today().strftime("%d.%m.%Y"),
                             f"Перевод {emp['name'] if emp else ''} (заявка {ident}): с ним в отдел «{dep}»", staff_id, who))
                try:  # прикреплённое (диск, монитор к системному блоку) — вслед за основным
                    m._follow_parent(cur, item_id, dict(id=staff_id, name=who))
                except Exception:  # noqa: BLE001
                    traceback.print_exc()
                done.append(f"{it['inv'] or 'без номера'} — с ним в отдел «{dep}»")
            conn.commit()
    if done:
        _touch(tdb, issue_id, actor.get("id"), "; ".join(done))
    return done


def set_skip(tdb, issue_id, step, on, actor):
    if step not in SKIPS:
        raise Error("Неизвестный шаг")
    tdb.run("UPDATE transfer_cases SET skip = CASE WHEN :on THEN array(SELECT DISTINCT unnest(skip || ARRAY[CAST(:s AS text)])) "
            "ELSE array_remove(skip, CAST(:s AS text)) END WHERE issue_id = :i", on=bool(on), s=step, i=issue_id)
    _touch(tdb, issue_id, actor.get("id"),
           (f"{SKIPS[step]} — {'остаётся как есть' if step == 'items' else 'не меняются'}") if on
           else f"{SKIPS[step]} — снова нужно оформить")


# ---------------------------------------------------------------- напоминания в разделах

_cache = {}
CACHE_SECONDS = 60


def _cached(cdb, tdb, issue_id, browser_host):
    hit = _cache.get(issue_id)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    return steps(cdb, tdb, issue_id, browser_host)


def reminders(cdb, tdb, user, app, browser_host=""):
    """Напоминания раздела app ('asset' | 'zayavki' | 'adm') по незакрытым переводам: что осталось сделать здесь.
    -> [{name, ident, url, text, action, label, kind: 'tr'}]"""
    from . import apps, sso
    orgs = list(sso.org_access(user))
    if not orgs:
        return []
    cases = tdb.all("""SELECT i.id, i.number, t.key, t.org_id FROM issues i JOIN teams t ON t.id = i.team_id
                       JOIN states s ON s.id = i.state_id
                       WHERE i.transfer AND i.deleted_at IS NULL AND s.type NOT IN ('completed', 'canceled')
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
        if not adm_view.rights(user)["m"]:
            return []
    out = []
    for c in cases:
        ident = f"{c['key']}-{c['number']}"
        try:
            st = _cached(cdb, tdb, c["id"], browser_host)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            continue
        base = dict(name=st["employee"]["name"], ident=ident, url=f"/tasks/issue/{ident}", kind="tr", org_id=c["org_id"])
        if app == "adm" and not st["ad_ok"] and not st["ad"].get("no_ad"):
            out.append(dict(base, text=f"перевод в «{st['case']['will']['path']}» — переведите учётку (кнопка в заявке)",
                            action=base["url"], label="Открыть перевод"))
        elif app == "asset" and st["ad_ok"] and not st["items_ok"]:
            out.append(dict(base, text=f"перевод: {st['pending']} ед. техники ещё в старом отделе — с ним в новый, "
                                       "на склад или другому", action=base["url"], label="Открыть перевод"))
        elif app == "zayavki" and st["zid"] and not st["rights_ok"]:
            out.append(dict(base, text="перевод в другой отдел — пересмотрите полномочия (новая заявка)",
                            action=st["rights"]["new_url"] or base["url"], label="Новая заявка"))
    return out
