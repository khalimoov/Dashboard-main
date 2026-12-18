"""Приложения портала и связь с ними: учреждения, профиль пользователя (что ему можно в приложении), загрузка
сотрудников из AD, цифры для дашборда.

Каждое приложение живёт в своей схеме базы со своими таблицами — портал работает с ними через их же код
(«Mercury» — пакет zayavki, «Athena» — модуль asset_app). Регистрирует приложения run.py: register(...).
"""
import json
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
    title = "Mercury"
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

    def move_users(self, old, new):
        """Пользователи «Заявок» из учреждения old — в new (old сейчас удалят или отвяжут)."""
        with self.pool.connection() as db:
            db.run("UPDATE users SET org_id = :n WHERE org_id = :o", n=new, o=old)

    def org_summary(self, oid):
        """Что лежит в учреждении — для «Администрирование → Учреждения»."""
        with self.pool.connection() as db:
            r = db.one("SELECT (SELECT count(*) FROM requests WHERE org_id = :o) AS req, "
                       "(SELECT count(*) FROM persons WHERE org_id = :o) AS per", o=oid)
        return f"заявок {r['req']}, сотрудников {r['per']}" if r["req"] or r["per"] else "пусто"

    # ---------- пользователь ----------
    def profile(self, core_user_id):
        with self.pool.connection() as db:
            return db.one("SELECT * FROM users WHERE core_user_id = :c AND deleted_at IS NULL", c=core_user_id)

    def has_access(self, core_user_id):
        p = self.profile(core_user_id)
        return bool(p and p["active"])

    @staticmethod
    def is_full_admin(p):
        return bool(p and p["active"] and p["role"] == "admin" and p["all_orgs"])

    @staticmethod
    def admin_form(p=None):
        """Форма профиля «полный администратор» — для главного администратора портала (orgs.ensure_owner)."""
        return dict(on=True, role="admin", pages=[], all_orgs=True)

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
        from zayavki.constants import PAGES, RIGHTS_ONLY, ROLE_HINTS, ROLES
        from zayavki.services import categories as cats
        with self.pool.connection() as db:
            p = db.one("SELECT * FROM users WHERE core_user_id = :c AND deleted_at IS NULL",
                       c=core_user["id"]) if core_user else None
            cat_pages = [(cats.page(c["id"]), "Заявки: " + c["name"]) for c in
                         (cats.all_cats(db, zayavki_org_id) if zayavki_org_id else [])]
        return dict(profile=p, roles=ROLES, hints=ROLE_HINTS, pages=cat_pages + list(PAGES.items()),
                    on=bool(p and p["active"]),
                    role=p["role"] if p else "operator",
                    checked=set(p["pages"]) if p else {k for k, _ in cat_pages} | (set(PAGES) - RIGHTS_ONLY),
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

    def ad_sync_one(self, cfg, o, rec):
        """Одна учётка AD (только что заведена или исправлена) — в справочник учреждения o. -> взяли ли её."""
        from zayavki.services import ad_sync
        from . import ad
        if not o["zayavki_org_id"]:
            return False
        with self.pool.connection() as db, db.tx():
            res = ad_sync.apply(db, ad.zayavki_cfg(cfg, o["ad"]), [rec], o["zayavki_org_id"], partial=True)
        return not res["skipped_disabled"] and not res["excluded"]

    def ensure_employee(self, e, zayavki_org_id):
        """Сотрудник без AD из общего списка портала -> карточка «Mercury» (связанная employee_id)."""
        from zayavki.services import persons as zp
        with self.pool.connection() as db:
            p = db.one("SELECT * FROM persons WHERE employee_id = :e", e=e["id"])
            if not p:
                p = db.one("SELECT * FROM persons WHERE org_id = :o AND employee_id IS NULL AND ad_guid IS NULL "
                           "AND fio_key = :k ORDER BY id LIMIT 1", o=zayavki_org_id, k=zp.norm(e["name"]))
            vals = dict(fio=e["name"], position=e["position"] or "", phone=e["phone"] or "",
                        department=e["department"] or "", subdivision=e["subdivision"] or "")
            with db.tx():
                if p:
                    full = zp.get(db, p["id"])
                    zp.update_card(db, full, {k: (full or {}).get(k, "") for k in zp.MANUAL_FIELDS} | vals | {"short_fio": ""})
                    pid = p["id"]
                else:
                    pid = zp.create_manual(db, zayavki_org_id, vals)
                db.run("UPDATE persons SET employee_id = :e, login = :l WHERE id = :id", e=e["id"], l=e["login"] or "", id=pid)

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
    title = "Athena"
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

    def move_users(self, old, new):
        """Сотрудники ИТ «Учёта» из учреждения old — в new."""
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("update staff set org_id = %s where org_id = %s", (new, old))

    def org_summary(self, oid):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("""select (select count(*) from item i join registry r on r.id = i.registry_id
                                    where r.org_id = %(o)s) as items,
                                  (select count(*) from person where org_id = %(o)s) as people""", {"o": oid})
            r = cur.fetchone()
        return f"техники {r['items']}, сотрудников {r['people']}" if r["items"] or r["people"] else "пусто"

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

    @staticmethod
    def is_full_admin(p):
        return bool(p and p["active"] and p["role_id"] == "role_admin")  # роль «Администратор» видит все учреждения

    @staticmethod
    def admin_form(p=None):
        """Форма профиля «полный администратор»; должность и «мастер» — как были."""
        return dict(on=True, role="role_admin", position=(p["position"] if p else "") or "",
                    is_master="1" if p and p["is_master"] else "", all_orgs="1" if p and p.get("all_orgs") else "")

    def roles(self):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("select id, name, descr from role order by sort, name")
            return cur.fetchall()

    def role_names(self):
        return {r["id"]: r["name"] for r in self.roles()}

    def role_of(self, profile):
        if profile["role_id"] == "role_admin":
            return "администратор"
        acc = self._access(profile["role_id"])[1]
        edit = [r["name"] for r in self.sections() if acc.get(r["key"]) == "edit"]
        return ("правит: " + ", ".join(edit) if edit else "просмотр") + (" · мастер" if profile["is_master"] else "")

    def sections(self):
        """Разделы учёта для галочек — по исходному имени («equipment» — и «org_…_equipment»), без повторов."""
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("""select r.id, r.name, r.icon from registry r left join org o on o.id = r.org_id
                            order by (r.org_id = 'org_main') desc, o.sort, o.name, r.sort, r.name""")
            rows = cur.fetchall()
        out, seen = [], set()
        for r in rows:
            k = self.m.reg_base(r["id"])
            if k not in seen:
                seen.add(k)
                out.append(dict(key=k, name=r["name"], icon=r["icon"] or ""))
        return out

    def _access(self, role_id):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("select perms, reg_access from role where id = %s", (role_id or "role_view",))
            r = cur.fetchone() or {}
        return list(r.get("perms") or []), dict(r.get("reg_access") or {})

    def form_data(self, core_user, asset_org_id):
        """Права в «Athena» — галочками в карточке пользователя портала: по каждому разделу «Правит» (видят все),
        по IP-адресам, накладным и справочникам — «Видит» и «Правит», и «Мастер» (список мастеров при ремонте)."""
        p = self.profile(core_user["id"]) if core_user else None
        _perms, acc = self._access(p["role_id"] if p and p["role_id"] != "role_admin" else "role_view")
        regs = [dict(r, level="edit" if acc.get(r["key"]) == "edit" else "view") for r in self.sections()]
        areas = [dict(key=k, title=t, group=g, level=self.m.area_level(acc, k, g)) for k, _c, t, g in self.m.AREAS]
        return dict(profile=p, on=bool(p and p["active"]), regs=regs, areas=areas,
                    is_master=bool(p and p["is_master"]), all_orgs=bool(p and p.get("all_orgs")),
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
            if not asset_org_id:
                raise AppError(f"«{self.title}»: укажите пользователю учреждение")
            if not p:  # прежний пользователь «Учёта» с тем же логином — привязываем
                cur.execute("select * from staff where lower(login) = lower(%s) and core_user_id is null",
                            (core_user["login"],))
                p = cur.fetchone()
            # должность — одна, из карточки пользователя портала; там пусто — остаётся прежняя в «Учёте»
            pos = (core_user.get("position") or "").strip() or (form.get("position") or "").strip() or \
                ((p["position"] or "") if p else "")
            if form.get("role") == "role_admin":  # администратор и руководитель портала — общая роль «Администратор»
                role, master = "role_admin", bool(p and p["is_master"])
            else:  # права — свои, из галочек карточки (своя строка в role)
                sid = p["id"] if p else "st_" + secrets.token_hex(6)
                role, master = self.m.personal_role_id(sid), bool(form.get("is_master"))
                old_perms, old_acc = self._access(p["role_id"] if p and p["role_id"] != "role_admin" else "role_view")
                acc = {k: v for k, v in old_acc.items() if not k.startswith("@")}  # разделы других учреждений — как были
                edit, see = set(form.get("edit") or []), set(form.get("see") or [])
                for r in self.sections():
                    acc[r["key"]] = "edit" if r["key"] in edit else "view"
                for k, _c, _t, g in self.m.AREAS:
                    acc[k] = "edit" if k in edit else "view" if (k in see or g == "ledger") else "none"
                cur.execute("""insert into role (id, name, descr, perms, reg_access, builtin, sort)
                               values (%s, %s, 'Права из карточки пользователя портала', %s, %s, false, 100)
                               on conflict (id) do update set name = excluded.name, reg_access = excluded.reg_access""",
                            (role, self.m.personal_role_name(core_user["name"], sid), json.dumps([x for x in old_perms if x != "admin"]),
                             json.dumps(acc)))
            vals = (core_user["name"], pos, role, master,
                    bool(form.get("all_orgs")), asset_org_id, "ad" if core_user["source"] == "ad" else "local",
                    core_user["id"])
            if p:
                cur.execute("""update staff set full_name = %s, position = %s, role_id = %s, is_master = %s,
                                      all_orgs = %s, org_id = %s, auth = %s, core_user_id = %s, active = true,
                                      can_edit = true, login = %s, pass_hash = null where id = %s""",
                            vals + (core_user["login"], p["id"]))
            else:
                cur.execute("""insert into staff (id, full_name, position, role_id, is_master, all_orgs, org_id,
                                                  auth, core_user_id, active, can_edit, login)
                               values (%s,%s,%s,%s,%s,%s,%s,%s,%s,true,true,%s)""",
                            ((sid if role != "role_admin" else "st_" + secrets.token_hex(6)),) + vals + (core_user["login"],))

    def ensure_employee(self, e, asset_org_id):
        """Сотрудник без AD из общего списка портала -> сотрудник «Athena» (связанный employee_id): за ним можно
        закрепить рацию, телефон и любую другую технику."""
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("select id from person where employee_id = %s", (e["id"],))
            r = cur.fetchone()
            if not r:
                cur.execute("""select id from person where org_id = %s and employee_id is null and ad_guid is null
                                 and lower(btrim(name)) = lower(btrim(%s)) order by id limit 1""", (asset_org_id, e["name"]))
                r = cur.fetchone()
            ref = lambda t, n: self.m.adsync._find_ref(cur, t, n, asset_org_id) if (n or "").strip() else None  # noqa: E731
            div = ref("division", e["subdivision"])
            dep = ref("department", e["department"])
            place = None  # место работы — только из заведённых мест, как при загрузке из AD (поле «Кабинет»)
            if (e.get("office") or "").strip():
                place, _why = self.m.adsync._match_place(self.m.adsync._place_index(cur, asset_org_id), e["office"], div)
            if r:
                cur.execute("""update person set name = %s, position = %s, phone = coalesce(nullif(%s, ''), phone),
                                      division_id = coalesce(%s, division_id), department_id = coalesce(%s, department_id),
                                      place_id = coalesce(%s, place_id), employee_id = %s where id = %s""",
                            (e["name"], e["position"] or "", e["phone"] or "", div, dep, place, e["id"], r["id"]))
            else:
                cur.execute("""insert into person (id, name, position, division_id, department_id, place_id, phone, email,
                                                   org_id, employee_id) values (%s,%s,%s,%s,%s,%s,%s,'',%s,%s)""",
                            ("u" + secrets.token_hex(7), e["name"], e["position"] or "", div, dep, place, e["phone"] or "",
                             asset_org_id, e["id"]))

    def person_ips(self, employee_id, ad_guid):
        """IP-адреса компьютеров, числящихся за сотрудником, — для заявок Mercury: [{ip, inv, type}].
        Компьютер — запись раздела «ПК» или с характеристикой «Имя ПК в AD»; списанные не в счёт."""
        if not employee_id and not ad_guid:
            return []
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("""select i.inv, coalesce(t.name, '') as type, btrim(kv.value) as ip
                             from item i
                             join person p on p.id = i.owner_id
                             join registry r on r.id = i.registry_id
                             left join item_type t on t.id = i.type_id
                            cross join lateral jsonb_each_text(i.specs) as kv(key, value)
                             join spec s on s.id = split_part(kv.key, '#', 1) and s.kind = 'ip'
                            where (p.employee_id = %(e)s or lower(p.ad_guid) = lower(%(g)s))
                              and i.status not in ('Списано', 'На списание') and btrim(kv.value) <> ''
                              and not coalesce(i.specs_none, '{}'::jsonb) ? kv.key
                              and (r.id = 'equipment' or right(r.id, 10) = '_equipment'
                                   or exists (select 1 from spec a where a.kind = 'adpc' and i.specs ? a.id))
                            order by i.inv, s.sort, kv.key""", {"e": employee_id, "g": ad_guid or None})
            out, seen = [], set()
            for x in cur.fetchall():
                if x["ip"] not in seen:
                    seen.add(x["ip"])
                    out.append(dict(ip=x["ip"], inv=x["inv"] or "", type=x["type"]))
        return out

    def person_pcs(self, employee_id, ad_guid):
        """Компьютеры, числящиеся за сотрудником, — для строки «Рабочая станция» заявок Mercury. Какие записи считать
        компьютером — как в person_ips. defs — характеристики этих записей: {id: {name, unit, kind}}."""
        if not employee_id and not ad_guid:
            return [], {}
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("""select i.id, i.inv, i.status, i.specs, i.specs_none, i.spec_slots,
                                  coalesce(t.name, '') as type, coalesce(pl.name, '') as place
                             from item i
                             join person p on p.id = i.owner_id
                             join registry r on r.id = i.registry_id
                             left join item_type t on t.id = i.type_id
                             left join place pl on pl.id = i.place_id
                            where (p.employee_id = %(e)s or lower(p.ad_guid) = lower(%(g)s))
                              and i.status not in ('Списано', 'На списание')
                              and (r.id = 'equipment' or right(r.id, 10) = '_equipment'
                                   or exists (select 1 from spec a where a.kind = 'adpc' and i.specs ? a.id))
                            order by i.inv, i.id""", {"e": employee_id, "g": ad_guid or None})
            items = cur.fetchall()
            ids = sorted({k.split("#", 1)[0] for x in items for k in x["specs"] or {}})
            cur.execute("select id, name, unit, kind from spec where id = any(%s)", (ids,))
            return items, {s["id"]: s for s in cur.fetchall()}

    def place_names(self, asset_org_id):
        """Места учреждения для подсказки «Место работы»: название, а если такое есть в нескольких зданиях —
        «Здание, название» (так его однозначно найдёт ensure_employee)."""
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("""select p.name, coalesce(b.name, '') as bld from place p left join building b on b.id = p.building_id
                            where p.org_id = %s""", (asset_org_id,))
            rows = cur.fetchall()
        key = lambda s: " ".join((s or "").split()).lower()  # noqa: E731
        n = {}
        for r in rows:
            n[key(r["name"])] = n.get(key(r["name"]), 0) + 1
        return sorted({(f"{r['bld'].strip()}, " if n[key(r["name"])] > 1 and r["bld"].strip() else "") + r["name"].strip()
                       for r in rows if (r["name"] or "").strip()}, key=str.lower)

    def update_identity(self, core_user, asset_org_id):
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("""update staff set full_name = %s, login = %s, auth = %s, org_id = coalesce(%s, org_id),
                                  position = coalesce(nullif(%s, ''), position)
                            where core_user_id = %s""",
                        (core_user["name"], core_user["login"], "ad" if core_user["source"] == "ad" else "local",
                         asset_org_id, (core_user.get("position") or "").strip(), core_user["id"]))

    def delete_profile(self, core_user_id):
        """Строка сотрудника ИТ остаётся (имя в истории техники и ремонтах), входа нет."""
        with self._cur() as conn, conn.cursor() as cur:
            cur.execute("update staff set active = false, login = null, core_user_id = null where core_user_id = %s",
                        (core_user_id,))

    # ---------- AD ----------
    def ad_sync(self, cfg, orgs, user, force=False):
        """Сотрудники «Учёта» — из одной загрузки портала по общему правилу (ad.org_records: папка учреждения без
        исключённых, с признаком учреждения, если он задан); отключённые учётки «Учёт» не берёт."""
        from . import ad
        parts, ok = [], True
        for o in orgs:
            if not o["asset_org_id"] or not o["ad"]["ad_base"].strip():
                continue
            try:
                found, _zcfg = ad.org_records(cfg, orgs, o)
                people = [self._ad_person(r) for r in found if not r["disabled"]]
                with self._cur() as conn, conn.cursor() as cur:
                    stats, _log = self.m.adsync.sync(cur, {}, o["asset_org_id"], people=people)
                    stats["by"] = user["name"] if user else "по расписанию"
                    stats["org"] = o["asset_org_id"]
                    self.m.org_setting_set(cur, o["asset_org_id"], "ldap_last", stats)
                parts.append(f"{o['name']}: найдено {stats['found']}, новых {stats['added']}, "
                             f"обновлено {stats['updated']}"
                             + (f", уже числятся в другом учреждении «Учёта» — {stats['elsewhere']}"
                                if stats.get("elsewhere") else ""))
            except Exception as e:  # noqa: BLE001
                ok = False
                parts.append(f"{o['name']}: {e}")
        return ok, "; ".join(parts) or "ни у одного учреждения не указана папка AD"

    @staticmethod
    def _ad_person(r):
        """Запись общей загрузки (ad.org_records) -> вид, в каком её ждёт adsync.sync."""
        return dict(guid=r["guid"], login=r["login"], name=r["fio"], position=r["position"],
                    department=r["ad_department"], company=r["company"], phone=r["phone"],
                    email=r["email"], office=r["office"],
                    division=r.get("ad_division") or "", emp_type=r.get("emp_type") or "")

    def ad_sync_one(self, cfg, o, rec):
        """Одна учётка AD (только что заведена или исправлена) — в справочник учреждения o. -> взяли ли её."""
        if not o["asset_org_id"] or rec["disabled"]:
            return False
        with self._cur() as conn, conn.cursor() as cur:
            stats, _log = self.m.adsync.sync(cur, {}, o["asset_org_id"], people=[self._ad_person(rec)])
        return bool(stats["added"] or stats["updated"])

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
