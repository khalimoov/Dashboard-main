"""Заявки: чтение (заявка собирается из таблиц request_*), проверка, сохранение, поиск.
Поиск и сохранение — в рамках учреждения (org); заявку по id views сверяют с учреждением пользователя."""
import re
from datetime import date

from ..constants import ACTIONS, FILE_KINDS, OUTCOMES, PC_KINDS, REFUSALS, STATUSES, STORE_TYPES, TYPE_KINDS
from ..text import norm, parse_date, short_fio
from . import approvers, docgen, files as file_store, persons

HEAD = ("kind", "action", "doc_date", "number", "status", "label", "head_position", "head_name", "note")
EDITABLE = tuple(k for k in HEAD if k != "status")  # статус меняется только сам — по сканам
EMP_FIELDS = ("subdivision", "department", "position", "phone", "fio", "short_fio", "passport", "note")
WS_FIELDS = ("responsible", "specs", "inv", "location")


def blank(kind="access", action="grant", approvers=()):
    return dict(id=None, kind=kind if kind in PC_KINDS else "access", action=action, doc_date=date.today().isoformat(),
                number="", status="created", label="", head_position="", head_name="",
                approvers=list(approvers), employees=[], resources=[], workstations=[], note="")


def default_approvers(db, org, subdivision=""):
    """Согласующие новой заявки — из набора подразделения сотрудника (или набора по умолчанию)."""
    return approvers.for_subdivision(db, org, subdivision)


# ---------- чтение ----------

def load_many(db, ids):
    """{id: заявка} — со всеми сотрудниками, ресурсами, рабочими станциями, согласующими и объектами (хранение),
    с названием категории."""
    ids = list(ids)
    if not ids:
        return {}
    out = {}
    for r in db.all("SELECT r.*, u.name AS author, c.name AS category_name, c.objects_label FROM requests r "
                    "LEFT JOIN users u ON u.id = r.created_by JOIN categories c ON c.id = r.category_id "
                    "WHERE r.id = ANY(:ids)", ids=ids):
        r["doc_date"] = r["doc_date"].isoformat()
        r.update(employees=[], resources=[], workstations=[], approvers=[], zones=[])
        out[r["id"]] = r
    for e in db.all("SELECT * FROM request_employees WHERE request_id = ANY(:ids) ORDER BY sort, id", ids=ids):
        out[e["request_id"]]["employees"].append({k: e[k] for k in ("person_id",) + EMP_FIELDS})
    nodes = {}
    for n in db.all("SELECT * FROM request_resources WHERE request_id = ANY(:ids) "
                    "ORDER BY parent_id NULLS FIRST, sort, id", ids=ids):
        node = dict(resource_id=n["resource_id"], name=n["name"], short=n["short"], info=n["info"], ip=n["ip"], perm=n["perm"],
                    row=n["id"], outcome=n["outcome"])
        if n["parent_id"] is None:
            node["children"] = []
            nodes[n["id"]] = node
            out[n["request_id"]]["resources"].append(node)
        else:
            nodes[n["parent_id"]]["children"].append(node)
    for w in db.all("SELECT * FROM request_workstations WHERE request_id = ANY(:ids) ORDER BY sort, id", ids=ids):
        out[w["request_id"]]["workstations"].append({k: w[k] for k in WS_FIELDS})
    for a in db.all("SELECT * FROM request_approvers WHERE request_id = ANY(:ids) ORDER BY sort, id", ids=ids):
        out[a["request_id"]]["approvers"].append(dict(position=a["position"], name=a["name"]))
    for z in db.all("SELECT * FROM request_zones WHERE request_id = ANY(:ids) ORDER BY sort, id", ids=ids):
        out[z["request_id"]]["zones"].append(dict(zone_id=z["zone_id"], name=z["name"], row=z["id"],
                                                  outcome=z["outcome"]))
    for r in out.values():
        for n in r["resources"]:  # у системы с подпунктами отметка — общая, если у всех подпунктов одна
            if n["children"]:
                marks = {c["outcome"] for c in n["children"]}
                n["outcome"] = marks.pop() if len(marks) == 1 else ""
        if r["kind"] == "store":
            r["display_label"] = ", ".join(z["name"] for z in r["zones"])
        else:
            r["display_label"] = r["label"] or docgen.auto_label(r)
    return out


