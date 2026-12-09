"""JSON API модуля: /tasks/api/… Ответ — JSON, ошибка — {"error": "текст по-русски"} с кодом 400/403/404/409.
CSRF закрыт на уровне сайта (Origin/Referer), вход — cookie сессии."""
from urllib.parse import quote

from flask import Blueprint, Response, g, jsonify, request

from .. import (COLORS, Error, can_manage_team, comments, files as fl, host, inbox, is_admin, issues as iss, last_rev, markup,
               people, projects, repairs as rp, requests as rq, search, team_for, teams as tm)
from .. import HEALTH
from ..host import login_required
from . import BASE, load_context, meta

bp = Blueprint("tasks_api", __name__, url_prefix=BASE + "/api")


@bp.before_request
@login_required
def _ctx():
    load_context()


@bp.errorhandler(Error)
def _error(e):
    return jsonify(error=str(e)), e.status


def body():
    return request.get_json(silent=True) or {}


def need_org():
    if not g.tk["org"]:
        raise Error("Вам не открыто ни одно учреждение — обратитесь к администратору", 403)
    return g.tk["org"]


def issue_or_404(ref):
    row = iss.find(g.tk["db"], g.tk["u"], ref)
    if not row:
        raise Error("Задача не найдена или вам не видна", 404)
    return row


def full(row):
    """Задача со всем, что нужно странице: описание, подзадачи, связи, лента, подписка, права."""
    db, u = g.tk["db"], g.tk["u"]
    data = iss.public(row, host.users([row["assignee_id"], row["creator_id"]]))
    team = team_for(db, u, row["team_id"])
    data.update(descr=row["descr"], descr_html=str(markup.render(row["descr"])),
                creator=host.users([row["creator_id"]]).get(row["creator_id"]),
                deleted=bool(row["deleted_at"]), org_id=row["org_id"])
    rel = iss.relations(db, row["id"])
    people_map = host.users([r["issue"]["assignee_id"] for r in rel])
    return dict(
        issue=data,
        children=iss.public_many(iss.children(db, row["id"])),
        parent=iss.public(iss.get(db, row["parent_id"])) if row["parent_id"] else None,
        relations=[dict(id=r["id"], kind=r["kind"], dir=r["dir"], name=r["name"], issue=iss.public(r["issue"], people_map))
                   for r in rel],
        activity=comments.activity(db, row["id"]),
        subscribed=bool(db.value("SELECT 1 FROM subscribers WHERE issue_id = :i AND user_id = :u", i=row["id"], u=u["id"])),
        milestones=[dict(id=m["id"], name=m["name"]) for m in projects.milestones(db, [row["project_id"]])]
        if row["project_id"] else [],
        can=dict(manage=can_manage_team(u, team), delete=can_manage_team(u, team) or row["creator_id"] == u["id"],
                 state=iss.can_change_state(db, u, row),
                 admin=is_admin(u)),
        repairs=[rp.public(r) for r in rp.for_issue(db, row["id"])] if row["kind"] == "request" else [],
        files=fl.of_issue(db, row["id"]),
    )


# ================================================================ справочники, изменения, счётчик, поиск

@bp.route("/meta")
def api_meta():
    return jsonify(meta())


@bp.route("/changes")
def api_changes():
    """Что-нибудь изменилось после номера since? Доска и списки спрашивают раз в 15 с."""
    db = g.tk["db"]
    iss.housekeeping(db)
    rev = last_rev(db)
    since = request.args.get("since", type=int)
    return jsonify(rev=rev, changed=since is not None and rev > since)


@bp.route("/count")
def api_count():
    db = g.tk["db"]
    new_requests = db.value("SELECT count(*) FROM issues i JOIN states s ON s.id = i.state_id WHERE i.kind = 'request' "
                            "AND i.team_id = ANY(:t) AND i.deleted_at IS NULL AND i.archived_at IS NULL AND i.assignee_id IS NULL "
                            "AND s.type NOT IN ('completed', 'canceled')", t=g.tk["team_ids"] or [0])
    n = inbox.count(db, g.tk["u"]["id"])
    return jsonify(inbox=n, requests=new_requests, last=inbox.last_unread(db, g.tk["u"]["id"], BASE) if n else None)


@bp.route("/search")
def api_search():
    org = g.tk["org"]
    if not org:
        return jsonify(groups=[])
    return jsonify(groups=search.run(g.tk["db"], g.tk["u"], org["id"], g.tk["team_ids"], request.args.get("q", ""), BASE))


@bp.route("/people")
def api_people():
    org = need_org()
    rows = people.search(g.tk["db"], org["id"], request.args.get("q", ""), limit=request.args.get("limit", 30, type=int))
    return jsonify(people=[dict(id=p["id"], name=p["name"], login=p["login"], position=p["position"],
                                dept=p["department"], n=p["n"]) for p in rows])


