"""Объединение двух учреждений со всеми данными («Администрирование → Учреждения → Объединить…»).

Учреждение src исчезает, всё его переходит к dst — во всех приложениях: заявки, сканы, техника, накладные, история,
пользователи, папки AD. Где у обоих учреждений есть «одно и то же» (сотрудник с тем же Ф.И.О., подразделение,
категория, ресурс, склад, здание, раздел «Учёта» с тем же названием) — решает администратор (preview -> execute):

    merge     объединить: остаётся запись dst, пустые поля дополняются из src
    keep_src  оставить одну — из src (её данные переписываются в запись dst)
    keep_dst  оставить одну — из dst
    both      оставить обе (если название должно быть уникальным — у записи src дописывается « (2)»)
    del_src / del_dst / del_both   удалить одну или обе

«Одна запись вместо двух» значит: всё, что ссылалось на удаляемую (заявки на сотрудника, техника на склад, вложенные
категории и модели раздела…), переводится на оставшуюся — ссылки находятся сами, по внешним ключам базы. Вложенное
(отделы подразделения, объекты категории, категории и модели раздела, этажи здания, подпункты ресурса) с одинаковыми
названиями объединяется само.

Всё — одной транзакцией подключением хозяина базы ([database] user — состоит во всех ролях приложений): если что-то
не вышло, не меняется ничего.
"""
from . import apps, orgs
from .db import Pool

# ------------------------------------------------------------------ что с чем сравнивать

def E(table, key, label, info=(), fields=(), unique=False, rename=("name",), where="", children=(), title="", groups=()):
    """Сущность: table — таблица схемы; key — SQL-выражение над t, по нему ищутся совпадения; label — что показать;
    info — [(название, SQL над t)] для сравнения; fields — колонки, которые дополняются/переписываются;
    unique — ключ уникален в учреждении (тогда «оставить обе» переименовывает); rename — колонки с названием
    (к ним дописывается « (2)», к name_key — тоже); where — доп. условие отбора; children — вложенное
    [(таблица, внешний ключ на родителя, сущность)], объединяется само; groups — наборы колонок, которые
    переносятся только вместе (у сотрудника «Заявок» GUID AD и его состояние связаны правилом базы) — по первой
    колонке набора решается, пуст ли он."""
    return dict(table=table, key=key, label=label, info=list(info), fields=list(fields), unique=unique,
                rename=list(rename), where=where, children=list(children), title=title, groups=list(groups))


def C(table, fk, key, children=(), unique=False, rename=("name",)):
    return (table, fk, E(table, key, "t.name", unique=unique, rename=rename, children=children))


_Z_DEPT = C("departments", "subdivision_id", "t.name_key", unique=True, rename=("name", "name_key"))
_Z_RES_CHILD = C("resources", "parent_id", "lower(btrim(t.name))")
_A_SUBCAT = C("subcategory", "category_id", "lower(btrim(t.name))")
_A_FLOOR = C("floor", "building_id", "lower(btrim(t.name))")
_A_PLACE = C("place", "building_id", "lower(btrim(t.name))")

