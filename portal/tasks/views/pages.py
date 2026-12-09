"""Страницы модуля: /tasks/… Списки, доска, задача, входящие и roadmap рисует JS по данным API (один путь отрисовки
и для страницы, и для обновления по опросу); проекты, сотрудники и настройки — обычные формы."""
import csv
import io
import os
from datetime import date

from flask import Blueprint, Response, abort, flash, g, redirect, render_template, request, url_for

from .. import (HEALTH, PRIORITY, PROJECT_STATUS, PROJECT_STATUSES, STATE_TYPES, Error, can_manage_team, can_team_settings, host, issues as iss,
                markup, people, projects, repairs as rp, requests as rq, sla, team_for, teams as tm, xlsx)
from ..host import login_required
from . import BASE, load_context, meta, org_switch_html, switch_org

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
bp = Blueprint("tasks", __name__, url_prefix=BASE, template_folder=os.path.join(ROOT, "templates"),
               static_folder=os.path.join(ROOT, "static"), static_url_path="/static")


@bp.before_request
@login_required
def _ctx():
    if request.endpoint == "tasks.static":
        return None
    load_context()


@bp.app_template_filter("md")
def _md(text):
    return markup.render(text, BASE)


@bp.context_processor
def _inject():
    if "tk" not in g:
        return {}
    return dict(tk=g.tk, org_switch=org_switch_html, BASE=BASE, PROJECT_STATUS=PROJECT_STATUS, HEALTH=HEALTH)


def page(template, **kw):
    """Страница модуля: справочники для JS — в самой странице (без лишнего запроса)."""
    return render_template(template, meta=meta(), **kw)


def team_or_404(key):
    t = team_for(g.tk["db"], g.tk["u"], key=key)
    if not t:
        abort(404)
    if g.tk["org"] and t["org_id"] != g.tk["org"]["id"] and switch_org(t["org_id"]):
        load_context()
    return t


def manage_or_403(team):
    if not can_team_settings(g.tk["u"], team):
        abort(403, "Настройки группы меняет её руководитель или администратор")


def need_org():
    if not g.tk["org"]:
        abort(403, "Вам не открыто ни одно учреждение — обратитесь к администратору")
    return g.tk["org"]


@bp.route("/org", methods=["POST"])
def org():
    switch_org(request.form.get("org", type=int))
    nxt = request.form.get("next") or BASE + "/"
    # страница конкретной группы, проекта или задачи другого учреждения — на «Мои задачи»
    resp = redirect(nxt if nxt.rstrip("/") in (BASE, BASE + "/projects", BASE + "/roadmap", BASE + "/inbox",
                                               BASE + "/people", BASE + "/settings", BASE + "/requests", BASE + "/repairs",
                                               BASE + "/summary", BASE + "/export", BASE + "/staff",
                                               BASE + "/settings/requests") else BASE + "/")
    return resp  # общий выбор портала (cookie) ставит tasks.register → after_request


# ================================================================ задачи

@bp.route("/")
def my():
    return page("tasks/list.html", mode="my", tab=request.args.get("tab", "assigned"), team=None, title="Мои задачи")


@bp.route("/team/<key>")
def team_list(key):
    t = team_or_404(key)
    view = request.args.get("view", "all")
    return page("tasks/list.html", mode="team", team=t, view=view,
                title=t["name"] + (" · Бэклог" if view == "backlog" else " · В работе" if view == "active" else ""))


@bp.route("/team/<key>/board")
def team_board(key):
    t = team_or_404(key)
    return page("tasks/board.html", team=t, title=t["name"] + " · Доска")


@bp.route("/issue/<ref>")
def issue_page(ref):
    row = iss.find(g.tk["db"], g.tk["u"], ref)
    if not row:
        abort(404)
    if ref != iss.ident(row):
        return redirect(url_for("tasks.issue_page", ref=iss.ident(row)))  # прежний номер или id -> текущий номер
    if g.tk["org"] and row["org_id"] != g.tk["org"]["id"] and switch_org(row["org_id"]):
        load_context()
    return page("tasks/issue.html", ref=iss.ident(row), title=f"{iss.ident(row)} {row['title']}",
                team=team_for(g.tk["db"], g.tk["u"], row["team_id"]))


@bp.route("/inbox")
def inbox_page():
    return page("tasks/inbox.html", title="Входящие")


# ================================================================ проекты и roadmap

