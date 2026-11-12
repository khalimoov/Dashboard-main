"""Приложения портала и связь с ними: учреждения, профиль пользователя (что ему можно в приложении), загрузка
сотрудников из AD, цифры для дашборда.

Каждое приложение живёт в своей схеме базы со своими таблицами — портал работает с ними через их же код
(«Заявки ИТ» — пакет zayavki, «Учёт ИТ» — модуль asset_app). Регистрирует приложения run.py: register(...).
"""
import secrets
import traceback

_APPS = []


def register(app):
    _APPS.append(app)


def all_apps():
    return list(_APPS)


def get(key):
    return next((a for a in _APPS if a.key == key), None)


def norm(s):
    return " ".join(str(s or "").lower().replace("ё", "е").split())


class AppError(ValueError):
    pass


# =====================================================================================================================
class ZayavkiApp:
    key = "zayavki"
    title = "Заявки ИТ"
    brand = "Mercury"
    url = "/zayavki/"
    short = "Заявки на доступ"
    descr = "Заявки на доступ к ресурсам, ключи E-Xat, удаление полномочий, хранение заявок (камеры и др.)"

    def __init__(self, flask_app):
        self.flask_app = flask_app
        self.pool = flask_app.extensions["db_pool"]

    # ---------- учреждения ----------
    def list_orgs(self):
        with self.pool.connection() as db:
            return [dict(id=o["id"], name=o["name"], note=o["note"]) for o in
                    db.all("SELECT id, name, note FROM orgs ORDER BY sort, id")]

    def create_org(self, name, note=""):
        from zayavki.services import orgs
        with self.pool.connection() as db:
            try:
                return orgs.save(db, dict(name=name, prefix=name, note=note))
            except orgs.OrgError as e:
                raise AppError(str(e)) from e

    def rename_org(self, oid, name, note=""):
        from zayavki.services import orgs
        with self.pool.connection() as db:
            o = orgs.get(db, oid)
            if not o:
                return
            try:  # префикс в имени файла Word — свой у «Заявок», не трогаем
                orgs.save(db, dict(name=name, prefix=o["prefix"], note=note), oid)
            except orgs.OrgError as e:
                raise AppError(str(e)) from e

    def delete_org(self, oid):
        from zayavki.services import orgs
        with self.pool.connection() as db:
            if not orgs.get(db, oid):
                return
            try:
                orgs.delete(db, oid)
            except orgs.OrgError as e:
                raise AppError(f"«{self.title}»: {e}") from e

    def org_busy(self, oid):
        """Почему учреждение нельзя удалить (есть данные) или пустая строка."""
        from zayavki.services import orgs
        with self.pool.connection() as db:
            for t in orgs.DATA_TABLES:
                if db.value(f"SELECT 1 FROM {t} WHERE org_id = :id LIMIT 1", id=oid):
                    return f"в «{self.title}» есть заявки, сотрудники или справочники"
        return ""

    # ---------- пользователь ----------
    def profile(self, core_user_id):
        with self.pool.connection() as db:
            return db.one("SELECT * FROM users WHERE core_user_id = :c AND deleted_at IS NULL", c=core_user_id)

    def has_access(self, core_user_id):
        p = self.profile(core_user_id)
        return bool(p and p["active"])

    def role_names(self):
        from zayavki.constants import ROLES
        return dict(ROLES)

    def role_of(self, profile):
        """Подпись роли в списке пользователей."""
        if profile["role"] == "admin":
            return "Главный администратор" if profile["all_orgs"] else "Администратор"
        return self.role_names().get(profile["role"], profile["role"])

    def form_data(self, core_user, zayavki_org_id):
        """Что показать в блоке приложения на карточке пользователя."""
        from zayavki.constants import PAGES, ROLE_HINTS, ROLES
        from zayavki.services import categories as cats
        with self.pool.connection() as db:
            p = db.one("SELECT * FROM users WHERE core_user_id = :c AND deleted_at IS NULL",
                       c=core_user["id"]) if core_user else None
            cat_pages = [(cats.page(c["id"]), "Заявки: " + c["name"]) for c in
                         (cats.all_cats(db, zayavki_org_id) if zayavki_org_id else [])]
        return dict(profile=p, roles=ROLES, hints=ROLE_HINTS, pages=cat_pages + list(PAGES.items()),
                    on=bool(p and p["active"]),
                    role=p["role"] if p else "operator",
                    checked=set(p["pages"]) if p else {k for k, _ in cat_pages} | set(PAGES),
                    all_orgs=bool(p and p["all_orgs"]))

    def save_profile(self, core_user, zayavki_org_id, form):
        """Профиль из формы карточки пользователя. form — dict: on, role, pages[], all_orgs."""
        from zayavki.constants import PAGES, ROLES
        from zayavki.services import categories as cats
        with self.pool.connection() as db:
            p = db.one("SELECT * FROM users WHERE core_user_id = :c AND deleted_at IS NULL", c=core_user["id"])
            if not form.get("on"):
                if p and p["active"]:
                    db.run("UPDATE users SET active = false, session_version = session_version + 1 WHERE id = :id",
                           id=p["id"])
                return
            role = form.get("role") if form.get("role") in ROLES else "operator"
            allowed = [cats.page(c["id"]) for c in (cats.all_cats(db, zayavki_org_id) if zayavki_org_id else [])]
            allowed += list(PAGES)
            pages = [x for x in allowed if x in form.get("pages", [])]
            all_orgs = role == "admin" and bool(form.get("all_orgs"))
            if role == "admin" and not pages:
                pages = allowed
            if not pages:
                raise AppError(f"«{self.title}»: отметьте хотя бы одну страницу, которую пользователь будет видеть")
            if not zayavki_org_id and not all_orgs:
                raise AppError(f"«{self.title}»: укажите пользователю учреждение")
            vals = dict(l=core_user["login"], n=core_user["name"], r=role, a=all_orgs, p=pages,
                        s=core_user["source"], o=zayavki_org_id, c=core_user["id"])
            if not p:  # прежний пользователь «Заявок» с тем же логином — привязываем, а не дублируем
                p = db.one("SELECT * FROM users WHERE lower(login) = lower(:l) AND deleted_at IS NULL "
                           "AND core_user_id IS NULL", l=core_user["login"])
            if p:
                db.run("UPDATE users SET login = :l, name = :n, role = :r, all_orgs = :a, pages = CAST(:p AS text[]), "
                       "source = :s, org_id = :o, core_user_id = :c, active = true, must_change_password = false "
                       "WHERE id = :id", id=p["id"], **vals)
            else:
                db.run("INSERT INTO users(login, name, password_hash, role, all_orgs, pages, source, org_id, "
                       "core_user_id) VALUES(:l, :n, '', :r, :a, CAST(:p AS text[]), :s, :o, :c)", **vals)

    def update_identity(self, core_user, zayavki_org_id):
        """Логин, имя, учреждение поменяли в портале — то же в профиле приложения."""
        with self.pool.connection() as db:
            db.run("UPDATE users SET login = :l, name = :n, source = :s, "
                   "org_id = CASE WHEN all_orgs THEN COALESCE(:o, org_id) ELSE :o END WHERE core_user_id = :c "
                   "AND deleted_at IS NULL", l=core_user["login"], n=core_user["name"], s=core_user["source"],
                   o=zayavki_org_id, c=core_user["id"])

    def delete_profile(self, core_user_id):
        """Пользователь удалён в портале: строка остаётся (имя в истории заявок), доступа нет."""
        with self.pool.connection() as db:
            db.run("UPDATE users SET deleted_at = now(), active = false, login = login || '~' || id, "
                   "core_user_id = NULL, session_version = session_version + 1 "
                   "WHERE core_user_id = :c", c=core_user_id)

    # ---------- AD ----------
    def ad_sync(self, cfg, orgs, user, force=False):
        from zayavki.services import ad_sync
        from . import ad
        items = [(o["zayavki_org_id"], o["name"], ad.zayavki_cfg(cfg, o["ad"])) for o in orgs
                 if o["zayavki_org_id"] and o["ad"]["ad_base"].strip()]
        with self.pool.connection() as db:
            uid = db.value("SELECT id FROM users WHERE core_user_id = :c", c=user["id"]) if user else None
            res = ad_sync.run_sync(db, uid, force=force, items=items)
        bad = res.get("error") or any(o["res"].get("error") for o in res.get("orgs", []))
        return not bad and not res.get("blocked"), ad_sync.summary(res)

    def ad_blocked(self):
        """Последняя загрузка не пометила удалёнными массово пропавших — нужна загрузка «всё равно»."""
        from zayavki.services import ad_sync
        with self.pool.connection() as db:
            last = ad_sync.last_log(db)
        return (last["details"] or {}).get("blocked", 0) if last and last["ok"] else 0

    # ---------- дашборд ----------
    def stats(self, core_user_id):
        try:
            with self.pool.connection() as db:
                p = db.one("SELECT * FROM users WHERE core_user_id = :c AND active AND deleted_at IS NULL",
                           c=core_user_id)
                if not p:
                    return []
                # главный администратор «Заявок» — без своего учреждения: берём учреждение из портала
                o = p["org_id"] or db.value("SELECT o.zayavki_org_id FROM core.users u JOIN core.orgs o "
                                            "ON o.id = u.org_id WHERE u.id = :c", c=core_user_id)
                if not o:
                    return []
                return [("заявок", db.value("SELECT count(*) FROM requests WHERE org_id = :o", o=o)),
                        ("сотрудников", db.value("SELECT count(*) FROM persons WHERE org_id = :o "
                                                 "AND ad_state <> 'removed'", o=o))]
        except Exception:  # noqa: BLE001 — цифры на плитке не должны ломать портал
            traceback.print_exc()
            return []