# ================================================================ задачи

@bp.route("/issues")
def api_issues():
    """Список: ?team=ID (иначе все видимые группы учреждения) + фильтры issues.query; mode=my&tab=assigned|created|subscribed."""
    a = request.args
    f = {k: a.get(k) for k in ("view", "assignee", "creator", "subscribed", "priority", "label", "project", "requester",
                               "state", "milestone", "parent", "q", "archived", "kind", "equipment", "program", "problem",
                               "dept", "pc", "item", "from", "to", "order")}
    team_ids = g.tk["team_ids"]
    if a.get("team"):
        t = team_for(g.tk["db"], g.tk["u"], a.get("team", type=int))
        if not t:
            raise Error("Группа не найдена", 404)
        team_ids = [t["id"]]
    if a.get("mode") == "my":
        tab = a.get("tab") or "assigned"
        f.update(assignee="me" if tab == "assigned" else f.get("assignee"),
                 creator="me" if tab == "created" else f.get("creator"),
                 subscribed=1 if tab == "subscribed" else f.get("subscribed"))
    rows = iss.query(g.tk["db"], team_ids, g.tk["u"]["id"], f)
    return jsonify(issues=iss.public_many(rows), rev=last_rev(g.tk["db"]))


@bp.route("/issues", methods=["POST"])
def api_create():
    d = body()
    t = team_for(g.tk["db"], g.tk["u"], int(d.get("team_id") or 0))
    if not t or t["org_id"] != (g.tk["org"] or {}).get("id"):
        raise Error("Выберите группу", 400)
    iid = iss.create(g.tk["db"], g.tk["u"], t, d)
    if d.get("file_ids"):  # вложения, загруженные в окне новой задачи (files.py)
        fl.attach(g.tk["db"], iid, d["file_ids"], g.tk["u"]["id"])
    row = iss.get(g.tk["db"], iid)
    return jsonify(issue=iss.public(row, host.users([row["assignee_id"]]))), 201


# ================================================================ вложения (files.py), метки из окна задачи

def _file_or_404(fid):
    """Файл задачи, которую человек видит, или его же загрузка из окна новой задачи."""
    f = fl.get(g.tk["db"], fid)
    if f and f["issue_id"]:
        issue_or_404(f["issue_id"])
    elif not f or f["comment_id"] or f["project_id"] or f["uploader_id"] != g.tk["u"]["id"]:
        raise Error("Файл не найден", 404)
    return f


@bp.route("/files", methods=["POST"])
def api_file_upload():
    """Файл к задаче (issue_id) — или в окно новой задачи (без issue_id: его заберёт создание задачи)."""
    up = request.files.get("file")
    if not up or not up.filename:
        raise Error("Файл не выбран")
    row = issue_or_404(request.form.get("issue_id", type=int)) if request.form.get("issue_id") else None
    db, u = g.tk["db"], g.tk["u"]
    f = fl.save(db, fl.make(up.filename, up.read(fl.MAX_FILE + 1)), u["id"], row["id"] if row else None)
    if row:
        iss._event(db, row["id"], u["id"], "file", None, {"name": f["name"]})
        fl.touch(db, row["id"])
    return jsonify(file=fl.public(f)), 201


@bp.route("/files/<int:fid>")
def api_file(fid):
    """Картинка — для показа (?full=1 — исходная), остальное — скачать (?dl=1 — и картинку скачать)."""
    f = _file_or_404(fid)
    full = request.args.get("full") == "1"
    data, has_view = fl.content(g.tk["db"], f, full)
    if data is None:
        raise Error("Файл не найден", 404)
    img = f["w"] is not None
    if img:
        mime = f["mime"] if (full or not has_view) else ("image/png" if f["mime"] == "image/png" else "image/jpeg")
    else:
        mime = "application/octet-stream"
    resp = Response(data, mimetype=mime)
    if not img or request.args.get("dl"):
        ascii_name = f["name"].encode("ascii", "replace").decode().replace('"', "_")
        resp.headers["Content-Disposition"] = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(f['name'])}"
    resp.headers["Cache-Control"] = "private, max-age=31536000, immutable"  # у файла свой постоянный id
    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return resp


@bp.route("/files/<int:fid>", methods=["DELETE"])
def api_file_delete(fid):
    """Убрать вложение: кто прикрепил или руководитель группы; своя загрузка из окна новой задачи — всегда."""
    f = _file_or_404(fid)
    db, u = g.tk["db"], g.tk["u"]
    row = iss.get(db, f["issue_id"]) if f["issue_id"] else None
    if row and f["uploader_id"] != u["id"] and not can_manage_team(u, team_for(db, u, row["team_id"])):
        raise Error("Убрать файл может тот, кто его прикрепил, или руководитель группы", 403)
    db.run("DELETE FROM files WHERE id = :id", id=fid)
    if row:
        iss._event(db, row["id"], u["id"], "file", {"name": f["name"]}, None)
        fl.touch(db, row["id"])
    return jsonify(ok=True)


