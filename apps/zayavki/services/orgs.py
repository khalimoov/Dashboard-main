"""Учреждения: у каждого свои категории заявок, заявки, сотрудники, справочники и настройки (папка AD, подписант)."""
from ..text import norm
from . import categories

# что считается «данными учреждения»: пока они есть, учреждение не удаляется
DATA_TABLES = ("requests", "persons", "subdivisions", "approvers", "resources", "templates", "camera_zones")


class OrgError(ValueError):
    pass


def all_orgs(db):
    return db.all("SELECT o.*, (SELECT count(*) FROM requests r WHERE r.org_id = o.id) AS nreq, "
                  "(SELECT count(*) FROM persons p WHERE p.org_id = o.id) AS npersons, "
                  "(SELECT count(*) FROM users u WHERE u.org_id = o.id) AS nusers "
                  "FROM orgs o ORDER BY o.sort, o.name")


def get(db, oid):
    return db.one("SELECT * FROM orgs WHERE id = :id", id=oid) if oid else None


def first(db):
    return db.one("SELECT * FROM orgs ORDER BY sort, id LIMIT 1")


def for_user(db, user, wanted=None):
    """Учреждение, в котором сейчас работает пользователь: выбранное (wanted), если оно ему открыто, иначе своё,
    иначе первое открытое. Открытые — из карточки пользователя портала (user['org_access']); подмена номера в
    сессии ничего не даёт."""
    if not user:
        return None
    acc = user.get("org_access")
    if acc is None:  # без портала — как раньше
        if user["all_orgs"]:
            return get(db, wanted) or get(db, user["org_id"]) or first(db)
        return get(db, user["org_id"])
    for oid in (wanted, user["org_id"], *acc):
        if oid in acc and get(db, oid):
            return get(db, oid)
    return None


def save(db, f, oid=None):
    name = " ".join(str(f.get("name") or "").split())
    if not name:
        raise OrgError("Укажите название учреждения")
    other = db.value("SELECT id FROM orgs WHERE name_key = :k", k=norm(name))
    if other and other != oid:
        raise OrgError(f"Учреждение «{name}» уже есть")
    vals = dict(n=name, k=norm(name), p=" ".join(str(f.get("prefix") or "").split()) or name,
                note=str(f.get("note") or "").strip())
    if oid:
        db.run("UPDATE orgs SET name = :n, name_key = :k, prefix = :p, note = :note WHERE id = :id", id=oid, **vals)
        return oid
    with db.tx():
        oid = db.insert("INSERT INTO orgs(name, name_key, prefix, note, sort) "
                        "VALUES(:n, :k, :p, :note, (SELECT COALESCE(max(sort), 0) + 10 FROM orgs)) RETURNING id", **vals)
        categories.create_default(db, oid)
    return oid


def delete(db, oid):
    """Удалить пустое учреждение. Пользователи остаются без учреждения — их переводит администратор."""
    for t in DATA_TABLES:
        if db.value(f"SELECT 1 FROM {t} WHERE org_id = :id LIMIT 1", id=oid):
            raise OrgError("В учреждении есть заявки, сотрудники или справочники — удалить можно только пустое")
    if db.value("SELECT count(*) FROM orgs") <= 1:
        raise OrgError("Это последнее учреждение")
    db.run("DELETE FROM orgs WHERE id = :id", id=oid)


# ---------- настройки учреждения ----------

def setting(db, oid, key, default=""):
    v = db.value("SELECT value FROM org_settings WHERE org_id = :o AND key = :k", o=oid, k=key)
    return default if v is None else v


def put_setting(db, oid, key, value):
    db.run("INSERT INTO org_settings(org_id, key, value) VALUES(:o, :k, :v) "
           "ON CONFLICT (org_id, key) DO UPDATE SET value = EXCLUDED.value", o=oid, k=key, v=str(value))
