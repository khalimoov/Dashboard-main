"""Задачи: номер SET-42, создание, изменение с историей и уведомлениями, перенос по доске, список с фильтрами.

Любое изменение задачи идёт через change(): транзакция, блокировка строки, проверка каждого поля, новый rev,
строки истории (events), подписки и уведомления. Поэтому список, доска, страница задачи, массовые действия
и палитра команд не расходятся в правилах.
"""
import json
import re
import time
from datetime import date, datetime

from . import ARCHIVE_DAYS, PRIORITY, TRASH_DAYS, Error, bump, host, inbox, sla

IDENT = re.compile(r"^\s*([A-Za-z][A-Za-z0-9]{1,5})-(\d{1,7})\s*$")
MAX_TITLE = 300
MAX_DESCR = 50_000
STEP = 1024.0  # шаг порядка карточек в колонке

SELECT = """
SELECT i.id, i.team_id, t.key AS team_key, t.name AS team_name, t.org_id, i.number, i.title, i.descr,
       i.state_id, s.name AS state_name, s.type AS state_type, s.color AS state_color, s.sort AS state_sort,
       i.priority, i.assignee_id, i.creator_id, i.requester_id, p.name AS requester_name,
       p.department AS requester_dept, p.position AS requester_pos, p.phone AS requester_phone,
       i.project_id, pr.name AS project_name, i.milestone_id, m.name AS milestone_name, i.parent_id,
       i.estimate, i.due_date, i.sort_order, i.created_at, i.updated_at, i.started_at, i.completed_at,
       i.canceled_at, i.archived_at, i.deleted_at, i.rev, i.ver, i.percent, i.accepted_at,
       i.kind, i.offboard, i.pc_id, i.pc_label, i.equipment_id, eq.name AS equipment_name, i.item_id, i.item_label,
       i.program_id, pg.name AS program_name, i.problem_id, pb.name AS problem_name, p.login AS requester_login,
       p.ad_guid AS requester_guid, i.onboard, oc.fio AS onboard_fio, i.transfer, tc.to_department AS transfer_to,
       i.sla_minutes, i.sla_paused_min, i.sla_warn_at, i.sla_due_at, i.sla_esc_at, i.sla_paused_at, i.sla_level,
       (SELECT r.id FROM repairs r WHERE r.issue_id = i.id AND r.to_date IS NULL ORDER BY r.id LIMIT 1) AS repair_open,
       ARRAY(SELECT il.label_id FROM issue_labels il WHERE il.issue_id = i.id ORDER BY il.label_id) AS labels,
       (SELECT count(*) FROM comments c WHERE c.issue_id = i.id AND c.deleted_at IS NULL) AS n_comments,
       (SELECT count(*) FROM issues ch WHERE ch.parent_id = i.id AND ch.deleted_at IS NULL) AS n_children,
       (SELECT count(*) FROM issues ch JOIN states cs ON cs.id = ch.state_id
         WHERE ch.parent_id = i.id AND ch.deleted_at IS NULL AND cs.type = 'completed') AS n_children_done
FROM issues i
JOIN teams t ON t.id = i.team_id
JOIN states s ON s.id = i.state_id
LEFT JOIN core.employees p ON p.id = i.requester_id
LEFT JOIN projects pr ON pr.id = i.project_id
LEFT JOIN milestones m ON m.id = i.milestone_id
LEFT JOIN equipment eq ON eq.id = i.equipment_id
LEFT JOIN programs pg ON pg.id = i.program_id
LEFT JOIN problems pb ON pb.id = i.problem_id
LEFT JOIN onboard_cases oc ON oc.issue_id = i.id
LEFT JOIN transfer_cases tc ON tc.issue_id = i.id
"""


def ident(row):
    return f"{row['team_key']}-{row['number']}"


def get(db, issue_id):
    return db.one(SELECT + " WHERE i.id = :id", id=issue_id)


def find(db, u, ref):
    """Задача по id, номеру SET-42 или прежнему номеру — если человек видит её группу. Иначе None."""
    from . import team_for
    ref = str(ref or "").strip()
    row = None
    if ref.isdigit():
        row = get(db, int(ref))
    else:
        m = IDENT.match(ref)
        if m:
            row = db.one(SELECT + " WHERE t.key = upper(:k) AND i.number = :n", k=m.group(1), n=int(m.group(2)))
            if not row:
                iid = db.value("SELECT issue_id FROM issue_aliases WHERE ident = upper(:r)", r=ref)
                row = get(db, iid) if iid else None
    if row and team_for(db, u, row["team_id"]):
        return row
    return None


# ================================================================ список с фильтрами

def _ints(v):
    if v in (None, ""):
        return []
    if isinstance(v, (list, tuple)):
        items = v
    else:
        items = str(v).split(",")
    out = []
    for x in items:
        try:
            out.append(int(x))
        except (TypeError, ValueError):
            pass
    return out


def _texts(v):
    """Список строк из «a|b|c» или списка (подразделения пишут с запятыми — поэтому разделитель |)."""
    if v in (None, ""):
        return []
    items = v if isinstance(v, (list, tuple)) else str(v).split("|")
    return [x for x in (" ".join(str(i).split()) for i in items) if x]


