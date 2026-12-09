"""Ремонты техники. Раньше — журнал «Ремонты» в «Athena» (asset.repair); теперь ремонт ведётся из заявки.

Отправить в ремонт: заявка + единица техники (ПК или оборудование из заявки) + мастер + причина. Запись учёта получает
статус «В ремонте», заявка — статус «В ремонте» (если он есть у группы), в истории заявки — строка «отправил в ремонт».
Вернуть из ремонта: дата, итог (Исправлено | Списано | Возвращено без ремонта) и что сделали. Запись учёта — снова
«В эксплуатации» или «Списано». Одна единица техники — не больше одного открытого ремонта (индекс repairs_one_open).
"""
from datetime import date

from . import REPAIR_RESULTS, REPAIR_STATE, Error, bump, host, inbox
from . import issues as iss

SELECT = """SELECT r.*, i.team_id, t.key AS team_key, i.number, i.title AS issue_title, i.deleted_at AS issue_deleted,
                   (r.to_date IS NULL AND r.from_date < current_date - 14) AS overdue,
                   coalesce(r.to_date, current_date) - r.from_date AS days
            FROM repairs r LEFT JOIN issues i ON i.id = r.issue_id LEFT JOIN teams t ON t.id = i.team_id"""
OVERDUE_DAYS = 14   # открытый ремонт дольше — подсвечивается


def _day(v, what):
    if v in (None, ""):
        return None
    try:
        return v if isinstance(v, date) else date.fromisoformat(str(v)[:10])
    except ValueError:
        raise Error(f"{what} — дата в виде ГГГГ-ММ-ДД")


def _master(uid):
    uid = iss._int_or_none(uid, "мастер")
    if not uid:
        raise Error("Выберите мастера — кто ремонтирует")
    ms = host.masters() or host.staff()
    m = next((s for s in ms if s["id"] == uid), None)
    if not m:
        raise Error("Мастер — сотрудник с ролью «Мастер» в «Athena»")
    return m


def get(db, rid, org_id=None):
    return db.one(SELECT + " WHERE r.id = :id" + (" AND r.org_id = :o" if org_id else ""), id=rid, o=org_id)


def for_issue(db, issue_id):
    return db.all(SELECT + " WHERE r.issue_id = :i ORDER BY r.from_date DESC, r.id DESC", i=issue_id)


def start(db, u, issue, data):
    """Отправить в ремонт из заявки. data: item_id (по умолчанию — оборудование, затем ПК заявки), master_id,
    from_date (сегодня), note — причина. -> id ремонта."""
    if issue["kind"] != "request":
        raise Error("В ремонт отправляют из заявки")
    item_id = str(data.get("item_id") or issue["item_id"] or issue["pc_id"] or "")
    if not item_id:
        raise Error("Укажите в заявке ПК или оборудование с инвентарным номером — что отправляем в ремонт")
    dev = host.device(item_id, issue["org_id"])
    if not dev:
        raise Error("Этой техники нет в учёте")
    master = _master(data.get("master_id"))
    from_date = _day(data.get("from_date"), "Дата поступления") or date.today()
    if from_date > date.today():
        raise Error("Дата поступления — не позже сегодняшней")
    note = str(data.get("note") or "").strip()[:2000] or issue["title"]
    with db.tx():
        if db.value("SELECT 1 FROM repairs WHERE item_id = :i AND to_date IS NULL", i=item_id):
            raise Error(f"{dev['label']} уже в ремонте")
        rid = db.insert("""INSERT INTO repairs(org_id, issue_id, item_id, inv, type_name, master_id, master_name,
                                               from_date, note, created_by, rev)
                           VALUES(:o, :iss, :item, :inv, :type, :m, :mn, :fd, :note, :u, :rev) RETURNING id""",
                        o=issue["org_id"], iss=issue["id"], item=item_id, inv=dev["inv"],
                        type=" · ".join(x for x in (dev["equipment"], dev["name"]) if x), m=master["id"],
                        mn=master["name"], fd=from_date, note=note, u=u["id"], rev=bump(db))
        host.set_device_status(item_id, host.ST_REPAIR, master_id=master["id"], actor=u,
                               note=f"ремонт по заявке {iss.ident(issue)}, мастер {master['name']}")
        db.run("UPDATE issues SET rev = :r WHERE id = :i", r=bump(db), i=issue["id"])
        iss._event(db, issue["id"], u["id"], "repair", None,
                   dict(id=rid, act="start", name=dev["label"], master=master["name"], date=from_date.isoformat()))
        st = db.value("SELECT id FROM states WHERE team_id = :t AND lower(name) = lower(:n)", t=issue["team_id"], n=REPAIR_STATE)
        if st and st != issue["state_id"]:
            iss.change(db, u, issue, {"state_id": st})
        if master["id"] != u["id"]:
            inbox.subscribe(db, issue["id"], master["id"], "repair")
            inbox.notify(db, [master["id"]], "repair", u["id"], issue_id=issue["id"])
    return rid


