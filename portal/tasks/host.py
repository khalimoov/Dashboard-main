"""host.py для портала IT-Portal — положить вместо portal/tasks/host.py при переносе (README, «Перенос в портал»).

Отличия от отдельного запуска:
  * пользователи, вход и учреждения — портала (portal.auth, portal.db, схема core), у людей — фото из профиля;
  * ПК и инв. номера в заявках — записи «Athena» (схема asset), своей таблицы техники нет (STANDALONE = False);
  * ремонт меняет статус записи в «Athena» и пишет строку в её историю — как сделал бы сам «Учёт».

Права роли tasks в чужих схемах — portal/roles.py, GRANTS["tasks"] (список — в README).

Сопоставления:
  учреждение       core.orgs.asset_org_id = asset.org.id; техника учреждения — asset.item → asset.registry.org_id
  за кем числится  asset.person.ad_guid = core.employees.ad_guid (оба из Active Directory)
  оборудование     tasks.equipment ↔ тип / категория «Учёта» по началу названия: «Принтер» ↔ «Принтер лазерный»,
                   «Принтеры»; не нашлось — техника всё равно выбирается, тип заявки остаётся тем, что выбрали
  мастер ремонта   core.users.id = asset.staff.core_user_id (сотрудник ИТ «Учёта»)
"""
from functools import wraps

from flask import jsonify, request

from portal import auth
from portal.auth import current_user  # noqa: F401
from portal.db import get_db as core_db


def login_required(fn):
    """Как portal.auth.login_required, но API модуля (/tasks/api/…) отвечает JSON 401/403, а не страницей входа."""
    page = auth.login_required(fn)

    @wraps(fn)
    def wrapper(*a, **kw):
        if "/api/" in request.path:
            u = current_user()
            if not u:
                return jsonify(error="Нужно войти заново"), 401
            if u["must_change_password"]:
                return jsonify(error="Сначала смените пароль"), 403
            return fn(*a, **kw)
        return page(*a, **kw)
    return wrapper

COLS = "id, login, name, position, active, deleted_at, avatar_v"
STANDALONE = False
ST_WORK, ST_REPAIR, ST_OFF = "В эксплуатации", "В ремонте", "Списано"


