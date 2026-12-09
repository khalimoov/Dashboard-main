"""Заявки категорий хранения («Камеры», «Пропуска»…): программа их только хранит — кто, на какие объекты,
скан от сотрудника. У категории «свой бланк» (type form) заявка такая же, плюс значения полей её бланка (requests.data),
руководитель и согласующие для подписей — бланк печатается из конструктора (services/blank.py). Заявка — та же запись requests (kind = 'store'): сотрудники, сканы и история —
как у заявок ПК. Объекты — справочник camera_zones, у каждой категории свой (первой категорией были камеры)."""
import json
import re
from datetime import date

from ..constants import STORE_ACTIONS
from ..text import norm, parse_date, short_fio
from . import approvers, blank as blanks, persons, requests


class ZoneError(ValueError):
    pass


# ---------- объекты ----------

def zones(db, cat, active_only=False):
    """Объекты категории со счётчиком заявок."""
    sql = ("SELECT z.*, (SELECT count(DISTINCT rz.request_id) FROM request_zones rz WHERE rz.zone_id = z.id) AS nreq "
           "FROM camera_zones z WHERE z.category_id = :c")
    return db.all(sql + (" AND active" if active_only else "") + " ORDER BY name_key", c=cat["id"])


def _name(s):
    return " ".join(str(s or "").split())


def save_zone(db, cat, name, note="", zid=None):
    name = _name(name)
    if not name:
        raise ZoneError("Укажите название")
    other = db.value("SELECT id FROM camera_zones WHERE category_id = :c AND name_key = :k", c=cat["id"], k=norm(name))
    if other and other != zid:
        raise ZoneError(f"«{name}» уже есть")
    if zid:
        db.run("UPDATE camera_zones SET name = :n, name_key = :k, note = :note WHERE id = :id AND category_id = :c",
               n=name, k=norm(name), note=_name(note), id=zid, c=cat["id"])
        return zid
    return db.insert("INSERT INTO camera_zones(org_id, category_id, name, name_key, note) "
                     "VALUES(:o, :c, :n, :k, :note) RETURNING id",
                     o=cat["org_id"], c=cat["id"], n=name, k=norm(name), note=_name(note))


def zone_by_name(db, cat, name):
    """Объект категории по названию; нового — завести в справочнике."""
    z = db.one("SELECT id, name FROM camera_zones WHERE category_id = :c AND name_key = :k", c=cat["id"], k=norm(name))
    return dict(zone_id=z["id"], name=z["name"]) if z else dict(zone_id=save_zone(db, cat, name), name=_name(name))


# ---------- заявка ----------

def blank():
    return dict(id=None, kind="store", action="grant", doc_date=date.today(), number="", note="", employees=[],
                zones=[], new_zones="", data={}, head_position="", head_name="", approvers=[])


def _employee(p):
    return dict(person_id=p["id"], fio=p["fio"], short_fio=p["short_fio"], subdivision=p["subdivision"],
                department=p["department"], position=p["position"], phone=p["phone"], passport=p["passport"],
                note="")


def from_person(db, org, pid):
    p = persons.get(db, pid, org)
    return [_employee(p)] if p else []


def current_zones(db, cat, pid):
    """Объекты категории, к которым у сотрудника доступ сейчас — для заявки на прекращение из его карточки."""
    s = next((s for s in person_storage(db, pid) if s["category"]["id"] == cat["id"]), None)
    return [dict(zone_id=z["zone_id"], name=z["name"]) for z in s["zones"]] if s else []


def default_approvers(db, org, subdivision=""):
    return approvers.for_subdivision(db, org, subdivision)


def from_form(db, cat, f):
    """Форма -> (заявка, ошибки). Сотрудник из справочника учреждения — снимок его карточки,
    вписанный вручную — как ввели."""
    org = cat["org_id"]
    r = blank()
    r.update(action=f.get("action") if f.get("action") in STORE_ACTIONS else "grant",
             doc_date=parse_date(f.get("doc_date")) or date.today(),
             number=_name(f.get("number")), note=str(f.get("note", "")).strip(), new_zones=f.get("new_zones", ""))
    seen = set()
    for pid, fio, pos, sub in zip(f.getlist("emp_pid"), f.getlist("emp_fio"), f.getlist("emp_position"),
                                  f.getlist("emp_subdivision")):
        p = persons.get(db, int(pid), org) if pid.isdigit() else None
        if p:
            e = _employee(p)
        elif _name(fio):
            fio = _name(fio)
            e = dict(person_id=None, fio=fio, short_fio=short_fio(fio), subdivision=_name(sub), department="",
                     position=_name(pos), phone="", passport="", note="")
        else:
            continue
        key = e["person_id"] or norm(e["fio"])
        if key not in seen:
            seen.add(key)
            r["employees"].append(e)
    ids = [int(x) for x in f.getlist("zone") if x.isdigit()]
    known = {z["id"]: z["name"] for z in db.all(
        "SELECT id, name FROM camera_zones WHERE category_id = :c AND id = ANY(:ids)", c=cat["id"], ids=ids)}
    r["zones"] = [dict(zone_id=i, name=known[i]) for i in dict.fromkeys(ids) if i in known]
    r["zones"] += [dict(zone_id=None, name=_name(n)) for n in re.split(r"[,;\n]+", r["new_zones"]) if _name(n)]
    errors = []
    if cat["type"] == "form":
        d = blanks.get(cat)
        r["data"], errors = blanks.field_values(d, f)
        r["head_position"], r["head_name"] = _name(f.get("head_position")), _name(f.get("head_name"))
        r["approvers"] = []
        for v in f.getlist("appr"):  # «должность<TAB>Ф.И.О.»
            pos, _, name = v.partition("	")
            if _name(pos) or _name(name):
                r["approvers"].append(dict(position=_name(pos), name=_name(name)))
    if not r["employees"]:
        errors.append("Добавьте сотрудника — найдите его в поиске или впишите вручную")
    if not r["zones"]:
        errors.append(f"Отметьте {(cat['objects_label'] or 'объекты').lower()}, к которым нужен доступ")
    return r, errors