# =====================================================================================================================
class AssetApp:
    key = "asset"
    title = "Учёт ИТ"
    brand = "Athena"
    url = "/asset/"
    short = "Учёт техники"
    descr = "Техника и расходные материалы, ремонты, IP-адреса, накладные, план зданий"

    def __init__(self, module):
        self.m = module  # asset_app

    def _cur(self):
        return self.m.db()

    # ---------- учреждения ----------
    def list_orgs(self):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("select id, name, note from org order by sort, name")
            return cur.fetchall()

    def create_org(self, name, note=""):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("select count(*) as n from org")
            if not cur.fetchone()["n"]:
                # первое учреждение пустой базы: заводские разделы ему заведёт seed() «Учёта» (без приставки)
                cur.execute("insert into org (id, name, note, sort) values ('org_main', %s, %s, 0)", (name, note))
                return "org_main"
            oid = "org_" + secrets.token_hex(4)
            self.m.create_org(cur, oid, name, note)
        return oid

    def rename_org(self, oid, name, note=""):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("update org set name = %s, note = %s where id = %s", (name, note, oid))

    def org_busy(self, oid):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("select count(*) as n from item i join registry r on r.id = i.registry_id "
                        "where r.org_id = %s", (oid,))
            if cur.fetchone()["n"]:
                return f"в «{self.title}» есть техника"
        return ""

    def delete_org(self, oid):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("select 1 from org where id = %s", (oid,))
            if not cur.fetchone():
                return
            why = self.org_busy(oid)
            if why:
                raise AppError(why)
            cur.execute("delete from org where id = %s", (oid,))

    # ---------- пользователь ----------
    def profile(self, core_user_id):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("select * from staff where core_user_id = %s", (core_user_id,))
            return cur.fetchone()

    def has_access(self, core_user_id):
        p = self.profile(core_user_id)
        return bool(p and p["active"])

    def roles(self):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("select id, name, descr from role order by sort, name")
            return cur.fetchall()

    def role_names(self):
        return {r["id"]: r["name"] for r in self.roles()}

    def role_of(self, profile):
        return self.role_names().get(profile["role_id"], "роль не назначена") + (" · мастер" if profile["is_master"]
                                                                                 else "")

    def form_data(self, core_user, asset_org_id):
        p = self.profile(core_user["id"]) if core_user else None
        return dict(profile=p, roles=self.roles(), on=bool(p and p["active"]),
                    role=(p["role_id"] if p else "") or "role_view", is_master=bool(p and p["is_master"]),
                    position=(p["position"] if p else "") or "")

    def save_profile(self, core_user, asset_org_id, form):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("select * from staff where core_user_id = %s", (core_user["id"],))
            p = cur.fetchone()
            if not form.get("on"):
                if p and p["active"]:
                    cur.execute("update staff set active = false where id = %s", (p["id"],))
                    cur.execute("delete from session where staff_id = %s", (p["id"],))
                return
            cur.execute("select id from role where id = %s", (form.get("role") or "",))
            role = (cur.fetchone() or {}).get("id")
            if not role:
                raise AppError(f"«{self.title}»: выберите роль")
            if not asset_org_id:
                raise AppError(f"«{self.title}»: укажите пользователю учреждение")
            if not p:  # прежний пользователь «Учёта» с тем же логином — привязываем
                cur.execute("select * from staff where lower(login) = lower(%s) and core_user_id is null",
                            (core_user["login"],))
                p = cur.fetchone()
            vals = (core_user["name"], (form.get("position") or "").strip(), role, bool(form.get("is_master")),
                    asset_org_id, "ad" if core_user["source"] == "ad" else "local", core_user["id"])
            if p:
                cur.execute("""update staff set full_name = %s, position = %s, role_id = %s, is_master = %s,
                                      org_id = %s, auth = %s, core_user_id = %s, active = true, can_edit = true,
                                      login = %s, pass_hash = null where id = %s""",
                            vals + (core_user["login"], p["id"]))
            else:
                cur.execute("""insert into staff (id, full_name, position, role_id, is_master, org_id, auth,
                                                  core_user_id, active, can_edit, login)
                               values (%s,%s,%s,%s,%s,%s,%s,%s,true,true,%s)""",
                            ("st_" + secrets.token_hex(6),) + vals + (core_user["login"],))

    def update_identity(self, core_user, asset_org_id):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("""update staff set full_name = %s, login = %s, auth = %s, org_id = coalesce(%s, org_id)
                            where core_user_id = %s""",
                        (core_user["name"], core_user["login"], "ad" if core_user["source"] == "ad" else "local",
                         asset_org_id, core_user["id"]))

    def delete_profile(self, core_user_id):
        """Строка сотрудника ИТ остаётся (имя в истории техники и ремонтах), входа нет."""
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("update staff set active = false, login = null, core_user_id = null where core_user_id = %s",
                        (core_user_id,))

    # ---------- AD ----------
    def ad_sync(self, cfg, orgs, user, force=False):
        from . import ad
        parts, ok = [], True
        for o in orgs:
            acfg = ad.asset_cfg(cfg, o["ad"])
            if not o["asset_org_id"] or not acfg["ou"].strip():
                continue
            try:
                with self._cur() as conn, conn.cursor() as cur:
                    stats, _log = self.m.adsync.sync(cur, self.m.adsync.merge_config(acfg, acfg), o["asset_org_id"])
                    stats["by"] = user["name"] if user else "по расписанию"
                    stats["org"] = o["asset_org_id"]
                    self.m.org_setting_set(cur, o["asset_org_id"], "ldap_last", stats)
                parts.append(f"{o['name']}: найдено {stats['found']}, новых {stats['added']}, "
                             f"обновлено {stats['updated']}")
            except Exception as e:  # noqa: BLE001
                ok = False
                parts.append(f"{o['name']}: {e}")
        return ok, "; ".join(parts) or "ни у одного учреждения не указана папка AD"

    # ---------- дашборд ----------
    def stats(self, core_user_id):
        try:
            p = self.profile(core_user_id)
            if not p or not p["active"] or not p["org_id"]:
                return []
            with self._cur() as conn, conn.cursor() as cur:
                cur.execute("select count(*) as n from item i join registry r on r.id = i.registry_id "
                            "where r.org_id = %s", (p["org_id"],))
                items = cur.fetchone()["n"]
                cur.execute("select count(*) as n from repair where org_id = %s and to_date is null",
                            (p["org_id"],))
                rep = cur.fetchone()["n"]
            return [("единиц учёта", items), ("в ремонте", rep)]
        except Exception:  # noqa: BLE001
            traceback.print_exc()
            return []