def start_direct(db, u, org_id, data):
    """Отправить в ремонт прямо из карточки записи «Athena» — без заявки. data: item_id, master_id, from_date (сегодня),
    note — причина (обязательна: без заявки больше неоткуда понять, с чем поступило). -> id ремонта.
    Дальше — как ремонт из заявки: журнал «TO DO» → Ремонты, возврат оттуда же."""
    item_id = str(data.get("item_id") or "")
    dev = host.device(item_id, org_id) if item_id else None
    if not dev:
        raise Error("Этой техники нет в учёте выбранного учреждения — выберите в шапке её учреждение")
    master = _master(data.get("master_id"))
    from_date = _day(data.get("from_date"), "Дата поступления") or date.today()
    if from_date > date.today():
        raise Error("Дата поступления — не позже сегодняшней")
    note = str(data.get("note") or "").strip()[:2000]
    if not note:
        raise Error("Напишите причину — с чем техника поступает в ремонт")
    with db.tx():
        if db.value("SELECT 1 FROM repairs WHERE item_id = :i AND to_date IS NULL", i=item_id):
            raise Error(f"{dev['label']} уже в ремонте")
        rid = db.insert("""INSERT INTO repairs(org_id, item_id, inv, type_name, master_id, master_name,
                                               from_date, note, created_by, rev)
                           VALUES(:o, :item, :inv, :type, :m, :mn, :fd, :note, :u, :rev) RETURNING id""",
                        o=org_id, item=item_id, inv=dev["inv"],
                        type=" · ".join(x for x in (dev["equipment"], dev["name"]) if x), m=master["id"],
                        mn=master["name"], fd=from_date, note=note, u=u["id"], rev=bump(db))
        host.set_device_status(item_id, host.ST_REPAIR, master_id=master["id"], actor=u,
                               note=f"в ремонт из «Athena», мастер {master['name']}: {note[:200]}")
    return rid


def close(db, u, rep, data):
    """Вернуть из ремонта: to_date (сегодня), result, done_note."""
    if rep["to_date"]:
        raise Error("Ремонт уже закрыт")
    result = str(data.get("result") or "")
    if result not in REPAIR_RESULTS:
        raise Error("Выберите итог: " + ", ".join(REPAIR_RESULTS))
    to_date = _day(data.get("to_date"), "Дата возврата") or date.today()
    if to_date < rep["from_date"]:
        raise Error("Дата возврата раньше даты поступления")
    done = str(data.get("done_note") or "").strip()[:2000]
    with db.tx():
        db.run("UPDATE repairs SET to_date = :d, result = :res, done_note = :dn, rev = :r WHERE id = :id",
               d=to_date, res=result, dn=done, r=bump(db), id=rep["id"])
        host.set_device_status(rep["item_id"], host.ST_OFF if result == "Списано" else host.ST_WORK, actor=u,
                               note=f"из ремонта: {result}" + (f", {done}" if done else ""))
        if rep["issue_id"]:
            db.run("UPDATE issues SET rev = :r WHERE id = :i", r=bump(db), i=rep["issue_id"])
            iss._event(db, rep["issue_id"], u["id"], "repair", None,
                       dict(id=rep["id"], act="close", name=rep["inv"] or rep["type_name"], result=result,
                            date=to_date.isoformat()))
            inbox.notify(db, inbox.subscribers(db, rep["issue_id"]), "repair_done", u["id"], issue_id=rep["issue_id"])
            # заявка ждала ремонта — снова «в работе»: дальше её закрывает исполнитель
            issue = iss.get(db, rep["issue_id"])
            if issue and not issue["deleted_at"] and issue["state_name"].lower() == REPAIR_STATE.lower():
                st = db.value("SELECT id FROM states WHERE team_id = :t AND type = 'started' AND lower(name) <> lower(:n) "
                              "ORDER BY sort LIMIT 1", t=issue["team_id"], n=REPAIR_STATE)
                if st:
                    iss.change(db, u, issue, {"state_id": st})


def update(db, u, rep, data):
    """Поправить мастера, дату поступления, причину, что сделали — без смены итога."""
    sets = {}
    if "master_id" in data:
        m = _master(data["master_id"])
        sets.update(master_id=m["id"], master_name=m["name"])
    if "from_date" in data:
        fd = _day(data["from_date"], "Дата поступления")
        if not fd or (rep["to_date"] and fd > rep["to_date"]):
            raise Error("Дата поступления — не позже даты возврата")
        sets["from_date"] = fd
    for k in ("note", "done_note"):
        if k in data:
            sets[k] = str(data[k] or "").strip()[:2000]
    if not sets:
        return
    with db.tx():
        sets["rev"] = bump(db)
        db.run("UPDATE repairs SET " + ", ".join(f"{k} = :{k}" for k in sets) + " WHERE id = :id", id=rep["id"], **sets)