def load(db, rid):
    return load_many(db, [rid]).get(rid)


def search(db, category, q="", kind="", status="", year="", zone=None):
    """Заявки категории, новые сверху; zone — только с этим объектом (категории хранения)."""
    sql = "SELECT id FROM requests WHERE category_id = :cat"
    params = {"cat": category["id"]}
    if kind in TYPE_KINDS[category["type"]]:
        sql += " AND kind = :kind"
        params["kind"] = kind
    if zone:
        sql += " AND id IN (SELECT request_id FROM request_zones WHERE zone_id = :zone)"
        params["zone"] = zone
    if status in STATUSES:  # в заявках ПК отказанные полностью — отдельно, хоть скан и приложен
        sql += " AND status = :status" + ("" if category["type"] in STORE_TYPES else " AND refusal <> 'full'")
        params["status"] = status
    elif status in REFUSALS:
        sql += " AND refusal = :status"
        params["status"] = status
    if re.fullmatch(r"\d{4}", year or ""):
        sql += " AND extract(year FROM doc_date) = :year"
        params["year"] = int(year)
    if q:
        sql += " AND search_key LIKE :q"
        params["q"] = f"%{norm(q)}%"
    sql += " ORDER BY doc_date DESC, id DESC"
    ids = [r["id"] for r in db.all(sql, **params)]
    reqs = load_many(db, ids)
    files = {r["request_id"]: r["n"] for r in db.all(
        "SELECT request_id, count(*) AS n FROM attachments WHERE request_id = ANY(:ids) GROUP BY 1", ids=ids)}
    rows = [reqs[i] for i in ids]
    for r in rows:
        r["files"] = files.get(r["id"], 0)
    return rows


def years(db, category):
    return [int(r["y"]) for r in db.all("SELECT DISTINCT extract(year FROM doc_date) AS y FROM requests "
                                        "WHERE category_id = :c ORDER BY 1 DESC", c=category["id"])]


def status_counts(db, category):
    """Сколько заявок категории в каждом статусе и с отказом: {created, done, partial, full}.
    В заявках ПК отказанные полностью не входят в «создана» / «исполнена»; в заявках хранения статус — только
    «есть ли скан», туда входят все."""
    c = {k: 0 for k in (*STATUSES, *REFUSALS)}
    for r in db.all("SELECT status, refusal, count(*) AS n FROM requests WHERE category_id = :c GROUP BY 1, 2",
                    c=category["id"]):
        if r["refusal"]:
            c[r["refusal"]] += r["n"]
        if r["refusal"] != "full" or category["type"] in STORE_TYPES:
            c[r["status"]] += r["n"]
    return c


def history(db, rid):
    return db.all("SELECT h.*, u.name AS who FROM history h LEFT JOIN users u ON u.id = h.user_id "
                  "WHERE request_id = :id ORDER BY h.id DESC", id=rid)


def log(db, rid, user_id, action):
    db.run("INSERT INTO history(request_id, user_id, action) VALUES(:r, :u, :a)", r=rid, u=user_id, a=action)


# ---------- проверка и сохранение ----------

def clean(data):
    """Данные из формы -> заявка в правильном виде (пустые строки отброшены, лишние поля не проходят)."""
    def s(v):
        return str(v if v is not None else "").strip()

    kind = data.get("kind") if data.get("kind") in PC_KINDS else "access"
    action = data.get("action") if data.get("action") in ACTIONS and kind == "access" else "grant"
    emps = []
    for e in data.get("employees") or []:
        pid = e.get("person_id")
        row = {k: s(e.get(k)) for k in EMP_FIELDS}
        if any(row.values()):
            row["short_fio"] = row["short_fio"] or short_fio(row["fio"])
            row["person_id"] = int(pid) if str(pid or "").isdigit() else None
            emps.append(row)

    def rid(v):
        return int(v) if str(v or "").isdigit() else None

    def ips(v):
        """IP-адреса под текстом «Информация, связи» — по одному в строке; в заявке на удаление там «Причина»."""
        return "\n".join([x.strip()[:200] for x in s(v).splitlines() if x.strip()][:50]) if action == "grant" else ""

    res = []
    if kind == "access":
        for n in data.get("resources") or []:
            node = dict(resource_id=rid(n.get("resource_id")), name=s(n.get("name")), short=s(n.get("short")),
                        info=s(n.get("info")), ip=ips(n.get("ip")), perm=s(n.get("perm")))
            node["children"] = [dict(resource_id=rid(c.get("resource_id")), name=s(c.get("name")),
                                     info=s(c.get("info")), ip=ips(c.get("ip")), perm=s(c.get("perm")))
                                for c in (n.get("children") or []) if s(c.get("name"))]
            if node["name"]:
                res.append(node)
    ws = [{k: s(w.get(k)) for k in WS_FIELDS} for w in data.get("workstations") or []] if kind == "access" else []
    appr = [dict(position=s(a.get("position")), name=s(a.get("name"))) for a in data.get("approvers") or []]
    return dict(kind=kind, action=action, doc_date=parse_date(data.get("doc_date")) or date.today(),
                number=s(data.get("number")), status="created", label=s(data.get("label")),
                head_position=s(data.get("head_position")), head_name=s(data.get("head_name")),
                note=s(data.get("note")), employees=emps, resources=res,
                workstations=[w for w in ws if any(w.values())],
                approvers=[a for a in appr if a["position"] or a["name"]])


