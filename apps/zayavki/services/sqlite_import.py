"""Перенос данных из старой базы SQLite (data/zayavki.db) в PostgreSQL.

Заявки там хранились с сотрудниками, ресурсами и подписантами в JSON — раскладываем по таблицам request_*.
Номера (id) сохраняются, поэтому ссылки и имена файлов сканов остаются прежними.
"""
import json
import sqlite3
from datetime import datetime

from .. import db as dbm
from ..text import norm, short_fio
from . import orgs, persons, requests

TABLES = ("history", "attachments", "request_approvers", "request_workstations", "request_resources",
          "request_employees", "requests", "persons", "departments", "subdivisions", "approvers", "template_items",
          "templates", "resources", "ad_sync_log", "settings", "users")


# настройки, которые теперь свои у каждого учреждения
ORG_SETTINGS = ("ad_base", "ad_exclude_ous", "ad_exclude_logins", "revoke_head_position", "revoke_head_name")


class ImportErrorDB(Exception):
    pass


def _ts(v):
    try:
        return datetime.strptime(str(v)[:19], "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return None


def _rows(src, table):
    if not src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return []
    return [dict(r) for r in src.execute(f"SELECT * FROM {table} ORDER BY rowid")]


def is_empty(db):
    return not db.value("SELECT EXISTS(SELECT 1 FROM requests) OR EXISTS(SELECT 1 FROM persons) "
                        "OR (SELECT count(*) FROM users) > 1")


def run(db, path, replace=False):
    src = sqlite3.connect(path)
    src.row_factory = sqlite3.Row
    stats = {}
    with db.tx():
        if not is_empty(db):
            if not replace:
                raise ImportErrorDB("В PostgreSQL уже есть данные. Чтобы заменить их данными из SQLite, "
                                    "запустите с ключом --replace")
        db.run(f"TRUNCATE {', '.join(TABLES)} RESTART IDENTITY CASCADE")
        org = orgs.first(db)["id"]  # всё старое — в первое учреждение

        for u in _rows(src, "users"):
            db.run("INSERT INTO users(id, login, name, password_hash, all_orgs, role, active, org_id) "
                   "VALUES(:id, :l, :n, :h, :a, :r, :ac, :org)", org=org, id=u["id"], l=u["login"], n=u["name"], h=u["password_hash"], a=bool(u["is_admin"]),
                   r="admin" if u["is_admin"] else "operator", ac=bool(u["active"]))
        res_ids = set()
        rows = _rows(src, "resources")
        for r in sorted(rows, key=lambda r: r["parent_id"] is not None):  # сначала системы, потом подпункты
            db.run("INSERT INTO resources(id, org_id, parent_id, name, short, default_info, default_perm, sort, active) "
                   "VALUES(:id, :org, :p, :n, :s, :i, :perm, :sort, :a)", org=org, id=r["id"], p=r["parent_id"], n=r["name"],
                   s=r["short"], i=r["default_info"], perm=r["default_perm"], sort=r["sort"], a=bool(r["active"]))
            res_ids.add(r["id"])
        for t in _rows(src, "templates"):
            db.run("INSERT INTO templates(id, org_id, name, description, sort) VALUES(:id, :org, :n, :d, :s)",
                   org=org, id=t["id"], n=t["name"], d=t["description"], s=t["sort"])
        for i in _rows(src, "template_items"):
            if i["resource_id"] in res_ids:
                db.run("INSERT INTO template_items(template_id, resource_id, info, perm, sort) VALUES(:t, :r, :i, :p, :s)",
                       t=i["template_id"], r=i["resource_id"], i=i["info"], p=i["perm"], s=i["sort"])
        for s in _rows(src, "subdivisions"):
            db.run("INSERT INTO subdivisions(id, org_id, name, name_key, head_position, head_name) "
                   "VALUES(:id, :org, :n, :k, :p, :h) ON CONFLICT (org_id, name_key) DO NOTHING",
                   org=org, id=s["id"], n=s["name"], k=norm(s["name"]), p=s["head_position"], h=s["head_name"])
        for a in _rows(src, "approvers"):
            db.run("INSERT INTO approvers(id, org_id, position, name, is_default, sort) "
                   "VALUES(:id, :org, :p, :n, :d, :s)", org=org, id=a["id"], p=a["position"], n=a["name"], d=bool(a["is_default"]), s=a["sort"])
        dbm.reset_sequences(db)  # дальше подразделения/отделы создаются без явных id

        person_ids = set()
        for p in _rows(src, "persons"):
            guid = p.get("ad_guid") or None
            state = p.get("ad_state") or "manual"
            if not guid:
                state = "manual"
            elif state == "manual":
                state = "active"
            sid = persons.subdivision_id(db, org, p["subdivision"])
            db.run("INSERT INTO persons(id, org_id, fio, fio_key, short_fio, subdivision_id, department_id, position, phone, "
                   "passport, login, ad_guid, ad_dn, ad_state, ad_seen_at, removed_at, revoke_ack, updated_at) "
                   "VALUES(:id, :org, :fio, :k, :sf, :sid, :did, :pos, :ph, :pp, :login, CAST(:g AS uuid), :dn, :st, :seen, "
                   ":rem, :ack, COALESCE(:upd, now()))",
                   org=org, id=p["id"], fio=p["fio"], k=norm(p["fio"]), sf=p["short_fio"] or short_fio(p["fio"]), sid=sid,
                   did=persons.department_id(db, sid, p.get("department", "")), pos=p["position"], ph=p["phone"],
                   pp=p["passport"], login=p.get("login", ""), g=guid, dn=p.get("dn", ""), st=state,
                   seen=_ts(p.get("ad_seen_at")), rem=_ts(p.get("removed_at")) if state == "removed" else None,
                   ack=bool(p.get("revoke_ack")), upd=_ts(p["updated_at"]))
            person_ids.add(p["id"])
        stats["persons"] = len(person_ids)

        user_ids = {u["id"] for u in _rows(src, "users")}
        n = 0
        for r in _rows(src, "requests"):
            data = dict(r)
            for k in ("approvers", "employees", "resources", "workstations"):
                data[k] = json.loads(r[k] or "[]")
            for e in data["employees"]:
                if e.get("person_id") not in person_ids:
                    e["person_id"] = None
            clean = requests.clean(data)
            for e, raw in zip(clean["employees"], data["employees"]):
                e["person_id"] = raw.get("person_id")
            clean["status"] = "done" if r["status"] == "done" else "created"
            _insert_request(db, org, r, clean, r["created_by"] if r["created_by"] in user_ids else None)
            n += 1
        stats["requests"] = n
        for a in _rows(src, "attachments"):
            db.run("INSERT INTO attachments(id, request_id, kind, filename, stored_name, size, uploaded_by, uploaded_at) "
                   "VALUES(:id, :r, :k, :f, :s, :sz, :u, COALESCE(:at, now()))", id=a["id"], r=a["request_id"],
                   k=a["kind"] if a["kind"] in ("scan", "passport", "other") else "other", f=a["filename"],
                   s=a["stored_name"], sz=a["size"], u=a["uploaded_by"] if a["uploaded_by"] in user_ids else None,
                   at=_ts(a["uploaded_at"]))
        for h in _rows(src, "history"):
            db.run("INSERT INTO history(request_id, user_id, action, at) VALUES(:r, :u, :a, COALESCE(:at, now()))",
                   r=h["request_id"], u=h["user_id"] if h["user_id"] in user_ids else None, a=h["action"],
                   at=_ts(h["at"]))
        for s in _rows(src, "settings"):
            if s["key"] in ORG_SETTINGS:
                orgs.put_setting(db, org, s["key"], s["value"])
            else:
                db.run("INSERT INTO settings(key, value) VALUES(:k, :v)", k=s["key"], v=s["value"])
        dbm.reset_sequences(db)
        stats["relinked"] = persons.relink(db)
        # статус «исполнена» — у заявок со сканом
        db.run("UPDATE requests r SET status = 'done' WHERE EXISTS "
               "(SELECT 1 FROM attachments a WHERE a.request_id = r.id AND a.kind = 'scan')")
        persons.refresh_search(db)
    src.close()
    return stats


def _insert_request(db, org, row, r, created_by):
    """Заявка с прежним id; сотрудники, ресурсы и т.д. — через общее сохранение не идём, чтобы не плодить историю."""
    head = {k: r[k] for k in requests.HEAD}
    db.run(f"INSERT INTO requests(id, org_id, category_id, {', '.join(requests.HEAD)}, search_key, created_by, "
           f"created_at, updated_at) VALUES(:id, :org, (SELECT id FROM categories WHERE org_id = :org AND type = 'pc' "
           f"ORDER BY sort LIMIT 1), {', '.join(':' + k for k in requests.HEAD)}, :sk, :u, COALESCE(:c, now()), "
           f"COALESCE(:upd, now()))", org=org, id=row["id"], sk=requests.search_key(r), u=created_by, c=_ts(row["created_at"]), upd=_ts(row["updated_at"]),
           **head)
    requests.resolve_resources(db, org, r)
    requests.insert_parts(db, row["id"], r)