def initials(name):
    parts = [p for p in (name or "").replace(".", " ").split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


def person(row):
    return dict(id=row["id"], name=row["name"], login=row["login"], position=row.get("position") or "",
                i=initials(row["name"]), c=row["id"] % 8,
                av=f"/avatar/{row['id']}?v={row['avatar_v']}" if row.get("avatar_v") else None,
                active=bool(row["active"]) and not row.get("deleted_at"))


def users(ids):
    ids = sorted({int(i) for i in ids if i})
    if not ids:
        return {}
    return {r["id"]: person(r) for r in core_db().all(f"SELECT {COLS} FROM users WHERE id = ANY(:ids)", ids=ids)}


def staff():
    return [person(r) for r in core_db().all(
        f"SELECT {COLS} FROM users WHERE active AND deleted_at IS NULL AND (can_tasks OR is_admin OR is_lead) ORDER BY name")]


def masters():
    """Мастера по ремонту — у кого в «Athena» роль «Мастер» (и доступ не закрыт). Никого — пусто:
    тогда мастером можно выбрать любого сотрудника ИТ (staff)."""
    from . import get_db
    try:
        ids = [r["core_user_id"] for r in get_db().all(
            "SELECT core_user_id FROM asset.staff WHERE active AND core_user_id IS NOT NULL "
            "AND (role_id = 'role_master' OR is_master)")]
    except Exception:  # noqa: BLE001 — «Учёта» нет или нет прав: обходимся без списка мастеров
        return []
    if not ids:
        return []
    return [person(r) for r in core_db().all(
        f"SELECT {COLS} FROM users WHERE id = ANY(:i) AND active AND deleted_at IS NULL ORDER BY name", i=ids)]


def by_login(logins):
    logins = sorted({str(x).lower() for x in logins if x})
    if not logins:
        return {}
    rows = core_db().all(f"SELECT {COLS} FROM users WHERE lower(login) = ANY(:l) AND active AND deleted_at IS NULL "
                         "AND (can_tasks OR is_admin OR is_lead)", l=logins)
    return {r["login"].lower(): person(r) for r in rows}


def orgs():
    return core_db().all("SELECT id, name FROM orgs ORDER BY sort, name")


# ---------------------------------------------------------------- техника — записи «Athena»

def _asset_org(org_id):
    return core_db().value("SELECT asset_org_id FROM orgs WHERE id = :id", id=org_id) if org_id else None


# Запрос идёт подключением модуля (роль tasks): people и equipment — свои таблицы, asset.* — по GRANTS.
# Как в «Athena» обычно называют категории и типы — к какому оборудованию заявки их отнести, если в настройках
# («Оборудование ↔ «Athena»») не выбрано и название не начинается с названия оборудования: «ПК», «Системный блок…»
_ALIASES = ", ".join(f"('{eq}', '{pat}')" for eq, pats in {
    "компьютер": ("пк", "пэвм", "эвм", "системный блок", "системник", "рабочая станция", "pc", "desktop", "компьютеры"),
    "ноутбук": ("ноутбуки", "laptop", "notebook"),
    "моноблок": ("моноблоки", "all-in-one", "aio"),
    "монитор": ("мониторы", "monitor", "дисплей"),
    "принтер": ("принтеры", "printer"),
    "мфу": ("mfp", "многофункциональное устройство"),
    "сканер": ("сканеры", "scanner"),
    "ибп": ("ups", "источник бесперебойного питания"),
    "телефон": ("телефоны", "ip-телефон", "ip телефон", "phone"),
    "камера": ("камеры", "видеокамера", "ip-камера", "camera"),
    "проектор": ("проекторы", "projector"),
    "сеть": ("коммутатор", "маршрутизатор", "свитч", "switch", "router", "сетевое оборудование"),
}.items() for pat in pats)

def _match(col):
    """Подзапрос: оборудование заявки по названию категории или типа «Учёта» — «Монитор…» → «Монитор»,
    «ПК», «Системный блок…» → «Компьютер» (_ALIASES)."""
    return f"""coalesce(
        (SELECT e.id FROM equipment e WHERE e.archived_at IS NULL AND lower({col}) LIKE lower(e.name) || '%'
         ORDER BY length(e.name) DESC LIMIT 1),
        (SELECT e.id FROM equipment e JOIN (VALUES {_ALIASES}) a(eq, pat) ON lower(e.name) = a.eq
         WHERE e.archived_at IS NULL AND (lower({col}) = a.pat OR lower({col}) LIKE a.pat || ' %'
                                          OR lower({col}) LIKE a.pat || '/%') LIMIT 1))"""


DEVICE_SQL = """
SELECT i.id, i.inv, coalesce(nullif(m.name, ''), '') AS name, eq.id AS equipment_id,
       coalesce(t.name, '') AS equipment, coalesce(c.name, '') AS category, tp.id AS owner_id, coalesce(ap.name, '') AS owner,
       coalesce(nullif(tp.department, ''), ad.name, '') AS department,
       coalesce((SELECT i.specs ->> s.id FROM asset.spec s WHERE s.kind = 'ip' AND i.specs ? s.id
                 AND i.specs ->> s.id <> '' LIMIT 1), '') AS ip,
       coalesce(pl.name, '') AS place, i.status, i.status <> 'Списано' AS active, r.org_id AS asset_org
FROM asset.item i
JOIN asset.registry r ON r.id = i.registry_id
LEFT JOIN asset.item_type t ON t.id = i.type_id
LEFT JOIN asset.category c ON c.id = t.category_id
LEFT JOIN asset.model m ON m.id = i.model_id
LEFT JOIN asset.person ap ON ap.id = i.owner_id
LEFT JOIN asset.department ad ON ad.id = i.department_id
LEFT JOIN asset.place pl ON pl.id = i.place_id
LEFT JOIN LATERAL (SELECT p.id, p.department FROM core.employees p
                   WHERE (ap.ad_guid IS NOT NULL AND p.ad_guid = ap.ad_guid)
                      OR (ap.ad_guid IS NULL AND ap.name IS NOT NULL AND btrim(ap.name) <> '' AND lower(p.name) = lower(btrim(ap.name)))
                   ORDER BY p.ad_guid IS NOT DISTINCT FROM ap.ad_guid DESC, p.active DESC LIMIT 1) tp ON true
LEFT JOIN LATERAL (SELECT coalesce(
                     (SELECT em.equipment_id FROM equipment_map em WHERE em.asset_id = t.id),
                     (SELECT em.equipment_id FROM equipment_map em WHERE em.asset_id = c.id),
                     """ + _match("c.name") + """,
                     """ + _match("t.name") + """) AS id) eq ON true
"""


def asset_kinds(org_id):
    """Категории и типы «Athena» учреждения — для сопоставления с оборудованием заявок (настройки заявок).
    -> [{id, kind, name, registry, category, items}] — категория, за ней её типы."""
    from . import get_db
    aorg = _asset_org(org_id)
    if not aorg:
        return []
    db = get_db()
    cats = db.all("""SELECT c.id, c.name, r.name AS registry,
                            (SELECT count(*) FROM asset.item i JOIN asset.item_type t ON t.id = i.type_id
                             WHERE t.category_id = c.id) AS n
                     FROM asset.category c JOIN asset.registry r ON r.id = c.registry_id
                     WHERE r.org_id = :ao ORDER BY r.name, c.name""", ao=aorg)
    types = db.all("""SELECT t.id, t.name, t.category_id, r.name AS registry,
                             (SELECT count(*) FROM asset.item i WHERE i.type_id = t.id) AS n
                      FROM asset.item_type t JOIN asset.registry r ON r.id = t.registry_id
                      WHERE r.org_id = :ao ORDER BY t.name""", ao=aorg)
    out, by_cat = [], {}
    for t in types:
        by_cat.setdefault(t["category_id"], []).append(t)
    for c in cats:
        out.append(dict(id=c["id"], kind="category", name=c["name"], registry=c["registry"], items=c["n"]))
        out += [dict(id=t["id"], kind="type", name=t["name"], registry=t["registry"], category=c["name"], items=t["n"])
                for t in by_cat.pop(c["id"], [])]
    for t in [x for lst in by_cat.values() for x in lst]:  # типы без категории
        out.append(dict(id=t["id"], kind="type", name=t["name"], registry=t["registry"], category="", items=t["n"]))
    return out


def ensure_category_equipment(org_id):
    """Каждая категория «Athena» учреждения — оборудование заявки. Категория, которая не подошла ни к одному
    оборудованию (ни выбором в настройках, ни по названию — даже убранному из выбора), добавляется в справочник
    своим названием и сразу сопоставляется: «Плоттер» в учёте → «Плоттер» в заявке. -> сколько добавлено."""
    from . import get_db
    aorg = _asset_org(org_id)
    if not aorg:
        return 0
    db = get_db()
    cats = db.all(f"""SELECT c.id, btrim(c.name) AS name FROM asset.category c JOIN asset.registry r ON r.id = c.registry_id
                      WHERE r.org_id = :ao AND btrim(coalesce(c.name, '')) <> ''
                        AND NOT EXISTS (SELECT 1 FROM equipment_map em WHERE em.asset_id = c.id)
                        AND NOT EXISTS (SELECT 1 FROM equipment e WHERE lower(c.name) LIKE lower(e.name) || '%')
                        AND NOT EXISTS (SELECT 1 FROM equipment e JOIN (VALUES {_ALIASES}) a(eq, pat) ON lower(e.name) = a.eq
                                        WHERE lower(c.name) = a.pat OR lower(c.name) LIKE a.pat || ' %'
                                           OR lower(c.name) LIKE a.pat || '/%')""", ao=aorg)
    for c in cats:
        name = c["name"][:1].upper() + c["name"][1:]
        with db.tx():
            eid = db.value("SELECT id FROM equipment WHERE lower(name) = lower(:n)", n=name) or db.value(
                "INSERT INTO equipment(name, sort) VALUES(:n, (SELECT coalesce(max(sort), 0) + 1 FROM equipment)) RETURNING id",
                n=name)
            db.run("INSERT INTO equipment_map(asset_id, kind, equipment_id) VALUES(:a, 'category', :e) ON CONFLICT DO NOTHING",
                   a=c["id"], e=eid)
    return len(cats)


def device_label(d):
    return " · ".join(x for x in (d.get("inv"), d.get("category"), d.get("name") or d.get("equipment"), d.get("ip"))
                      if x) or "без номера"


def _device(r):
    return dict(id=r["id"], inv=r["inv"], name=r["name"], equipment_id=r["equipment_id"], equipment=r["equipment"],
                category=r["category"],
                owner_id=r["owner_id"], owner=r["owner"], dept=r["department"], ip=r["ip"], place=r["place"],
                status=r["status"], active=r["active"], label=device_label(r))


def devices(org_id, q="", owner_id=None, equipment_id=None, limit=30):
    from . import get_db
    aorg = _asset_org(org_id)
    if not aorg:
        return []
    q = " ".join(str(q or "").lower().replace("ё", "е").split())
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = get_db().all(DEVICE_SQL + """ WHERE r.org_id = :ao AND i.status <> 'Списано'
        AND (:q = '' OR lower(i.inv) LIKE :like OR lower(coalesce(m.name, '')) LIKE :like OR lower(coalesce(t.name, '')) LIKE :like
             OR translate(lower(coalesce(ap.name, '')), 'ё', 'е') LIKE :like OR i.specs::text LIKE :like)
        AND (CAST(:eq AS bigint) IS NULL OR eq.id = :eq)
        ORDER BY (tp.id IS NOT DISTINCT FROM CAST(:own AS bigint)) DESC, i.inv LIMIT :n""",
                        ao=aorg, q=q, like=like, eq=equipment_id, own=owner_id, n=limit)
    return [_device(r) for r in rows]


def device(dev_id, org_id=None):
    from . import get_db
    if not dev_id:
        return None
    aorg = _asset_org(org_id) if org_id else None
    r = get_db().one(DEVICE_SQL + " WHERE i.id = :id" + (" AND r.org_id = :ao" if aorg else ""), id=str(dev_id), ao=aorg)
    return _device(r) if r else None


def set_device_status(dev_id, status, master_id=None, actor=None, note=""):
    """Статус записи «Athena» + строка в её истории. «В ремонте» — с мастером (asset.staff по core_user_id)."""
    from . import get_db
    if not dev_id:
        return
    db = get_db()
    cur = db.one("SELECT status FROM asset.item WHERE id = :id", id=str(dev_id))
    if not cur:
        return  # запись удалили в «Учёте» — ремонт в «Задачах» всё равно ведётся
    master = db.value("SELECT id FROM asset.staff WHERE core_user_id = :u", u=master_id) if master_id else None
    who = (actor or {}).get("name", "") if isinstance(actor, dict) else ""
    db.run("""UPDATE asset.item SET status = :s, status_date = current_date, status_note = :note,
                     master_id = CASE WHEN :s = 'В ремонте' THEN CAST(:m AS text) ELSE NULL END,
                     updated_at = now(), updated_by_name = :who
              WHERE id = :id""", s=status, note=note[:500], m=master, who=who, id=str(dev_id))
    db.run("""INSERT INTO asset.item_history(item_id, d, t, staff_id, who)
              VALUES(:id, to_char(current_date, 'DD.MM.YYYY'), :t,
                     (SELECT id FROM asset.staff WHERE core_user_id = CAST(:u AS bigint)), :who)""",
           id=str(dev_id), t=f"Статус: {cur['status'] or '—'} → {status}" + (f" ({note[:300]})" if note else ""),
           u=(actor or {}).get("id") if isinstance(actor, dict) else None, who=who)