SPEC = {
    "zayavki": dict(schema="zayavki", org_table="orgs", entities=[
        E("subdivisions", "t.name_key", "t.name", title="Подразделения",
          info=[("Руководитель", "concat_ws(' ', nullif(t.head_position, ''), nullif(t.head_name, ''))"),
                ("Отделов", "(SELECT count(*) FROM zayavki.departments d WHERE d.subdivision_id = t.id)")],
          fields=["head_position", "head_name", "approver_set_id"], unique=True, rename=("name", "name_key"),
          children=[_Z_DEPT]),
        E("categories", "t.name_key", "t.name", title="Категории заявок",
          info=[("Вид", "t.type"), ("Заявок", "(SELECT count(*) FROM zayavki.requests r WHERE r.category_id = t.id)")],
          fields=["objects_label", "blank"], unique=True, rename=("name", "name_key"),
          children=[C("camera_zones", "category_id", "t.name_key", unique=True, rename=("name", "name_key"))]),
        E("approver_sets", "lower(btrim(t.name))", "t.name", title="Наборы согласующих",
          info=[("Согласующих", "(SELECT count(*) FROM zayavki.approver_set_items i WHERE i.set_id = t.id)")]),
        E("approvers", "lower(btrim(t.name))", "t.name", title="Согласующие",
          info=[("Должность", "t.position")], fields=["position"]),
        E("resources", "lower(btrim(t.name))", "t.name", title="Информационные ресурсы", where="t.parent_id IS NULL",
          info=[("Кратко", "t.short"), ("Подпунктов", "(SELECT count(*) FROM zayavki.resources c WHERE c.parent_id = t.id)")],
          fields=["short", "default_info", "default_perm"], children=[_Z_RES_CHILD]),
        E("templates", "lower(btrim(t.name))", "t.name", title="Шаблоны заявок",
          info=[("Описание", "t.description")], fields=["description"]),
        E("persons", "lower(btrim(t.fio))", "t.fio", title="Сотрудники",
          info=[("Должность", "t.position"), ("Телефон", "t.phone"), ("Паспорт", "t.passport"), ("Логин", "t.login"),
                ("Подразделение", "(SELECT s.name FROM zayavki.subdivisions s WHERE s.id = t.subdivision_id)"),
                ("Заявок", "(SELECT count(*) FROM zayavki.request_employees e WHERE e.person_id = t.id)")],
          fields=["short_fio", "position", "phone", "passport", "login", "subdivision_id", "department_id",
                  "manager_dn", "manager_position", "manager_name"],
          groups=[("ad_guid", "ad_dn", "ad_state", "ad_seen_at", "removed_at")]),
    ]),
    "asset": dict(schema="asset", org_table="org", entities=[
        E("division", "lower(btrim(t.name))", "t.name", title="Подразделения «Учёта»",
          info=[("Отделов", "(SELECT count(*) FROM asset.department d WHERE d.division_id = t.id)")],
          children=[C("department", "division_id", "lower(btrim(t.name))")]),
        E("department", "lower(btrim(t.name))", "t.name", title="Отделы «Учёта»", where="t.division_id IS NULL"),
        E("registry", "lower(btrim(t.name)) || '|' || t.kind", "t.name", title="Разделы учёта",
          info=[("Единиц", "(SELECT count(*) FROM asset.item i WHERE i.registry_id = t.id)")],
          children=[C("category", "registry_id", "lower(btrim(t.name))", children=[_A_SUBCAT]),
                    C("item_type", "registry_id", "lower(btrim(t.name))"),
                    C("model", "registry_id", "lower(btrim(t.name))")]),
        E("warehouse", "lower(btrim(t.name))", "t.name", title="Склады",
          info=[("Код", "t.code"), ("Единиц", "(SELECT count(*) FROM asset.item i WHERE i.warehouse_id = t.id)")],
          fields=["code", "note"]),
        E("building", "lower(btrim(t.name))", "t.name", title="Здания", where="t.parent_id IS NULL",
          info=[("Помещений", "(SELECT count(*) FROM asset.place p WHERE p.building_id = t.id)")], fields=["note"],
          children=[C("building", "parent_id", "lower(btrim(t.name))", children=[_A_FLOOR, _A_PLACE]),
                    _A_FLOOR, _A_PLACE]),
        E("place", "lower(btrim(t.name))", "t.name", title="Места без здания", where="t.building_id IS NULL",
          fields=["note"]),
        E("supply", "lower(btrim(t.name)) || '|' || coalesce(t.unit, '')", "t.name", title="Расходные материалы",
          info=[("Ед.", "t.unit")], fields=["note"]),
        E("act_template", "lower(btrim(t.name))", "t.name", title="Шаблоны актов", info=[("Файл", "t.orig_name")]),
        E("person", "lower(btrim(t.name))", "t.name", title="Сотрудники «Учёта»",
          info=[("Должность", "t.position"), ("Телефон", "t.phone"), ("Почта", "t.email"),
                ("Подразделение", "(SELECT d.name FROM asset.division d WHERE d.id = t.division_id)"),
                ("Техники за ним", "(SELECT count(*) FROM asset.item i WHERE i.owner_id = t.id)")],
          fields=["position", "phone", "email", "division_id", "department_id", "place_id", "ad_guid"]),
    ]),
}

# сколько чего переедет без вопросов — подписи таблиц
TITLES = {
    ("zayavki", "requests"): "заявок", ("zayavki", "persons"): "сотрудников", ("zayavki", "users"): "пользователей",
    ("zayavki", "resources"): "ресурсов", ("zayavki", "subdivisions"): "подразделений",
    ("zayavki", "categories"): "категорий", ("zayavki", "camera_zones"): "объектов (камеры)",
    ("zayavki", "approvers"): "согласующих", ("zayavki", "templates"): "шаблонов",
    ("asset", "registry"): "разделов", ("asset", "person"): "сотрудников", ("asset", "document"): "накладных",
    ("asset", "transfer"): "передач", ("asset", "repair"): "ремонтов", ("asset", "warehouse"): "складов",
    ("asset", "building"): "зданий", ("asset", "place"): "мест", ("asset", "supply"): "расходников",
    ("asset", "division"): "подразделений", ("asset", "department"): "отделов", ("asset", "staff"): "сотрудников ИТ",
    ("asset", "notice"): "уведомлений", ("asset", "deletion"): "записей журнала удалений",
}

