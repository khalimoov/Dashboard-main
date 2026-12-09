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


def access_of(db, user_id):
    """{id учреждения: 'view' | 'work'} из карточки пользователя (без поправки на администратора)."""
    return {r["org_id"]: r["level"] for r in db.all("SELECT org_id, level FROM user_orgs WHERE user_id = :u", u=user_id)}


def save_access(db, user_id, levels, home_org_id=None):
    """Права по учреждениям: levels — {id учреждения: 'view' | 'work'}; основное учреждение — всегда «работать»."""
    levels = {int(k): v for k, v in levels.items() if v in ("view", "work")}
    if home_org_id:
        levels[int(home_org_id)] = "work"
    db.run("DELETE FROM user_orgs WHERE user_id = :u", u=user_id)
    for oid, lvl in levels.items():
        db.run("INSERT INTO user_orgs(user_id, org_id, level) VALUES(:u, :o, :l) ON CONFLICT DO NOTHING",
               u=user_id, o=oid, l=lvl)
    return levels


def seed_access(db, tasks_db=None, log=print):
    """Один раз: права «все учреждения» из прежних настроек приложений — в общую таблицу core.user_orgs.
    «Mercury», администратор во всех учреждениях — работать во всех; «Athena»: администратор — работать во всех,
    «все учреждения (просмотр)» — смотреть все; «TO DO» — учреждения его групп — работать. Ничьи права не сужаются."""
    if db.value("SELECT 1 FROM settings WHERE key = 'user_orgs_seeded'"):
        return
    every = [r["id"] for r in db.all("SELECT id FROM orgs")]
    users = db.all("SELECT id FROM users WHERE deleted_at IS NULL AND NOT is_admin")
    want = {}

    def give(uid, oid, lvl):
        cur = want.setdefault(uid, {}).get(oid)
        if cur != "work":
            want[uid][oid] = lvl

    for u in users:
        for a in apps.all_apps():
            try:
                p = a.profile(u["id"])
            except Exception:  # noqa: BLE001 — приложение без профилей: пропускаем
                p = None
            if not p or not p.get("active"):
                continue
            if a.key == "zayavki" and p.get("all_orgs"):
                for oid in every:
                    give(u["id"], oid, "work")
            if a.key == "asset":
                if p.get("role_id") == "role_admin":
                    for oid in every:
                        give(u["id"], oid, "work")
                elif p.get("all_orgs"):
                    for oid in every:
                        give(u["id"], oid, "view")
    if tasks_db is not None:
        for r in tasks_db.all("SELECT DISTINCT m.user_id, t.org_id FROM tasks.team_members m JOIN tasks.teams t ON t.id = m.team_id"):
            give(r["user_id"], r["org_id"], "work")
    n = 0
    with db.tx():
        for uid, levels in want.items():
            for oid, lvl in levels.items():
                n += 1
                db.run("INSERT INTO user_orgs(user_id, org_id, level) VALUES(:u, :o, :l) "
                       "ON CONFLICT (user_id, org_id) DO UPDATE SET level = CASE WHEN user_orgs.level = 'work' "
                       "THEN 'work' ELSE EXCLUDED.level END", u=uid, o=oid, l=lvl)
        db.run("INSERT INTO settings(key, value) VALUES('user_orgs_seeded', '1') ON CONFLICT (key) DO NOTHING")
    if n:
        log(f"  права по учреждениям: перенесено из разделов {n}")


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
            aid = _spare(db, app)
            if aid:  # пустая установка: заводское учреждение приложения («Основное») становится этим
                app.rename_org(aid, name, note)
            else:
                aid = app.create_org(name, note)
            db.run(f"UPDATE orgs SET {LINK[app.key]} = :a WHERE id = :id", a=aid, id=oid)
        except AppError as e:
            errors.append(str(e))
    ensure_owner(db)
    if errors:
        raise OrgError("Учреждение заведено, но не во всех приложениях: " + "; ".join(errors))
    return oid


