"""Характеристики ПК из «Athena» по инвентарному номеру — для строки «Рабочая станция» в заявке.

Обе программы в одной базе: «Учёт» — схема asset, читаем её напрямую, только чтение. Из характеристик записи
берутся лишь нужные для бланка — SPEC_NAMES, в этом порядке; как они названы в «Учёте», не важно до регистра,
точек, дефисов и пробелов («M.2» = «M2», «ram» = «RAM»). В бланк идут одни значения, без названий. Характеристика,
которой несколько (второй диск, вторая планка памяти), идёт через «+»; снятые запчасти («снято …») не берутся.

Инвентарный номер (10 цифр) идёт в бланк целиком, у номенклатурного (7 цифр) порядковый номер после «/» отбрасывается.
"""
import re

SPEC_NAMES = ("RAM", "HDD", "SSD", "M2", "CPU", "GPU")
SUGGEST_LIMIT = 15


def _key(name):
    return re.sub(r"[^0-9A-ZА-ЯЁ]", "", (name or "").upper())


WANTED = {_key(n): i for i, n in enumerate(SPEC_NAMES)}


def form_inv(inv):
    """Номер для бланка: «3613500/12» (номенклатурный) -> «3613500», инвентарный из 10 цифр — как есть."""
    inv = (inv or "").strip()
    m = re.fullmatch(r"(\d{7})\s*/.*", inv)
    return m.group(1) if m else inv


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


def _spec_values(item, defs):
    """Заполненные характеристики записи: [(характеристика, значение)] — без «нет» и снятых, по номеру строки."""
    vals, none, slots = item["specs"] or {}, item["specs_none"] or {}, item["spec_slots"] or {}
    out = []
    # «s1», «s1#2», «s1#3» — по номеру строки
    for k in sorted(vals, key=lambda k: (k.split("#", 1)[0], int(k.split("#", 1)[1]) if "#" in k else 1)):
        sp, v = defs.get(k.split("#", 1)[0]), str(vals[k] or "").strip()
        if sp and v and not none.get(k) and not (slots.get(k) or {}).get("off"):
            out.append((sp, v))
    return out


def specs_text(item, defs):
    """«8 ГБ + 8 ГБ, 512 ГБ, i5-10400» — только SPEC_NAMES, в их порядке, без названий."""
    found = {}  # порядковый номер в SPEC_NAMES -> [значения]
    for sp, v in _spec_values(item, defs):
        if _key(sp["name"]) not in WANTED:
            continue
        unit = (sp["unit"] or "").strip()
        if unit and not v.lower().endswith(unit.lower()):
            v = f"{v} {unit}"
        found.setdefault(WANTED[_key(sp["name"])], []).append(v)
    return ", ".join(" + ".join(vs) for _, vs in sorted(found.items()))


def pc(db, inv, zayavki_org):
    """Запись «Учёта» с этим инвентарным номером: {inv (для бланка), type, owner, place, status, specs} — или None."""
    inv = (inv or "").strip()
    if not inv or not _available(db):
        return None
    params = {"inv": inv}
    where = " AND lower(btrim(i.inv)) = lower(:inv)" + _org_filter(db, zayavki_org, params)
    row = db.one(BASE_SQL.format(where=where) + " LIMIT 1", **params)
    if not row:
        return None
    ids = sorted({k.split("#", 1)[0] for k in row["specs"] or {}})
    defs = {s["id"]: s for s in db.all("SELECT id, name, unit FROM asset.spec WHERE id = ANY(:ids)", ids=ids)} if ids else {}
    return dict(inv=form_inv(row["inv"]), type=row["type"] or "", owner=row["owner"] or "", place=row["place"] or "",
                status=row["status"] or "", specs=specs_text(row, defs))


def person_pcs(db, pid):
    """ПК сотрудника из «Athena» для строки «Рабочая станция»: [{inv (для бланка), full_inv, type, place, status, specs,
    ip, ad, main}]. main — указаны и IP-адрес, и данные AD (имя ПК или логин): рабочий ПК сотрудника, такие первыми."""
    from portal import apps
    a = apps.get("asset")
    p = db.one("SELECT employee_id, ad_guid::text AS guid FROM persons WHERE id = :id", id=pid)
    if not a or not p:
        return []
    items, defs = a.person_pcs(p["employee_id"], p["guid"])
    out = []
    for it in items:
        by_kind = {}
        for sp, v in _spec_values(it, defs):
            by_kind.setdefault(sp["kind"], v)
        ip, ad = by_kind.get("ip", ""), by_kind.get("adpc") or by_kind.get("adlogin") or ""
        out.append(dict(inv=form_inv(it["inv"]), full_inv=it["inv"] or "", type=it["type"], place=it["place"],
                        status=it["status"] or "", specs=specs_text(it, defs), ip=ip, ad=ad, main=bool(ip and ad)))
    # сначала рабочий ПК, затем — где указано хоть что-то из двух; при равенстве — по номеру, как пришли
    return sorted(out, key=lambda x: -(bool(x["ip"]) + bool(x["ad"])))


def person_ips(db, pid):
    """IP-адреса ПК, числящихся в «Athena» за сотрудником: [{ip, inv, type}]. Спрашиваем «Athena» через портал —
    под её пользователем базы (у «Mercury» своего доступа к схеме asset может и не быть)."""
    from portal import apps
    a = apps.get("asset")
    p = db.one("SELECT employee_id, ad_guid::text AS guid FROM persons WHERE id = :id", id=pid)
    return a.person_ips(p["employee_id"], p["guid"]) if a and p else []


def suggest(db, q, zayavki_org):
    """Подсказки к полю «Инв. №»: записи, у которых номер начинается с q (а за ними — содержит q)."""
    q = (q or "").strip()
    if len(q) < 2 or not _available(db):
        return []
    params = {"q": "%" + _like(q) + "%", "p": _like(q) + "%", "n": SUGGEST_LIMIT}
    where = " AND i.inv ILIKE :q" + _org_filter(db, zayavki_org, params)
    rows = db.all(BASE_SQL.format(where=where) + " ORDER BY (i.inv ILIKE :p) DESC, i.inv LIMIT :n", **params)
    return [dict(inv=r["inv"], type=r["type"] or "", owner=r["owner"] or "") for r in rows]
