"""API для других программ (напр. «Athena отдела»): сотрудники, их заявки, полномочия и заявки категорий хранения
(«Камеры» и др.) — только чтение.

Доступ — по ключу, который выдаёт администратор на странице «Пользователи» → «Ключи API»:
    Authorization: Bearer zk_...
Ответы — JSON; даты — ISO 8601 (YYYY-MM-DD, время — с часовым поясом). Описание адресов — GET /api/v1.
"""
from datetime import date, datetime
from functools import wraps

from flask import Blueprint, g, jsonify, request, url_for

from ..constants import ACTIONS, AD_STATES, KINDS, OUTCOMES, PERSON_FILE_KINDS, REFUSALS, STORE_ACTIONS
from ..db import get_db
from ..services import api_tokens, blank as blanks, cameras, categories as cats, orgs, persons, requests, rights
from ..text import info_full

bp = Blueprint("api", __name__, url_prefix="/api/v1")

MAX_PER_PAGE = 500
RIGHT_STATES = {"active": "Действует", "requested": "Заявка создана, скан не приложен", "revoking": "На удалении"}


# Вызов из «Athena» внутри того же процесса портала (без HTTP и ключа): метку в окружении запроса из сети
# не поставить — заголовки попадают в environ только как HTTP_*.
INTERNAL = "itportal.internal"


def token_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if request.environ.get(INTERNAL) is True:
            g.api_client = dict(id=None, name="Athena (портал)")
            return fn(*a, **kw)
        auth = request.headers.get("Authorization", "")
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else request.headers.get("X-API-Key", "")
        g.api_client = api_tokens.check(get_db(), token)
        if not g.api_client:
            resp = jsonify(error="Нужен действующий ключ API: заголовок Authorization: Bearer <ключ>")
            resp.headers["WWW-Authenticate"] = 'Bearer realm="zayavki"'
            return resp, 401
        return fn(*a, **kw)
    return wrapper


def _iso(v):
    if isinstance(v, datetime):
        return v.isoformat(timespec="seconds")
    if isinstance(v, date):
        return v.isoformat()
    return v


def _link(endpoint, **kw):
    return url_for(endpoint, _external=True, **kw)


def _org(oid):
    """Учреждение записи: {id, name} (на запрос — из кеша, их немного)."""
    cache = g.setdefault("api_orgs", {})
    if oid not in cache:
        o = orgs.get(get_db(), oid)
        cache[oid] = dict(id=o["id"], name=o["name"]) if o else None
    return cache[oid]


def _person_brief(p):
    return dict(id=p["id"], org=_org(p["org_id"]), fio=p["fio"], short_fio=p["short_fio"], login=p["login"] or None,
                ad_guid=str(p["ad_guid"]) if p["ad_guid"] else None,
                ad_state=p["ad_state"], ad_state_name=AD_STATES.get(p["ad_state"], p["ad_state"]),
                subdivision=p["subdivision"], department=p["department"], position=p["position"], phone=p["phone"],
                removed_from_ad_at=_iso(p["removed_at"]), revoke_pending=bool(p["revoke_pending"]),
                requests_count=p["nreq"], updated_at=_iso(p["updated_at"]),
                url=_link("persons.card", pid=p["id"]), api_url=_link("api.person", pid=p["id"]))


def _req_ref(ref):
    if not ref:
        return None
    return dict(id=ref["id"], date=_iso(ref["doc_date"]), number=ref["number"] or None, status=ref["status"],
                status_name=requests.status_name(ref), refusal=ref.get("refusal") or None,
                url=_link("requests.view", rid=ref["id"]))


def _right(it):
    state = "revoking" if it.get("revoke") else "active" if it["req"]["status"] == "done" else "requested"
    return dict(system=it["group"] or None, resource=it["name"], resource_id=it["resource_id"],
                e_xat=it["key"] == ("exat",), info=it["info"], permission=it["perm"],
                state=state, state_name=RIGHT_STATES[state], request=_req_ref(it["req"]),
                revoke_request=_req_ref(it.get("revoke")))


