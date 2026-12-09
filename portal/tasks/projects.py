"""Проекты учреждения: руководитель, участники, группы, сроки (полоса на roadmap), этапы, обновления статуса, прогресс.

Прогресс этапа: выполнен — 100 %; отмечен вручную («Отметить прогресс») — последняя отметка; иначе — завершённые
задачи этапа / все без отменённых. Прогресс проекта: есть этапы — среднее по этапам, нет — по задачам проекта.
«Здоровье» — из последнего обновления статуса.
"""
from datetime import date

from . import COLORS, HEALTH, PROJECT_STATUS, Error, bump, host, inbox, is_admin

MAX_NAME = 200
NOW = object()  # «поставить now()» в UPDATE


def _date(v, what):
    if v in (None, ""):
        return None
    try:
        return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])
    except ValueError:
        raise Error(f"{what} — дата в виде ГГГГ-ММ-ДД")


def can_edit(db, u, project):
    """Править проект, его сроки и этапы, писать обновления: руководитель, участники (и люди групп проекта), автор,
    администратор."""
    if is_admin(u) or u["id"] in (project["lead_id"], project["created_by"]):
        return True
    return u["id"] in people(project)


def people(project):
    """Кто в проекте: руководитель, участники и участники групп проекта (подключены группой)."""
    return sorted(({project["lead_id"]} - {None}) | set(project.get("members") or []) | set(project.get("team_people") or []))


def progress(db, project_ids, by="project_id"):
    """{id: {total, done, started}} — по проектам (by=project_id) или этапам (by=milestone_id)."""
    if not project_ids:
        return {}
    rows = db.all(f"""SELECT i.{by} AS k, count(*) FILTER (WHERE s.type <> 'canceled') AS total,
                             count(*) FILTER (WHERE s.type = 'completed') AS done,
                             count(*) FILTER (WHERE s.type = 'started') AS started,
                             coalesce(sum(CASE WHEN s.type = 'completed' THEN 100 ELSE coalesce(i.percent, 0) END)
                                      FILTER (WHERE s.type <> 'canceled'), 0) AS pct_sum
                      FROM issues i JOIN states s ON s.id = i.state_id
                      WHERE i.deleted_at IS NULL AND i.{by} = ANY(:ids) GROUP BY i.{by}""", ids=list(project_ids))
    # avg — средний процент задач: выполненная — 100, остальные — сколько отметил исполнитель
    return {r["k"]: dict(total=r["total"], done=r["done"], started=r["started"],
                         avg=round(r["pct_sum"] / r["total"]) if r["total"] else 0) for r in rows}


def health(db, project_ids):
    if not project_ids:
        return {}
    rows = db.all("SELECT DISTINCT ON (project_id) project_id, health, created_at FROM project_updates "
                  "WHERE project_id = ANY(:ids) ORDER BY project_id, id DESC", ids=list(project_ids))
    return {r["project_id"]: r for r in rows}


def listing(db, org_id, status=None, team_id=None, archived=False):
    where, p = ["p.org_id = :o"], dict(o=org_id)
    if not archived:
        where.append("p.archived_at IS NULL")
    if status == "active":
        where.append("p.status IN ('planned', 'started', 'paused')")
    elif status in PROJECT_STATUS:
        where.append("p.status = :st")
        p["st"] = status
    if team_id:
        where.append("EXISTS (SELECT 1 FROM project_teams pt WHERE pt.project_id = p.id AND pt.team_id = :t)")
        p["t"] = team_id
    rows = db.all("SELECT p.*, ARRAY(SELECT team_id FROM project_teams pt WHERE pt.project_id = p.id) AS teams, "
                  "ARRAY(SELECT user_id FROM project_members pm WHERE pm.project_id = p.id) AS members, "
                  "ARRAY(SELECT DISTINCT tm.user_id FROM team_members tm JOIN project_teams pt ON pt.team_id = tm.team_id WHERE pt.project_id = p.id) AS team_people "
                  f"FROM projects p WHERE {' AND '.join(where)} "
                  "ORDER BY CASE p.status WHEN 'started' THEN 0 WHEN 'planned' THEN 1 WHEN 'paused' THEN 2 "
                  "WHEN 'backlog' THEN 3 ELSE 4 END, p.target_date NULLS LAST, p.sort, p.name", **p)
    ids = [r["id"] for r in rows]
    prog, hl = progress(db, ids), health(db, ids)
    for r in rows:
        r["progress"] = prog.get(r["id"], dict(total=0, done=0, started=0))
        r["health"] = hl.get(r["id"])
    _with_pct(db, rows)
    return rows