def _day(v):
    if not v:
        return None
    try:
        return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def query(db, team_ids, me_id, f, limit=2000, count=False):
    """Задачи групп team_ids по фильтрам f (словарь из адресной строки):
        view       all | active (не начата, в работе) | backlog | open (не завершена) | done (завершена, отменена)
        assignee   me | none | id[,id]       creator   me        subscribed  1
        priority   0,1,2…                    label     id[,id]   project     id | none
        requester  id                        state     id[,id]   milestone   id
        parent     id                        q         слова или SET-42
        archived   1 — вместе с архивом, only — только архив
    заявки:
        kind       task | request            equipment, program, problem, team   id[,id]
        dept       подразделение[|подразделение]   pc, item   id записи учёта
        from, to   ГГГГ-ММ-ДД — создана в этот период (включительно)"""
    if not team_ids:
        return 0 if count else []
    where, p = ["i.deleted_at IS NULL", "i.team_id = ANY(:teams)"], dict(teams=list(team_ids))
    if f.get("archived") == "only":
        where.append("i.archived_at IS NOT NULL")
    elif not f.get("archived"):
        where.append("i.archived_at IS NULL")
    if f.get("kind") in ("task", "request"):
        where.append("i.kind = :kind")
        p["kind"] = f["kind"]
    for key, col in (("equipment", "equipment_id"), ("program", "program_id"), ("problem", "problem_id"),
                     ("team", "team_id")):
        if f.get(key) == "none":
            where.append(f"i.{col} IS NULL")
        elif _ints(f.get(key)):
            where.append(f"i.{col} = ANY(:f_{key})")
            p["f_" + key] = _ints(f[key])
    depts = _texts(f.get("dept"))
    if depts:
        where.append("p.department = ANY(:depts)")
        p["depts"] = depts
    for key in ("pc", "item"):
        if f.get(key):
            where.append(f"i.{key}_id = :f_{key}")
            p["f_" + key] = str(f[key])
    for key, op in (("from", ">="), ("to", "<")):
        d = _day(f.get(key))
        if d:
            where.append(f"i.created_at {op} CAST(:d_{key} AS date)" + (" + 1" if key == "to" else ""))
            p["d_" + key] = d
    view = f.get("view") or "all"
    if view == "active":
        where.append("s.type IN ('unstarted', 'started')")
    elif view == "backlog":
        where.append("s.type = 'backlog'")
    elif view == "open":
        where.append("s.type NOT IN ('completed', 'canceled')")
    elif view == "done":
        where.append("s.type IN ('completed', 'canceled')")
    a = f.get("assignee")
    if a == "me":
        where.append("i.assignee_id = :me")
    elif a == "none":
        where.append("i.assignee_id IS NULL")
    elif _ints(a):
        where.append("i.assignee_id = ANY(:asg)")
        p["asg"] = _ints(a)
    if f.get("creator") == "me":
        where.append("i.creator_id = :me")
    if f.get("subscribed"):
        where.append("EXISTS (SELECT 1 FROM subscribers sb WHERE sb.issue_id = i.id AND sb.user_id = :me)")
    if f.get("priority") not in (None, ""):
        where.append("i.priority = ANY(:pri)")
        p["pri"] = _ints(f["priority"]) or [-1]
    if _ints(f.get("label")):
        where.append("EXISTS (SELECT 1 FROM issue_labels il WHERE il.issue_id = i.id AND il.label_id = ANY(:lab))")
        p["lab"] = _ints(f["label"])
    if f.get("project") == "none":
        where.append("i.project_id IS NULL")
    elif _ints(f.get("project")):
        where.append("i.project_id = ANY(:prj)")
        p["prj"] = _ints(f["project"])
    if _ints(f.get("requester")):
        where.append("i.requester_id = ANY(:req)")
        p["req"] = _ints(f["requester"])
    if _ints(f.get("state")):
        where.append("i.state_id = ANY(:st)")
        p["st"] = _ints(f["state"])
    if _ints(f.get("milestone")):
        where.append("i.milestone_id = ANY(:ms)")
        p["ms"] = _ints(f["milestone"])
    if _ints(f.get("parent")):
        where.append("i.parent_id = :par")
        p["par"] = _ints(f["parent"])[0]
    q = " ".join(str(f.get("q") or "").split())[:100]
    if q:
        from .search import tsquery
        m = IDENT.match(q)
        if m:
            where.append("t.key = upper(:qk) AND i.number = :qn")
            p.update(qk=m.group(1), qn=int(m.group(2)))
        elif q.isdigit():
            where.append("i.number = :qn")
            p["qn"] = int(q)
        else:
            tq = tsquery(q)
            like = "%" + q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(lower(i.title) LIKE :like" + (" OR i.tsv @@ to_tsquery('russian', :tq)" if tq else "") + ")")
            p.update(like=like, tq=tq) if tq else p.update(like=like)
    if "me" in (a, f.get("creator")) or f.get("subscribed"):
        p["me"] = me_id
    if count:  # только сколько — для экспорта
        return db.value("SELECT count(*) " + SELECT[SELECT.index("FROM issues i"):] + " WHERE " + " AND ".join(where), **p)
    order = "i.created_at DESC, i.id DESC" if f.get("order") == "created" else "s.sort, i.sort_order, i.id DESC"
    sql = SELECT + " WHERE " + " AND ".join(where) + f" ORDER BY {order} LIMIT :lim"
    return db.all(sql, lim=limit, **p)


# ================================================================ проверка полей

def _title(v):
    t = " ".join(str(v or "").split())
    if not t:
        raise Error("Введите название задачи")
    return t[:MAX_TITLE]


def _int_or_none(v, what):
    if v in (None, "", "none", "null"):
        return None
    try:
        return int(v)
    except (TypeError, ValueError):
        raise Error(f"Неверное значение: {what}")


