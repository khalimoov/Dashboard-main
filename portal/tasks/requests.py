"""Заявки пользователей: справочники (оборудование, программы, виды проблем), учёт техники для отдельного запуска,
сводка за период и экспорт с настройкой.

Сама заявка — задача с kind = 'request' (issues.py): те же статусы группы, исполнитель, метки, комментарии,
история, доска и входящие. Здесь — то, что есть только у заявок.
"""
import csv
import io
import json
from datetime import date, datetime, timedelta

from . import Error, bump, host
from . import issues as iss

DIR_TABLES = {"equipment": "Оборудование", "programs": "Программы", "problems": "Виды проблем"}


# ================================================================ справочники

def dirs(db, all_rows=False):
    """{equipment: [{id, name, sort, archived[, used]}], programs: […], problems: […]} — для формы;
    all_rows — для настроек: и убранные из выбора, и сколько заявок с этим значением."""
    out = {}
    for table, col in (("equipment", "equipment_id"), ("programs", "program_id"), ("problems", "problem_id")):
        used = f", (SELECT count(*) FROM issues i WHERE i.{col} = d.id) AS used" if all_rows else ""
        extra = ", d.program_ids, d.problem_ids" if table == "equipment" else ""  # что предлагать после него
        rows = db.all(f"""SELECT d.id, d.name, d.sort, d.archived_at IS NOT NULL AS archived{used}{extra}
                          FROM {table} d {'' if all_rows else 'WHERE d.archived_at IS NULL'}
                          ORDER BY d.archived_at IS NOT NULL, d.sort, lower(d.name)""")
        out[table] = [dict(r) for r in rows]
    return out


def save_choices(db, form):
    """«Что предлагать»: у каждого оборудования — какие программы и виды проблем показывает форма заявки.
    Поля формы: prog_all_<id> / prob_all_<id> = 1 — «все» (NULL), иначе отмеченные prog_<id> / prob_<id>. -> сколько изменено"""
    n = 0
    with db.tx():
        for e in db.all("SELECT id, program_ids, problem_ids FROM equipment"):
            vals = {}
            for key, col in (("prog", "program_ids"), ("prob", "problem_ids")):
                if form.get(f"{key}_all_{e['id']}"):
                    vals[col] = None
                else:
                    vals[col] = sorted({int(x) for x in form.getlist(f"{key}_{e['id']}") if str(x).isdigit()})
            old = {c: (sorted(e[c]) if e[c] is not None else None) for c in ("program_ids", "problem_ids")}
            if vals != old:
                db.run("UPDATE equipment SET program_ids = CAST(:p AS bigint[]), problem_ids = CAST(:q AS bigint[]) WHERE id = :id",
                       p=vals["program_ids"], q=vals["problem_ids"], id=e["id"])
                n += 1
        if n:
            bump(db)
    return n


def equipment_map(db):
    """{asset_id: equipment_id} — сопоставление категорий и типов «Athena» с оборудованием заявок."""
    return {r["asset_id"]: r["equipment_id"] for r in db.all("SELECT asset_id, equipment_id FROM equipment_map")}


def save_equipment_map(db, kinds, form):
    """Сохранить выбор из настроек: поле map_<asset_id> = id оборудования или пусто (по началу названия)."""
    known = {k["id"]: k["kind"] for k in kinds}
    ids = {r["id"] for r in db.all("SELECT id FROM equipment")}
    n = 0
    with db.tx():
        for aid, kind in known.items():
            key = "map_" + aid
            if key not in form:
                continue
            v = form.get(key) or ""
            if v.isdigit() and int(v) in ids:
                n += db.run("INSERT INTO equipment_map(asset_id, kind, equipment_id) VALUES(:a, :k, :e) "
                            "ON CONFLICT (asset_id) DO UPDATE SET equipment_id = excluded.equipment_id "
                            "WHERE equipment_map.equipment_id <> excluded.equipment_id", a=aid, k=kind, e=int(v)) or 0
            else:
                n += db.run("DELETE FROM equipment_map WHERE asset_id = :a", a=aid) or 0
    return n