def search_key(r):
    parts = [r["number"], r["note"]] + [z["name"] for z in r["zones"]] + list((r.get("data") or {}).values())
    for e in r["employees"]:
        parts += [e["fio"], e["short_fio"], e["subdivision"], e["department"], e["position"]]
    return norm(" | ".join(p for p in parts if p))


def fill_head(db, org, r):
    """Руководитель для подписи — если не вписан: руководитель первого сотрудника из AD, иначе — из справочника
    подразделений по его подразделению."""
    if r["head_position"] or r["head_name"] or not r["employees"]:
        return
    e = r["employees"][0]
    r["head_position"], r["head_name"] = persons.head_for(db, org, e.get("person_id"), e["subdivision"])


def save(db, cat, r, user_id, rid=None):
    """Сохранить заявку из from_form в категорию cat; новые объекты попадают в её справочник. Возвращает id."""
    org = cat["org_id"]
    with db.tx():
        persons.remember(db, org, r["employees"])
        if cat["type"] == "form":
            fill_head(db, org, r)
        zones_, seen = [], set()
        for z in r["zones"]:
            z = z if z["zone_id"] else zone_by_name(db, cat, z["name"])
            if z["zone_id"] not in seen:
                seen.add(z["zone_id"])
                zones_.append(z)
        r["zones"] = zones_
        head = dict(action=r["action"], doc_date=r["doc_date"], number=r["number"], note=r["note"],
                    sk=search_key(r), data=json.dumps(r.get("data") or {}, ensure_ascii=False),
                    hp=r.get("head_position") or "", hn=r.get("head_name") or "")
        refusal = None  # у новой заявки отказа нет
        if rid:
            # объекты пересоздаются — отметки отказа остаются на тех же объектах
            marks = {_zone_key(z): z["outcome"] for z in db.all(
                "SELECT zone_id, name, outcome FROM request_zones WHERE request_id = :id", id=rid)}
            for z in r["zones"]:
                z["outcome"] = marks.get(_zone_key(z), "")
            refusal = requests.refusal_of(r)
            db.run("UPDATE requests SET action = :action, doc_date = :doc_date, number = :number, note = :note, "
                   "search_key = :sk, data = CAST(:data AS jsonb), head_position = :hp, head_name = :hn, "
                   "updated_at = now() WHERE id = :id", id=rid, **head)
            for t in ("request_employees", "request_zones", "request_approvers"):
                db.run(f"DELETE FROM {t} WHERE request_id = :id", id=rid)
            requests.log(db, rid, user_id, "Заявка отредактирована")
        else:
            rid = db.insert("INSERT INTO requests(org_id, category_id, kind, action, doc_date, number, note, "
                            "search_key, data, head_position, head_name, created_by) VALUES(:org, :cat, 'store', "
                            ":action, :doc_date, :number, :note, :sk, CAST(:data AS jsonb), :hp, :hn, :u) RETURNING id",
                            org=org, cat=cat["id"], u=user_id, **head)
            requests.log(db, rid, user_id, "Заявка создана")
        requests.insert_parts(db, rid, dict(employees=r["employees"], resources=[], workstations=[],
                                            approvers=r.get("approvers") or []))
        for i, z in enumerate(r["zones"]):
            db.run("INSERT INTO request_zones(request_id, sort, zone_id, name, outcome) VALUES(:r, :i, :z, :n, :o)",
                   r=rid, i=i, z=z["zone_id"], n=z["name"], o=z.get("outcome", ""))
        if refusal is not None:
            requests.store_refusal(db, rid, refusal, user_id)
    return rid


def _zone_key(z):
    return z["zone_id"] or norm(z["name"])


def person_storage(db, pid):
    """По каждой категории хранения, где есть заявки сотрудника: категория, его заявки (новые сверху) и объекты,
    к которым доступ сейчас. Доступ — по заявкам на предоставление, пока после них не было заявки на прекращение
    по тому же объекту."""
    rows = db.all("SELECT DISTINCT e.request_id, r.doc_date, r.category_id FROM request_employees e "
                  "JOIN requests r ON r.id = e.request_id WHERE e.person_id = :p AND r.kind = 'store' "
                  "ORDER BY r.doc_date, e.request_id", p=pid)
    loaded = requests.load_many(db, [r["request_id"] for r in rows])
    out = []
    for c in db.all("SELECT * FROM categories WHERE id = ANY(:ids) ORDER BY sort, id",
                    ids=list({r["category_id"] for r in rows})):
        reqs = [loaded[r["request_id"]] for r in rows if r["category_id"] == c["id"]]
        now = {}
        for r in reqs:
            for z in r["zones"]:
                if z.get("outcome"):  # отказано / убран из заявки: доступ не дан (не прекращён)
                    continue
                key = z["zone_id"] or norm(z["name"])
                if r["action"] == "revoke":
                    now.pop(key, None)
                else:
                    now[key] = dict(z, req=dict(id=r["id"], doc_date=r["doc_date"], number=r["number"]))
        out.append(dict(category=c, reqs=list(reversed(reqs)), zones=sorted(now.values(), key=lambda z: norm(z["name"]))))
    return out
