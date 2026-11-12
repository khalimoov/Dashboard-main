"""Характеристики ПК из «Учёта ИТ» (Athena) по инвентарному номеру — для строки «Рабочая станция» в заявке.

Обе программы в одной базе: «Учёт» — схема asset, читаем её напрямую, только чтение. Из характеристик записи
берутся лишь нужные для бланка — SPEC_NAMES, в этом порядке; как они названы в «Учёте», не важно до регистра,
точек, дефисов и пробелов («M.2» = «M2», «ram» = «RAM»). Характеристика, которой несколько (второй диск, вторая
планка памяти), идёт через «+»; снятые запчасти («снято …» в карточке) не берутся.
"""
import re

SPEC_NAMES = ("RAM", "HDD", "SSD", "M2", "CPU", "GPU")
SUGGEST_LIMIT = 15


def _key(name):
    return re.sub(r"[^0-9A-ZА-ЯЁ]", "", (name or "").upper())


WANTED = {_key(n): i for i, n in enumerate(SPEC_NAMES)}


def _like(q):
    return q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _asset_org(db, zayavki_org):
    """Учреждение «Учёта», связанное с учреждением «Заявок» (через портал), — или None: тогда ищем везде."""
    try:
        return db.value("SELECT asset_org_id FROM core.orgs WHERE zayavki_org_id = :o", o=zayavki_org)
    except Exception:  # noqa: BLE001 — без портала (отдельный запуск «Заявок») просто без отбора
        return None


def _available(db):
    return bool(db.value("SELECT to_regclass('asset.item') IS NOT NULL"))


BASE_SQL = """
    SELECT i.id, i.inv, i.specs, i.specs_none, i.spec_slots, i.status, t.name AS type, p.name AS owner,
           pl.name AS place
      FROM asset.item i
      JOIN asset.registry g ON g.id = i.registry_id
      LEFT JOIN asset.item_type t ON t.id = i.type_id
      LEFT JOIN asset.person p ON p.id = i.owner_id
      LEFT JOIN asset.place pl ON pl.id = i.place_id
     WHERE g.kind <> 'supplies' AND i.inv <> '' {where}"""


def _org_filter(db, zayavki_org, params):
    ao = _asset_org(db, zayavki_org)
    if ao:
        params["ao"] = ao
        return " AND g.org_id = :ao"
    return ""


def specs_text(db, item):
    """«CPU i5-10400, RAM 8 ГБ + 8 ГБ, SSD 512 ГБ» — только SPEC_NAMES, в их порядке."""
    vals, none, slots = item["specs"] or {}, item["specs_none"] or {}, item["spec_slots"] or {}
    ids = sorted({k.split("#", 1)[0] for k in vals})
    if not ids:
        return ""
    specs = {s["id"]: s for s in db.all("SELECT id, name, unit FROM asset.spec WHERE id = ANY(:ids)", ids=ids)}
    found = {}  # порядковый номер в SPEC_NAMES -> [название, [значения]]
    # «s1», «s1#2», «s1#3» — по номеру строки
    for k in sorted(vals, key=lambda k: (k.split("#", 1)[0], int(k.split("#", 1)[1]) if "#" in k else 1)):
        sid = k.split("#", 1)[0]
        sp = specs.get(sid)
        if not sp or _key(sp["name"]) not in WANTED or none.get(k) or (slots.get(k) or {}).get("off"):
            continue
        v = str(vals[k] or "").strip()
        if not v:
            continue
        unit = (sp["unit"] or "").strip()
        if unit and not v.lower().endswith(unit.lower()):
            v = f"{v} {unit}"
        found.setdefault(WANTED[_key(sp["name"])], [sp["name"].strip(), []])[1].append(v)
    return ", ".join(f"{name} {' + '.join(vs)}" for _, (name, vs) in sorted(found.items()))


def pc(db, inv, zayavki_org):
    """Запись «Учёта» с этим инвентарным номером: {inv, type, owner, place, status, specs} — или None."""
    inv = (inv or "").strip()
    if not inv or not _available(db):
        return None
    params = {"inv": inv}
    where = " AND lower(btrim(i.inv)) = lower(:inv)" + _org_filter(db, zayavki_org, params)
    row = db.one(BASE_SQL.format(where=where) + " LIMIT 1", **params)
    if not row:
        return None
    return dict(inv=row["inv"], type=row["type"] or "", owner=row["owner"] or "", place=row["place"] or "",
                status=row["status"] or "", specs=specs_text(db, row))


def suggest(db, q, zayavki_org):
    """Подсказки к полю «Инв. №»: записи, у которых номер начинается с q (а за ними — содержит q)."""
    q = (q or "").strip()
    if len(q) < 2 or not _available(db):
        return []
    params = {"q": "%" + _like(q) + "%", "p": _like(q) + "%", "n": SUGGEST_LIMIT}
    where = " AND i.inv ILIKE :q" + _org_filter(db, zayavki_org, params)
    rows = db.all(BASE_SQL.format(where=where) + " ORDER BY (i.inv ILIKE :p) DESC, i.inv LIMIT :n", **params)
    return [dict(inv=r["inv"], type=r["type"] or "", owner=r["owner"] or "") for r in rows]