def _task_pct(pr):
    """По задачам: средний процент (выполненные — 100, прочие — отмеченный исполнителем)."""
    return pr.get("avg", round(100 * pr["done"] / pr["total"]) if pr["total"] else 0) if pr["total"] else 0


def _with_pct(db, projects):
    """progress.pct проекта: есть этапы — среднее их процентов (by='этапы'), нет — по задачам (by='задачи')."""
    by = {}
    for m in milestones(db, [p["id"] for p in projects]):
        by.setdefault(m["project_id"], []).append(m["progress"]["pct"])
    for p in projects:
        ms = by.get(p["id"])
        p["progress"]["pct"] = round(sum(ms) / len(ms)) if ms else _task_pct(p["progress"])
        p["progress"]["by"] = "этапы" if ms else "задачи"
        p["progress"]["ms_total"] = len(ms or [])
        p["progress"]["ms_done"] = sum(1 for x in ms or [] if x >= 100)


def get(db, pid):
    p = db.one("SELECT p.*, ARRAY(SELECT team_id FROM project_teams pt WHERE pt.project_id = p.id) AS teams, "
               "ARRAY(SELECT user_id FROM project_members pm WHERE pm.project_id = p.id) AS members, "
               "ARRAY(SELECT DISTINCT tm.user_id FROM team_members tm JOIN project_teams pt ON pt.team_id = tm.team_id WHERE pt.project_id = p.id) AS team_people "
               "FROM projects p WHERE p.id = :id", id=pid)
    if p:
        p["progress"] = progress(db, [pid]).get(pid, dict(total=0, done=0, started=0))
        p["health"] = health(db, [pid]).get(pid)
        _with_pct(db, [p])
    return p


def _clean(db, org_id, data, current=None):
    out = {}
    if "name" in data or not current:
        name = " ".join(str(data.get("name") or "").split())[:MAX_NAME]
        if not name:
            raise Error("Введите название проекта")
        out["name"] = name
    if "descr" in data:
        out["descr"] = str(data.get("descr") or "")[:50_000]
    if "status" in data:
        if data["status"] not in PROJECT_STATUS:
            raise Error("Неизвестный статус проекта")
        out["status"] = data["status"]
    if "color" in data:
        try:
            out["color"] = max(0, min(COLORS - 1, int(data["color"])))
        except (TypeError, ValueError):
            out["color"] = 0
    if "lead_id" in data:
        lead = data.get("lead_id")
        if lead in (None, ""):
            out["lead_id"] = None
        else:
            if int(lead) not in {s["id"] for s in host.staff()}:
                raise Error("Руководитель — сотрудник, кому открыт «TO DO»")
            out["lead_id"] = int(lead)
    for k, what in (("start_date", "Начало"), ("target_date", "Срок")):
        if k in data:
            out[k] = _date(data.get(k), what)
    s = out.get("start_date", current["start_date"] if current else None)
    t = out.get("target_date", current["target_date"] if current else None)
    if s and t and t < s:
        raise Error("Срок проекта раньше его начала")
    return out


def _set_links(db, pid, org_id, data):
    if "teams" in data:
        ids = {int(x) for x in data.get("teams") or []}
        ok = {r["id"] for r in db.all("SELECT id FROM teams WHERE id = ANY(:i) AND org_id = :o", i=list(ids) or [0], o=org_id)}
        db.run("DELETE FROM project_teams WHERE project_id = :p", p=pid)
        for t in ok:
            db.run("INSERT INTO project_teams(project_id, team_id) VALUES(:p, :t)", p=pid, t=t)
    if "members" in data:
        staff = {s["id"] for s in host.staff()}
        ids = {int(x) for x in data.get("members") or []} & staff
        db.run("DELETE FROM project_members WHERE project_id = :p", p=pid)
        for uid in ids:
            db.run("INSERT INTO project_members(project_id, user_id) VALUES(:p, :u)", p=pid, u=uid)