def _resolve(db, team, field, value, cur=None):
    """Проверить новое значение поля -> (значение для базы, подпись для истории)."""
    org = team["org_id"]
    if field == "state_id":
        sid = _int_or_none(value, "статус")
        st = db.one("SELECT id, name, type FROM states WHERE id = :id AND team_id = :t", id=sid, t=team["id"]) if sid else None
        if not st:
            raise Error("Такого статуса в группе нет")
        return st["id"], dict(id=st["id"], name=st["name"], type=st["type"])
    if field == "priority":
        pr = _int_or_none(value, "приоритет") or 0
        if pr not in PRIORITY:
            raise Error("Приоритет — от 0 до 4")
        return pr, dict(id=pr, name=PRIORITY[pr])
    if field == "assignee_id":
        uid = _int_or_none(value, "исполнитель")
        if uid is None:
            return None, None
        person = next((s for s in host.staff() if s["id"] == uid), None)
        if not person:
            raise Error("Исполнитель — только сотрудник, кому открыт «TO DO»")
        return uid, dict(id=uid, name=person["name"])
    if field == "requester_id":
        pid = _int_or_none(value, "для кого")
        if pid is None:
            return None, None
        p = db.one("SELECT id, name, active FROM core.employees WHERE id = :id AND org_id = :o", id=pid, o=org)
        if not p or (not p["active"] and (not cur or cur.get("requester_id") != pid)):
            raise Error("Сотрудник не найден в этом учреждении")
        return pid, dict(id=pid, name=p["name"])
    if field == "project_id":
        pid = _int_or_none(value, "проект")
        if pid is None:
            return None, None
        p = db.one("SELECT id, name FROM projects WHERE id = :id AND org_id = :o AND archived_at IS NULL", id=pid, o=org)
        if not p:
            raise Error("Проект не найден в этом учреждении")
        return pid, dict(id=pid, name=p["name"])
    if field == "milestone_id":
        mid = _int_or_none(value, "этап")
        if mid is None:
            return None, None
        m = db.one("SELECT id, name, project_id FROM milestones WHERE id = :id", id=mid)
        if not m:
            raise Error("Этап не найден")
        return mid, dict(id=mid, name=m["name"], project_id=m["project_id"])
    if field == "parent_id":
        pid = _int_or_none(value, "родительская задача")
        if pid is None:
            return None, None
        par = get(db, pid)
        if not par or par["deleted_at"] or par["org_id"] != org:
            raise Error("Родительская задача не найдена")
        seen, x = set(), par
        while x:  # не даём замкнуть кольцо: задача не может быть подзадачей своей подзадачи
            if cur and x["id"] == cur["id"]:
                raise Error("Задача не может быть подзадачей самой себя")
            if x["id"] in seen or len(seen) > 50:
                break
            seen.add(x["id"])
            x = db.one("SELECT id, parent_id FROM issues WHERE id = :id", id=x["parent_id"]) if x["parent_id"] else None
        return pid, dict(id=pid, name=f"{ident(par)} {par['title']}")
    if field == "estimate":
        e = _int_or_none(value, "оценка")
        if e is not None and not 0 <= e <= 100:
            raise Error("Оценка — от 0 до 100")
        return e, dict(v=e)
    if field == "due_date":
        if value in (None, ""):
            return None, None
        try:
            d = value if isinstance(value, date) else date.fromisoformat(str(value)[:10])
        except ValueError:
            raise Error("Срок — дата в виде ГГГГ-ММ-ДД")
        return d, dict(v=d.isoformat())
    if field in ("pc_id", "item_id"):
        did = str(value or "").strip()
        if not did or did in ("none", "null"):
            return None, None
        if cur and cur.get(field) == did:  # та же запись — даже если её уже убрали из учёта
            return did, dict(id=did, name=cur.get(field.replace("_id", "_label")) or "")
        d = host.device(did, org)
        if not d or not d["active"]:
            raise Error("ПК не найден в учёте техники" if field == "pc_id" else "Оборудование не найдено в учёте техники")
        return did, dict(id=did, name=d["label"], equipment_id=d["equipment_id"])
    if field in DIRS:
        table, what = DIRS[field]
        did = _int_or_none(value, what)
        if did is None:
            return None, None
        r = db.one(f"SELECT id, name, archived_at FROM {table} WHERE id = :id", id=did)
        if not r or (r["archived_at"] and not (cur and cur.get(field) == did)):
            raise Error(f"Нет такого значения: {what}")
        return did, dict(id=did, name=r["name"])
    raise Error(f"Поле {field} менять нельзя")


# справочники заявок: поле -> (таблица, что это)
DIRS = {"equipment_id": ("equipment", "оборудование"), "program_id": ("programs", "программа"),
        "problem_id": ("problems", "вид проблемы")}
# у заявки обязательны: поле -> что сказать, если пусто
REQUIRED = {"requester_id": "Выберите учётную запись — для кого заявка", "equipment_id": "Выберите оборудование",
            "problem_id": "Выберите вид проблемы"}
REQUEST_FIELDS = ("pc_id", "equipment_id", "item_id", "program_id", "problem_id")


SIMPLE = ("priority", "assignee_id", "requester_id", "project_id", "milestone_id", "parent_id", "estimate", "due_date",
          "pc_id", "equipment_id", "item_id", "program_id", "problem_id")
EVENT_OF = {"priority": "priority", "assignee_id": "assignee", "requester_id": "requester", "project_id": "project",
            "milestone_id": "milestone", "parent_id": "parent", "estimate": "estimate", "due_date": "due",
            "pc_id": "pc", "equipment_id": "equipment", "item_id": "item", "program_id": "program", "problem_id": "problem"}


def _shown(db, field, value, cur=None):
    """Подпись прежнего значения для истории."""
    if value is None:
        return None
    if field in ("pc_id", "item_id"):
        return dict(id=value, name=(cur or {}).get(field.replace("_id", "_label")) or "")
    if field in DIRS:
        return dict(id=value, name=db.value(f"SELECT name FROM {DIRS[field][0]} WHERE id = :id", id=value) or "?")
    if field == "priority":
        return dict(id=value, name=PRIORITY.get(value, ""))
    if field == "assignee_id":
        p = host.users([value]).get(value)
        return dict(id=value, name=p["name"] if p else "?")
    if field == "requester_id":
        return dict(id=value, name=db.value("SELECT name FROM core.employees WHERE id = :id", id=value) or "?")
    if field == "project_id":
        return dict(id=value, name=db.value("SELECT name FROM projects WHERE id = :id", id=value) or "?")
    if field == "milestone_id":
        return dict(id=value, name=db.value("SELECT name FROM milestones WHERE id = :id", id=value) or "?")
    if field == "parent_id":
        par = get(db, value)
        return dict(id=value, name=f"{ident(par)} {par['title']}" if par else "?")
    if field == "state_id":
        st = db.one("SELECT id, name, type FROM states WHERE id = :id", id=value)
        return dict(st) if st else None
    if isinstance(value, date):
        return dict(v=value.isoformat())
    return dict(v=value)