@bp.route("/labels", methods=["POST"])
def api_label_create():
    """Новая метка прямо из выбора меток (окно новой задачи, карточка задачи) — метка группы задачи. Такая уже есть
    (общая или группы) — отдаём её, а не ошибку: человек хотел эту метку, а не вторую такую же."""
    d = body()
    db = g.tk["db"]
    t = team_for(db, g.tk["u"], int(d.get("team_id") or 0))
    if not t or t["org_id"] != (g.tk["org"] or {}).get("id"):
        raise Error("Выберите группу", 400)
    name = " ".join(str(d.get("name") or "").split())[:60]
    lb = db.one("SELECT * FROM labels WHERE (team_id IS NULL OR team_id = :t) AND lower(name) = lower(:n) "
                "AND archived_at IS NULL ORDER BY team_id NULLS FIRST LIMIT 1", t=t["id"], n=name)
    if not lb:
        color = (db.value("SELECT count(*) FROM labels WHERE team_id = :t", t=t["id"]) or 0) % COLORS
        lb = db.one("SELECT * FROM labels WHERE id = :id", id=tm.save_label(db, name, color, t["id"]))
    return jsonify(label=dict(id=lb["id"], name=lb["name"], color=lb["color"], team_id=lb["team_id"]))


@bp.route("/issues/<ref>")
def api_issue(ref):
    row = issue_or_404(ref)
    # открыли задачу — не важно откуда (входящие, список, доска, ссылка): свои уведомления по ней прочитаны
    inbox.read_issue(g.tk["db"], row["id"], g.tk["u"]["id"])
    return jsonify(full(row))


@bp.route("/issues/<int:iid>", methods=["PATCH"])
def api_update(iid):
    row = issue_or_404(iid)
    iss.change(g.tk["db"], g.tk["u"], row, body())
    return jsonify(full(iss.get(g.tk["db"], iid)))


@bp.route("/issues/<int:iid>/move", methods=["POST"])
def api_move(iid):
    row = issue_or_404(iid)
    d = body()
    iss.move(g.tk["db"], g.tk["u"], row, d.get("state_id"), d.get("prev_id"), d.get("next_id"))
    r = iss.get(g.tk["db"], iid)
    return jsonify(issue=iss.public(r, host.users([r["assignee_id"]])))


@bp.route("/issues/bulk", methods=["POST"])
def api_bulk():
    """Одно изменение для нескольких задач: {ids: [...], changes: {...}}, {ids, delete: true} или {ids, archive: bool}."""
    d = body()
    db, u = g.tk["db"], g.tk["u"]
    rows = [r for r in (iss.find(db, u, i) for i in (d.get("ids") or [])[:500]) if r]
    with db.tx():
        for r in rows:
            if d.get("archive") is not None:  # {ids, archive: true|false} — в архив / из архива
                iss.archive(db, u, r, bool(d["archive"]))
            elif d.get("delete"):
                t = team_for(db, u, r["team_id"])
                if not (can_manage_team(u, t) or r["creator_id"] == u["id"]):
                    raise Error(f"{iss.ident(r)}: удалить может автор, руководитель группы или администратор", 403)
                iss.delete(db, u, r)
            else:
                ch = dict(d.get("changes") or {})
                if "add_label" in ch:  # добавить метку к уже стоящим
                    ch = dict(labels=sorted(set(r["labels"] or []) | {int(ch.pop("add_label"))}), **ch)
                iss.change(db, u, r, ch)
    return jsonify(ok=True, n=len(rows))


@bp.route("/issues/<int:iid>", methods=["DELETE"])
def api_delete(iid):
    db, u = g.tk["db"], g.tk["u"]
    row = issue_or_404(iid)
    t = team_for(db, u, row["team_id"])
    if not (can_manage_team(u, t) or row["creator_id"] == u["id"]):
        raise Error("Удалить задачу может её автор, руководитель группы или администратор", 403)
    iss.delete(db, u, row)
    return jsonify(ok=True)


@bp.route("/issues/<int:iid>/archive", methods=["POST"])
def api_archive(iid):
    """{on: true} — в архив, {on: false} — из архива."""
    row = issue_or_404(iid)
    iss.archive(g.tk["db"], g.tk["u"], row, bool(body().get("on", True)))
    return jsonify(full(iss.get(g.tk["db"], iid)))


