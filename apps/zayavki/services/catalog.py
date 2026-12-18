"""Справочник информационных ресурсов и шаблоны (наборы ресурсов для типовых должностей) — свои у каждого
учреждения (org). Изменение по id проверяет, что ресурс / шаблон этого учреждения."""
from ..text import norm_loose


class CatalogError(ValueError):
    pass


def resources(db, org):
    return db.all("SELECT * FROM resources WHERE org_id = :o ORDER BY sort, id", o=org)


def templates(db, org):
    tpls = db.all("SELECT * FROM templates WHERE org_id = :o ORDER BY sort, name", o=org)
    items = db.all("SELECT ti.*, r.name, r.parent_id FROM template_items ti JOIN resources r ON r.id = ti.resource_id "
                   "JOIN templates t ON t.id = ti.template_id WHERE t.org_id = :o ORDER BY ti.sort, ti.id", o=org)
    for t in tpls:
        t["items"] = [i for i in items if i["template_id"] == t["id"]]
    return tpls


def _next_sort(db, org, parent_id):
    return db.value("SELECT COALESCE(max(sort), 0) + 10 FROM resources WHERE org_id = :o "
                    "AND parent_id IS NOT DISTINCT FROM :p", o=org, p=parent_id)


def _own(db, table, org, oid):
    if not db.value(f"SELECT 1 FROM {table} WHERE id = :id AND org_id = :o", id=oid, o=org):
        raise CatalogError("Не найдено — возможно, уже удалено")


def save_resource(db, org, d, res_id=None):
    parent = int(d["parent_id"]) if str(d.get("parent_id") or "").isdigit() else None
    f = dict(parent_id=parent, name=str(d.get("name") or "").strip(), short=str(d.get("short") or "").strip(),
             default_info=str(d.get("default_info") or "").strip(),
             default_perm=str(d.get("default_perm") or "").strip(), sort=int(d.get("sort") or 0),
             with_ip=bool(d.get("with_ip")))
    if not f["name"]:
        raise CatalogError("Укажите наименование ресурса")
    if res_id and parent == res_id:
        raise CatalogError("Ресурс не может входить сам в себя")
    if parent:
        p = db.one("SELECT parent_id FROM resources WHERE id = :id AND org_id = :o", id=parent, o=org)
        if not p or p["parent_id"]:
            raise CatalogError("Подпункт можно добавить только в систему верхнего уровня")
    if res_id:
        _own(db, "resources", org, res_id)
        if parent and db.value("SELECT 1 FROM resources WHERE parent_id = :id LIMIT 1", id=res_id):
            raise CatalogError("У ресурса есть подпункты — его нельзя сделать подпунктом")
        db.run("UPDATE resources SET parent_id = :parent_id, name = :name, short = :short, "
               "default_info = :default_info, default_perm = :default_perm, sort = :sort, "
               "with_ip = :with_ip WHERE id = :id",
               id=res_id, **f)
        return res_id
    f["sort"] = f["sort"] or _next_sort(db, org, parent)
    return db.insert("INSERT INTO resources(org_id, parent_id, name, short, default_info, default_perm, sort, with_ip) "
                     "VALUES(:org, :parent_id, :name, :short, :default_info, :default_perm, :sort, :with_ip) RETURNING id",
                     org=org, **f)


def delete_resource(db, org, res_id):
    db.run("DELETE FROM resources WHERE id = :id AND org_id = :o", id=res_id, o=org)


def save_template(db, org, d, tid=None):
    name = str(d.get("name") or "").strip()
    if not name:
        raise CatalogError("Укажите название шаблона")
    desc = str(d.get("description") or "").strip()
    items = d.get("items") or []
    ids = [int(it["resource_id"]) for it in items]
    if ids and db.value("SELECT count(DISTINCT id) FROM resources WHERE org_id = :o AND id = ANY(:ids)",
                        o=org, ids=ids) != len(set(ids)):
        raise CatalogError("В шаблоне ресурс, которого нет в справочнике")
    with db.tx():
        if tid:
            _own(db, "templates", org, tid)
            db.run("UPDATE templates SET name = :n, description = :d WHERE id = :id", n=name, d=desc, id=tid)
            db.run("DELETE FROM template_items WHERE template_id = :id", id=tid)
        else:
            tid = db.insert("INSERT INTO templates(org_id, name, description) VALUES(:o, :n, :d) RETURNING id",
                            o=org, n=name, d=desc)
        for k, it in enumerate(items):
            db.run("INSERT INTO template_items(template_id, resource_id, info, perm, sort) "
                   "VALUES(:t, :r, :i, :p, :s)", t=tid, r=int(it["resource_id"]),
                   i=str(it.get("info") or "").strip(), p=str(it.get("perm") or "").strip(), s=k)
    return tid


def delete_template(db, org, tid):
    db.run("DELETE FROM templates WHERE id = :id AND org_id = :o", id=tid, o=org)


def import_trees(db, org, files):
    """Ресурсы, разобранные из старых заявок -> справочник (без дублей); по желанию — шаблон на каждый файл."""
    added = tpl_made = 0

    def find_or_add(name, parent_id, info, perm):
        nonlocal added
        for r in db.all("SELECT id, name FROM resources WHERE org_id = :o AND parent_id IS NOT DISTINCT FROM :p",
                        o=org, p=parent_id):
            if norm_loose(r["name"]) == norm_loose(name):
                return r["id"]
        added += 1
        return db.insert("INSERT INTO resources(org_id, parent_id, name, default_info, default_perm, sort) "
                         "VALUES(:o, :p, :n, :i, :perm, :s) RETURNING id",
                         o=org, p=parent_id, n=name, i=info, perm=perm, s=_next_sort(db, org, parent_id))

    with db.tx():
        for f in files:
            items = []
            for node in f.get("tree") or []:
                if node.get("children"):
                    gid = find_or_add(node["name"], None, "", "")
                    for ch in node["children"]:
                        cid = find_or_add(ch["name"], gid, ch.get("info", ""), ch.get("perm", ""))
                        items.append(dict(resource_id=cid, info=ch.get("info", ""), perm=ch.get("perm", "")))
                else:
                    rid = find_or_add(node["name"], None, node.get("info", ""), node.get("perm", ""))
                    items.append(dict(resource_id=rid, info=node.get("info", ""), perm=node.get("perm", "")))
            tname = str(f.get("template_name") or "").strip()
            if f.get("make_template") and tname and items:
                save_template(db, org, dict(name=tname, description=f"Импорт из {f.get('file', '')}", items=items))
                tpl_made += 1
    return added, tpl_made