def _event(db, issue_id, actor_id, kind, old=None, new=None):
    db.run("INSERT INTO events(issue_id, actor_id, kind, old, new) VALUES(:i, :a, :k, CAST(:o AS jsonb), CAST(:n AS jsonb))",
           i=issue_id, a=actor_id, k=kind, o=json.dumps(old, ensure_ascii=False) if old is not None else None,
           n=json.dumps(new, ensure_ascii=False) if new is not None else None)


def _state_times(stype, cur=None):
    """Отметки времени при смене статуса."""
    sets = {}
    if stype in ("started", "completed") and not (cur and cur["started_at"]):
        sets["started_at"] = "now()"
    sets["completed_at"] = "now()" if stype == "completed" else "NULL"
    sets["canceled_at"] = "now()" if stype == "canceled" else "NULL"
    if stype not in ("completed", "canceled"):
        sets["archived_at"] = "NULL"
    return sets


def _set_labels(db, team, issue_id, ids):
    """Метки задачи = ids (только общие и своей группы). -> (было, стало) списками {id, name} или None."""
    ids = sorted({int(i) for i in (ids or [])})
    ok = {r["id"]: r["name"] for r in db.all(
        "SELECT id, name FROM labels WHERE id = ANY(:ids) AND archived_at IS NULL AND (team_id IS NULL OR team_id = :t)",
        ids=ids or [0], t=team["id"])}
    if len(ok) != len(ids):
        raise Error("Такой метки нет у группы")
    old = {r["id"]: r["name"] for r in db.all("SELECT l.id, l.name FROM issue_labels il JOIN labels l ON l.id = il.label_id "
                                              "WHERE il.issue_id = :i", i=issue_id)}
    if set(old) == set(ok):
        return None
    db.run("DELETE FROM issue_labels WHERE issue_id = :i AND NOT (label_id = ANY(:ids))", i=issue_id, ids=ids or [0])
    for lid in ids:
        db.run("INSERT INTO issue_labels(issue_id, label_id) VALUES(:i, :l) ON CONFLICT DO NOTHING", i=issue_id, l=lid)
    return ([dict(id=k, name=v) for k, v in sorted(old.items())], [dict(id=k, name=v) for k, v in sorted(ok.items())])


# ================================================================ создание

def create(db, u, team, data):
    """Новая задача в группе team. data — поля как в change() плюс title, descr, labels.
    kind = 'request' — заявка пользователя: обязательны requester_id (учётная запись), equipment_id, problem_id;
    название можно не писать — соберётся из вида проблемы, оборудования и программы. -> id"""
    kind = "request" if data.get("kind") == "request" else "task"
    # заявка «Увольнение» (portal/offboard.py): без оборудования и вида проблемы, сотрудник может быть уже не активен
    offboard = kind == "request" and bool(data.get("offboard"))
    # заявка «Приём на работу» (portal/onboard.py): сотрудника в AD может ещё не быть — без учётной записи
    onboard = kind == "request" and not offboard and bool(data.get("onboard"))
    # заявка «Перевод» (portal/transfer.py): сотрудник есть, оборудования и вида проблемы нет
    transfer = kind == "request" and not offboard and not onboard and bool(data.get("transfer"))
    special = offboard or onboard or transfer
    descr = str(data.get("descr") or "")[:MAX_DESCR]
    with db.tx():
        if data.get("state_id"):
            state_id, st = _resolve(db, team, "state_id", data["state_id"])
            stype = st["type"]
        else:
            st = db.one("SELECT id, type FROM states WHERE team_id = :t ORDER BY is_default DESC, sort LIMIT 1", t=team["id"])
            if not st:
                raise Error("У группы нет статусов — заведите их в настройках группы")
            state_id, stype = st["id"], st["type"]
        vals, shown = {}, {}
        for f in SIMPLE:
            if data.get(f) not in (None, ""):
                vals[f], shown[f] = _resolve(db, team, f, data[f], {"requester_id": data.get("requester_id")} if offboard else None)
        if kind == "request" and not special:
            if vals.get("item_id") and not vals.get("equipment_id") and shown["item_id"].get("equipment_id"):
                vals["equipment_id"] = shown["item_id"]["equipment_id"]  # выбрали единицу — тип берём её
                shown["equipment_id"] = _shown(db, "equipment_id", vals["equipment_id"])
            for f, text in REQUIRED.items():
                if not vals.get(f):
                    raise Error(text)
        if data.get("title") or kind == "task":
            title = _title(data.get("title"))
        else:
            title = request_title(*(shown.get(f, {}) and shown[f]["name"] for f in ("problem_id", "equipment_id", "program_id")))
        if vals.get("milestone_id"):
            ms_project = db.value("SELECT project_id FROM milestones WHERE id = :id", id=vals["milestone_id"])
            if vals.get("project_id") and ms_project != vals["project_id"]:
                raise Error("Этап — из другого проекта")
            vals["project_id"] = ms_project
        number = db.value("UPDATE teams SET issue_seq = issue_seq + 1 WHERE id = :t RETURNING issue_seq", t=team["id"])
        sort = db.value("SELECT coalesce(min(sort_order), 0) - :step FROM issues WHERE team_id = :t AND state_id = :s "
                        "AND deleted_at IS NULL", t=team["id"], s=state_id, step=STEP)
        times = _state_times(stype)
        rev = bump(db)
        iid = db.insert(
            f"""INSERT INTO issues(team_id, number, title, descr, state_id, priority, assignee_id, creator_id,
                    requester_id, project_id, milestone_id, parent_id, estimate, due_date, sort_order, rev,
                    started_at, completed_at, canceled_at,
                    kind, offboard, onboard, transfer, pc_id, pc_label, equipment_id, item_id, item_label, program_id, problem_id)
                VALUES(:t, :num, :title, :descr, :st, :priority, :assignee_id, :me, :requester_id, :project_id,
                    :milestone_id, :parent_id, :estimate, :due_date, :sort, :rev,
                    {times.get('started_at', 'NULL')}, {times['completed_at']}, {times['canceled_at']},
                    :kind, :offboard, :onboard, :transfer, :pc_id, :pc_label, :equipment_id, :item_id, :item_label, :program_id, :problem_id) RETURNING id""",
            t=team["id"], num=number, title=title, descr=descr, st=state_id, me=u.get("id"), sort=sort, rev=rev, kind=kind,
            offboard=offboard, onboard=onboard, transfer=transfer,
            pc_label=shown["pc_id"]["name"] if vals.get("pc_id") else "",
            item_label=shown["item_id"]["name"] if vals.get("item_id") else "",
            **{f: vals.get(f, 0 if f == "priority" else None) for f in SIMPLE})
        if data.get("labels"):
            _set_labels(db, team, iid, data["labels"])
        _event(db, iid, u.get("id"), "created")
        if u.get("id"):  # заводит сам портал (увольнение из AD) — автора нет
            inbox.subscribe(db, iid, u["id"], "creator")
        if vals.get("assignee_id"):
            inbox.subscribe(db, iid, vals["assignee_id"], "assignee")
            inbox.notify(db, [vals["assignee_id"]], "assigned", u.get("id"), issue_id=iid)
            if vals["assignee_id"] == u.get("id"):  # поручил сам себе — уже принята
                db.run("UPDATE issues SET accepted_at = now() WHERE id = :i", i=iid)
        if kind == "request" and not special:
            sla.recalc(db, iid)  # нормы сроков группы (tasks/sla.py)
    return iid