def _spare(db, app):
    """Единственное учреждение приложения, ни к чему не привязанное и пустое, — заводское пустой установки
    (его «Учёт» заводит сам, со своими разделами). Иначе None."""
    have = app.list_orgs()
    if len(have) != 1 or db.value(f"SELECT 1 FROM orgs WHERE {LINK[app.key]} = :a", a=have[0]["id"]):
        return None
    return have[0]["id"] if app.org_summary(have[0]["id"]) == "пусто" else None


def ensure_owner(db, log=None):
    """Главный администратор портала — всегда полный администратор во всех приложениях и всех учреждениях:
    доступ ему не выдают вручную. Зовётся при запуске, после заведения/привязки учреждения и после правки его
    карточки. Своего учреждения нет — первое; в «Учёте» доступ появляется вместе с первым учреждением."""
    first = db.one("SELECT * FROM orgs ORDER BY sort, id LIMIT 1")
    for u in db.all("SELECT * FROM users WHERE is_owner AND is_admin AND active AND deleted_at IS NULL"):
        if not u["org_id"] and first:
            db.run("UPDATE users SET org_id = :o WHERE id = :id", o=first["id"], id=u["id"])
            u = db.one("SELECT * FROM users WHERE id = :id", id=u["id"])
        for app in apps.all_apps():
            p = app.profile(u["id"])
            if app.is_full_admin(p):
                continue
            col = LINK[app.key]
            aid = (app_org_id(db, u["org_id"], app.key) if u["org_id"] else None) or \
                db.value(f"SELECT {col} FROM orgs WHERE {col} IS NOT NULL ORDER BY sort, id LIMIT 1")
            try:
                app.save_profile(u, aid, app.admin_form(p))
                if log:
                    log(f"  {u['login']}: полный доступ в «{app.title}»")
            except AppError as e:  # «Учёт» без единого учреждения — подождёт первого
                if log:
                    log(f"  {u['login']}: «{app.title}» — {e}")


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


def loose(name):
    """Название для сравнения: без регистра, кавычек и лишних пробелов — «РУ "Кизилкум"» = «РУ Кизилкум»."""
    s = norm(name)
    for ch in "\"'«»“”„‘’`":
        s = s.replace(ch, "")
    return " ".join(s.split())


def reconcile(db, log=print):
    """Связать учреждения приложений с учреждениями портала по названию (без учёта кавычек и регистра); учреждениям
    портала, которых нет в приложении, — завести их там. Вызывается при каждом запуске.
    Новых учреждений портала отсюда НЕ появляется: учреждения заводит только администратор. Учреждение приложения,
    которое не с чем связать (напр. пришло с переносом данных под другим названием), ждёт его решения в
    «Администрирование → Учреждения» (link / merge / app_delete)."""
    waiting = {}  # приложение -> есть несвязанные учреждения: тогда своё пустое не заводим, а ждём решения
    for app in apps.all_apps():
        col = LINK[app.key]
        app_orgs = app.list_orgs()
        have = {ao["id"] for ao in app_orgs}
        # ссылки на учреждения, которых в приложении больше нет (напр. его данные заменили переносом)
        for r in db.all(f"SELECT id, {col} AS a FROM orgs WHERE {col} IS NOT NULL"):
            if r["a"] not in have:
                db.run(f"UPDATE orgs SET {col} = NULL WHERE id = :id", id=r["id"])
        linked = {r[col] for r in db.all(f"SELECT {col} FROM orgs WHERE {col} IS NOT NULL")}
        for ao in app_orgs:
            if ao["id"] in linked:
                continue
            free = [o for o in db.all(f"SELECT * FROM orgs WHERE {col} IS NULL") if loose(o["name"]) == loose(ao["name"])]
            if free:
                db.run(f"UPDATE orgs SET {col} = :a WHERE id = :id", a=ao["id"], id=free[0]["id"])
                linked.add(ao["id"])
                log(f"  учреждение «{ao['name']}» в «{app.title}» связано с «{free[0]['name']}»")
            else:
                waiting[app.key] = True
                log(f"  [!] учреждение «{ao['name']}» в «{app.title}» ни с чем не связано — "
                    "решите в «Администрирование → Учреждения»")
    # учреждения портала, которых нет в приложении, — завести там (кроме случая, когда в приложении есть
    # несвязанные: скорее всего это они и есть под другим названием — привяжет администратор)
    for o in db.all("SELECT * FROM orgs ORDER BY sort, id"):
        for app in apps.all_apps():
            col = LINK[app.key]
            if o[col] or waiting.get(app.key):
                continue
            try:
                aid = app.create_org(o["name"], o["note"])
                db.run(f"UPDATE orgs SET {col} = :a WHERE id = :id", a=aid, id=o["id"])
                log(f"  учреждение «{o['name']}» заведено в «{app.title}»")
            except AppError as e:
                log(f"  [ВНИМАНИЕ] учреждение «{o['name']}» не заведено в «{app.title}»: {e}")


