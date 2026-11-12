"""Сотрудники: справочник, поиск, привязка сотрудников заявок к карточкам.
У каждого учреждения свои сотрудники и подразделения — функции получают org (id учреждения)."""
import os

from ..constants import PERSON_FILE_EXT
from . import files as file_store
from ..text import norm, short_fio

MANUAL_FIELDS = ("fio", "short_fio", "subdivision", "department", "position", "phone", "passport")
AD_EDITABLE = ("phone", "passport")  # остальное ведёт AD


def subdivision_id(db, org, name, create=True):
    key = norm(name)
    if not key:
        return None
    sid = db.value("SELECT id FROM subdivisions WHERE org_id = :o AND name_key = :k", o=org, k=key)
    if sid is None and create:
        sid = db.insert("INSERT INTO subdivisions(org_id, name, name_key) VALUES(:o, :n, :k) "
                        "ON CONFLICT (org_id, name_key) DO UPDATE SET name = subdivisions.name RETURNING id",
                        o=org, n=name.strip(), k=key)
    return sid


def department_id(db, sub_id, name):
    key = norm(name)
    if not sub_id or not key:
        return None
    return db.insert("INSERT INTO departments(subdivision_id, name, name_key) VALUES(:s, :n, :k) "
                     "ON CONFLICT (subdivision_id, name_key) DO UPDATE SET name = departments.name RETURNING id",
                     s=sub_id, n=name.strip(), k=key)


def head_for(db, org, person_id, subdivision):
    """Руководитель для подписи: из AD («Руководитель» в карточке учётки), иначе — из справочника подразделений."""
    m = db.one("SELECT manager_position, manager_name FROM persons WHERE id = :id", id=person_id) if person_id else None
    if m and (m["manager_position"] or m["manager_name"]):
        return m["manager_position"], m["manager_name"]
    return subdivision_head(db, org, subdivision)


def subdivision_head(db, org, name):
    s = db.one("SELECT head_position, head_name FROM subdivisions WHERE org_id = :o AND name_key = :k",
               o=org, k=norm(name))
    return (s["head_position"], s["head_name"]) if s else ("", "")


def refresh_search(db, ids=None):
    """Пересчитать search_key (Ф.И.О., Фамилия И.О., логин, должность, подразделение, отдел)."""
    where = "WHERE id = ANY(:ids)" if ids is not None else ""
    params = dict(ids=list(ids)) if ids is not None else {}
    for p in db.all(f"SELECT id, fio, short_fio, login, position, subdivision, department, search_key "
                    f"FROM persons_v {where}", **params):
        key = norm(" | ".join([p["fio"], p["short_fio"], p["login"], p["position"], p["subdivision"], p["department"]]))
        if key != p["search_key"]:
            db.run("UPDATE persons SET search_key = :k WHERE id = :id", k=key, id=p["id"])


def get(db, pid, org=None):
    """Карточка; с org — только если она этого учреждения."""
    p = db.one("SELECT * FROM persons_v WHERE id = :id", id=pid) if pid else None
    return p if p and (org is None or p["org_id"] == org) else None


def find_by_fio(db, org, fio):
    """Карточка с таким Ф.И.О. в учреждении, если она однозначна (при тёзках — единственная активная в AD)."""
    rows = db.all("SELECT * FROM persons_v WHERE org_id = :o AND fio_key = :k", o=org, k=norm(fio)) if norm(fio) else []
    if len(rows) > 1:
        rows = [r for r in rows if r["ad_state"] == "active"]
    return rows[0] if len(rows) == 1 else None


def create_manual(db, org, e):
    sid = subdivision_id(db, org, e.get("subdivision", ""))
    pid = db.insert(
        "INSERT INTO persons(org_id, fio, fio_key, short_fio, subdivision_id, department_id, position, phone, passport) "
        "VALUES(:org, :fio, :key, :short, :sid, :did, :pos, :phone, :passport) RETURNING id", org=org,
        fio=e["fio"], key=norm(e["fio"]), short=e.get("short_fio") or short_fio(e["fio"]), sid=sid,
        did=department_id(db, sid, e.get("department", "")), pos=e.get("position", ""), phone=e.get("phone", ""),
        passport=e.get("passport", ""))
    refresh_search(db, [pid])
    return pid


def update_card(db, p, values):
    """Сохранить карточку. У сотрудника из AD меняются только телефон и паспорт."""
    keys = AD_EDITABLE if p["ad_guid"] else MANUAL_FIELDS
    v = {k: str(values.get(k, p[k]) or "").strip() for k in keys}
    if p["ad_guid"]:
        db.run("UPDATE persons SET phone = :phone, passport = :passport, updated_at = now() WHERE id = :id",
               id=p["id"], **v)
        return
    v["fio"] = v["fio"] or p["fio"]
    v["short_fio"] = v["short_fio"] or short_fio(v["fio"])
    sid = subdivision_id(db, p["org_id"], v["subdivision"])
    db.run("UPDATE persons SET fio = :fio, fio_key = :key, short_fio = :short_fio, subdivision_id = :sid, "
           "department_id = :did, position = :position, phone = :phone, passport = :passport, updated_at = now() "
           "WHERE id = :id", id=p["id"], key=norm(v["fio"]), sid=sid, did=department_id(db, sid, v["department"]),
           fio=v["fio"], short_fio=v["short_fio"], position=v["position"], phone=v["phone"], passport=v["passport"])
    refresh_search(db, [p["id"]])