@bp.route("/issues/<int:iid>/restore", methods=["POST"])
def api_restore(iid):
    db, u = g.tk["db"], g.tk["u"]
    row = iss.get(db, iid)
    t = team_for(db, u, row["team_id"]) if row else None
    if not t:
        raise Error("Задача не найдена", 404)
    iss.restore(db, u, iid)
    return jsonify(ok=True)


@bp.route("/issues/<int:iid>/comments", methods=["POST"])
def api_comment(iid):
    row = issue_or_404(iid)
    comments.add(g.tk["db"], g.tk["u"], row, body().get("body"))
    return jsonify(activity=comments.activity(g.tk["db"], iid))


@bp.route("/comments/<int:cid>", methods=["PATCH", "DELETE"])
def api_comment_edit(cid):
    db, u = g.tk["db"], g.tk["u"]
    iid = comments.issue_of(db, cid)
    row = issue_or_404(iid) if iid else None
    if not row:
        raise Error("Комментарий не найден", 404)
    if request.method == "PATCH":
        comments.edit(db, u, cid, body().get("body"))
    else:
        comments.delete(db, u, cid, can_moderate=can_manage_team(u, team_for(db, u, row["team_id"])))
    return jsonify(activity=comments.activity(db, iid))


@bp.route("/issues/<int:iid>/relations", methods=["POST"])
def api_relation_add(iid):
    row = issue_or_404(iid)
    d = body()
    other = iss.find(g.tk["db"], g.tk["u"], d.get("other"))
    if not other:
        raise Error("Связанная задача не найдена — укажите номер, например SET-42", 404)
    iss.add_relation(g.tk["db"], g.tk["u"], row, d.get("kind"), other)
    return jsonify(full(iss.get(g.tk["db"], iid)))


@bp.route("/issues/<int:iid>/relations/<int:rid>", methods=["DELETE"])
def api_relation_del(iid, rid):
    row = issue_or_404(iid)
    iss.remove_relation(g.tk["db"], g.tk["u"], row, rid)
    return jsonify(full(iss.get(g.tk["db"], iid)))


@bp.route("/issues/<int:iid>/subscribe", methods=["POST"])
def api_subscribe(iid):
    row = issue_or_404(iid)
    if body().get("on"):
        inbox.subscribe(g.tk["db"], row["id"], g.tk["u"]["id"], "manual")
    else:
        inbox.unsubscribe(g.tk["db"], row["id"], g.tk["u"]["id"])
    return jsonify(ok=True)


# ================================================================ проекты и roadmap

def project_or_404(pid):
    p = projects.get(g.tk["db"], pid)
    if not p or p["org_id"] not in [o["id"] for o in g.tk["orgs"]]:
        raise Error("Проект не найден", 404)
    return p


def public_project(p):
    from ..issues import _iso
    return dict(id=p["id"], name=p["name"], status=p["status"], color=p["color"], lead_id=p["lead_id"],
                start=_iso(p["start_date"]), target=_iso(p["target_date"]), progress=p["progress"],
                health=p["health"]["health"] if p.get("health") else None, teams=list(p["teams"] or []),
                members=list(p["members"] or []), milestones=[dict(id=m["id"], name=m["name"], target=_iso(m["target_date"]),
                                                                  progress=m["progress"]) for m in p.get("milestones", [])])


@bp.route("/projects")
def api_projects():
    org = need_org()
    return jsonify(projects=[public_project(p) for p in projects.listing(g.tk["db"], org["id"], request.args.get("status"))])


@bp.route("/projects", methods=["POST"])
def api_project_create():
    org = need_org()
    pid = projects.create(g.tk["db"], g.tk["u"], org["id"], body())
    return jsonify(project=public_project(projects.get(g.tk["db"], pid))), 201


@bp.route("/projects/<int:pid>", methods=["PATCH"])
def api_project_update(pid):
    p = project_or_404(pid)
    if not projects.can_edit(g.tk["db"], g.tk["u"], p):
        raise Error("Править проект могут его руководитель, участники и администратор", 403)
    projects.update(g.tk["db"], g.tk["u"], p, body())
    return jsonify(project=public_project(projects.get(g.tk["db"], pid)))


@bp.route("/projects/<int:pid>/milestones")
def api_milestones(pid):
    project_or_404(pid)
    from ..issues import _iso
    return jsonify(milestones=[dict(id=m["id"], name=m["name"], target=_iso(m["target_date"]), progress=m["progress"])
                               for m in projects.milestones(g.tk["db"], [pid])])


@bp.route("/roadmap")
def api_roadmap():
    org = need_org()
    team = request.args.get("team", type=int)
    rows = projects.roadmap(g.tk["db"], org["id"], team)
    leads = host.users([r["lead_id"] for r in rows])
    out = []
    for r in rows:
        p = public_project(r)
        p["lead"] = leads.get(r["lead_id"])
        out.append(p)
    return jsonify(projects=out, teams=[dict(id=t["id"], key=t["key"], name=t["name"]) for t in g.tk["teams"]])