# что ссылается на запись — для «удалить нельзя: на неё ссылаются …»
REF_TITLES = {"requests": "заявки", "request_employees": "заявки", "request_resources": "заявки",
              "request_zones": "заявки", "camera_zones": "объекты", "item": "единицы учёта",
              "supply_issue": "выдачи расходников", "stock_writeoff": "списания", "person": "сотрудники",
              "departments": "отделы", "persons": "сотрудники", "template_items": "шаблоны"}

CHOICES = ("merge", "keep_src", "keep_dst", "both", "del_src", "del_dst", "del_both")


class MergeError(ValueError):
    pass


_pool = {}


def _db(cfg):
    """Подключение хозяина базы (все схемы)."""
    if "p" not in _pool:
        _pool["p"] = Pool(cfg.database, schema="core", size=1, app_name="it-portal org-merge")
    return _pool["p"]


# ------------------------------------------------------------------ ссылки и уникальность — из каталога базы

_cat = {}  # каталог (ссылки, уникальные индексы) — на время одного объединения: схема в нём не меняется


def _refs(db, schema, table):
    """Кто ссылается на schema.table(id): [(схема, таблица, колонка, правило удаления: a|r|c|n|d)]."""
    key = ("r", schema, table)
    if key not in _cat:
        _cat[key] = _refs_q(db, schema, table)
    return _cat[key]


def _refs_q(db, schema, table):
    return [(r["s"], r["t"], r["c"], r["d"]) for r in db.all(
        "SELECT n.nspname s, cl.relname t, a.attname c, con.confdeltype d FROM pg_constraint con "
        "JOIN pg_class cl ON cl.oid = con.conrelid JOIN pg_namespace n ON n.oid = cl.relnamespace "
        "JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = con.conkey[1] "
        "WHERE con.contype = 'f' AND array_length(con.conkey, 1) = 1 AND con.confrelid = CAST(:r AS regclass)",
        r=f"{schema}.{table}")]


def _uniques(db, schema, table):
    """Наборы колонок уникальных индексов таблицы (без частичных и по выражениям). Имена колонок — строкой:
    pg8000 не разбирает int2vector (pg_index.indkey)."""
    key = ("u", schema, table)
    if key not in _cat:
        _cat[key] = [r["cols"].split(",") for r in db.all(
            "SELECT array_to_string(ARRAY(SELECT a.attname FROM unnest(CAST(ix.indkey AS int2[])) WITH ORDINALITY "
            "AS k(n, o) JOIN pg_attribute a ON a.attrelid = ix.indrelid AND a.attnum = k.n ORDER BY k.o), ',') AS cols "
            "FROM pg_index ix WHERE ix.indrelid = CAST(:r AS regclass) AND ix.indisunique "
            "AND ix.indpred IS NULL AND ix.indexprs IS NULL", r=f"{schema}.{table}")]
    return _cat[key]


def _q(name):
    return '"' + name.replace('"', '""') + '"'


def _repoint(db, schema, table, a, b, col_override=None):
    """Всё, что ссылалось на запись a, — на b. Строки, которые после этого задвоились бы в уникальном индексе
    (напр. согласующий дважды в одном наборе), — убираются у a."""
    refs = _refs(db, schema, table) if col_override is None else col_override
    for rs, rt, rc, _ in refs:
        full = f"{_q(rs)}.{_q(rt)}"
        for cols in _uniques(db, rs, rt):
            if rc not in cols:
                continue
            others = [c for c in cols if c != rc]
            if not others:
                continue  # уникальна сама ссылка (1:1) — её задвоение снимется ниже удалением a
            cond = " AND ".join(f"y.{_q(c)} IS NOT DISTINCT FROM x.{_q(c)}" for c in others)
            db.run(f"DELETE FROM {full} x WHERE x.{_q(rc)} = :a AND EXISTS "
                   f"(SELECT 1 FROM {full} y WHERE y.{_q(rc)} = :b AND {cond})", a=a, b=b)
        db.run(f"UPDATE {full} SET {_q(rc)} = :b WHERE {_q(rc)} = :a", a=a, b=b)