def _resource(n):
    out = dict(resource_id=n["resource_id"], name=n["name"], info=info_full(n), permission=n["perm"],
               outcome=n.get("outcome") or None, outcome_name=OUTCOMES.get(n.get("outcome")))
    if n.get("children"):
        out["children"] = [_resource(c) for c in n["children"]]
    return out


def _request(r):
    out = _request_pc(r) if r["kind"] != "store" else _request_store(r)
    out.update(org=_org(r["org_id"]), category=dict(id=r["category_id"], name=r["category_name"]),
               url=_link("cameras.view" if r["kind"] == "store" else "requests.view", rid=r["id"]),
               api_url=_link("api.request", rid=r["id"]))
    return out


def _employees(r):
    return [dict(person_id=e["person_id"], fio=e["fio"], short_fio=e["short_fio"], subdivision=e["subdivision"],
                 department=e["department"], position=e["position"], phone=e["phone"], note=e["note"] or None)
            for e in r["employees"]]


def _request_store(r):
    """Заявка категории хранения: программа её только хранит — кто, на какие объекты, есть ли скан."""
    return dict(id=r["id"], kind="store", kind_name=KINDS["store"],
                action=r["action"], action_name=STORE_ACTIONS[r["action"]],
                date=_iso(r["doc_date"]), number=r["number"] or None,
                has_scan=r["status"] == "done", label=r["display_label"], author=r["author"],
                refusal=r["refusal"] or None, refusal_name=REFUSALS.get(r["refusal"]),
                refusal_note=r["refusal_note"] or None,
                employees=_employees(r), zones=[dict(zone_id=z["zone_id"], name=z["name"], outcome=z["outcome"] or None,
                                                     outcome_name=OUTCOMES.get(z["outcome"])) for z in r["zones"]],
                note=r["note"] or None, created_at=_iso(r["created_at"]), updated_at=_iso(r["updated_at"]),
                **_blank_values(r))


def _blank_values(r):
    """Заявка категории со своим бланком: значения полей бланка, руководитель и согласующие для подписей."""
    c = cats.get(get_db(), r["category_id"])
    if not c or c["type"] != "form":
        return {}
    return dict(fields=[dict(name=f["name"], value=v) for f, v in blanks.shown_values(blanks.get(c), r["data"])],
                head=dict(position=r["head_position"], name=r["head_name"]), approvers=r["approvers"])


def _request_pc(r):
    return dict(id=r["id"], kind=r["kind"], kind_name=KINDS.get(r["kind"], r["kind"]),
                action=r["action"], action_name=ACTIONS.get(r["action"], r["action"]),
                date=_iso(r["doc_date"]), number=r["number"] or None,
                status=r["status"], status_name=requests.status_name(r),
                refusal=r["refusal"] or None, refusal_name=REFUSALS.get(r["refusal"]),
                refusal_note=r["refusal_note"] or None, label=r["display_label"], author=r["author"],
                employees=_employees(r),
                resources=[_resource(n) for n in r["resources"]],
                workstations=r["workstations"],
                approvers=r["approvers"], head=dict(position=r["head_position"], name=r["head_name"]),
                note=r["note"] or None, created_at=_iso(r["created_at"]), updated_at=_iso(r["updated_at"]))