def save_dir(db, table, did, name, sort=None):
    if table not in DIR_TABLES:
        raise Error("Нет такого справочника")
    name = " ".join(str(name or "").split())[:100]
    if not name:
        raise Error("Введите название")
    if db.value(f"SELECT 1 FROM {table} WHERE lower(name) = lower(:n) AND id IS DISTINCT FROM CAST(:id AS bigint)",
                n=name, id=did or None):
        raise Error(f"«{name}» уже есть в справочнике")
    with db.tx():
        if did:
            db.run(f"UPDATE {table} SET name = :n, sort = coalesce(CAST(:s AS integer), sort) WHERE id = :id",
                   n=name, s=sort, id=int(did))
            db.run(f"UPDATE issues SET rev = :r WHERE {_col(table)} = :id", r=bump(db), id=int(did))
            return int(did)
        return db.insert(f"INSERT INTO {table}(name, sort) VALUES(:n, coalesce(CAST(:s AS integer), "
                         f"(SELECT coalesce(max(sort) + 1, 0) FROM {table} WHERE sort < 99))) RETURNING id", n=name, s=sort)


def _col(table):
    return {"equipment": "equipment_id", "programs": "program_id", "problems": "problem_id"}[table]


def archive_dir(db, table, did, on=True):
    """Убрать из выбора (в старых заявках остаётся) или вернуть. Неиспользованное значение удаляется совсем."""
    if table not in DIR_TABLES:
        raise Error("Нет такого справочника")
    with db.tx():
        if on and not db.value(f"SELECT 1 FROM issues WHERE {_col(table)} = :id", id=int(did)) and not (
                table == "equipment" and db.value("SELECT 1 FROM devices WHERE equipment_id = :id", id=int(did))):
            db.run(f"DELETE FROM {table} WHERE id = :id", id=int(did))
            return "deleted"
        db.run(f"UPDATE {table} SET archived_at = {'now()' if on else 'NULL'} WHERE id = :id", id=int(did))
    return "archived" if on else "restored"


# ================================================================ техника (отдельный запуск; в портале — «Athena»)

def devices_list(db, org_id, q="", limit=500):
    return host.devices(org_id, q, limit=limit) if q else [
        host._device(r) for r in db.all(host.DEVICE_SQL + " WHERE d.org_id = :o AND d.active ORDER BY e.sort, d.inv LIMIT :n",
                                        o=org_id, n=limit)]


def save_device(db, org_id, did, data):
    inv = " ".join(str(data.get("inv") or "").split())[:50]
    name = " ".join(str(data.get("name") or "").split())[:200]
    if not inv and not name:
        raise Error("Введите инвентарный номер или модель")
    eq = iss._int_or_none(data.get("equipment_id"), "оборудование")
    if not eq:
        raise Error("Выберите тип оборудования")
    owner = iss._int_or_none(data.get("owner_id"), "за кем числится")
    if not owner and str(data.get("owner_login") or "").strip():
        owner = db.value("SELECT id FROM core.employees WHERE org_id = :o AND lower(login) = lower(:l)", o=org_id,
                         l=str(data["owner_login"]).strip())
        if not owner:
            raise Error(f"Учётной записи {data['owner_login']} нет в списке сотрудников")
    if owner and not db.value("SELECT 1 FROM core.employees WHERE id = :id AND org_id = :o", id=owner, o=org_id):
        raise Error("Сотрудник не найден в этом учреждении")
    if inv and db.value("SELECT 1 FROM devices WHERE org_id = :o AND lower(inv) = lower(:inv) AND active "
                        "AND id IS DISTINCT FROM :id", o=org_id, inv=inv, id=did or None):
        raise Error(f"Инвентарный номер {inv} уже есть в учёте")
    vals = dict(inv=inv, name=name, eq=eq, owner=owner, ip=str(data.get("ip") or "").strip()[:50],
                place=" ".join(str(data.get("place") or "").split())[:100])
    with db.tx():
        if did:
            db.run("UPDATE devices SET inv = :inv, name = :name, equipment_id = :eq, owner_id = :owner, ip = :ip, "
                   "place = :place, updated_at = now() WHERE id = :id AND org_id = :o", id=did, o=org_id, **vals)
            return did
        return db.value("INSERT INTO devices(org_id, inv, name, equipment_id, owner_id, ip, place) "
                        "VALUES(:o, :inv, :name, :eq, :owner, :ip, :place) RETURNING id", o=org_id, **vals)