def request_title(problem, equipment, program=None):
    """Название заявки, если его не написали: «Не печатает — Принтер», «Ошибка программы — Компьютер, 1С»."""
    head = problem or "Заявка"
    tail = ", ".join(x for x in (equipment, program) if x)
    return _title(f"{head} — {tail}" if tail else head)


# ================================================================ изменение

def offboard_left(emp_id):
    """Что ещё не сделано по увольнению (portal/offboard.py) — пусто, если можно закрывать; без портала — пусто."""
    try:
        from portal import offboard
        from portal.db import get_db as core_db
    except ImportError:
        return []
    return offboard.remaining(core_db(), emp_id) if emp_id else []


def onboard_left(db, issue_id):
    """Что ещё не сделано по приёму на работу (portal/onboard.py) — пусто, если можно закрывать.
    db — то же подключение, что у изменения (заявка видна и внутри его транзакции)."""
    try:
        from portal import onboard
        from portal.db import get_db as core_db
    except ImportError:
        return []
    return onboard.remaining(core_db(), db, issue_id)


def transfer_left(db, issue_id):
    """Что ещё не сделано по переводу (portal/transfer.py) — пусто, если можно закрывать."""
    try:
        from portal import transfer
        from portal.db import get_db as core_db
    except ImportError:
        return []
    return transfer.remaining(core_db(), db, issue_id)


def can_change_state(db, u, issue):
    """Задача или заявка с исполнителем: сменить статус (и на доске) — строго исполнитель, автор, руководитель группы
    или общая роль «Руководитель». Администратор портала сам по себе права не даёт. Без исполнителя — любой в группе."""
    from . import team_for
    if not issue.get("assignee_id") or u["id"] in (issue["assignee_id"], issue.get("creator_id")) or u.get("is_lead"):
        return True
    t = team_for(db, u, issue["team_id"])
    return bool(t and t.get("role") == "lead")