@bp.route("/projects", methods=["GET", "POST"])
def projects_page():
    org = need_org()
    db, u = g.tk["db"], g.tk["u"]
    if request.method == "POST":
        f = request.form
        try:
            pid = projects.create(db, u, org["id"], dict(name=f.get("name"), status=f.get("status", "planned"),
                                                         lead_id=f.get("lead_id"), start_date=f.get("start_date"),
                                                         target_date=f.get("target_date"), teams=f.getlist("teams"),
                                                         members=f.getlist("members"), descr=f.get("descr", "")))
            return redirect(url_for("tasks.project_page", pid=pid))
        except Error as e:
            flash(str(e), "error")
    status = request.args.get("status", "active")
    rows = projects.listing(db, org["id"], None if status == "all" else status)
    return page("tasks/projects.html", projects=rows, status=status, statuses=PROJECT_STATUSES,
                people=host.users([p["lead_id"] for p in rows]), team_people=_team_people(db), title="Проекты")


def _team_people(db):
    """{id группы: [id людей]} — для формы проекта: выбрали группу — её люди подключаются к проекту сами."""
    out = {}
    ids = [t["id"] for t in g.tk["teams"]]
    for r in db.all("SELECT team_id, user_id FROM team_members WHERE team_id = ANY(:t)", t=ids or [0]):
        out.setdefault(r["team_id"], []).append(r["user_id"])
    return out


@bp.route("/project/<int:pid>", methods=["GET", "POST"])
def project_page(pid):
    db, u = g.tk["db"], g.tk["u"]
    p = projects.get(db, pid)
    if not p or p["org_id"] not in [o["id"] for o in g.tk["orgs"]]:
        abort(404)
    if g.tk["org"] and p["org_id"] != g.tk["org"]["id"] and switch_org(p["org_id"]):
        load_context()
    editable = projects.can_edit(db, u, p)
    if request.method == "POST":
        if not editable:
            abort(403, "Править проект могут его руководитель, участники и администратор")
        f, act = request.form, request.form.get("act")
        try:
            if act == "save":
                projects.update(db, u, p, dict(name=f.get("name"), descr=f.get("descr", ""), status=f.get("status"),
                                               lead_id=f.get("lead_id"), start_date=f.get("start_date"),
                                               target_date=f.get("target_date"), teams=f.getlist("teams"),
                                               members=f.getlist("members"), color=f.get("color", 0)))
                flash("Проект сохранён", "ok")
            elif act == "milestone":
                projects.save_milestone(db, p, f.get("name"), f.get("target_date"), mid=f.get("mid", type=int))
            elif act == "milestone_del":
                projects.delete_milestone(db, p, f.get("mid", type=int))
            elif act == "ms_progress":
                projects.milestone_progress(db, u, p, f.get("mid", type=int), f.get("percent"), f.get("body"))
                flash("Прогресс этапа отмечен", "ok")
            elif act in ("ms_done", "ms_reopen"):
                projects.milestone_done(db, u, p, f.get("mid", type=int), done=act == "ms_done", body=f.get("body"))
                flash("Этап выполнен" if act == "ms_done" else "Этап снова в работе", "ok")
            elif act == "update":
                projects.add_update(db, u, p, f.get("health"), f.get("body"))
                flash("Обновление опубликовано", "ok")
            elif act == "archive":
                projects.update(db, u, p, dict(archived=not p["archived_at"]))
            elif act == "delete":
                projects.delete(db, p)
                flash("Проект удалён, его задачи остались без проекта", "ok")
                return redirect(url_for("tasks.projects_page"))
        except Error as e:
            flash(str(e), "error")
        return redirect(url_for("tasks.project_page", pid=pid, tab=request.args.get("tab", "overview")))
    ms = projects.milestones(db, [pid])
    notes = projects.milestone_notes(db, [m["id"] for m in ms])
    ups = projects.updates(db, pid)
    who = host.users([p["lead_id"], p["created_by"]] + projects.people(p) + [x["author_id"] for x in ups]
                     + [n["author_id"] for lst in notes.values() for n in lst])
    return page("tasks/project.html", p=p, milestones=ms, notes=notes, updates=ups, who=who, editable=editable,
                team_people=_team_people(db), people=projects.people(p), edit_open=bool(request.args.get("edit")),
                tab=request.args.get("tab", "overview"), statuses=PROJECT_STATUSES, title=p["name"])