def delete_device(db, org_id, did):
    """Убрать из учёта. В старых заявках остаётся подпись (pc_label / item_label)."""
    db.run("UPDATE devices SET active = false, updated_at = now() WHERE id = :id AND org_id = :o", id=did, o=org_id)


def import_devices(db, org_id, text):
    """CSV (; или ,): инв. номер; модель; тип оборудования; логин или Ф.И.О. владельца; IP; кабинет.
    Первая строка — заголовок, если в ней нет цифр. Тот же инв. номер — обновляется. -> (добавлено, обновлено, пропущено)"""
    sample = text[:2000]
    rows = list(csv.reader(io.StringIO(text), delimiter=";" if sample.count(";") >= sample.count(",") else ","))
    if rows and not any(ch.isdigit() for ch in "".join(rows[0])):
        rows = rows[1:]
    eq = {r["name"].lower(): r["id"] for r in db.all("SELECT id, name FROM equipment")}
    added = updated = skipped = 0
    with db.tx():
        for r in rows:
            r = [c.strip() for c in r] + [""] * 6
            inv, name, typ, owner, ip, place = r[:6]
            if not (inv or name):
                continue
            eid = eq.get(typ.lower())
            if not eid and typ:
                eid = db.insert("INSERT INTO equipment(name, sort) VALUES(:n, 50) RETURNING id", n=typ[:100])
                eq[typ.lower()] = eid
            if not eid:
                skipped += 1
                continue
            pid = db.value("SELECT id FROM core.employees WHERE org_id = :o AND (lower(login) = lower(:x) OR lower(name) = lower(:x)) "
                           "ORDER BY active DESC LIMIT 1", o=org_id, x=owner) if owner else None
            cur = db.value("SELECT id FROM devices WHERE org_id = :o AND lower(inv) = lower(:inv) AND active",
                           o=org_id, inv=inv) if inv else None
            save_device(db, org_id, cur, dict(inv=inv, name=name, equipment_id=eid, owner_id=pid, ip=ip, place=place))
            if cur:
                updated += 1
            else:
                added += 1
    return added, updated, skipped


# ================================================================ сводка

