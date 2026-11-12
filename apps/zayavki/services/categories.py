"""Категории заявок — свои у каждого учреждения («ПК», «Камеры», «Пропуска»…). Тип pc — заявки с бланком Word,
ресурсами и полномочиями; store — программа только хранит присланные заявки со сканом и свой список объектов;
form — как store, плюс печатный бланк из конструктора (services/blank.py).
Заводит и меняет их администратор: «Справочники → Категории»."""
from ..constants import CATEGORY_TYPES, STORE_TYPES
from ..text import norm


class CategoryError(ValueError):
    pass


def page(cid):
    """Ключ права на категорию в users.pages: её заявки и объекты."""
    return f"cat:{cid}"


def all_cats(db, org):
    """Категории учреждения по порядку, с числом заявок."""
    return db.all("SELECT c.*, (SELECT count(*) FROM requests r WHERE r.category_id = c.id) AS nreq "
                  "FROM categories c WHERE c.org_id = :o ORDER BY c.sort, c.id", o=org)


def by_org(db):
    """{id учреждения: [категории]} — для прав пользователей всех учреждений."""
    out = {}
    for c in db.all("SELECT * FROM categories ORDER BY sort, id"):
        out.setdefault(c["org_id"], []).append(c)
    return out


def get(db, cid):
    return db.one("SELECT * FROM categories WHERE id = :id", id=cid) if cid else None


def save(db, org, f, cid=None):
    name = " ".join(str(f.get("name") or "").split())
    if not name:
        raise CategoryError("Укажите название категории")
    other = db.value("SELECT id FROM categories WHERE org_id = :o AND name_key = :k", o=org, k=norm(name))
    if other and other != cid:
        raise CategoryError(f"Категория «{name}» уже есть")
    type_ = f.get("type") if f.get("type") in CATEGORY_TYPES else "store"
    label = " ".join(str(f.get("objects_label") or "").split()) if type_ in STORE_TYPES else ""
    try:
        sort = int(f.get("sort") or 0)
    except ValueError:
        sort = 0
    vals = dict(n=name, k=norm(name), t=type_, lbl=label or ("Объекты" if type_ in STORE_TYPES else ""), s=sort, o=org)
    if cid:
        cur = get(db, cid)
        # хранение и свой бланк устроены одинаково — между ними тип меняется и с заявками
        same = cur["type"] in STORE_TYPES and type_ in STORE_TYPES
        if cur["type"] != type_ and not same and db.value("SELECT 1 FROM requests WHERE category_id = :id LIMIT 1", id=cid):
            raise CategoryError(f"В категории «{cur['name']}» уже есть заявки — тип менять нельзя")
        db.run("UPDATE categories SET name = :n, name_key = :k, type = :t, objects_label = :lbl, sort = :s "
               "WHERE id = :id AND org_id = :o", id=cid, **vals)
        return cid
    if not f.get("sort"):
        vals["s"] = db.value("SELECT COALESCE(max(sort), 0) + 10 FROM categories WHERE org_id = :o", o=org)
    return db.insert("INSERT INTO categories(org_id, name, name_key, type, objects_label, sort) "
                     "VALUES(:o, :n, :k, :t, :lbl, :s) RETURNING id", **vals)


def delete(db, org, cid):
    """Удалить пустую категорию (вместе с её объектами). С заявками — только скрыть."""
    c = db.one("SELECT * FROM categories WHERE id = :id AND org_id = :o", id=cid, o=org)
    if not c:
        return
    if db.value("SELECT 1 FROM requests WHERE category_id = :id LIMIT 1", id=cid):
        raise CategoryError(f"В категории «{c['name']}» есть заявки — её можно только скрыть")
    db.run("DELETE FROM categories WHERE id = :id", id=cid)


def create_default(db, org):
    """Новому учреждению — категория «ПК»; остальные администратор заведёт сам."""
    save(db, org, dict(name="ПК", type="pc", sort=10))