def search_key(r):
    parts = [r["number"], r["label"], r["note"]]
    for e in r["employees"]:
        parts += [e["fio"], e["short_fio"], e["subdivision"], e["department"], e["position"], e["passport"]]
    for n in r["resources"]:
        parts += [n["name"], n["short"]] + [c["name"] for c in n["children"]]
    return norm(" | ".join(p for p in parts if p))


def resolve_resources(db, org, r):
    """Ссылки на ресурсы, которых нет в справочнике учреждения (удалены или чужие), — обнулить."""
    ids = [n["resource_id"] for n in r["resources"] if n["resource_id"]]
    ids += [c["resource_id"] for n in r["resources"] for c in n["children"] if c["resource_id"]]
    have = {x["id"] for x in db.all("SELECT id FROM resources WHERE org_id = :o AND id = ANY(:ids)",
                                    o=org, ids=ids)} if ids else set()
    for n in r["resources"]:
        for item in [n] + n["children"]:
            if item["resource_id"] not in have:
                item["resource_id"] = None


def insert_parts(db, rid, r):
    """Сотрудники, ресурсы, рабочие станции и согласующие заявки."""
    for i, e in enumerate(r["employees"]):
        db.run(f"INSERT INTO request_employees(request_id, sort, person_id, {', '.join(EMP_FIELDS)}) "
               f"VALUES(:rid, :i, :person_id, {', '.join(':' + k for k in EMP_FIELDS)})", rid=rid, i=i, **e)
    for i, n in enumerate(r["resources"]):
        nid = db.insert("INSERT INTO request_resources(request_id, sort, resource_id, name, short, info, ip, perm, "
                        "outcome) VALUES(:rid, :i, :resource_id, :name, :short, :info, :ip, :perm, :o) RETURNING id",
                        rid=rid, i=i, o="" if n["children"] else n.get("outcome", ""),
                        **{k: n[k] for k in ("resource_id", "name", "short", "info", "ip", "perm")})
        for k, c in enumerate(n["children"]):
            db.run("INSERT INTO request_resources(request_id, parent_id, sort, resource_id, name, info, ip, perm, outcome) "
                   "VALUES(:rid, :p, :i, :resource_id, :name, :info, :ip, :perm, :o)", rid=rid, p=nid, i=k,
                   o=c.get("outcome", ""), **{x: c[x] for x in ("resource_id", "name", "info", "ip", "perm")})
    for i, w in enumerate(r["workstations"]):
        db.run("INSERT INTO request_workstations(request_id, sort, responsible, specs, inv, location) "
               "VALUES(:rid, :i, :responsible, :specs, :inv, :location)", rid=rid, i=i, **w)
    for i, a in enumerate(r["approvers"]):
        db.run("INSERT INTO request_approvers(request_id, sort, position, name) VALUES(:rid, :i, :position, :name)",
               rid=rid, i=i, **a)