def period(f):
    """Период сводки и экспорта: from/to из запроса или быстрый выбор p = today|week|month|quarter|year|30d."""
    today = date.today()
    d1, d2 = iss._day(f.get("from")), iss._day(f.get("to"))
    p = f.get("p") or ("" if d1 or d2 else "month")
    if p == "today":
        d1 = d2 = today
    elif p == "week":
        d1, d2 = today - timedelta(days=today.weekday()), today
    elif p == "month":
        d1, d2 = today.replace(day=1), today
    elif p == "quarter":
        d1, d2 = date(today.year, (today.month - 1) // 3 * 3 + 1, 1), today
    elif p == "year":
        d1, d2 = date(today.year, 1, 1), today
    elif p == "30d":
        d1, d2 = today - timedelta(days=29), today
    d1 = d1 or (d2 or today) - timedelta(days=29)
    d2 = d2 or today
    if d2 < d1:
        d1, d2 = d2, d1
    if (d2 - d1).days > 3660:
        raise Error("Период — не больше 10 лет")
    return d1, d2, p


def summary(db, team_ids, f):
    """Сводка заявок, созданных в период: итоги и разрезы — группы, виды проблем, оборудование, программы,
    подразделения, исполнители, статусы; по дням (или неделям / месяцам) — поступило и выполнено."""
    d1, d2, p = period(f)
    base = dict(teams=list(team_ids) or [0], d1=d1, d2=d2)
    cond = """i.kind = 'request' AND i.deleted_at IS NULL AND i.team_id = ANY(:teams)
              AND i.created_at >= CAST(:d1 AS date) AND i.created_at < CAST(:d2 AS date) + 1"""
    extra, xp = [], {}
    for key, col in (("team", "team_id"), ("equipment", "equipment_id"), ("problem", "problem_id"),
                     ("program", "program_id")):
        if iss._ints(f.get(key)):
            extra.append(f"i.{col} = ANY(:x_{key})")
            xp["x_" + key] = iss._ints(f[key])
    if iss._texts(f.get("dept")):
        extra.append("p.department = ANY(:x_dept)")
        xp["x_dept"] = iss._texts(f["dept"])
    cond += "".join(" AND " + e for e in extra)
    base.update(xp)
    frm = """FROM issues i JOIN states s ON s.id = i.state_id LEFT JOIN core.employees p ON p.id = i.requester_id"""
    tot = db.one(f"""SELECT count(*) AS total,
                            count(*) FILTER (WHERE s.type NOT IN ('completed', 'canceled')) AS open,
                            count(*) FILTER (WHERE s.type = 'completed') AS done,
                            count(*) FILTER (WHERE s.type = 'canceled') AS canceled,
                            count(*) FILTER (WHERE i.assignee_id IS NULL AND s.type NOT IN ('completed', 'canceled'))
                                AS unassigned,
                            count(*) FILTER (WHERE i.sla_due_at IS NOT NULL AND s.type = 'completed') AS sla_done,
                            count(*) FILTER (WHERE i.sla_due_at IS NOT NULL AND s.type = 'completed'
                                             AND i.completed_at <= i.sla_due_at) AS sla_met,
                            count(*) FILTER (WHERE i.sla_due_at IS NOT NULL AND s.type NOT IN ('completed', 'canceled')
                                             AND i.sla_due_at < coalesce(i.sla_paused_at, now())) AS sla_over,
                            round(CAST(avg(extract(epoch FROM i.completed_at - i.created_at) / 3600)
                                  FILTER (WHERE s.type = 'completed') AS numeric), 1) AS avg_hours,
                            round(CAST(percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM
                                  i.completed_at - i.created_at) / 3600) FILTER (WHERE s.type = 'completed')
                                  AS numeric), 1) AS median_hours
                     {frm} WHERE {cond}""", **base)

    def by(label_sql, join="", key_sql=None, limit=50):
        rows = db.all(f"""SELECT {key_sql or label_sql} AS key, {label_sql} AS name, count(*) AS n,
                                 count(*) FILTER (WHERE s.type NOT IN ('completed', 'canceled')) AS open,
                                 count(*) FILTER (WHERE s.type = 'completed') AS done
                          {frm} {join} WHERE {cond}
                          GROUP BY 1, 2 ORDER BY n DESC, name LIMIT {int(limit)}""", **base)
        return [dict(key=r["key"], name=r["name"] or "—", n=r["n"], open=r["open"], done=r["done"]) for r in rows]

    out = dict(
        period={"from": d1.isoformat(), "to": d2.isoformat(), "p": p},
        totals={k: float(v) if v is not None and not isinstance(v, int) else v for k, v in tot.items()},
        teams=by("t.name", "JOIN teams t ON t.id = i.team_id", "t.id"),
        problems=by("pb.name", "LEFT JOIN problems pb ON pb.id = i.problem_id", "i.problem_id"),
        equipment=by("eq.name", "LEFT JOIN equipment eq ON eq.id = i.equipment_id", "i.equipment_id"),
        programs=by("coalesce(pg.name, 'Без программы')", "LEFT JOIN programs pg ON pg.id = i.program_id", "i.program_id"),
        depts=by("nullif(p.department, '')", key_sql="nullif(p.department, '')", limit=30),
        states=by("s.name", key_sql="s.type"),
    )
    staff = {s["id"]: s for s in host.staff()}
    asg = db.all(f"""SELECT i.assignee_id AS key, count(*) AS n,
                            count(*) FILTER (WHERE s.type NOT IN ('completed', 'canceled')) AS open,
                            count(*) FILTER (WHERE s.type = 'completed') AS done
                     {frm} WHERE {cond} GROUP BY 1 ORDER BY n DESC""", **base)
    users = host.users([r["key"] for r in asg])
    out["assignees"] = [dict(key=r["key"], name=(users.get(r["key"]) or staff.get(r["key"]) or {}).get("name") or
                             ("Без исполнителя" if not r["key"] else "?"), n=r["n"], open=r["open"], done=r["done"])
                        for r in asg]
    # ряд по времени: дни (до 62 дней), недели (до ~1 года), месяцы
    days = (d2 - d1).days + 1
    step = "day" if days <= 62 else "week" if days <= 370 else "month"
    series = db.all(f"""WITH b AS (SELECT generate_series(date_trunc(:st, CAST(:d1 AS timestamp)), CAST(:d2 AS timestamp),
                                                       CAST('1 ' || :st AS interval)) AS b)
                        SELECT CAST(b.b AS date) AS d,
                               (SELECT count(*) {frm} WHERE {cond} AND CAST(date_trunc(:st, i.created_at) AS timestamp) = b.b) AS created,
                               (SELECT count(*) FROM issues i JOIN states s ON s.id = i.state_id
                                  LEFT JOIN core.employees p ON p.id = i.requester_id
                                WHERE i.kind = 'request' AND i.deleted_at IS NULL AND i.team_id = ANY(:teams)
                                  {''.join(' AND ' + e for e in extra)}
                                  AND s.type = 'completed' AND CAST(date_trunc(:st, i.completed_at) AS timestamp) = b.b) AS done
                        FROM b ORDER BY b.b""", st=step, **base)
    out["series"] = dict(step=step, rows=[dict(d=r["d"].isoformat(), created=r["created"], done=r["done"]) for r in series])
    return out


# ================================================================ экспорт

def _dt(v):
    return v.astimezone().replace(tzinfo=None) if isinstance(v, datetime) and v.tzinfo else v


def _hours(a, b):
    return round((b - a).total_seconds() / 3600, 1) if a and b else None


# столбец: (ключ, заголовок, значение из строки задачи + словарь людей)
COLUMNS = [
    ("ident", "Номер", lambda r, u: iss.ident(r)),
    ("created", "Создана", lambda r, u: _dt(r["created_at"])),
    ("team", "Группа", lambda r, u: r["team_name"]),
    ("state", "Статус", lambda r, u: r["state_name"]),
    ("login", "Учётная запись", lambda r, u: r["requester_login"] or ""),
    ("requester", "Сотрудник", lambda r, u: r["requester_name"] or ""),
    ("dept", "Подразделение", lambda r, u: r["requester_dept"] or ""),
    ("position", "Должность", lambda r, u: r["requester_pos"] or ""),
    ("pc", "ПК", lambda r, u: r["pc_label"] or ""),
    ("equipment", "Оборудование", lambda r, u: r["equipment_name"] or ""),
    ("item", "Инв. номер / единица", lambda r, u: r["item_label"] or ""),
    ("program", "Программа", lambda r, u: r["program_name"] or ""),
    ("problem", "Вид проблемы", lambda r, u: r["problem_name"] or ""),
    ("title", "Название", lambda r, u: r["title"]),
    ("descr", "Доп. информация", lambda r, u: r["descr"] or ""),
    ("assignee", "Исполнитель", lambda r, u: (u.get(r["assignee_id"]) or {}).get("name", "") if r["assignee_id"] else ""),
    ("priority", "Приоритет", lambda r, u: iss.PRIORITY.get(r["priority"], "")),
    ("completed", "Выполнена", lambda r, u: _dt(r["completed_at"])),
    ("hours", "Часов до выполнения", lambda r, u: _hours(r["created_at"], r["completed_at"])),
    ("creator", "Принял(а)", lambda r, u: (u.get(r["creator_id"]) or {}).get("name", "")),
    ("repair", "В ремонте", lambda r, u: bool(r["repair_open"])),
    ("archived", "В архиве", lambda r, u: bool(r["archived_at"])),
]
COLUMN = {c[0]: c for c in COLUMNS}
DEFAULT_COLUMNS = ["ident", "created", "requester", "dept", "pc", "equipment", "program", "problem", "title",
                   "assignee", "state", "completed"]


def export_filters(f):
    """Фильтры экспорта из запроса: период + списки (несколько значений через запятую, подразделения — через |)."""
    d1, d2, p = period(f)
    out = {"kind": "request", "from": d1.isoformat(), "to": d2.isoformat(), "p": p, "order": "created"}
    for key in ("team", "equipment", "program", "problem", "requester", "assignee", "state"):
        if iss._ints(f.get(key)):
            out[key] = ",".join(str(i) for i in iss._ints(f[key]))
    for key in ("assignee", "program"):
        if f.get(key) == "none":
            out[key] = "none"
    if iss._texts(f.get("dept")):
        out["dept"] = "|".join(iss._texts(f["dept"]))
    if f.get("view") in ("open", "done"):
        out["view"] = f["view"]
    if f.get("archived") in ("1", "only"):
        out["archived"] = f["archived"]
    return out


def columns_of(v):
    cols = [c for c in (v if isinstance(v, list) else str(v or "").split(",")) if c in COLUMN]
    return cols or list(DEFAULT_COLUMNS)


def export_rows(db, team_ids, f, cols, limit=50_000):
    """-> (заголовок, строки, отобранные задачи)."""
    rows = iss.query(db, team_ids, None, f, limit=limit)
    people = host.users([r["assignee_id"] for r in rows] + [r["creator_id"] for r in rows])
    people["_labels"] = {r["id"]: r["name"] for r in db.all("SELECT id, name FROM labels")}
    header = [COLUMN[c][1] for c in cols]
    return header, [[COLUMN[c][2](r, people) for c in cols] for r in rows], rows


def to_csv(header, rows):
    """CSV для Excel: UTF-8 с BOM, разделитель «;», даты — ДД.ММ.ГГГГ ЧЧ:ММ."""
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(header)
    for r in rows:
        w.writerow([v.strftime("%d.%m.%Y %H:%M") if isinstance(v, datetime) else v.strftime("%d.%m.%Y")
                    if isinstance(v, date) else ("Да" if v else "Нет") if isinstance(v, bool) else
                    "" if v is None else v for v in r])
    return ("﻿" + buf.getvalue()).encode("utf-8")


# ---------------------------------------------------------------- сохранённые настройки экспорта

def presets(db, org_id, user_id):
    rows = db.all("SELECT * FROM export_presets WHERE org_id = :o AND (owner_id = :u OR shared) ORDER BY lower(name)",
                  o=org_id, u=user_id)
    return [dict(id=r["id"], name=r["name"], filters=r["filters"], columns=r["columns"], shared=r["shared"],
                 mine=r["owner_id"] == user_id) for r in rows]


def save_preset(db, org_id, u, name, filters, cols, shared=False, pid=None):
    name = " ".join(str(name or "").split())[:100]
    if not name:
        raise Error("Введите название настройки")
    filters = {k: v for k, v in (filters or {}).items() if k not in ("from", "to") or not filters.get("p")}
    filters.pop("order", None)
    filters.pop("kind", None)
    if pid:
        own = db.value("SELECT owner_id FROM export_presets WHERE id = :id AND org_id = :o", id=pid, o=org_id)
        if own is None or (own != u["id"] and not u.get("is_admin")):
            raise Error("Эту настройку менять может только её автор", 403)
        db.run("UPDATE export_presets SET name = :n, filters = CAST(:f AS jsonb), columns = CAST(:c AS jsonb), "
               "shared = :s WHERE id = :id", n=name, f=json.dumps(filters, ensure_ascii=False),
               c=json.dumps(columns_of(cols)), s=bool(shared), id=pid)
        return pid
    return db.insert("INSERT INTO export_presets(org_id, owner_id, name, filters, columns, shared) "
                     "VALUES(:o, :u, :n, CAST(:f AS jsonb), CAST(:c AS jsonb), :s) RETURNING id",
                     o=org_id, u=u["id"], n=name, f=json.dumps(filters, ensure_ascii=False),
                     c=json.dumps(columns_of(cols)), s=bool(shared))


def delete_preset(db, org_id, u, pid):
    own = db.value("SELECT owner_id FROM export_presets WHERE id = :id AND org_id = :o", id=pid, o=org_id)
    if own is None:
        raise Error("Настройка не найдена", 404)
    if own != u["id"] and not u.get("is_admin"):
        raise Error("Удалить может только автор", 403)
    db.run("DELETE FROM export_presets WHERE id = :id", id=pid)


def departments(db, org_id):
    return [r["department"] for r in db.all("SELECT DISTINCT department FROM core.employees WHERE org_id = :o AND department <> '' "
                                             "ORDER BY department", o=org_id)]