def change(db, u, issue, data):
    """Изменить поля задачи. issue — строка из find()/get(). -> список событий [(вид, было, стало)]."""
    from . import team_for
    events = []
    with db.tx():
        cur = db.one("SELECT * FROM issues WHERE id = :id FOR UPDATE", id=issue["id"])
        if not cur or cur["deleted_at"]:
            raise Error("Задача удалена", 404)
        team = db.one("SELECT * FROM teams WHERE id = :t", t=cur["team_id"])
        sets = {}
        if "team_id" in data and _int_or_none(data["team_id"], "группа") not in (None, cur["team_id"]):
            new_team = team_for(db, u, int(data["team_id"]))
            if not new_team or new_team["org_id"] != team["org_id"]:
                raise Error("Такой группы в этом учреждении нет")
            events += _move_team(db, u, cur, team, new_team)
            cur = db.one("SELECT * FROM issues WHERE id = :id", id=cur["id"])
            team = new_team
        if "title" in data:
            t = _title(data["title"])
            if t != cur["title"]:
                sets["title"] = t
                events.append(("title", dict(v=cur["title"]), dict(v=t)))
        if "descr" in data:
            d = str(data["descr"] or "")[:MAX_DESCR]
            if d != cur["descr"]:
                if data.get("ver") not in (None, "") and int(data["ver"]) != cur["ver"]:
                    raise Error("Описание только что изменил кто-то другой. Обновите страницу — ваш текст не потеряется: "
                                "скопируйте его перед обновлением.", 409)
                sets["descr"] = d
                sets["ver"] = cur["ver"] + 1
                events.append(("descr", None, None))
        if "state_id" in data:
            sid, st = _resolve(db, team, "state_id", data["state_id"])
            if sid != cur["state_id"]:
                if not can_change_state(db, u, cur):
                    raise Error(f"{team['key']}-{cur['number']}: статус меняет исполнитель, автор или руководитель", 403)
                if cur.get("offboard") and st["type"] == "completed":
                    left = offboard_left(cur["requester_id"])
                    if left:
                        raise Error(f"{team['key']}-{cur['number']}: увольнение ещё не оформлено — " + "; ".join(left), 409)
                if cur.get("onboard") and st["type"] == "completed":
                    left = onboard_left(db, cur["id"])
                    if left:
                        raise Error(f"{team['key']}-{cur['number']}: приём ещё не оформлен — " + "; ".join(left), 409)
                if cur.get("transfer") and st["type"] == "completed":
                    left = transfer_left(db, cur["id"])
                    if left:
                        raise Error(f"{team['key']}-{cur['number']}: перевод ещё не оформлен — " + "; ".join(left), 409)
                sets["state_id"] = sid
                events.append(("state", _shown(db, "state_id", cur["state_id"]), st))
                for k, v in _state_times(st["type"], cur).items():
                    sets[k] = ("raw", v)
        for f in SIMPLE:
            if f not in data:
                continue
            val, shown = _resolve(db, team, f, data[f], cur)
            if val is None and cur["kind"] == "request" and f in REQUIRED:
                raise Error(REQUIRED[f])
            if val != cur[f]:
                sets[f] = val
                if f in ("pc_id", "item_id"):
                    sets[f.replace("_id", "_label")] = shown["name"] if shown else ""
                    shown = dict(id=shown["id"], name=shown["name"]) if shown else None
                events.append((EVENT_OF[f], _shown(db, f, cur[f], cur), shown))
        # заявка с названием «по умолчанию» (вид проблемы — оборудование, программа): поменяли поля — меняется и название
        if cur["kind"] == "request" and "title" not in sets and any(f in sets for f in DIRS):
            def names(src):
                return [db.value(f"SELECT name FROM {DIRS[f][0]} WHERE id = :id", id=src[f]) if src.get(f) else None
                        for f in ("problem_id", "equipment_id", "program_id")]
            if cur["title"] == request_title(*names(cur)):
                t = request_title(*names({**cur, **sets}))
                if t != cur["title"]:
                    sets["title"] = t
                    events.append(("title", dict(v=cur["title"]), dict(v=t)))
        # этап — только из проекта задачи: сменили проект — этап сбрасывается; выбрали этап — проект берётся его
        if sets.get("milestone_id"):
            mp = db.value("SELECT project_id FROM milestones WHERE id = :id", id=sets["milestone_id"])
            if "project_id" in sets and sets["project_id"] != mp:
                raise Error("Этап — из другого проекта")
            if cur["project_id"] != mp and "project_id" not in sets:
                sets["project_id"] = mp
                events.append(("project", _shown(db, "project_id", cur["project_id"]), _shown(db, "project_id", mp)))
        elif "project_id" in sets and cur["milestone_id"] and "milestone_id" not in sets:
            sets["milestone_id"] = None
            events.append(("milestone", _shown(db, "milestone_id", cur["milestone_id"]), None))
        label_change = _set_labels(db, team, cur["id"], data["labels"]) if "labels" in data else None
        if label_change:
            events.append(("labels",) + label_change)
        if not sets and not events:
            return []
        if "assignee_id" in sets:  # новый исполнитель должен принять задачу (себе — принята сразу)
            sets["accepted_at"] = ("raw", "now()" if sets["assignee_id"] == u["id"] else "NULL")
        sets["rev"] = bump(db)
        assign = ", ".join(f"{k} = {v[1]}" if isinstance(v, tuple) else f"{k} = :{k}" for k, v in sets.items())
        db.run(f"UPDATE issues SET {assign}, updated_at = now() WHERE id = :id", id=cur["id"],
               **{k: v for k, v in sets.items() if not isinstance(v, tuple)})
        for kind, old, new in events:
            if kind != "team":  # перенос в группу записан в _move_team
                _event(db, cur["id"], u["id"], kind, old, new)
        if cur["kind"] == "request":  # нормы сроков (tasks/sla.py): пауза в статусе, новый приоритет или группа
            if "state_id" in sets:
                sla.on_state(db, cur["id"], cur["state_id"], sets["state_id"])
            if "priority" in sets or any(e[0] == "team" for e in events):
                sla.recalc(db, cur["id"])
        _after_change(db, u, cur, sets)
    return events


def accept(db, u, issue):
    """Исполнитель принял задачу: отметка в истории, автору и руководителю проекта — во «Входящие»; задача из
    «нового» (бэклог, к выполнению) переходит в первый статус «в работе» группы."""
    if issue["assignee_id"] != u["id"]:
        raise Error("Принять задачу может только её исполнитель", 403)
    if issue["accepted_at"]:
        return
    with db.tx():
        rev = bump(db)
        st = None
        if issue["state_type"] in ("backlog", "unstarted"):
            st = db.one("SELECT id, name, type FROM states WHERE team_id = :t AND type = 'started' "
                        "ORDER BY is_default DESC, sort LIMIT 1", t=issue["team_id"])
        if st:
            db.run("UPDATE issues SET accepted_at = now(), state_id = :s, started_at = coalesce(started_at, now()), "
                   "rev = :r, updated_at = now() WHERE id = :i", s=st["id"], r=rev, i=issue["id"])
        else:
            db.run("UPDATE issues SET accepted_at = now(), rev = :r, updated_at = now() WHERE id = :i", r=rev, i=issue["id"])
        _event(db, issue["id"], u["id"], "accepted")
        if st:
            _event(db, issue["id"], u["id"], "state", _shown(db, "state_id", issue["state_id"]), st)
        lead = db.value("SELECT lead_id FROM projects WHERE id = :p", p=issue["project_id"]) if issue["project_id"] else None
        inbox.notify(db, [issue["creator_id"], lead], "accepted", u["id"], issue_id=issue["id"])


def set_progress(db, u, issue, percent, body=""):
    """Прогресс задачи: процент (0–100, по 1 %) и что сделано — в историю и комментарием."""
    from . import comments
    body = (body or "").strip()
    pct = None
    if str(percent if percent is not None else "").strip() != "":
        try:
            pct = max(0, min(100, int(float(str(percent).replace(",", ".").replace("%", "")))))
        except ValueError:
            raise Error("Процент — число от 0 до 100")
    if pct is None and not body:
        raise Error("Напишите, что сделано, или укажите процент")
    if pct is not None and pct != (issue["percent"] or 0):
        with db.tx():
            db.run("UPDATE issues SET percent = CAST(:p AS smallint), rev = :r, updated_at = now() WHERE id = :i",
                   p=pct, r=bump(db), i=issue["id"])
            _event(db, issue["id"], u["id"], "progress", dict(v=issue["percent"] or 0), dict(v=pct))
    if body:
        comments.add(db, u, issue, (f"**Сделано{' — ' + str(pct) + ' %' if pct is not None else ''}:** " + body))


