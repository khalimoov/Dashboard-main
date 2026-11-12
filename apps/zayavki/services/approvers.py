"""Согласующие учреждения и наборы согласующих: какие согласующие (и в каком порядке) попадают в новую заявку
для сотрудника того или иного подразделения."""
from ..text import norm


def all_approvers(db, org):
    return db.all("SELECT * FROM approvers WHERE org_id = :o ORDER BY sort, id", o=org)


def sets(db, org):
    """Наборы учреждения: согласующие по порядку и подразделения, для которых набор действует.
    Набор по умолчанию — первым."""
    out = db.all("SELECT * FROM approver_sets WHERE org_id = :o ORDER BY NOT is_default, sort, name, id", o=org)
    by = {s["id"]: s for s in out}
    for s in out:
        s.update(items=[], subs=[])
    if not by:
        return out
    for r in db.all("SELECT i.set_id, a.id, a.position, a.name FROM approver_set_items i "
                    "JOIN approvers a ON a.id = i.approver_id WHERE i.set_id = ANY(:ids) ORDER BY i.sort, a.sort, a.id",
                    ids=list(by)):
        by[r["set_id"]]["items"].append(dict(id=r["id"], position=r["position"], name=r["name"]))
    for r in db.all("SELECT id, name, approver_set_id FROM subdivisions WHERE approver_set_id = ANY(:ids) ORDER BY name",
                    ids=list(by)):
        by[r["approver_set_id"]]["subs"].append(dict(id=r["id"], name=r["name"]))
    return out


def _set_for(db, org, subdivision):
    sid = None
    if norm(subdivision):
        sid = db.value("SELECT approver_set_id FROM subdivisions WHERE org_id = :o AND name_key = :k",
                       o=org, k=norm(subdivision))
    return sid or db.value("SELECT id FROM approver_sets WHERE org_id = :o AND is_default", o=org)


def for_subdivision(db, org, subdivision=""):
    """Согласующие для новой заявки: набор подразделения сотрудника, иначе — набор по умолчанию."""
    sid = _set_for(db, org, subdivision)
    if not sid:
        return []
    return db.all("SELECT a.position, a.name FROM approver_set_items i JOIN approvers a ON a.id = i.approver_id "
                  "WHERE i.set_id = :s ORDER BY i.sort, a.sort, a.id", s=sid)


def for_form(db, org):
    """Для формы заявки: наборы и какой набор у какого подразделения (ключ — norm(название))."""
    ss = sets(db, org)
    return dict(sets=[dict(id=s["id"], name=s["name"], approvers=[dict(position=a["position"], name=a["name"])
                                                                   for a in s["items"]]) for s in ss],
                default=next((s["id"] for s in ss if s["is_default"]), None),
                subs={r["name_key"]: r["approver_set_id"] for r in db.all(
                    "SELECT name_key, approver_set_id FROM subdivisions WHERE org_id = :o AND approver_set_id IS NOT NULL",
                    o=org)})


def save_set(db, org, f, sid=None):
    """Набор из формы справочника: название, «по умолчанию», согласующие по порядку (appr), подразделения (sub)."""
    name = " ".join(f.get("name", "").split())
    if not name:
        return None
    with db.tx():
        if sid:
            if not db.value("SELECT 1 FROM approver_sets WHERE id = :id AND org_id = :o", id=sid, o=org):
                return None
            db.run("UPDATE approver_sets SET name = :n WHERE id = :id", n=name, id=sid)
        else:
            sid = db.insert("INSERT INTO approver_sets(org_id, name, sort) VALUES(:o, :n, "
                            "(SELECT COALESCE(max(sort), 0) + 1 FROM approver_sets WHERE org_id = :o)) RETURNING id",
                            o=org, n=name)
        if f.get("is_default"):
            db.run("UPDATE approver_sets SET is_default = false WHERE org_id = :o AND id <> :id", o=org, id=sid)
            db.run("UPDATE approver_sets SET is_default = true WHERE id = :id", id=sid)
        elif "is_default_shown" in f:
            db.run("UPDATE approver_sets SET is_default = false WHERE id = :id", id=sid)
        if "items_shown" in f:
            own = {r["id"] for r in all_approvers(db, org)}
            ids = [int(x) for x in f.getlist("appr") if x.isdigit() and int(x) in own]
            db.run("DELETE FROM approver_set_items WHERE set_id = :s", s=sid)
            for k, aid in enumerate(dict.fromkeys(ids)):
                db.run("INSERT INTO approver_set_items(set_id, approver_id, sort) VALUES(:s, :a, :k)", s=sid, a=aid, k=k)
        if "subs_shown" in f:
            subs = [int(x) for x in f.getlist("sub") if x.isdigit()]
            db.run("UPDATE subdivisions SET approver_set_id = NULL WHERE org_id = :o AND approver_set_id = :s "
                   "AND NOT (id = ANY(CAST(:ids AS bigint[])))", o=org, s=sid, ids=subs)
            if subs:
                db.run("UPDATE subdivisions SET approver_set_id = :s WHERE org_id = :o AND id = ANY(:ids)",
                       o=org, s=sid, ids=subs)
    return sid


def delete_set(db, org, sid):
    db.run("DELETE FROM approver_sets WHERE id = :id AND org_id = :o", id=sid, o=org)