def save(db, org, r, user_id, rid=None, category=None):
    """Сохранить очищенную заявку (см. clean) в учреждение org; новую — в категорию category. Возвращает id."""
    with db.tx():
        persons.remember(db, org, r["employees"])
        resolve_resources(db, org, r)
        head = {k: r[k] for k in HEAD}
        refusal = None  # у новой заявки отказа нет
        if rid:
            refusal = _keep_outcomes(db, rid, r)
            db.run(f"UPDATE requests SET {', '.join(f'{k} = :{k}' for k in EDITABLE)}, search_key = :sk, "
                   f"updated_at = now() WHERE id = :id", id=rid, sk=search_key(r), **{k: head[k] for k in EDITABLE})
            for t in ("request_employees", "request_resources", "request_workstations", "request_approvers"):
                db.run(f"DELETE FROM {t} WHERE request_id = :id", id=rid)
            log(db, rid, user_id, "Заявка отредактирована")
        else:
            rid = db.insert(f"INSERT INTO requests(org_id, category_id, {', '.join(HEAD)}, search_key, created_by) "
                            f"VALUES(:org, :cat, {', '.join(':' + k for k in HEAD)}, :sk, :u) RETURNING id",
                            org=org, cat=category["id"], sk=search_key(r), u=user_id, **head)
            log(db, rid, user_id, "Заявка создана")
        insert_parts(db, rid, r)
        if refusal is not None:
            store_refusal(db, rid, refusal, user_id)
    return rid


# ---------- отказ руководства ----------
# Заявку подписывают, но руководство может отказать в части ресурсов (или во всех) либо вычеркнуть ресурс
# из заявки. Отметка ставится каждой строке ресурса (подпункту системы или ресурсу без подпунктов); итог —
# requests.refusal: '' / partial / full. У заявки без ресурсов (E-Xat) отказ ставится целиком.
# Отказанное не считается выданным: services.rights.request_items его пропускает.

def leaves(r):
    """Строки, которым ставится отметка: [(система или None, строка)] — подпункты систем и ресурсы без подпунктов;
    у заявки хранения — её объекты."""
    if r.get("kind") == "store":
        return [(None, z) for z in r["zones"]]
    out = []
    for n in r["resources"]:
        out += [(n, c) for c in n["children"]] if n["children"] else [(None, n)]
    return out


def refusal_of(r, whole=""):
    """Итог по отметкам строк; whole — отметка всей заявки, если строк нет."""
    marks = [it.get("outcome", "") for _, it in leaves(r)]
    if not marks:
        return "full" if whole in OUTCOMES else ""
    k = sum(1 for m in marks if m)
    return "" if not k else "full" if k == len(marks) else "partial"


def status_name(r):
    """Статус одной строкой: «Отказано полностью», «Заявка исполнена · частично отказано», «Заявка создана»."""
    if r.get("refusal") == "full":
        return REFUSALS["full"]
    st = STATUSES.get(r["status"], r["status"])
    return f"{st} · {REFUSALS['partial'].lower()}" if r.get("refusal") == "partial" else st


def _keep_outcomes(db, rid, r):
    """Заявку отредактировали — строки ресурсов пересоздаются: отметки отказа переносятся на те же ресурсы
    (по названию системы и ресурса). Возвращает новый итог."""
    old = db.all("SELECT c.name, c.outcome, p.name AS grp FROM request_resources c "
                 "LEFT JOIN request_resources p ON p.id = c.parent_id WHERE c.request_id = :id "
                 "AND NOT EXISTS (SELECT 1 FROM request_resources x WHERE x.parent_id = c.id)", id=rid)
    marks = {(norm(o["grp"] or ""), norm(o["name"])): o["outcome"] for o in old}
    for g, it in leaves(r):
        it["outcome"] = marks.get((norm(g["name"]) if g else "", norm(it["name"])), "")
    was = db.value("SELECT refusal FROM requests WHERE id = :id", id=rid)
    # заявка без ресурсов (E-Xat) остаётся отказанной целиком, если такой и была
    return refusal_of(r, "refused" if was == "full" and not old else "")


def store_refusal(db, rid, refusal, user_id, note=None):
    """Записать итог (note=None — причина прежняя); без отказа причина не хранится. Смена итога — в историю."""
    was = db.one("SELECT refusal, refusal_note FROM requests WHERE id = :id", id=rid)
    note = (was["refusal_note"] if note is None else note) if refusal else ""
    db.run("UPDATE requests SET refusal = :x, refusal_note = :n, updated_at = now() WHERE id = :id",
           id=rid, x=refusal, n=note)
    if was["refusal"] != refusal:
        log(db, rid, user_id, "Статус: " + (REFUSALS[refusal] if refusal else "отказ снят"))