def _after_change(db, u, cur, sets):
    """Подписки и уведомления после изменения."""
    iid = cur["id"]
    if "assignee_id" in sets:
        if sets["assignee_id"]:
            inbox.subscribe(db, iid, sets["assignee_id"], "assignee")
            inbox.notify(db, [sets["assignee_id"]], "assigned", u["id"], issue_id=iid)
        if cur["assignee_id"]:
            inbox.notify(db, [cur["assignee_id"]], "unassigned", u["id"], issue_id=iid)
    if "state_id" in sets:
        inbox.notify(db, inbox.subscribers(db, iid), "state", u["id"], issue_id=iid)
    if sets.get("priority") == 1:
        assignee = sets.get("assignee_id", cur["assignee_id"])
        if assignee:
            inbox.notify(db, [assignee], "priority", u["id"], issue_id=iid)
    if (cur.get("offboard") or cur.get("onboard") or cur.get("transfer")) and "state_id" in sets:  # увольнение (приём) закрыто — уведомления по нему больше не висят ни у кого
        st = db.one("SELECT type FROM states WHERE id = :s", s=sets["state_id"])
        if st and st["type"] in ("completed", "canceled"):
            inbox.read_issue(db, iid)


def _move_team(db, u, cur, old_team, new_team):
    """Перенос в другую группу: новый номер, статус того же типа, метки чужой группы снимаются, старый номер — ссылкой."""
    old_state = db.one("SELECT name, type FROM states WHERE id = :id", id=cur["state_id"])
    st = db.one("SELECT id, name, type FROM states WHERE team_id = :t ORDER BY (type = :ty) DESC, is_default DESC, sort LIMIT 1",
                t=new_team["id"], ty=old_state["type"])
    if not st:
        raise Error("У новой группы нет статусов")
    number = db.value("UPDATE teams SET issue_seq = issue_seq + 1 WHERE id = :t RETURNING issue_seq", t=new_team["id"])
    db.run("INSERT INTO issue_aliases(ident, issue_id) VALUES(:a, :i) ON CONFLICT (ident) DO UPDATE SET issue_id = :i",
           a=f"{old_team['key']}-{cur['number']}", i=cur["id"])
    db.run("DELETE FROM issue_labels il USING labels l WHERE il.issue_id = :i AND l.id = il.label_id "
           "AND l.team_id IS NOT NULL AND l.team_id <> :t", i=cur["id"], t=new_team["id"])
    db.run("UPDATE issues SET team_id = :t, number = :n, state_id = :s WHERE id = :i",
           t=new_team["id"], n=number, s=st["id"], i=cur["id"])
    old = dict(id=old_team["id"], name=old_team["name"], ident=f"{old_team['key']}-{cur['number']}")
    new = dict(id=new_team["id"], name=new_team["name"], ident=f"{new_team['key']}-{number}")
    _event(db, cur["id"], u["id"], "team", old, new)
    return [("team", old, new)]


def move(db, u, issue, state_id=None, prev_id=None, next_id=None):
    """Перетаскивание на доске: новый статус (если другой колонкой) и место между соседями prev (выше) и next (ниже)."""
    with db.tx():
        if state_id and int(state_id) != issue["state_id"]:
            change(db, u, issue, {"state_id": state_id})
        cur = db.one("SELECT team_id, state_id FROM issues WHERE id = :id", id=issue["id"])

        def sort_of(i):
            if not i:
                return None
            return db.value("SELECT sort_order FROM issues WHERE id = :id AND team_id = :t AND state_id = :s "
                            "AND deleted_at IS NULL AND id <> :me", id=int(i), t=cur["team_id"], s=cur["state_id"], me=issue["id"])
        a, b = sort_of(prev_id), sort_of(next_id)
        if a is not None and b is not None and abs(b - a) < 1e-6:
            _renumber(db, cur["team_id"], cur["state_id"])
            a, b = sort_of(prev_id), sort_of(next_id)
        new = (a + b) / 2 if a is not None and b is not None else a + STEP if a is not None else b - STEP if b is not None else 0.0
        db.run("UPDATE issues SET sort_order = :s, rev = :r WHERE id = :id", s=new, r=bump(db), id=issue["id"])


def _renumber(db, team_id, state_id):
    db.run("""UPDATE issues SET sort_order = x.rn * :step FROM (
                SELECT id, row_number() OVER (ORDER BY sort_order, id) AS rn FROM issues
                WHERE team_id = :t AND state_id = :s AND deleted_at IS NULL) x
              WHERE issues.id = x.id""", t=team_id, s=state_id, step=STEP)


def delete(db, u, issue):
    with db.tx():
        db.run("UPDATE issues SET deleted_at = now(), rev = :r WHERE id = :id", r=bump(db), id=issue["id"])
        _event(db, issue["id"], u["id"], "deleted")


def restore(db, u, issue_id):
    with db.tx():
        db.run("UPDATE issues SET deleted_at = NULL, archived_at = NULL, rev = :r WHERE id = :id", r=bump(db), id=issue_id)
        _event(db, issue_id, u["id"], "restored")


def archive(db, u, issue, on=True):
    """Вручную в архив (из списков и с доски уходит, в поиске, экспорте и сводке остаётся) или из архива."""
    if bool(issue["archived_at"]) == bool(on):
        return False
    with db.tx():
        db.run(f"UPDATE issues SET archived_at = {'now()' if on else 'NULL'}, rev = :r WHERE id = :id",
               r=bump(db), id=issue["id"])
        _event(db, issue["id"], u["id"], "archived" if on else "unarchived")
    return True


def trash(db, team_id):
    return db.all(SELECT + " WHERE i.team_id = :t AND i.deleted_at IS NOT NULL ORDER BY i.deleted_at DESC", t=team_id)


# ================================================================ подзадачи и связи

def children(db, issue_id):
    return db.all(SELECT + " WHERE i.parent_id = :p AND i.deleted_at IS NULL ORDER BY s.sort, i.sort_order", p=issue_id)


RELATION_NAMES = {"blocks": ("Блокирует", "Заблокирована"), "related": ("Связана", "Связана"),
                  "duplicate": ("Дубликат", "Есть дубликат")}