def _blocked(db, schema, table, rid):
    """Почему запись нельзя удалить (на неё ссылается то, что удалять нельзя) или пусто."""
    for rs, rt, rc, d in _refs(db, schema, table):
        if d in ("a", "r") and not (rs == schema and rt == table):
            n = db.value(f"SELECT count(*) FROM {_q(rs)}.{_q(rt)} WHERE {_q(rc)} = :id", id=rid)
            if n:
                return f"на неё ссылаются {REF_TITLES.get(rt, rt)}: {n}"
    return ""


# ------------------------------------------------------------------ объединение двух записей

def _row(db, schema, table, rid):
    return db.one(f"SELECT * FROM {_q(schema)}.{_q(table)} WHERE id = :id", id=rid)


def _merge_rows(db, schema, ent, a, b, mode):
    """Запись a — в b: вложенное с одинаковыми названиями объединяется, ссылки на a переходят на b, a удаляется;
    mode: fill — пустые поля b дополняются из a, overwrite — поля b = поля a, keep — b как есть."""
    if a == b:
        return
    va = _row(db, schema, ent["table"], a)
    for ct, fk, cent in ent["children"]:
        _merge_children(db, schema, ct, fk, cent, a, b)
    _repoint(db, schema, ent["table"], a, b)
    db.run(f"DELETE FROM {_q(schema)}.{_q(ent['table'])} WHERE id = :a", a=a)
    if mode == "keep" or not va:
        return
    # всё одним UPDATE: правила таблицы (CHECK) проверяются на готовой строке, а не на полпути
    sets, vals = [], {}
    for n, c in enumerate(ent["fields"]):
        v = va.get(c)
        if mode == "fill" and (v is None or v == ""):
            continue  # «оставить из src» (overwrite) — точная копия, пустое тоже
        vals[f"v{n}"] = v
        sets.append(f"{_q(c)} = :v{n}" if mode == "overwrite" else
                    f"{_q(c)} = CASE WHEN {_q(c)} IS NULL OR CAST({_q(c)} AS text) = '' THEN :v{n} ELSE {_q(c)} END")
    for g, cols in enumerate(ent["groups"]):
        lead = cols[0]
        if mode == "fill" and va.get(lead) in (None, ""):
            continue  # у a набора нет — дополнять нечем
        empty = f"({_q(lead)} IS NULL OR CAST({_q(lead)} AS text) = '')"
        for n, c in enumerate(cols):
            vals[f"g{g}_{n}"] = va.get(c)
            sets.append(f"{_q(c)} = :g{g}_{n}" if mode == "overwrite" else
                        f"{_q(c)} = CASE WHEN {empty} THEN :g{g}_{n} ELSE {_q(c)} END")
    if sets:
        db.run(f"UPDATE {_q(schema)}.{_q(ent['table'])} SET {', '.join(sets)} WHERE id = :b", b=b, **vals)


def _merge_children(db, schema, ct, fk, cent, a, b):
    """Вложенные записи родителя a с теми же названиями, что у вложенных b, объединяются (рекурсивно)."""
    sql = f"SELECT t.id, {cent['key']} AS k FROM {_q(schema)}.{_q(ct)} t WHERE t.{_q(fk)} = :p"
    mine = {}
    for r in db.all(sql, p=b):
        mine.setdefault(r["k"], r["id"])
    for r in db.all(sql, p=a):
        if r["k"] in mine and mine[r["k"]] != r["id"]:
            _merge_rows(db, schema, cent, r["id"], mine[r["k"]], "fill")


def _rename(db, schema, ent, rid):
    """« (2)» к названию — чтобы обе записи ужились под уникальным ключом."""
    sets = ", ".join(f"{_q(c)} = {_q(c)} || ' (2)'" for c in ent["rename"])
    db.run(f"UPDATE {_q(schema)}.{_q(ent['table'])} SET {sets} WHERE id = :id", id=rid)


# ------------------------------------------------------------------ предпросмотр

def _pairs(db, sp, ent, sa, da):
    """Совпадения: [(строка src, строка dst)] по ключу сущности (по одной на ключ)."""
    sch = sp["schema"]
    cols = ", ".join([f"{ent['key']} AS k", f"{ent['label']} AS label"] +
                     [f"({sql}) AS i{n}" for n, (_, sql) in enumerate(ent["info"])])
    where = f" AND {ent['where']}" if ent["where"] else ""
    sql = f"SELECT t.id, {cols} FROM {_q(sch)}.{_q(ent['table'])} t WHERE t.org_id = :o{where} ORDER BY t.id"
    dst = {}
    for r in db.all(sql, o=da):
        dst.setdefault(r["k"], r)
    out, seen = [], set()
    for r in db.all(sql, o=sa):
        if r["k"] in dst and r["k"] not in seen:
            seen.add(r["k"])
            out.append((r, dst[r["k"]]))
    return out


