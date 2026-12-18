"""Полномочия сотрудника: что выдано по его заявкам и что уже снято заявками на удаление."""
from ..constants import EXAT_RIGHT
from ..text import fmt_date, info_full, norm, norm_loose
from . import orgs, persons, requests

REVOKE_REASON_FIRED = "Увольнение"


def _key(item, group=None):
    if not group and norm_loose(item.get("name")) == norm_loose(EXAT_RIGHT):
        return ("exat",)
    if item.get("resource_id"):
        return ("r", item["resource_id"])
    return ("n", norm_loose(group["name"]) if group else "", norm_loose(item.get("name")))


def request_items(r):
    """Полномочия из одной заявки — плоским списком (подпункты систем по отдельности). В чём руководство
    отказало или что убрало из заявки, — не выдано (и не снято, если это заявка на удаление)."""
    if r.get("refusal") == "full":
        return []
    if r["kind"] == "exat":
        return [dict(key=("exat",), group="", group_id=None, short="E-Xat", name=EXAT_RIGHT, resource_id=None,
                     info="", perm="")]
    out = []
    for n in r["resources"]:
        g = n if n["children"] else None
        for c in n["children"] or [n]:
            if c.get("outcome"):
                continue
            out.append(dict(key=_key(c, g), group=g["name"] if g else "", group_id=g["resource_id"] if g else None,
                            short=n["short"], name=c["name"], resource_id=c["resource_id"], info=info_full(c),
                            perm=c["perm"]))
    return out


def person_requests(db, pid):
    """Заявки ПК сотрудника, старые сверху (заявки хранения — services.cameras)."""
    ids = [r["request_id"] for r in db.all(
        "SELECT DISTINCT e.request_id, r.doc_date FROM request_employees e JOIN requests r ON r.id = e.request_id "
        "WHERE e.person_id = :p AND r.kind <> 'store' ORDER BY r.doc_date, e.request_id", p=pid)]
    reqs = requests.load_many(db, ids)
    return [reqs[i] for i in ids]


def person_rights(db, pid, skip=None):
    """(заявки — новые сверху, действующие полномочия, удалённые полномочия).
    skip — заявка, которую сейчас редактируют: её полномочия не считаются уже выданными."""
    reqs = [r for r in person_requests(db, pid) if r["id"] != skip]
    rights, removed = {}, []
    for r in reqs:
        ref = dict(id=r["id"], doc_date=r["doc_date"], number=r["number"], status=r["status"],
                   refusal=r["refusal"])
        for it in request_items(r):
            if r["action"] == "revoke":
                cur = rights.get(it["key"])
                if cur and r["status"] == "done":
                    removed.append(dict(rights.pop(it["key"]), revoke=ref))
                elif cur:
                    cur["revoke"] = ref
            else:
                rights[it["key"]] = dict(it, req=ref, revoke=None)
    # подпункты одной системы — рядом, даже если выданы разными заявками
    pos, keyed = {}, []
    for i, it in enumerate(rights.values()):
        k = ("g", it["group"]) if it["group"] else ("i", i)
        keyed.append((pos.setdefault(k, i), i, it))
    return list(reversed(reqs)), [it for *_, it in sorted(keyed, key=lambda x: x[:2])], removed


def _workstations(reqs, p):
    """Рабочие станции сотрудника из его последней заявки на доступ, где они указаны."""
    for r in reversed(reqs):
        if r["kind"] != "access" or r["action"] != "grant" or not r["workstations"]:
            continue
        own = [w for w in r["workstations"] if norm(w["responsible"]) in (norm(p["short_fio"]), norm(p["fio"]))]
        if own or len(r["employees"]) == 1:
            return own or r["workstations"]
    return []


def revoke_draft(db, org, pids):
    """Черновик заявки на удаление всех действующих полномочий сотрудников учреждения (одного или нескольких)."""
    head_pos = orgs.setting(db, org, "revoke_head_position")
    head_name = orgs.setting(db, org, "revoke_head_name")
    req = requests.blank("access", "revoke")
    req.update(head_position=head_pos, head_name=head_name)
    nodes, groups, seen, ws, notes = [], {}, set(), [], []
    for pid in pids:
        p = persons.get(db, pid, org)
        if not p:
            continue
        reqs, rights, _ = person_rights(db, pid)
        fired = p["ad_state"] == "removed"
        req["employees"].append(dict(person_id=p["id"], fio=p["fio"], short_fio=p["short_fio"],
                                     subdivision=p["subdivision"], department=p["department"],
                                     position=p["position"], phone=p["phone"],
                                     passport=p["passport"], note=REVOKE_REASON_FIRED if fired else "",
                                     ad_state=p["ad_state"]))
        if fired:
            notes.append(f"{p['short_fio']} удалён из AD {fmt_date(p['removed_at'])}")
        for w in _workstations(list(reversed(reqs)), p):
            if w not in ws:
                ws.append(dict(w))
        for it in rights:
            if it["revoke"] or it["key"] in seen:
                continue  # уже есть заявка на удаление / уже в списке у другого сотрудника
            seen.add(it["key"])
            item = dict(resource_id=it["resource_id"], name=it["name"], info="", perm=it["perm"] or "Пользователь")
            if it["group"]:
                gk = it["group_id"] or norm_loose(it["group"])
                if gk not in groups:
                    groups[gk] = dict(resource_id=it["group_id"], name=it["group"], short=it["short"], info="",
                                      perm="", children=[])
                    nodes.append(groups[gk])
                groups[gk]["children"].append(item)
            else:
                nodes.append(dict(item, short=it["short"], children=[]))
    req.update(resources=nodes, workstations=ws, note="; ".join(notes),
               approvers=requests.default_approvers(db, org, req["employees"][0]["subdivision"] if req["employees"] else ""))
    return req