# ================================================================ входящие

@bp.route("/inbox")
def api_inbox():
    from ..issues import _iso
    db, u = g.tk["db"], g.tk["u"]
    rows = inbox.items(db, u["id"])
    actors = host.users([r["actor_id"] for r in rows])
    items = [dict(id=r["id"], kind=r["kind"], text=inbox.KINDS.get(r["kind"], r["kind"]), at=_iso(r["created_at"]),
                  read=bool(r["read_at"]), actor=actors.get(r["actor_id"]), issue_id=r["issue_id"],
                  ident=f"{r['team_key']}-{r['number']}" if r["issue_id"] else None, title=r["title"] or r["project_name"],
                  state=dict(name=r["state_name"], type=r["state_type"], color=r["state_color"]) if r["issue_id"] else None,
                  priority=r["priority"], project_id=r["project_id"],
                  comment=markup.plain(r["comment"] or r["upd_body"] or "")[:200],
                  update=dict(health=r["upd_health"], health_name=HEALTH.get(r["upd_health"], ""),
                              html=str(markup.render(r["upd_body"] or ""))) if r["upd_health"] else None)
             for r in rows]
    return jsonify(items=items, unread=sum(1 for i in items if not i["read"]))


@bp.route("/inbox/read", methods=["POST"])
def api_inbox_read():
    d = body()
    inbox.mark_read(g.tk["db"], g.tk["u"]["id"], ids=d.get("ids"), issue_id=d.get("issue_id"), unread=bool(d.get("unread")))
    return jsonify(ok=True, inbox=inbox.count(g.tk["db"], g.tk["u"]["id"]))


@bp.route("/inbox/<int:nid>/snooze", methods=["POST"])
def api_inbox_snooze(nid):
    inbox.snooze(g.tk["db"], g.tk["u"]["id"], nid)
    return jsonify(ok=True)


@bp.route("/inbox/clear", methods=["POST"])
def api_inbox_clear():
    inbox.clear_read(g.tk["db"], g.tk["u"]["id"])
    return jsonify(ok=True)


# ================================================================ заявки: техника, ремонты, сводка

@bp.route("/devices")
def api_devices():
    """Поиск техники для полей «ПК» и «Оборудование»: ?q=инв. номер, модель, IP, Ф.И.О.; owner — учётная запись заявки
    (её техника — первой); equipment — только этого типа."""
    org = need_org()
    a = request.args
    rows = host.devices(org["id"], a.get("q", ""), owner_id=a.get("owner", type=int),
                        equipment_id=a.get("equipment", type=int), limit=min(a.get("limit", 30, type=int), 100))
    return jsonify(devices=rows)


def repair_or_404(rid):
    org = need_org()
    r = rp.get(g.tk["db"], rid, org["id"])
    if not r:
        raise Error("Ремонт не найден", 404)
    return r


@bp.route("/repairs")
def api_repairs():
    org = need_org()
    db = g.tk["db"]
    f = {k: request.args.get(k) for k in ("status", "master", "q", "from", "to", "result")}
    return jsonify(repairs=[rp.public(r) for r in rp.listing(db, org["id"], f)], stats={k: float(v) if v is not None and not isinstance(v, int) else v
                                                                    for k, v in rp.stats(db, org["id"]).items()},
                   rev=last_rev(db))


@bp.route("/dirs/<table>", methods=["POST"])
def api_dir_add(table):
    """Новое значение справочника заявок (вид проблемы, оборудование, программа) прямо из формы — сразу у всех в выборе.
    Только администратор «TO DO»."""
    from .. import requests as rq
    if not g.tk["settings"]:
        raise Error("Справочники заявок пополняет только администратор портала", 403)
    did = rq.save_dir(g.tk["db"], table, None, body().get("name"))
    row = g.tk["db"].one(f"SELECT id, name FROM {table} WHERE id = :id", id=did)
    return jsonify(item=dict(id=row["id"], name=row["name"])), 201


@bp.route("/issues/<int:iid>/accept", methods=["POST"])
def api_issue_accept(iid):
    row = issue_or_404(iid)
    iss.accept(g.tk["db"], g.tk["u"], row)
    return jsonify(full(iss.get(g.tk["db"], iid)))


@bp.route("/issues/<int:iid>/progress", methods=["POST"])
def api_issue_progress(iid):
    row = issue_or_404(iid)
    d = body()
    iss.set_progress(g.tk["db"], g.tk["u"], row, d.get("percent"), d.get("body"))
    return jsonify(full(iss.get(g.tk["db"], iid)))