def _side(db, sp, ent, r):
    info = [dict(t=t, v="" if r[f"i{n}"] is None else str(r[f"i{n}"])) for n, (t, _) in enumerate(ent["info"])]
    return dict(id=str(r["id"]), label=r["label"] or "", info=info,
                blocked=_blocked(db, sp["schema"], ent["table"], r["id"]))


def _app_ids(src, dst, app):
    col = orgs.LINK[app.key]
    return src[col], dst[col]


def preview(cfg, core_db, src_id, dst_id):
    """Что будет при объединении: по приложениям — сколько чего переедет и совпадения, по которым нужен выбор."""
    _cat.clear()
    src, dst = orgs.get(core_db, src_id), orgs.get(core_db, dst_id)
    if not src or not dst or src_id == dst_id:
        raise MergeError("Выберите два разных учреждения")
    out = dict(src=dict(id=src["id"], name=src["name"]), dst=dict(id=dst["id"], name=dst["name"]), apps=[])
    with _db(cfg).connection() as db:
        for app in apps.all_apps():
            sp = SPEC.get(app.key)
            sa, da = _app_ids(src, dst, app)
            if not sp or not sa:
                continue
            item = dict(key=app.key, title=app.title, moved=[], groups=[], relink=not da)
            for (s, t), title in TITLES.items():
                if s == sp["schema"]:
                    n = db.value(f"SELECT count(*) FROM {_q(s)}.{_q(t)} WHERE org_id = :o", o=sa)
                    if n:
                        item["moved"].append(f"{title}: {n}")
            if da:
                for ent in sp["entities"]:
                    pairs = _pairs(db, sp, ent, sa, da)
                    if not pairs:
                        continue
                    rows = []
                    for ra, rb in pairs:
                        a, b = _side(db, sp, ent, ra), _side(db, sp, ent, rb)
                        same = [x["v"] for x in a["info"]] == [x["v"] for x in b["info"]]
                        rows.append(dict(id=f"{app.key}:{ent['table']}:{a['id']}:{b['id']}", a=a, b=b, same=same))
                    item["groups"].append(dict(table=ent["table"], title=ent["title"], unique=ent["unique"],
                                               cols=[t for t, _ in ent["info"]], rows=rows))
            out["apps"].append(item)
    return out


# ------------------------------------------------------------------ выполнение