@bp.route("/roadmap")
def roadmap_page():
    need_org()
    return page("tasks/roadmap.html", title="Roadmap")


# ================================================================ сотрудники (для кого)

@bp.route("/people", methods=["GET", "POST"])
def people_page():
    org = need_org()
    db = g.tk["db"]
    if request.method == "POST":
        if not g.tk["admin"] and not any(t["role"] == "lead" for t in g.tk["teams"]):
            abort(403, "Сотрудников заводит администратор или руководитель группы")
        try:
            if request.files.get("csv"):
                raw = request.files["csv"].read()
                text = raw.decode("utf-8-sig") if raw[:3] == b"\xef\xbb\xbf" or _utf8(raw) else raw.decode("cp1251")
                dialect = csv.Sniffer().sniff(text[:4096], delimiters=";,\t")
                rows = [r for r in csv.reader(io.StringIO(text), dialect) if r and any(c.strip() for c in r)]
                if rows and rows[0] and rows[0][0].strip().lower() in ("логин", "login"):
                    rows = rows[1:]
                res = people.import_rows(db, org["id"], rows)
                flash(f"Загружено: добавлено {res['added']}, обновлено {res['updated']}, пропущено {res['skipped']}", "ok")
            else:
                f = request.form
                people.save(db, org["id"], dict(login=f.get("login"), name=f.get("name"), position=f.get("position"),
                                                department=f.get("department"), active=f.get("active", "1") == "1"),
                            pid=f.get("id", type=int))
                flash("Сохранено", "ok")
        except (Error, csv.Error, UnicodeDecodeError) as e:
            flash(str(e) if isinstance(e, Error) else "Не удалось прочитать CSV: нужен файл «логин;Ф.И.О.;должность;подразделение»",
                  "error")
        return redirect(url_for("tasks.people_page", q=request.args.get("q", "")))
    q = request.args.get("q", "")
    rows = people.search(db, org["id"], q, limit=500, active=request.args.get("all") != "1")
    return page("tasks/people.html", rows=rows, q=q, title="Сотрудники учреждений")


def _utf8(raw):
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


@bp.route("/person/<int:pid>")
def person_page(pid):
    org = need_org()
    p = people.get(g.tk["db"], pid, org["id"])
    if not p:
        abort(404)
    return page("tasks/person.html", p=p, title=p["name"])


# ================================================================ настройки: группы, статусы, метки

@bp.route("/settings", methods=["GET", "POST"])
def settings():
    org = need_org()
    db, u = g.tk["db"], g.tk["u"]
    if g.tk["lead"]:
        abort(403, "Настройки «TO DO» открыты администратору портала")
    if request.method == "POST":
        if not g.tk["settings"]:
            abort(403, "Группы заводит администратор портала")
        f = request.form
        try:
            if f.get("act") == "label":
                tm.save_label(db, f.get("name"), f.get("color"), None, f.get("id", type=int))
            elif f.get("act") == "label_del":
                tm.delete_label(db, f.get("id", type=int))
            else:
                tid = tm.create(db, org["id"], f.get("key"), f.get("name"), f.get("descr", ""), bool(f.get("private")),
                                lead_id=u["id"], requests=bool(f.get("requests")))
                t = db.one("SELECT key FROM teams WHERE id = :id", id=tid)
                flash("Группа заведена. Добавьте участников и проверьте статусы.", "ok")
                return redirect(url_for("tasks.team_settings", key=t["key"]))
        except Error as e:
            flash(str(e), "error")
        return redirect(url_for("tasks.settings"))
    all_teams = db.all("SELECT t.*, (SELECT count(*) FROM team_members m WHERE m.team_id = t.id) AS n_members, "
                       "(SELECT count(*) FROM issues i WHERE i.team_id = t.id AND i.deleted_at IS NULL) AS n_issues "
                       "FROM teams t WHERE t.org_id = :o ORDER BY t.archived_at IS NOT NULL, t.sort, t.name", o=org["id"])
    visible = set(g.tk["team_ids"])
    all_teams = [t for t in all_teams if g.tk["settings"] or t["id"] in visible]
    common = [lb for lb in tm.labels(db, []) if lb["team_id"] is None]
    return page("tasks/settings.html", all_teams=all_teams, common_labels=common, standalone=host.STANDALONE, title="Настройки")


