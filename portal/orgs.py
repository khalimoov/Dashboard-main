"""Учреждения портала. В каждом приложении у учреждения своя строка (там его данные и свои настройки) —
портал держит их в согласии: заводит, переименовывает и удаляет сразу везде."""
from . import apps
from .apps import AppError, norm


class OrgError(ValueError):
    pass


LINK = {"zayavki": "zayavki_org_id", "asset": "asset_org_id"}


def all_orgs(db):
    return db.all("SELECT o.*, (SELECT count(*) FROM users u WHERE u.org_id = o.id AND u.deleted_at IS NULL) "
                  "AS nusers FROM orgs o ORDER BY o.sort, o.name")


def get(db, oid):
    return db.one("SELECT * FROM orgs WHERE id = :id", id=oid) if oid else None


def app_org_id(db, core_org_id, app_key):
    """id учреждения в приложении по учреждению портала."""
    o = get(db, core_org_id)
    return o[LINK[app_key]] if o else None


def _clean(name):
    return " ".join(str(name or "").split())


def create(db, name, note=""):
    name = _clean(name)
    if not name:
        raise OrgError("Укажите название учреждения")
    if db.value("SELECT 1 FROM orgs WHERE name_key = :k", k=norm(name)):
        raise OrgError(f"Учреждение «{name}» уже есть")
    oid = db.insert("INSERT INTO orgs(name, name_key, note, sort) VALUES(:n, :k, :note, "
                    "(SELECT COALESCE(max(sort), 0) + 10 FROM orgs)) RETURNING id", n=name, k=norm(name), note=note)
    errors = []
    for app in apps.all_apps():
        try:
            aid = app.create_org(name, note)
            db.run(f"UPDATE orgs SET {LINK[app.key]} = :a WHERE id = :id", a=aid, id=oid)
        except AppError as e:
            errors.append(str(e))
    if errors:
        raise OrgError("Учреждение заведено, но не во всех приложениях: " + "; ".join(errors))
    return oid


def rename(db, oid, name, note=""):
    o = get(db, oid)
    name = _clean(name)
    if not o or not name:
        raise OrgError("Укажите название учреждения")
    other = db.value("SELECT id FROM orgs WHERE name_key = :k", k=norm(name))
    if other and other != oid:
        raise OrgError(f"Учреждение «{name}» уже есть")
    db.run("UPDATE orgs SET name = :n, name_key = :k, note = :note WHERE id = :id",
           n=name, k=norm(name), note=note, id=oid)
    for app in apps.all_apps():
        if o[LINK[app.key]]:
            try:
                app.rename_org(o[LINK[app.key]], name, note)
            except AppError as e:
                raise OrgError(str(e)) from e


def delete(db, oid):
    o = get(db, oid)
    if not o:
        return
    if db.value("SELECT count(*) FROM orgs") <= 1:
        raise OrgError("Это последнее учреждение")
    if db.value("SELECT 1 FROM users WHERE org_id = :id AND deleted_at IS NULL LIMIT 1", id=oid):
        raise OrgError("В учреждении работают пользователи — сначала переведите их в другое")
    busy = [why for app in apps.all_apps() if o[LINK[app.key]] for why in [app.org_busy(o[LINK[app.key]])] if why]
    if busy:
        raise OrgError("Удалить можно только пустое учреждение: " + "; ".join(busy))
    for app in apps.all_apps():
        if o[LINK[app.key]]:
            try:
                app.delete_org(o[LINK[app.key]])
            except AppError as e:
                raise OrgError(str(e)) from e
    db.run("DELETE FROM orgs WHERE id = :id", id=oid)


def reconcile(db, log=print):
    """Связать учреждения приложений с учреждениями портала (по названию) и завести недостающие.
    Вызывается при каждом запуске: после переноса данных и после правок в обход портала всё сходится само."""
    for app in apps.all_apps():
        col = LINK[app.key]
        linked = {r[col] for r in db.all(f"SELECT {col} FROM orgs WHERE {col} IS NOT NULL")}
        for ao in app.list_orgs():
            if ao["id"] in linked:
                continue
            core = db.one(f"SELECT * FROM orgs WHERE name_key = :k AND {col} IS NULL", k=norm(ao["name"]))
            if core:
                db.run(f"UPDATE orgs SET {col} = :a WHERE id = :id", a=ao["id"], id=core["id"])
            else:
                db.run(f"INSERT INTO orgs(name, name_key, note, sort, {col}) VALUES(:n, :k, :note, "
                       "(SELECT COALESCE(max(sort), 0) + 10 FROM orgs), :a)",
                       n=_clean(ao["name"]), k=norm(ao["name"]), note=ao.get("note") or "", a=ao["id"])
                log(f"  учреждение «{ao['name']}» из «{app.title}» добавлено в портал")
        # ссылки на удалённые в приложении учреждения
        have = {ao["id"] for ao in app.list_orgs()}
        for r in db.all(f"SELECT id, {col} AS a FROM orgs WHERE {col} IS NOT NULL"):
            if r["a"] not in have:
                db.run(f"UPDATE orgs SET {col} = NULL WHERE id = :id", id=r["id"])
    # учреждения портала, которых нет в приложении, — завести там
    for o in db.all("SELECT * FROM orgs ORDER BY sort, id"):
        for app in apps.all_apps():
            col = LINK[app.key]
            if not o[col]:
                try:
                    aid = app.create_org(o["name"], o["note"])
                    db.run(f"UPDATE orgs SET {col} = :a WHERE id = :id", a=aid, id=o["id"])
                    log(f"  учреждение «{o['name']}» заведено в «{app.title}»")
                except AppError as e:
                    log(f"  [ВНИМАНИЕ] учреждение «{o['name']}» не заведено в «{app.title}»: {e}")