# ------------------------------------------------------------------ учреждения в приложениях (администратор)

def app_view(db):
    """Для страницы «Учреждения»: по каждому приложению — его учреждения, что в них лежит и к какому учреждению
    портала каждое привязано. [{key, title, orgs: [{id, name, summary, core_id}]}]"""
    out = []
    for app in apps.all_apps():
        col = LINK[app.key]
        by_app = {r[col]: r["id"] for r in db.all(f"SELECT id, {col} FROM orgs WHERE {col} IS NOT NULL")}
        rows = []
        for ao in app.list_orgs():
            try:
                summary = app.org_summary(ao["id"])
            except Exception:  # noqa: BLE001 — сводка не важнее страницы
                summary = ""
            rows.append(dict(id=ao["id"], name=ao["name"], summary=summary, core_id=by_app.get(ao["id"])))
        out.append(dict(key=app.key, title=app.title, orgs=rows))
    return out


def _app(key):
    app = apps.get(key)
    if not app:
        raise OrgError("Нет такого приложения")
    return app


def _app_org(app, aid):
    """Учреждение приложения по id из формы (у «Заявок» id — число, у «Учёта» — строка) — или ошибка."""
    for ao in app.list_orgs():
        if str(ao["id"]) == str(aid):
            return ao
    raise OrgError(f"В «{app.title}» нет такого учреждения")


def link(db, app_key, app_org_id, core_id):
    """Привязать учреждение приложения к учреждению портала (прежние привязки обоих снимаются). Название в
    приложении становится как в портале. -> (учреждение портала, учреждение приложения)."""
    app = _app(app_key)
    col = LINK[app.key]
    ao = _app_org(app, app_org_id)
    o = get(db, core_id)
    if not o:
        raise OrgError("Нет такого учреждения портала")
    try:  # сначала имя (может не выйти: такое же название у другого учреждения приложения), потом привязка
        app.rename_org(ao["id"], o["name"], o["note"])
    except AppError as e:
        raise OrgError(f"{e} — сначала удалите лишнее учреждение с таким названием в «{app.title}»") from e
    old = o[col]
    db.run(f"UPDATE orgs SET {col} = NULL WHERE {col} = :a OR id = :id", a=ao["id"], id=o["id"])
    db.run(f"UPDATE orgs SET {col} = :a WHERE id = :id", a=ao["id"], id=o["id"])
    if old and old != ao["id"]:
        app.move_users(old, ao["id"])  # пользователи приложения из прежнего учреждения — в привязанное
    ensure_owner(db)
    return o, ao


def app_delete(db, app_key, app_org_id):
    """Удалить лишнее учреждение в приложении — только не привязанное и пустое. -> его название."""
    app = _app(app_key)
    ao = _app_org(app, app_org_id)
    holder = db.one(f"SELECT name FROM orgs WHERE {LINK[app.key]} = :a", a=ao["id"])
    if holder:
        raise OrgError(f"«{ao['name']}» в «{app.title}» привязано к «{holder['name']}» — удалить можно только "
                       "непривязанное (или объедините учреждения портала)")
    try:
        app.delete_org(ao["id"])
    except AppError as e:
        raise OrgError(str(e)) from e
    return ao["name"]