@bp.route("/settings/team/<key>", methods=["GET", "POST"])
def team_settings(key):
    db, u = g.tk["db"], g.tk["u"]
    t = team_for(db, u, key=key)
    if not t:
        abort(404)
    if request.method == "POST":
        manage_or_403(t)
        f, act = request.form, request.form.get("act")
        try:
            if act == "team":
                tm.update(db, t, f.get("name"), f.get("descr"), bool(f.get("private")), f.get("color", 0), f.get("key"),
                          requests=bool(f.get("requests")), offboard=bool(f.get("offboard")))
                t = db.one("SELECT * FROM teams WHERE id = :id", id=t["id"])
            elif act == "sla":  # нормы сроков заявок (tasks/sla.py)
                cfg = sla.parse_form(f, tm.states(db, [t["id"]]))
                n = sla.save(db, t, cfg)
                t = db.one("SELECT * FROM teams WHERE id = :id", id=t["id"])
                flash(("Нормы сохранены" if cfg else "Нормы сняты") + (f" — пересчитано открытых заявок: {n}" if n else ""), "ok")
                return redirect(url_for("tasks.team_settings", key=t["key"]) + "#sla")
            elif act == "member":
                uid = f.get("user_id", type=int)
                if uid not in {s["id"] for s in host.staff()}:
                    raise Error("Участник — сотрудник, кому открыт «TO DO»")
                tm.set_member(db, t["id"], uid, f.get("role", "member"))
            elif act == "member_del":
                if f.get("user_id", type=int) == u["id"] and not g.tk["admin"]:
                    raise Error("Себя из группы может убрать только администратор")
                tm.remove_member(db, t["id"], f.get("user_id", type=int))
            elif act == "state":
                tm.save_state(db, t["id"], f.get("name"), f.get("type"), f.get("color"), f.get("id", type=int))
            elif act == "state_default":
                tm.default_state(db, t["id"], f.get("id", type=int))
            elif act in ("state_up", "state_down"):
                tm.move_state(db, t["id"], f.get("id", type=int), -1 if act == "state_up" else 1)
            elif act == "state_del":
                tm.delete_state(db, t["id"], f.get("id", type=int), f.get("move_to", type=int))
            elif act == "label":
                tm.save_label(db, f.get("name"), f.get("color"), t["id"], f.get("id", type=int))
            elif act == "label_del":
                tm.delete_label(db, f.get("id", type=int))
            elif act == "restore":
                iss.restore(db, u, f.get("id", type=int))
            elif act == "archive":
                if not g.tk["settings"]:
                    raise Error("Архивировать группу может администратор портала", 403)
                tm.archive(db, t, not t["archived_at"])
            flash("Сохранено", "ok")
        except Error as e:
            flash(str(e), "error")
        return redirect(url_for("tasks.team_settings", key=t["key"]) + "#" + (act or ""))
    states = tm.states(db, [t["id"]])
    mem = tm.members(db, t["id"])
    who = host.users([m["user_id"] for m in mem])
    labels = [lb for lb in tm.labels(db, [t["id"]]) if lb["team_id"] == t["id"]]
    return page("tasks/team_settings.html", t=t, team=t, states=states, members=mem, who=who, staff=host.staff(),
                labels=labels, trash=iss.trash(db, t["id"]), state_types=STATE_TYPES, can=can_team_settings(u, t),
                sla_cfg=sla.config(t) or {}, priorities=[(p, PRIORITY[p]) for p in (1, 2, 3, 4, 0)],
                ident=iss.ident, title=t["name"] + " · Настройки")


# ================================================================ заявки пользователей

REQ_TABS = [("open", "Открытые"), ("mine", "Мои"), ("unassigned", "Без исполнителя"), ("all", "Все"), ("archive", "Архив")]


@bp.route("/requests")
def requests_page():
    need_org()
    tab = request.args.get("tab", "open")
    if tab not in dict(REQ_TABS):
        tab = "open"
    return page("tasks/requests.html", tab=tab, tabs=REQ_TABS, title="Заявки · " + dict(REQ_TABS)[tab])


@bp.route("/repairs")
def repairs_page():
    need_org()
    return page("tasks/repairs.html", title="Ремонты")


@bp.route("/summary")
def summary_page():
    org = need_org()
    if not g.tk["admin"]:  # кнопка видна всем; остальным — закрытая страница (без данных)
        return page("tasks/summary.html", locked=True, depts=[], title="Сводка по заявкам")
    return page("tasks/summary.html", locked=False, depts=rq.departments(g.tk["db"], org["id"]), title="Сводка по заявкам")