def create(db, u, org_id, data):
    vals = _clean(db, org_id, data)
    vals.setdefault("status", "planned")
    with db.tx():
        vals["rev"] = bump(db)
        cols = ", ".join(vals)
        pid = db.insert(f"INSERT INTO projects(org_id, created_by, {cols}) VALUES(:org, :me, "
                        + ", ".join(f":{k}" for k in vals) + ") RETURNING id", org=org_id, me=u["id"], **vals)
        _set_links(db, pid, org_id, data)
    return pid


def update(db, u, project, data):
    vals = _clean(db, project["org_id"], data, project)
    with db.tx():
        vals["rev"] = bump(db)
        if vals.get("status") == "completed" and project["status"] != "completed":
            vals["completed_at"] = NOW
        elif "status" in vals and vals["status"] != "completed":
            vals["completed_at"] = None
        sets = ", ".join(f"{k} = now()" if v is NOW else f"{k} = :{k}" for k, v in vals.items())
        db.run(f"UPDATE projects SET {sets}, updated_at = now() WHERE id = :id", id=project["id"],
               **{k: v for k, v in vals.items() if v is not NOW})
        _set_links(db, project["id"], project["org_id"], data)
        if "archived" in data:
            db.run("UPDATE projects SET archived_at = CASE WHEN :a THEN now() END WHERE id = :id",
                   a=bool(data["archived"]), id=project["id"])


def delete(db, project):
    """Удалить проект: задачи остаются, просто без проекта."""
    with db.tx():
        r = bump(db)
        db.run("UPDATE issues SET project_id = NULL, milestone_id = NULL, rev = :r WHERE project_id = :p", r=r, p=project["id"])
        db.run("DELETE FROM projects WHERE id = :p", p=project["id"])


# ---------------------------------------------------------------- этапы

def milestones(db, project_ids):
    if not project_ids:
        return []
    rows = db.all("SELECT * FROM milestones WHERE project_id = ANY(:p) ORDER BY project_id, target_date NULLS LAST, sort, id",
                  p=list(project_ids))
    prog = progress(db, [m["id"] for m in rows], by="milestone_id")
    for m in rows:
        pr = prog.get(m["id"], dict(total=0, done=0, started=0))
        if m["done_at"]:
            pr.update(pct=100, by="выполнен")
        elif m["percent"] is not None:
            pr.update(pct=m["percent"], by="вручную")
        else:
            pr.update(pct=_task_pct(pr), by="задачи")
        m["progress"] = pr
    return rows


def milestone_notes(db, mids):
    """{id этапа: [отметки, новые сверху]} — история: что сделано и какой стал процент."""
    out = {}
    if mids:
        for r in db.all("SELECT * FROM milestone_notes WHERE milestone_id = ANY(:m) ORDER BY id DESC", m=list(mids)):
            out.setdefault(r["milestone_id"], []).append(r)
    return out


def _ms(db, project, mid):
    m = db.one("SELECT * FROM milestones WHERE id = :m AND project_id = :p", m=mid, p=project["id"])
    if not m:
        raise Error("Этап не найден", 404)
    return m


def milestone_progress(db, u, project, mid, percent, body):
    """«Отметить прогресс»: что сделано и (по желанию) новый процент. 100 % — этап выполнен."""
    _ms(db, project, mid)
    body = (body or "").strip()[:5000]
    pct = None
    if str(percent or "").strip() != "":
        try:
            pct = max(0, min(100, int(float(str(percent).replace(",", ".").replace("%", "")))))
        except ValueError:
            raise Error("Процент — число от 0 до 100")
    if pct is None and not body:
        raise Error("Напишите, что сделано, или укажите процент")
    with db.tx():
        db.run("INSERT INTO milestone_notes(milestone_id, author_id, percent, kind, body) VALUES(:m, :a, :p, :k, :b)",
               m=mid, a=u["id"], p=pct, k="done" if pct == 100 else "progress", b=body)
        if pct is not None:
            db.run("UPDATE milestones SET percent = CAST(:p AS smallint), "
                   "done_at = CASE WHEN CAST(:p AS smallint) = 100 THEN coalesce(done_at, now()) END "
                   "WHERE id = :m", p=pct, m=mid)
        db.run("UPDATE projects SET rev = :r, updated_at = now() WHERE id = :p", r=bump(db), p=project["id"])