@bp.route("/issues/<int:iid>/repair", methods=["POST"])
def api_repair_start(iid):
    row = issue_or_404(iid)
    rp.start(g.tk["db"], g.tk["u"], row, body())
    return jsonify(full(iss.get(g.tk["db"], iid))), 201


@bp.route("/repairs/masters")
def api_repair_masters():
    """Кого можно выбрать мастером: роль «Мастер» в «Athena», а если таких нет — сотрудники ИТ (как в заявке)."""
    return jsonify(masters=host.masters() or host.staff(), me=g.tk["u"]["id"])


@bp.route("/repairs", methods=["POST"])
def api_repair_direct():
    """В ремонт из карточки записи «Athena» (без заявки): item_id, master_id, from_date, note."""
    org = need_org()
    rid = rp.start_direct(g.tk["db"], g.tk["u"], org["id"], body())
    return jsonify(repair=rp.public(rp.get(g.tk["db"], rid))), 201


@bp.route("/repairs/<int:rid>/close", methods=["POST"])
def api_repair_close(rid):
    rep = repair_or_404(rid)
    rp.close(g.tk["db"], g.tk["u"], rep, body())
    return jsonify(repair=rp.public(rp.get(g.tk["db"], rid)))


@bp.route("/repairs/<int:rid>", methods=["PATCH", "DELETE"])
def api_repair_edit(rid):
    rep = repair_or_404(rid)
    db, u = g.tk["db"], g.tk["u"]
    if request.method == "DELETE":
        if not is_admin(u):
            raise Error("Удалить запись ремонта может только администратор", 403)
        rp.delete(db, u, rep)
        return jsonify(ok=True)
    rp.update(db, u, rep, body())
    return jsonify(repair=rp.public(rp.get(db, rid)))


@bp.route("/summary")
def api_summary():
    """Сводка заявок за период: ?p=today|week|month|quarter|year|30d или from/to; team, equipment, problem, program, dept."""
    if not g.tk["admin"]:
        raise Error("Сводка доступна только администраторам и руководителям", 403)
    a = request.args
    f = {k: a.get(k) for k in ("p", "from", "to", "team", "equipment", "problem", "program", "dept")}
    return jsonify(rq.summary(g.tk["db"], g.tk["team_ids"], f))


# ---------------------------------------------------------------- увольнение (portal/offboard.py)

def _offboard():
    """Модуль увольнения портала; при отдельном запуске «TO DO» его нет."""
    try:
        from portal import offboard
        return offboard
    except ImportError:
        raise Error("Увольнение доступно только в портале", 400) from None


def _case(iid):
    row = issue_or_404(iid)
    if not row.get("offboard"):
        raise Error("Это не заявка на увольнение", 400)
    return row


def _run(fn, *a, **kw):
    ob = _offboard()
    try:
        return fn(*a, **kw)
    except ob.Error as e:
        raise Error(str(e), 400) from None


@bp.route("/offboard", methods=["POST"])
def api_offboard_start():
    """Завести увольнение вручную («Уволить…» в карточке сотрудника): {employee_id, reason} -> {ident, created}."""
    ob = _offboard()
    d = body()
    eid = d.get("employee_id")
    if not eid and d.get("ad_guid"):  # из «Athena» — сотрудник по учётке AD
        eid = host.core_db().value("SELECT id FROM employees WHERE lower(ad_guid) = lower(:g) ORDER BY active DESC, id DESC LIMIT 1",
                                   g=str(d["ad_guid"]).strip())
    if not str(eid or "").isdigit():
        raise Error("Сотрудник не найден в общем списке портала", 400)
    if int(eid) not in {r["id"] for r in host.core_db().all("SELECT id FROM employees WHERE id = :i AND org_id = ANY(:o)",
                                                             i=int(eid), o=[o["id"] for o in g.tk["orgs"]])}:
        raise Error("Сотрудник из учреждения, которое вам не открыто", 403)
    if g.tk["view_only"]:
        raise Error("В этом учреждении у вас только просмотр", 403)
    reason = " ".join(str(d.get("reason") or "").split())[:300] or "Отмечен уволенным вручную"
    with host.core_db().tx():
        host.core_db().run("UPDATE employees SET left_at = coalesce(left_at, now()), "
                           "left_reason = CASE WHEN left_at IS NULL THEN :r ELSE left_reason END WHERE id = :id",
                           r=reason, id=int(eid))
    res = _run(ob.start, host.core_db(), g.tk["db"], int(eid), g.tk["u"], reason)
    return jsonify(res)


@bp.route("/issues/<int:iid>/offboard")
def api_offboard_steps(iid):
    row = _case(iid)
    ob = _offboard()
    return jsonify(_run(ob.steps, host.core_db(), row["requester_id"], request.host.split(":")[0]))