# ---------------------------------------------------------------- экспорт

@bp.route("/export", methods=["GET", "POST"])
def export_page():
    """Настройка экспорта: период, подразделения, учётные записи, виды проблем, программы, оборудование, группы,
    исполнители, статус, архив; столбцы и их порядок; сохранённые настройки. ?download=xlsx|csv — файл."""
    org = need_org()
    db, u = g.tk["db"], g.tk["u"]
    if request.method == "POST":
        f = request.form
        try:
            if f.get("act") == "preset_del":
                rq.delete_preset(db, org["id"], u, f.get("id", type=int))
                flash("Настройка удалена", "ok")
                return redirect(url_for("tasks.export_page"))
            filters = rq.export_filters(_export_args(f))
            pid = rq.save_preset(db, org["id"], u, f.get("preset_name"), filters, f.getlist("col"),
                                 shared=bool(f.get("shared")), pid=f.get("id", type=int) if f.get("act") == "preset_update" else None)
            flash("Настройка экспорта сохранена", "ok")
            return redirect(url_for("tasks.export_page", preset=pid))
        except Error as e:
            flash(str(e), "error")
            return redirect(url_for("tasks.export_page"))
    presets = rq.presets(db, org["id"], u["id"])
    args = _export_args(request.args)
    cur = None
    if request.args.get("preset", type=int):
        cur = next((p for p in presets if p["id"] == request.args.get("preset", type=int)), None)
        if cur and set(request.args) == {"preset"}:  # выбрали настройку — её фильтры; дальше форма шлёт свои
            args = dict(cur["filters"], col=cur["columns"])
    try:
        filters = rq.export_filters(args)
    except Error as e:
        flash(str(e), "error")
        filters = rq.export_filters({})
    cols = rq.columns_of(args.get("col") or "")
    team_ids = g.tk["team_ids"]
    if request.args.get("download") in ("xlsx", "csv"):
        header, rows, _ = rq.export_rows(db, team_ids, filters, cols)
        name = f"zayavki_{filters['from']}_{filters['to']}"
        if request.args["download"] == "csv":
            return Response(rq.to_csv(header, rows), content_type="text/csv; charset=utf-8",
                            headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})
        return Response(xlsx.build("Заявки", header, rows),
                        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": f'attachment; filename="{name}.xlsx"'})
    header, rows, found = rq.export_rows(db, team_ids, filters, cols, limit=20)
    total = iss.query(db, team_ids, None, filters, count=True)
    sel_people = {p["id"]: p for p in db.all("SELECT id, name, department FROM core.employees WHERE id = ANY(:ids)",
                                            ids=iss._ints(filters.get("requester")) or [0])}
    return page("tasks/export.html", f=filters, cols=cols, all_cols=rq.COLUMNS, presets=presets, cur=cur,
                header=header, rows=rows, total=total, depts=rq.departments(db, org["id"]), dirs=rq.dirs(db, True),
                staff=host.staff(), sel_people=sel_people, req_teams=[t for t in g.tk["teams"]],
                ints=iss._ints, texts=iss._texts, title="Экспорт заявок")


def _export_args(src):
    """Параметры формы экспорта -> словарь фильтров (списки — через запятую, подразделения — через |)."""
    out = {k: src.get(k) for k in ("p", "from", "to", "view", "archived")}
    for k in ("team", "equipment", "program", "problem", "requester", "assignee", "state"):
        vals = src.getlist(k) if hasattr(src, "getlist") else src.get(k)
        out[k] = ",".join(str(v) for v in vals if v) if isinstance(vals, list) else vals
    depts = src.getlist("dept") if hasattr(src, "getlist") else src.get("dept")
    out["dept"] = "|".join(d for d in depts if d) if isinstance(depts, list) else depts
    out["col"] = src.getlist("col") if hasattr(src, "getlist") else src.get("col")
    return out


# ---------------------------------------------------------------- сотрудники ИТ: прикреплённые задачи и заявки

@bp.route("/staff")
def staff_page():
    db = g.tk["db"]
    stats = {r["assignee_id"]: r for r in db.all(
        """SELECT i.assignee_id,
                  count(*) FILTER (WHERE i.kind = 'request' AND s.type NOT IN ('completed', 'canceled')) AS req_open,
                  count(*) FILTER (WHERE i.kind = 'task' AND s.type NOT IN ('completed', 'canceled')) AS task_open,
                  count(*) FILTER (WHERE s.type = 'completed' AND i.completed_at > now() - interval '30 days') AS done30,
                  count(*) FILTER (WHERE i.priority = 1 AND s.type NOT IN ('completed', 'canceled')) AS urgent,
                  (SELECT count(*) FROM repairs r WHERE r.master_id = i.assignee_id AND r.to_date IS NULL) AS repairs
           FROM issues i JOIN states s ON s.id = i.state_id
           WHERE i.team_id = ANY(:t) AND i.deleted_at IS NULL AND i.assignee_id IS NOT NULL GROUP BY i.assignee_id""",
        t=g.tk["team_ids"] or [0])}
    return page("tasks/staff.html", staff=host.staff(), stats=stats, title="Пользователи портала")


@bp.route("/staff/<int:uid>")
def staff_person(uid):
    person = next((s for s in host.staff() if s["id"] == uid), None)
    if not person:
        abort(404)
    return page("tasks/staff_person.html", person=person, title=person["name"])


# ---------------------------------------------------------------- настройки заявок: справочники и техника

@bp.route("/settings/requests", methods=["GET", "POST"])
def requests_settings():
    org = need_org()
    db = g.tk["db"]
    # справочники заявок и сопоставление с «Athena» — только администратор «TO DO» (страница закрыта остальным)
    if not g.tk["settings"]:
        abort(403, "Настройки заявок открыты только администратору портала")
    lead = True
    if request.method == "POST":
        f, act = request.form, request.form.get("act")
        try:
            if act == "dir":
                rq.save_dir(db, f.get("table"), f.get("id", type=int), f.get("name"), f.get("sort", type=int))
                flash("Сохранено", "ok")
            elif act in ("dir_archive", "dir_restore"):
                res = rq.archive_dir(db, f.get("table"), f.get("id", type=int), act == "dir_archive")
                flash({"deleted": "Удалено — заявок с этим значением не было", "archived": "Убрано из выбора — в старых "
                       "заявках остаётся", "restored": "Возвращено в выбор"}[res], "ok")
            elif act == "choices":
                n = rq.save_choices(db, f)
                flash(f"Сохранено: изменено {n}" if n else "Ничего не изменилось", "ok")
            elif act == "eqmap" and not host.STANDALONE:
                n = rq.save_equipment_map(db, host.asset_kinds(org["id"]), f)
                flash(f"Сопоставление сохранено: изменено {n}" if n else "Ничего не изменилось", "ok")
            elif act.startswith("device") and not host.STANDALONE:
                raise Error("Техника ведётся в «Athena»")
            elif act == "device":
                rq.save_device(db, org["id"], f.get("id") or None, f)
                flash("Техника сохранена", "ok")
            elif act == "device_del":
                rq.delete_device(db, org["id"], f.get("id"))
                flash("Убрано из учёта", "ok")
            elif act == "device_csv" and request.files.get("csv"):
                raw = request.files["csv"].read()
                text = raw.decode("utf-8-sig") if raw[:3] == b"\xef\xbb\xbf" or _utf8(raw) else raw.decode("cp1251")
                a, upd, sk = rq.import_devices(db, org["id"], text)
                flash(f"Техника: добавлено {a}, обновлено {upd}, пропущено {sk}", "ok")
        except Error as e:
            flash(str(e), "error")
        return redirect(url_for("tasks.requests_settings", tab=request.args.get("tab", "dirs"), q=request.args.get("q", "")))
    tab = request.args.get("tab", "dirs")
    if tab not in (("dirs", "choices", "devices") if host.STANDALONE else ("dirs", "choices", "eqmap")):
        tab = "dirs"  # в портале техника — в «Athena»; вместо неё — сопоставление оборудования с «Учётом»
    kinds = host.asset_kinds(org["id"]) if tab == "eqmap" else []
    q = request.args.get("q", "")
    devices = rq.devices_list(db, org["id"], q) if tab == "devices" else []
    return page("tasks/requests_settings.html", tab=tab, q=q, dirs=rq.dirs(db, True), dir_names=rq.DIR_TABLES,
                devices=devices, lead=lead, standalone=host.STANDALONE, title="Настройки заявок",
                kinds=kinds, eqmap=rq.equipment_map(db) if tab == "eqmap" else {},
                logins=people.search(db, org["id"], "", limit=2000) if tab == "devices" and lead else [])