def remember(db, org, emps):
    """Сотрудники из сохраняемой заявки -> справочник учреждения; каждому проставляется person_id.
    Ссылка на карточку другого учреждения не принимается — ищется / заводится своя."""
    for e in emps:
        old = get(db, e["person_id"], org) if e.get("person_id") else None
        if old is None and e["fio"]:
            old = find_by_fio(db, org, e["fio"])
        if old is None:
            e["person_id"] = create_manual(db, org, e) if e["fio"] else None
            continue
        e["person_id"] = old["id"]
        if old["ad_guid"]:
            # из заявки берём только то, чего нет в AD
            db.run("UPDATE persons SET passport = :passport, phone = :phone, updated_at = now() WHERE id = :id",
                   passport=e["passport"] or old["passport"], phone=old["phone"] or e["phone"], id=old["id"])
        else:
            update_card(db, old, {k: e.get(k) or old[k] for k in MANUAL_FIELDS if k != "fio"} | {"fio": old["fio"]})


def relink(db):
    """Сотрудники заявок без карточки -> карточка с тем же Ф.И.О. (после синхронизации с AD, переноса базы)."""
    n = 0
    for e in db.all("SELECT e.id, e.fio, r.org_id FROM request_employees e JOIN requests r ON r.id = e.request_id "
                    "WHERE e.person_id IS NULL AND e.fio <> ''"):
        p = find_by_fio(db, e["org_id"], e["fio"])
        if p:
            db.run("UPDATE request_employees SET person_id = :p WHERE id = :id", p=p["id"], id=e["id"])
            n += 1
    return n


def autocomplete(db, org, q, limit=12):
    q = norm(q)
    if len(q) < 2:
        return []
    return db.all(
        "SELECT id, fio, short_fio, subdivision, department, position, phone, passport, login, ad_state, "
        "manager_position, manager_name "
        "FROM persons_v WHERE org_id = :o AND search_key LIKE :q "
        "ORDER BY ad_state = 'removed', ad_state = 'manual', updated_at DESC LIMIT :n", o=org, q=f"%{q}%", n=limit)


def search(db, org, q="", state="", sub=""):
    """org=None — все учреждения (для API)."""
    sql, params = "SELECT * FROM persons_v WHERE true", {}
    if org is not None:
        sql += " AND org_id = :org"
        params["org"] = org
    if q:
        sql += " AND search_key LIKE :q"
        params["q"] = f"%{norm(q)}%"
    if state == "pending":
        sql += " AND revoke_pending"
    elif state in ("active", "removed", "manual"):
        sql += " AND ad_state = :state"
        params["state"] = state
    if sub:
        sql += " AND subdivision = :sub"
        params["sub"] = sub
    return db.all(sql + " ORDER BY subdivision, department, fio", **params)


def counts(db, org):
    c = {r["ad_state"]: r["n"] for r in db.all(
        "SELECT ad_state, count(*) AS n FROM persons WHERE org_id = :o GROUP BY ad_state", o=org)}
    c["pending"] = pending_count(db, org)
    return c


def pending_count(db, org):
    return db.value("SELECT count(*) FROM persons_v WHERE org_id = :o AND revoke_pending", o=org)


def subdivisions_in_use(db, org):
    return [r["name"] for r in db.all(
        "SELECT DISTINCT s.name FROM subdivisions s JOIN persons p ON p.subdivision_id = s.id "
        "WHERE s.org_id = :o ORDER BY 1", o=org)]


def delete(db, pid):
    """Удалить карточку вместе с её файлами Lotus / E-Xat (заявки остаются)."""
    db.run("DELETE FROM persons WHERE id = :id", id=pid)


# ---------- файлы Lotus (.id) и ключи E-Xat (.cer + .prk) ----------

def file_kind(filename):
    return PERSON_FILE_EXT.get(os.path.splitext(filename)[1].lower())


def files(db, pid):
    return db.all("SELECT f.*, u.name AS who FROM person_files f LEFT JOIN users u ON u.id = f.uploaded_by "
                  "WHERE f.person_id = :id ORDER BY f.kind DESC, f.filename", id=pid)


def add_file(db, pid, filename, data, user_id):
    """Сохранить файл в карточку. Файл с тем же расширением того же вида заменяет прежний
    (новый ключ E-Xat — вместо старого). Возвращает число заменённых файлов."""
    ext = os.path.splitext(filename)[1].lower()
    kind = file_kind(filename)
    with db.tx():
        old = db.run("DELETE FROM person_files WHERE person_id = :p AND kind = :k AND lower(right(filename, :n)) = :ext",
                     p=pid, k=kind, n=len(ext), ext=ext)
        fid = db.insert("INSERT INTO person_files(person_id, kind, filename, size, uploaded_by) "
                        "VALUES(:p, :k, :f, :sz, :u) RETURNING id", p=pid, k=kind, f=filename, sz=len(data), u=user_id)
        file_store.save(db, "person_files", fid, data)
    return old