@bp.route("/issues/<int:iid>/offboard/items", methods=["POST"])
def api_offboard_items(iid):
    """Технику уволенного — переоформить или на склад: {moves: [{item, to: 'e<сотрудник>' | 'w<склад>'}]}."""
    row = _case(iid)
    ob = _offboard()
    moves = [m for m in (body().get("moves") or [])[:200] if isinstance(m, dict)]
    if not moves:
        raise Error("Не выбрано, что и куда передать", 400)
    done = _run(ob.move, host.core_db(), row["requester_id"], moves, g.tk["u"], iss.ident(row))
    db = g.tk["db"]
    with db.tx():
        for t in done:
            iss._event(db, row["id"], g.tk["u"]["id"], "offboard", None, dict(text=t))
        db.run("UPDATE issues SET updated_at = now(), rev = :r WHERE id = :i", r=iss.bump(db), i=row["id"])
    res = _run(ob.steps, host.core_db(), row["requester_id"], request.host.split(":")[0])
    res["done"] = done
    return jsonify(res)


# ---------------------------------------------------------------- приём на работу (portal/onboard.py)

def _onboard():
    try:
        from portal import onboard
        return onboard
    except ImportError:
        raise Error("Приём на работу доступен только в портале", 400) from None


def _on_case(iid):
    row = issue_or_404(iid)
    if not row.get("onboard"):
        raise Error("Это не заявка на приём", 400)
    return row


def _on_run(fn, *a, **kw):
    on = _onboard()
    try:
        return fn(*a, **kw)
    except on.Error as e:
        raise Error(str(e), 400) from None


def _on_steps(row):
    on = _onboard()
    return _on_run(on.steps, host.core_db(), g.tk["db"], row["id"], request.host.split(":")[0])


@bp.route("/onboard", methods=["POST"])
def api_onboard_start():
    """Завести приём на работу: {fio, position, department, phone, start_date, descr} -> {ident, created}."""
    org = need_org()
    on = _onboard()
    return jsonify(_on_run(on.start, host.core_db(), g.tk["db"], org["id"], body(), g.tk["u"]))


@bp.route("/issues/<int:iid>/onboard")
def api_onboard_steps(iid):
    return jsonify(_on_steps(_on_case(iid)))


@bp.route("/issues/<int:iid>/onboard/link", methods=["POST"])
def api_onboard_link(iid):
    """Учётка уже есть — указать сотрудника: {employee_id}."""
    row = _on_case(iid)
    eid = body().get("employee_id")
    if not str(eid or "").isdigit():
        raise Error("Выберите сотрудника", 400)
    on = _onboard()
    _on_run(on.link_manual, host.core_db(), g.tk["db"], row["id"], int(eid), g.tk["u"])
    return jsonify(dict(full(iss.get(g.tk["db"], iid)), steps=_on_steps(row)))


@bp.route("/issues/<int:iid>/onboard/skip", methods=["POST"])
def api_onboard_skip(iid):
    """Шаг «не нужно» (или снова нужно): {step: 'items' | 'rights', on: true|false}."""
    row = _on_case(iid)
    d = body()
    on = _onboard()
    _on_run(on.set_skip, g.tk["db"], row["id"], str(d.get("step") or ""), bool(d.get("on")), g.tk["u"])
    return jsonify(dict(full(iss.get(g.tk["db"], iid)), steps=_on_steps(row)))


@bp.route("/issues/<int:iid>/onboard/stock")
def api_onboard_stock(iid):
    """Техника на складах учреждения: ?q=слова."""
    row = _on_case(iid)
    on = _onboard()
    return jsonify(items=_on_run(on.stock, host.core_db(), row["org_id"], request.args.get("q", "")))


@bp.route("/issues/<int:iid>/onboard/items", methods=["POST"])
def api_onboard_items(iid):
    """Выдать со склада: {items: [id техники]}."""
    row = _on_case(iid)
    ids = [str(x) for x in (body().get("items") or [])[:50] if x]
    if not ids:
        raise Error("Не выбрано, что выдать", 400)
    on = _onboard()
    done = _on_run(on.give, host.core_db(), g.tk["db"], row["id"], ids, g.tk["u"])
    db = g.tk["db"]
    with db.tx():
        for t in done:
            iss._event(db, row["id"], g.tk["u"]["id"], "onboard", None, dict(text=t))
        db.run("UPDATE issues SET updated_at = now(), rev = :r WHERE id = :i", r=iss.bump(db), i=row["id"])
    res = _on_steps(row)
    res["done"] = done
    return jsonify(res)


# ---------------------------------------------------------------- перевод в другой отдел (portal/transfer.py)