def set_outcomes(db, r, marks, note, user_id):
    """Отметить отказ: marks — {id строки: '' | refused | removed}, у заявки без ресурсов — {'all': …}.
    Возвращает новый итог (requests.refusal)."""
    note = " ".join((note or "").split())[:500]
    changes = []
    rows = leaves(r)
    table = "request_zones" if r["kind"] == "store" else "request_resources"
    with db.tx():
        for g, it in rows:
            new = marks.get(it["row"], "")
            new = new if new in OUTCOMES else ""
            if new != it["outcome"]:
                db.run(f"UPDATE {table} SET outcome = :o WHERE id = :id AND request_id = :r",
                       o=new, id=it["row"], r=r["id"])
                name = f"{g['name']} → {it['name']}" if g else it["name"]
                changes.append(f"{name} — {OUTCOMES.get(new, 'как в заявке').lower()}")
                it["outcome"] = new
        refusal = refusal_of(r, "" if rows else marks.get("all", ""))
        if not rows and refusal != r["refusal"]:
            changes.append("вся заявка — " + ("отказано" if refusal else "отказ снят"))
        if changes:
            log(db, r["id"], user_id, "Отказ руководства: " + "; ".join(changes))
        elif refusal and note != r["refusal_note"]:
            log(db, r["id"], user_id, "Причина отказа: " + (note or "—"))
        store_refusal(db, r["id"], refusal, user_id, note)
    return refusal


def refresh_status(db, rid, user_id=None):
    """Статус по сканам. Нет скана заявки — «создана». Есть: у заявки хранения — «исполнена» (скан приложен);
    у заявки ПК — «готова к исполнению», а «исполнена» остаётся исполненной (решена в GLPI или отмечено вручную);
    если заявка в GLPI уже решена — сразу «исполнена». Возвращает новый статус, если поменялся."""
    r = db.one("SELECT kind, status, glpi_status FROM requests WHERE id = :id", id=rid)
    if not r:
        return None
    has_scan = db.value("SELECT 1 FROM attachments WHERE request_id = :id AND kind = 'scan' LIMIT 1", id=rid)
    if not has_scan:
        st = "created"
    elif r["kind"] == "store" or r["status"] == "done" or r["glpi_status"] in (5, 6):
        st = "done"
    else:
        st = "ready"
    if db.value("UPDATE requests SET status = :st, updated_at = now() WHERE id = :id AND status <> :st RETURNING id",
                id=rid, st=st):
        log(db, rid, user_id, f"Статус: {STATUSES[st]}")
        return st


def attach(db, rid, uploads, kind, user_id):
    """Файлы к заявке — в базу, с записью в историю. Возвращает (сколько загружено, имена слишком больших)."""
    n, big = 0, []
    for f in uploads:
        if not f or not f.filename:
            continue
        try:
            data = file_store.read_upload(f)
        except file_store.TooLarge:
            big.append(f.filename)
            continue
        was = len(data)
        name, data, shrunk = file_store.shrink_image(f.filename, data)  # фото с телефона — в разы меньше
        note = f", уменьшен с {was / 1048576:.1f} до {len(data) / 1048576:.1f} МБ".replace(".", ",") if shrunk else ""
        with db.tx():
            aid = db.insert("INSERT INTO attachments(request_id, kind, filename, size, uploaded_by) "
                            "VALUES(:r, :k, :f, :sz, :u) RETURNING id", r=rid, k=kind, f=name, sz=len(data),
                            u=user_id)
            file_store.save(db, "attachments", aid, data)
            log(db, rid, user_id, f"Загружен файл: {name} ({FILE_KINDS[kind]}{note})")
        n += 1
    return n, big


def delete(db, rid):
    """Удалить заявку вместе со сканами."""
    db.run("DELETE FROM requests WHERE id = :id", id=rid)


def set_done(db, rid, done, user_id):
    """Отметка вручную (заявка исполнена не через GLPI): «готова к исполнению» ↔ «исполнена»."""
    if db.value("UPDATE requests SET status = :st, updated_at = now() WHERE id = :id AND kind <> 'store' "
                "AND status = :was RETURNING id", id=rid, st="done" if done else "ready",
                was="ready" if done else "done"):
        log(db, rid, user_id, "Статус: " + (STATUSES["done"] + " (отмечено вручную)" if done else STATUSES["ready"]))
        return True
    return False