def execute(cfg, src_id, dst_id, decisions):
    """Объединить src в dst. decisions — {id совпадения из preview: выбор из CHOICES}; не выбранное — merge.
    -> что сделано, списком строк."""
    done = []
    _cat.clear()
    with _db(cfg).connection() as db, db.tx():
        src = db.one("SELECT * FROM core.orgs WHERE id = :id", id=src_id)
        dst = db.one("SELECT * FROM core.orgs WHERE id = :id", id=dst_id)
        if not src or not dst or src_id == dst_id:
            raise MergeError("Выберите два разных учреждения")
        for app in apps.all_apps():
            sp = SPEC.get(app.key)
            col = orgs.LINK[app.key]
            sa, da = src[col], dst[col]
            if not sp or not sa:
                continue
            sch = sp["schema"]
            if not da:  # у dst в этом приложении учреждения нет — просто отдаём ему учреждение src
                db.run(f"UPDATE core.orgs SET {col} = NULL WHERE id = :s", s=src_id)
                db.run(f"UPDATE core.orgs SET {col} = :a WHERE id = :d", a=sa, d=dst_id)
                db.run(f"UPDATE {_q(sch)}.{_q(sp['org_table'])} SET name = :n WHERE id = :a", n=dst["name"], a=sa)
                done.append(f"«{app.title}»: учреждение «{src['name']}» стало «{dst['name']}»")
                continue
            stats = {"merged": 0, "both": 0, "deleted": 0}
            for ent in sp["entities"]:
                for ra, rb in _pairs(db, sp, ent, sa, da):
                    a, b = ra["id"], rb["id"]
                    ch = decisions.get(f"{app.key}:{ent['table']}:{a}:{b}", "merge")
                    ch = ch if ch in CHOICES else "merge"
                    label = ra["label"]
                    if ch in ("merge", "keep_src", "keep_dst"):
                        _merge_rows(db, sch, ent, a, b, {"merge": "fill", "keep_src": "overwrite", "keep_dst": "keep"}[ch])
                        stats["merged"] += 1
                    elif ch == "both":
                        if ent["unique"]:
                            _rename(db, sch, ent, a)
                        stats["both"] += 1
                    else:
                        for rid, side in ((a, "src"), (b, "dst")):
                            if ch in (f"del_{side}", "del_both"):
                                why = _blocked(db, sch, ent["table"], rid)
                                if why:
                                    raise MergeError(f"«{app.title}», {ent['title'].lower()}: «{label}» удалить нельзя — "
                                                     f"{why}. Выберите «объединить» или «оставить»")
                                db.run(f"DELETE FROM {_q(sch)}.{_q(ent['table'])} WHERE id = :id", id=rid)
                                stats["deleted"] += 1
            _move_org(db, sch, sp, sa, da)
            db.run(f"DELETE FROM {_q(sch)}.{_q(sp['org_table'])} WHERE id = :a", a=sa)
            db.run(f"UPDATE core.orgs SET {col} = NULL WHERE id = :s", s=src_id)
            done.append(f"«{app.title}»: данные перенесены"
                        + (f", совпадений объединено {stats['merged']}" if stats["merged"] else "")
                        + (f", оставлено обоих {stats['both']}" if stats["both"] else "")
                        + (f", удалено {stats['deleted']}" if stats["deleted"] else ""))
        n = db.value("WITH u AS (UPDATE core.users SET org_id = :d WHERE org_id = :s RETURNING 1) SELECT count(*) FROM u",
                     s=src_id, d=dst_id)
        if n:
            done.append(f"пользователей портала переведено: {n}")
        n = _move_tasks(db, src_id, dst_id)
        if n:
            done.append(f"«TO DO»: перенесено записей {n}")
        db.run("INSERT INTO core.org_settings(org_id, key, value) SELECT :d, key, value FROM core.org_settings "
               "WHERE org_id = :s AND value <> '' ON CONFLICT (org_id, key) DO NOTHING", s=src_id, d=dst_id)
        db.run("DELETE FROM core.orgs WHERE id = :id", id=src_id)
    for app in apps.all_apps():  # кэши приложений (раздел -> учреждение у «Учёта»)
        cache = getattr(getattr(app, "m", None), "_REG_ORG", None)
        if hasattr(cache, "clear"):
            cache.clear()
    return done


def _move_tasks(db, src, dst):
    """«TO DO» (схема tasks) ссылаются прямо на core.orgs: группы, проекты, техника, ремонты, настройки экспорта —
    учреждению dst. Сотрудники — общий список портала (portal/employees.py move_org): тот же человек уже есть в dst —
    ссылки задач и техники на него, дубль удаляется."""
    from . import employees
    n = employees.move_org(db, src, dst)
    if not db.value("SELECT 1 FROM pg_namespace WHERE nspname = 'tasks'"):
        return n
    for t in ("teams", "projects", "devices", "repairs", "export_presets"):
        n += db.value(f"WITH u AS (UPDATE tasks.{t} SET org_id = :d WHERE org_id = :s RETURNING 1) "
                      "SELECT count(*) FROM u", s=src, d=dst) or 0
    return n


def _move_org(db, sch, sp, sa, da):
    """Всё, что осталось у учреждения sa (после решений по совпадениям), — учреждению da."""
    if sch == "zayavki":  # набор согласующих «по умолчанию» у учреждения один
        db.run("UPDATE zayavki.approver_sets SET is_default = false WHERE org_id = :s AND is_default "
               "AND EXISTS (SELECT 1 FROM zayavki.approver_sets WHERE org_id = :d AND is_default)", s=sa, d=da)
    tables = db.all("SELECT c.relname t, a.attname col FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "JOIN pg_attribute a ON a.attrelid = c.oid AND a.attname IN ('org_id', 'to_org_id') "
                    "AND NOT a.attisdropped WHERE n.nspname = :s AND c.relkind = 'r' AND c.relname <> :o",
                    s=sch, o=sp["org_table"])
    for r in tables:
        # строки, которые задвоились бы в уникальном индексе с учреждением (настройки по ключу и т. п.), —
        # остаётся строка dst
        _repoint(db, sch, sp["org_table"], sa, da, col_override=[(sch, r["t"], r["col"], "")])