def _transfer():
    try:
        from portal import transfer
        return transfer
    except ImportError:
        raise Error("Перевод сотрудников доступен только в портале", 400) from None


def _tr_case(iid):
    row = issue_or_404(iid)
    if not row.get("transfer"):
        raise Error("Это не заявка на перевод", 400)
    return row


def _tr_run(fn, *a, **kw):
    tr = _transfer()
    try:
        return fn(*a, **kw)
    except tr.Error as e:
        raise Error(str(e), 400) from None


def _tr_steps(row):
    tr = _transfer()
    return _tr_run(tr.steps, host.core_db(), g.tk["db"], row["id"], request.host.split(":")[0])


def _tr_reply(iid, row, done=None):
    res = dict(full(iss.get(g.tk["db"], iid)), steps=_tr_steps(row))
    if done is not None:
        res["done"] = done
    return jsonify(res)


@bp.route("/transfer/ous")
def api_transfer_ous():
    """Папки AD для выбора нового отдела."""
    tr = _transfer()
    return jsonify(ous=_tr_run(tr.ous, host.core_db()))


@bp.route("/transfer/employee/<int:eid>")
def api_transfer_employee(eid):
    """Для окна «Перевод сотрудника»: где он сейчас и есть ли незакрытый перевод."""
    tr = _transfer()
    e = host.core_db().one("SELECT id, org_id, name, login, position, department, subdivision, dn, ad_guid, in_ad "
                           "FROM employees WHERE id = :i AND org_id = ANY(:o)", i=eid, o=[o["id"] for o in g.tk["orgs"]])
    if not e:
        raise Error("Сотрудник не найден или его учреждение вам не открыто", 404)
    ou = path = ""
    if e["dn"] and e["in_ad"]:
        try:
            from portal import adm
            ou = adm.parent(e["dn"])
            path = adm.path(adm.settings(host.core_db()), ou)
        except Exception:  # noqa: BLE001
            ou = path = ""
    case = tr.open_case(g.tk["db"], eid)
    return jsonify(id=e["id"], name=e["name"], login=e["login"], position=e["position"], department=e["department"],
                   ou=ou, path=path, ad=bool(e["ad_guid"] and e["in_ad"]), case=case)


@bp.route("/transfer", methods=["POST"])
def api_transfer_start():
    """Завести перевод: {employee_id, to_ou, to_department, to_position, move_date, descr} -> {ident, created}."""
    if g.tk["view_only"]:
        raise Error("В этом учреждении у вас только просмотр", 403)
    tr = _transfer()
    return jsonify(_tr_run(tr.start, host.core_db(), g.tk["db"], body(), g.tk["u"], [o["id"] for o in g.tk["orgs"]]))


@bp.route("/issues/<int:iid>/transfer")
def api_transfer_steps(iid):
    return jsonify(_tr_steps(_tr_case(iid)))


@bp.route("/issues/<int:iid>/transfer/ad", methods=["POST"])
def api_transfer_ad(iid):
    """«Перевести в AD»: {pcs: [guid компьютеров]}; у сотрудника без AD — правка общего списка."""
    row = _tr_case(iid)
    tr = _transfer()
    case = tr.case_of(g.tk["db"], row["id"])
    if case and not case["to_ou"]:
        done = _tr_run(tr.apply_manual, host.core_db(), g.tk["db"], row["id"], g.tk["u"])
    else:
        pcs = [str(x) for x in (body().get("pcs") or [])[:20] if x]
        done = _tr_run(tr.do_ad, host.core_db(), g.tk["db"], row["id"], g.tk["u"], pcs)
    return _tr_reply(iid, row, done)


@bp.route("/issues/<int:iid>/transfer/items", methods=["POST"])
def api_transfer_items(iid):
    """Техника: {moves: [{item, to: 'keep' | 'e<сотрудник>' | 'w<склад>'}]}."""
    row = _tr_case(iid)
    moves = [m for m in (body().get("moves") or [])[:200] if isinstance(m, dict)]
    if not moves:
        raise Error("Не выбрано, что и куда передать", 400)
    tr = _transfer()
    done = _tr_run(tr.move_items, host.core_db(), g.tk["db"], row["id"], moves, g.tk["u"])
    return _tr_reply(iid, row, done)


@bp.route("/issues/<int:iid>/transfer/skip", methods=["POST"])
def api_transfer_skip(iid):
    """Шаг «не нужно» (или снова нужно): {step: 'items' | 'rights', on: true|false}."""
    row = _tr_case(iid)
    d = body()
    tr = _transfer()
    _tr_run(tr.set_skip, g.tk["db"], row["id"], str(d.get("step") or ""), bool(d.get("on")), g.tk["u"])
    return _tr_reply(iid, row)