def delete(db, u, rep):
    """Удалить ошибочную запись (только администратор). Открытый ремонт — технике возвращается «В эксплуатации»."""
    with db.tx():
        db.run("DELETE FROM repairs WHERE id = :id", id=rep["id"])
        if not rep["to_date"]:
            host.set_device_status(rep["item_id"], host.ST_WORK, actor=u, note="запись о ремонте удалена")
        if rep["issue_id"]:
            db.run("UPDATE issues SET rev = :r WHERE id = :i", r=bump(db), i=rep["issue_id"])


def listing(db, org_id, f):
    """Журнал ремонтов учреждения. f: status open|closed|all, master id, q — инв. номер, техника, причина;
    from, to — поступил в период; result."""
    where, p = ["r.org_id = :o"], dict(o=org_id)
    st = f.get("status") or "open"
    if st == "open":
        where.append("r.to_date IS NULL")
    elif st == "closed":
        where.append("r.to_date IS NOT NULL")
    if iss._ints(f.get("master")):
        where.append("r.master_id = ANY(:m)")
        p["m"] = iss._ints(f["master"])
    if f.get("result") in REPAIR_RESULTS:
        where.append("r.result = :res")
        p["res"] = f["result"]
    for key, op in (("from", ">="), ("to", "<=")):
        d = iss._day(f.get(key))
        if d:
            where.append(f"r.from_date {op} :d_{key}")
            p["d_" + key] = d
    q = " ".join(str(f.get("q") or "").lower().split())[:100]
    if q:
        where.append("(lower(r.inv) LIKE :q OR lower(r.type_name) LIKE :q OR lower(r.note) LIKE :q "
                     "OR lower(r.master_name) LIKE :q OR lower(r.done_note) LIKE :q)")
        p["q"] = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return db.all(SELECT + " WHERE " + " AND ".join(where) +
                  " ORDER BY r.to_date IS NOT NULL, r.from_date DESC, r.id DESC LIMIT 1000", **p)


def stats(db, org_id):
    """Плитки над журналом: в ремонте, из них дольше 14 дней, вернули за 30 дней, списано за год, средний срок."""
    return db.one("""SELECT count(*) FILTER (WHERE to_date IS NULL) AS open,
                            count(*) FILTER (WHERE to_date IS NULL AND from_date < current_date - CAST(:od AS integer)) AS overdue,
                            count(*) FILTER (WHERE to_date >= current_date - 30) AS closed30,
                            count(*) FILTER (WHERE result = 'Списано' AND to_date >= current_date - 365) AS written_off,
                            round(avg(to_date - from_date) FILTER (WHERE to_date >= current_date - 365), 1) AS avg_days
                     FROM repairs WHERE org_id = :o""", o=org_id, od=OVERDUE_DAYS)


def public(r):
    return dict(id=r["id"], issue_id=r["issue_id"], ident=f"{r['team_key']}-{r['number']}" if r["team_key"] else None,
                issue_title=r["issue_title"] or "", item_id=r["item_id"], inv=r["inv"], type_name=r["type_name"],
                master_id=r["master_id"], master_name=r["master_name"], from_date=r["from_date"].isoformat(),
                to_date=r["to_date"].isoformat() if r["to_date"] else None, result=r["result"], note=r["note"],
                done_note=r["done_note"], days=r["days"], overdue=bool(r["overdue"]))


def import_legacy(db, org_id, rows):
    """Перенос журнала из «Athena»: строки asset.repair (id, item_id, inv, type_name, master_id, master_name,
    from_date, to_date, result, note, done_note). Повторный запуск не дублирует — по legacy_id. -> сколько добавлено."""
    n = 0
    with db.tx():
        for r in rows:
            n += db.value("""INSERT INTO repairs(org_id, item_id, inv, type_name, master_id, master_name, from_date, to_date,
                                                 result, note, done_note, legacy_id, rev)
                             VALUES(:o, :item, :inv, :type, :m, :mn, :fd, :td, :res, :note, :dn, :lid, nextval('rev_seq'))
                             ON CONFLICT (legacy_id) DO NOTHING RETURNING 1""",
                             o=org_id, item=r.get("item_id"), inv=r.get("inv") or "", type=r.get("type_name") or "",
                             m=r.get("master_id"), mn=r.get("master_name") or "", fd=_day(r.get("from_date"), "Дата") or date.today(),
                             td=_day(r.get("to_date"), "Дата"), res=r.get("result") or "", note=r.get("note") or "",
                             dn=r.get("done_note") or "", lid=str(r["id"])) or 0
    return n