def _person_full(db, p):
    reqs, items, removed = rights.person_rights(db, p["id"])
    files = db.all("SELECT kind, filename, size, uploaded_at FROM person_files WHERE person_id = :id "
                   "ORDER BY kind DESC, filename", id=p["id"])
    return dict(_person_brief(p), passport=p["passport"] or None,
                rights=[_right(it) for it in items],
                removed_rights=[_right(it) for it in removed],
                requests=[_request(r) for r in reqs],
                storage=[dict(category=dict(id=s["category"]["id"], name=s["category"]["name"]),
                              zones=[dict(zone_id=z["zone_id"], name=z["name"],
                                          request=dict(id=z["req"]["id"], date=_iso(z["req"]["doc_date"]),
                                                       number=z["req"]["number"] or None,
                                                       url=_link("cameras.view", rid=z["req"]["id"])))
                                     for z in s["zones"]],
                              requests=[_request(r) for r in s["reqs"]])
                         for s in cameras.person_storage(db, p["id"])],
                files=[dict(kind=f["kind"], kind_name=PERSON_FILE_KINDS.get(f["kind"], f["kind"]),
                            filename=f["filename"], size=f["size"], uploaded_at=_iso(f["uploaded_at"]))
                       for f in files])


def _not_found(what):
    return jsonify(error=f"{what} не найден"), 404


@bp.route("")
@token_required
def index():
    """Список адресов API — чтобы не искать документацию."""
    return jsonify(
        name="Mercury — API заявок ИТ", version=1, client=g.api_client["name"],
        endpoints={
            "GET /api/v1/persons": "сотрудники всех учреждений; параметры: q (поиск по Ф.И.О., логину, должности, "
                                   "отделу), login, org (id учреждения), state (active | removed | manual | pending), "
                                   "subdivision, page, per_page (до 500)",
            "GET /api/v1/orgs": "учреждения",
            "GET /api/v1/persons/<id>": "сотрудник целиком: данные, действующие и снятые полномочия ПК, заявки ПК, "
                                        "заявки категорий хранения — «Камеры» и др. (объекты и заявки), файлы",
            "GET /api/v1/persons/by-login/<login>": "то же по логину AD (sAMAccountName)",
            "GET /api/v1/requests/<id>": "заявка целиком: category — категория учреждения, kind — access / exat "
                                         "(ПК) или store (хранение: «Камеры» и др.)",
        })


@bp.route("/persons")
@token_required
def persons_list():
    db = get_db()
    a = request.args
    login, org = a.get("login", "").strip(), a.get("org", type=int)
    if login:
        rows = db.all("SELECT * FROM persons_v WHERE lower(login) = lower(:l) ORDER BY ad_state = 'removed', id", l=login)
        rows = [p for p in rows if org is None or p["org_id"] == org]
    else:
        rows = persons.search(db, org, a.get("q", "").strip(), a.get("state", ""), a.get("subdivision", ""))
    per_page = min(max(1, a.get("per_page", 100, type=int)), MAX_PER_PAGE)
    page = max(1, a.get("page", 1, type=int))
    chunk = rows[(page - 1) * per_page:page * per_page]
    return jsonify(total=len(rows), page=page, per_page=per_page, items=[_person_brief(p) for p in chunk])


@bp.route("/orgs")
@token_required
def orgs_list():
    return jsonify([dict(id=o["id"], name=o["name"], prefix=o["prefix"], requests_count=o["nreq"],
                         persons_count=o["npersons"]) for o in orgs.all_orgs(get_db())])


@bp.route("/persons/<int:pid>")
@token_required
def person(pid):
    db = get_db()
    p = persons.get(db, pid)
    return jsonify(_person_full(db, p)) if p else _not_found("Сотрудник")


@bp.route("/persons/by-login/<path:login>")
@token_required
def person_by_login(login):
    db = get_db()
    # при одинаковых логинах (уволен и принят снова) — действующая учётка
    p = db.one("SELECT * FROM persons_v WHERE lower(login) = lower(:l) ORDER BY ad_state = 'removed', id DESC LIMIT 1",
               l=login.strip())
    return jsonify(_person_full(db, p)) if p else _not_found("Сотрудник")


@bp.route("/requests/<int:rid>", endpoint="request")
@token_required
def request_(rid):
    r = requests.load(get_db(), rid)
    return jsonify(_request(r)) if r else _not_found("Заявка")