def relations(db, issue_id):
    """Связи задачи с обеих сторон: [{id, kind, dir, name, issue}]."""
    rows = db.all("""SELECT r.id, r.kind, 'out' AS dir, r.to_id AS other FROM issue_relations r WHERE r.from_id = :i
                     UNION ALL
                     SELECT r.id, r.kind, 'in', r.from_id FROM issue_relations r WHERE r.to_id = :i""", i=issue_id)
    out = []
    for r in rows:
        o = get(db, r["other"])
        if o and not o["deleted_at"]:
            names = RELATION_NAMES[r["kind"]]
            out.append(dict(id=r["id"], kind=r["kind"], dir=r["dir"], name=names[0] if r["dir"] == "out" else names[1],
                            issue=o))
    return out


def add_relation(db, u, issue, kind, other):
    if kind not in RELATION_NAMES:
        raise Error("Неизвестная связь")
    if other["id"] == issue["id"]:
        raise Error("Задачу нельзя связать с самой собой")
    with db.tx():
        db.run("INSERT INTO issue_relations(kind, from_id, to_id, created_by) VALUES(:k, :a, :b, :u) "
               "ON CONFLICT DO NOTHING", k=kind, a=issue["id"], b=other["id"], u=u["id"])
        r = bump(db)
        db.run("UPDATE issues SET rev = :r WHERE id = ANY(:ids)", r=r, ids=[issue["id"], other["id"]])
        _event(db, issue["id"], u["id"], "relation", None, dict(kind=kind, id=other["id"], name=f"{ident(other)} {other['title']}"))


def remove_relation(db, u, issue, rel_id):
    with db.tx():
        r = db.one("SELECT * FROM issue_relations WHERE id = :id AND (from_id = :i OR to_id = :i)", id=rel_id, i=issue["id"])
        if not r:
            raise Error("Связь не найдена", 404)
        db.run("DELETE FROM issue_relations WHERE id = :id", id=rel_id)
        db.run("UPDATE issues SET rev = :r WHERE id = ANY(:ids)", r=bump(db), ids=[r["from_id"], r["to_id"]])
        other = get(db, r["to_id"] if r["from_id"] == issue["id"] else r["from_id"])
        _event(db, issue["id"], u["id"], "relation", dict(kind=r["kind"], id=other["id"],
                                                          name=f"{ident(other)} {other['title']}"), None)


# ================================================================ уборка

_last_housekeeping = [0.0]


def housekeeping(db, every=3600):
    """Раз в час: завершённые старше ARCHIVE_DAYS — в архив, корзина старше TRASH_DAYS — насовсем,
    брошенные загрузки файлов — удалить. Вызывается из API, планировщик не нужен."""
    if time.monotonic() - _last_housekeeping[0] < every:
        return
    _last_housekeeping[0] = time.monotonic()
    with db.tx():
        db.run("""UPDATE issues SET archived_at = now(), rev = nextval('rev_seq')
                  WHERE archived_at IS NULL AND deleted_at IS NULL
                    AND coalesce(completed_at, canceled_at) < now() - make_interval(days => :d)""", d=ARCHIVE_DAYS)
        db.run("UPDATE issues SET parent_id = NULL WHERE parent_id IN (SELECT id FROM issues "
               "WHERE deleted_at < now() - make_interval(days => :d))", d=TRASH_DAYS)
        db.run("DELETE FROM issues WHERE deleted_at < now() - make_interval(days => :d)", d=TRASH_DAYS)
        db.run("DELETE FROM files WHERE issue_id IS NULL AND comment_id IS NULL AND project_id IS NULL "
               "AND created_at < now() - interval '1 day'")


# ================================================================ для API

def _iso(v):
    return v.isoformat() if isinstance(v, (date, datetime)) else v


def public(row, people=None):
    """Задача для JSON: только нужное интерфейсу."""
    people = people or {}
    return dict(
        id=row["id"], ident=ident(row), team_id=row["team_id"], team_key=row["team_key"], number=row["number"],
        title=row["title"], state=dict(id=row["state_id"], name=row["state_name"], type=row["state_type"],
                                       color=row["state_color"]),
        priority=row["priority"], assignee=people.get(row["assignee_id"]) if row["assignee_id"] else None,
        assignee_id=row["assignee_id"], creator_id=row["creator_id"],
        requester=dict(id=row["requester_id"], name=row["requester_name"], dept=row["requester_dept"] or "",
                       pos=row["requester_pos"] or "", guid=row.get("requester_guid") or "",
                       phone=row.get("requester_phone") or "")
        if row["requester_id"] else None,
        project=dict(id=row["project_id"], name=row["project_name"]) if row["project_id"] else None,
        milestone=dict(id=row["milestone_id"], name=row["milestone_name"]) if row["milestone_id"] else None,
        parent_id=row["parent_id"], estimate=row["estimate"], due=_iso(row["due_date"]), labels=list(row["labels"] or []),
        comments=row["n_comments"], children=row["n_children"], children_done=row["n_children_done"],
        sort=row["sort_order"], created=_iso(row["created_at"]), updated=_iso(row["updated_at"]),
        completed=_iso(row["completed_at"]), canceled=_iso(row["canceled_at"]), archived=bool(row["archived_at"]),
        rev=row["rev"], ver=row["ver"], kind=row["kind"], percent=row.get("percent"), accepted=_iso(row.get("accepted_at")),
        offboard=bool(row.get("offboard")), onboard=bool(row.get("onboard")), onboard_fio=row.get("onboard_fio") or "",
        transfer=bool(row.get("transfer")), transfer_to=row.get("transfer_to") or "",
        sla=sla.public(row),
        **(request_part(row) if row["kind"] == "request" else {}))


def request_part(row):
    """Поля заявки для JSON."""
    def ref(i, n):
        return dict(id=i, name=n or "") if i else None
    return dict(pc=ref(row["pc_id"], row["pc_label"]), item=ref(row["item_id"], row["item_label"]),
                equipment=ref(row["equipment_id"], row["equipment_name"]), program=ref(row["program_id"], row["program_name"]),
                problem=ref(row["problem_id"], row["problem_name"]), repair=row["repair_open"],
                login=row["requester_login"] or "")


def public_many(rows):
    people = host.users([r["assignee_id"] for r in rows])
    return [public(r, people) for r in rows]
