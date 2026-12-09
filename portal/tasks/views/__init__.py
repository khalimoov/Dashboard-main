"""Страницы (pages.py, /tasks/…) и JSON API (api.py, /tasks/api/…) модуля.

Общее для обоих: кто вошёл, его учреждение (переключатель в шапке, запоминается в cookie сессии), группы, которые он
видит, — g.tk; и meta() — справочники для интерфейса (группы со статусами, метки, люди, проекты, приоритеты).
"""
from flask import abort, g, request, session

from .. import (PRIORITIES, PROJECT_STATUSES, REPAIR_RESULTS, STATE_TYPES, Error, can_settings, can_use, get_db, is_admin,
                orgs_for, teams_for)
from ..host import current_user

BASE = "/tasks"


def load_context():
    """Заполнить g.tk. Вызывается перед каждым запросом модуля (после проверки входа)."""
    u = current_user()
    if not can_use(u):
        abort(403, "«TO DO» вам не открыт — попросите администратора поставить галочку «TO DO» в вашей карточке.")
    db = get_db()
    orgs = orgs_for(db, u)
    ids = [o["id"] for o in orgs]
    # учреждение — общее для портала (portal/orgpref.py: выбрали в шапке любого раздела), иначе своя память
    oid = g.get("portal_org") or _portal_org()  # только что переключились (запись другого учреждения) — оно
    if oid not in ids:
        oid = session.get("tasks_org")
    if oid not in ids:
        oid = u.get("org_id") if u.get("org_id") in ids else (ids[0] if ids else None)
    org = next((o for o in orgs if o["id"] == oid), None)
    teams = teams_for(db, u, oid) if oid else []
    g.tk = dict(u=u, db=db, org=org, orgs=orgs, teams=teams, team_ids=[t["id"] for t in teams],
                admin=is_admin(u), settings=can_settings(u), lead=bool(not u.get("is_admin") and is_admin(u)), view_only=bool(org and org.get("level") == "view"))
    # в учреждении «только смотреть» — ничего не меняется (кроме своего: входящие, подписка, выбор учреждения)
    if g.tk["view_only"] and request.method not in ("GET", "HEAD", "OPTIONS") and not _own_action():
        if request.path.startswith(BASE + "/api/"):
            raise Error(f"В учреждении «{org['name']}» у вас только просмотр", 403)
        abort(403, f"В учреждении «{org['name']}» у вас только просмотр — работать здесь может тот, кому это "
                   "открыто в карточке пользователя портала.")
    return g.tk


def _own_action():
    """Действия «для себя», разрешённые и при просмотре: выбор учреждения, входящие, подписка на задачу."""
    p = request.path
    return p in (BASE + "/org",) or p.startswith(BASE + "/api/inbox") or p.endswith("/subscribe")


def switch_org(oid):
    if oid in [o["id"] for o in g.tk["orgs"]]:
        session["tasks_org"] = oid
        g.portal_org = oid  # и для всех разделов портала (cookie — в ответе, pages.org)
        return True
    return False


def _portal_org():
    try:
        from portal import orgpref
        return orgpref.app_id(request, "tasks")
    except ImportError:  # отдельный запуск «TO DO»
        return None


def meta():
    """Справочники для страниц: всё, что нужно выпадающим спискам и отрисовке задач."""
    from .. import host, requests as rq, teams as tm
    tk = g.tk
    db = tk["db"]
    states = tm.states(db, tk["team_ids"])
    by_team = {}
    for s in states:
        by_team.setdefault(s["team_id"], []).append(dict(id=s["id"], name=s["name"], type=s["type"], color=s["color"],
                                                         default=s["is_default"]))
    me = host.users([tk["u"]["id"]]).get(tk["u"]["id"]) or {}
    _sync_categories(tk)
    from .. import projects as pj
    prj = db.all("SELECT p.id, p.name, p.status, p.color, p.lead_id, "
                 "ARRAY(SELECT user_id FROM project_members pm WHERE pm.project_id = p.id) AS members, "
                 "ARRAY(SELECT DISTINCT tm.user_id FROM team_members tm JOIN project_teams pt ON pt.team_id = tm.team_id WHERE pt.project_id = p.id) AS team_people "
                 "FROM projects p WHERE p.org_id = :o AND p.archived_at IS NULL "
                 "ORDER BY p.status = 'completed', p.name", o=tk["org"]["id"]) if tk["org"] else []
    prj = [dict(id=x["id"], name=x["name"], status=x["status"], color=x["color"], people=pj.people(x)) for x in prj]
    return dict(
        base=BASE, org=tk["org"], orgs=tk["orgs"],
        # dirs_edit — может пополнять справочники заявок прямо из формы («+ Добавить…») — только администратор портала
        me=dict(me, admin=tk["admin"], lead=tk["lead"], dirs_edit=tk["settings"]),
        teams=[dict(id=t["id"], key=t["key"], name=t["name"], color=t["color"], private=t["is_private"], role=t["role"],
                    requests=t["requests"], states=by_team.get(t["id"], [])) for t in tk["teams"]],
        labels=[dict(id=lb["id"], name=lb["name"], color=lb["color"], team_id=lb["team_id"])
                for lb in tm.labels(db, tk["team_ids"])],
        staff=host.staff(), masters=host.masters(), projects=prj,
        priorities=[dict(id=k, name=v) for k, v in PRIORITIES],
        state_types=[dict(id=k, name=v) for k, v in STATE_TYPES],
        project_statuses=[dict(id=k, name=v) for k, v in PROJECT_STATUSES],
        # у оборудования — что предлагать после него: program_ids / problem_ids (None — все, [] — ничего)
        dirs={k: [dict(id=r["id"], name=r["name"], **({"programs": r["program_ids"], "problems": r["problem_ids"]}
                                                       if k == "equipment" else {})) for r in v]
              for k, v in rq.dirs(db).items()},
        repair_results=REPAIR_RESULTS,
        adm=_adm_rights(tk["u"]),  # «AD» из заявки: v — видит учётку, p — пароль и блокировка
    )


def _sync_categories(tk):
    """Новые категории «Athena» → оборудование заявок (host.ensure_category_equipment). Сбой — не повод не
    открыть страницу: справочник останется прежним."""
    from .. import host
    if tk["org"] and hasattr(host, "ensure_category_equipment"):
        try:
            host.ensure_category_equipment(tk["org"]["id"])
        except Exception:  # noqa: BLE001
            __import__("logging").getLogger("tasks").exception("tasks: категории «Athena» → оборудование")


def _adm_rights(u):
    from portal.views import adm
    return adm.rights(u)


def org_switch_html():
    """Переключатель учреждения для шапки (место приложения — slot), если учреждений больше одного."""
    from markupsafe import Markup, escape
    tk = g.tk
    if len(tk["orgs"]) < 2:
        return Markup(f'<span class="ps-org">{escape(tk["org"]["name"])}</span>') if tk["org"] else ""
    opts = "".join(f'<option value="{o["id"]}"{" selected" if tk["org"] and o["id"] == tk["org"]["id"] else ""}>'
                   f'{escape(o["name"])}</option>' for o in tk["orgs"])
    return Markup(f'<form method="post" action="{BASE}/org"><input type="hidden" name="next" value="{escape(request.path)}">'
                  f'<select name="org" aria-label="Учреждение" onchange="this.form.submit()">{opts}</select></form>')