def milestone_done(db, u, project, mid, done=True, body=""):
    """Этап выполнен (100 %) или «Вернуть в работу» — тогда процент — последняя отметка меньше 100 или по задачам."""
    _ms(db, project, mid)
    with db.tx():
        if done:
            db.run("UPDATE milestones SET done_at = now(), percent = 100 WHERE id = :m", m=mid)
        else:
            last = db.value("SELECT percent FROM milestone_notes WHERE milestone_id = :m AND percent < 100 "
                            "ORDER BY id DESC LIMIT 1", m=mid)
            db.run("UPDATE milestones SET done_at = NULL, percent = CAST(:p AS smallint) WHERE id = :m", p=last, m=mid)
        db.run("INSERT INTO milestone_notes(milestone_id, author_id, percent, kind, body) VALUES(:m, :a, :p, :k, :b)",
               m=mid, a=u["id"], p=100 if done else None, k="done" if done else "reopen", b=(body or "").strip()[:5000])
        db.run("UPDATE projects SET rev = :r, updated_at = now() WHERE id = :p", r=bump(db), p=project["id"])


def save_milestone(db, project, name, target_date=None, descr="", mid=None):
    name = " ".join((name or "").split())[:MAX_NAME]
    if not name:
        raise Error("Введите название этапа")
    d = _date(target_date, "Срок этапа")
    with db.tx():
        db.run("UPDATE projects SET rev = :r WHERE id = :p", r=bump(db), p=project["id"])
        if mid:
            n = db.run("UPDATE milestones SET name = :n, target_date = :d, descr = :ds WHERE id = :id AND project_id = :p",
                       n=name, d=d, ds=descr or "", id=mid, p=project["id"])
            if not n:
                raise Error("Этап не найден", 404)
            return mid
        return db.insert("INSERT INTO milestones(project_id, name, target_date, descr, sort) VALUES(:p, :n, :d, :ds, "
                         "coalesce((SELECT max(sort) + 1 FROM milestones WHERE project_id = :p), 0)) RETURNING id",
                         p=project["id"], n=name, d=d, ds=descr or "")


def delete_milestone(db, project, mid):
    with db.tx():
        r = bump(db)
        db.run("UPDATE issues SET milestone_id = NULL, rev = :r WHERE milestone_id = :m", r=r, m=mid)
        db.run("DELETE FROM milestones WHERE id = :m AND project_id = :p", m=mid, p=project["id"])
        db.run("UPDATE projects SET rev = :r WHERE id = :p", r=r, p=project["id"])


# ---------------------------------------------------------------- обновления статуса

def updates(db, pid, limit=50):
    return db.all("SELECT * FROM project_updates WHERE project_id = :p ORDER BY id DESC LIMIT :n", p=pid, n=limit)


def add_update(db, u, project, health_code, body):
    if health_code not in HEALTH:
        raise Error("Выберите: идёт по плану, есть риск или отстаёт")
    body = (body or "").strip()[:20_000]
    with db.tx():
        uid = db.insert("INSERT INTO project_updates(project_id, author_id, health, body) VALUES(:p, :a, :h, :b) RETURNING id",
                        p=project["id"], a=u["id"], h=health_code, b=body)
        db.run("UPDATE projects SET rev = :r, updated_at = now() WHERE id = :p", r=bump(db), p=project["id"])
        inbox.notify(db, people(project), "project_update", u["id"], project_id=project["id"])
    return uid


def roadmap(db, org_id, team_id=None):
    """Проекты с датами (и без — отдельно), этапы, прогресс, «здоровье» — для таймлайна."""
    rows = [r for r in listing(db, org_id, team_id=team_id) if r["status"] != "canceled"]
    ms = milestones(db, [r["id"] for r in rows])
    by_project = {}
    for m in ms:
        by_project.setdefault(m["project_id"], []).append(m)
    for r in rows:
        r["milestones"] = by_project.get(r["id"], [])
    return rows
