"""«Сотрудники учреждений» (/people/) — общий список и карточка сотрудника (portal/people.py). Список и карточка
открываются и из разделов: static/people.js подключается в «TO DO», «Mercury», «Athena» и в общем поиске."""
import csv
import io

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, url_for

from .. import people
from .. import sso
from ..auth import current_user, login_required

bp = Blueprint("people", __name__, url_prefix="/people")


def _guard():
    u = current_user()
    if not people.can_view(u):
        abort(403, "Сотрудники учреждений видны тем, кому открыт «TO DO», «Mercury» или «Athena»")
    return u


def _add_orgs(u):
    """Учреждения, куда человек может заводить сотрудников без AD: где у него «работать»."""
    from ..db import get_db
    ids = [o for o, lvl in sso.org_access(u).items() if lvl == "work"]
    return get_db().all("SELECT id, name FROM orgs WHERE id = ANY(:i) ORDER BY sort, name", i=ids or [0])


def _hints(orgs):
    """Подсказки к форме по учреждениям: должности, отделы и подразделения — из общего списка сотрудников,
    места работы — справочник «Место» в «Athena» (по нему она и найдёт место)."""
    from .. import apps
    from .. import orgs as orgs_mod
    from ..db import get_db
    db, out = get_db(), {}
    asset = apps.get("asset")
    for o in orgs:
        col = lambda c: [r["v"] for r in db.all(  # noqa: E731
            f"SELECT DISTINCT {c} AS v FROM core.employees WHERE org_id = :o AND {c} <> '' ORDER BY 1 LIMIT 500", o=o["id"])]
        h = dict(position=col("position"), department=col("department"), subdivision=col("subdivision"), office=[])
        aid = orgs_mod.app_org_id(db, o["id"], "asset") if asset else None
        if aid:
            try:
                h["office"] = asset.place_names(aid)
            except Exception:  # noqa: BLE001 — без подсказки мест форма всё равно работает
                pass
        out[o["id"]] = h
    return out


@bp.route("/")
@login_required
def page():
    u = _guard()
    orgs = _add_orgs(u)
    return render_template("people.html", open_key=request.args.get("open", ""), add_orgs=orgs,
                           add_hints=_hints(orgs) if orgs else {})


@bp.route("/add", methods=["POST"])
@login_required
def add():
    """Сотрудник без AD (рация, телефон — компьютера нет) — только здесь, в портале: он попадает в общий список и
    сразу во все разделы («Athena», «Mercury», «TO DO») — employees.push_apps. Из CSV — так же."""
    from .. import employees
    from ..db import get_db
    u = _guard()
    f = request.form
    org = f.get("org_id", type=int)
    if org not in {o["id"] for o in _add_orgs(u)}:
        abort(403, "В этом учреждении вам не открыто «работать»")
    db = get_db()
    try:
        if request.files.get("csv") and request.files["csv"].filename:
            raw = request.files["csv"].read()
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp1251")
            rows = [r for r in csv.reader(io.StringIO(text), csv.Sniffer().sniff(text[:4096], delimiters=";,\t"))
                    if r and any(c.strip() for c in r)]
            if rows and rows[0] and rows[0][0].strip().lower() in ("логин", "login"):
                rows = rows[1:]
            res = employees.import_rows(db, org, rows)
            for r in db.all("SELECT id FROM core.employees WHERE org_id = :o AND ad_guid IS NULL", o=org):
                employees.push_apps(db, r["id"])
            flash(f"Загружено: добавлено {res['added']}, обновлено {res['updated']}, пропущено {res['skipped']}", "ok")
        else:
            # те же данные, что у новой учётки AD; без должности, отдела и места работы не заводим, остальное — по желанию
            need = [t for k, t in (("position", "должность"), ("department", "отдел"), ("office", "место работы"))
                    if not (f.get(k) or "").strip()]
            if need:
                raise employees.Error("Укажите " + ", ".join(need))
            with db.tx():
                eid = employees.save(db, org, dict(login=f.get("login"), name=f.get("name"), position=f.get("position"),
                                                   department=f.get("department")))
                db.run("UPDATE core.employees SET phone = :p, office = :of, subdivision = :sd WHERE id = :id",
                       p=" ".join(f.get("phone", "").split())[:64], of=" ".join(f.get("office", "").split())[:128],
                       sd=" ".join(f.get("subdivision", "").split())[:128], id=eid)
            employees.push_apps(db, eid)
            flash(f"Добавлен: {f.get('name', '').strip()} — он уже есть в «Athena», «Mercury» и «TO DO»", "ok")
    except employees.Error as e:
        flash(str(e), "error")
    except (csv.Error, UnicodeDecodeError):
        flash("Не удалось прочитать CSV: нужен файл «логин;Ф.И.О.;должность;отдел;место работы;телефон»", "error")
    return redirect(url_for("people.page"))


@bp.route("/api/search")
@login_required
def api_search():
    u = current_user()
    if not people.can_view(u):
        return jsonify(error="Нет доступа"), 403
    rows, total, orgs = people.page(u, request.args.get("q", ""), request.args.get("offset", 0, type=int),
                                    request.args.get("limit", people.LIMIT, type=int), _org_arg(u))
    return jsonify(people=[{k: p[k] for k in ("key", "name", "login", "position", "department", "phone", "place", "org",
                                               "org_id", "items", "in_ad")} | {"apps": sorted(p["ids"])} for p in rows],
                   total=total, orgs=orgs, org=_org_arg(u), rights=people.rights(u))


def _org_arg(u):
    """?org=<id> — одно учреждение, пусто — все; auto — своё учреждение пользователя (или первое открытое)."""
    v = request.args.get("org", "")
    if v != "auto":
        return int(v) if v.isdigit() else None
    acc = sso.org_access(u)
    if len(acc) < 2:
        return None
    return u.get("org_id") if u.get("org_id") in acc else None


@bp.route("/api/card")
@login_required
def api_card():
    u = current_user()
    if not people.can_view(u):
        return jsonify(error="Нет доступа"), 403
    d = people.card(u, request.args.get("key", ""), request.host.split(":")[0])
    if not d:
        return jsonify(error="Сотрудник не найден или его учреждение вам не открыто"), 404
    return jsonify(d)


@bp.route("/api/offboard")
@login_required
def api_offboard_reminders():
    """Напоминания об увольнениях для раздела (?app=asset|zayavki|adm): что осталось сделать здесь
    (static/offboard-remind.js показывает их в углу страницы при каждом заходе, пока не сделают)."""
    from flask import current_app
    from .. import offboard
    from ..db import get_db
    app = request.args.get("app", "")
    if app not in ("asset", "zayavki", "adm"):
        return jsonify(items=[])
    pool = current_app.extensions.get("tasks_pool")
    if not pool:
        return jsonify(items=[])
    from .. import onboard, transfer
    with pool.connection() as tdb:
        items = offboard.reminders(get_db(), tdb, current_user(), app, request.host.split(":")[0])
        try:  # приёмы на работу (portal/onboard.py) — в той же карточке
            items += onboard.reminders(get_db(), tdb, current_user(), app, request.host.split(":")[0])
        except Exception:  # noqa: BLE001 — сбой приёмов не прячет увольнения
            current_app.logger.exception("напоминания о приёме")
        try:  # переводы в другой отдел (portal/transfer.py)
            items += transfer.reminders(get_db(), tdb, current_user(), app, request.host.split(":")[0])
        except Exception:  # noqa: BLE001
            current_app.logger.exception("напоминания о переводе")
    # к какому учреждению — тем, кому видно больше одного (администратор, права на несколько учреждений)
    u = current_user()
    multi = bool(u.get("is_admin") or u.get("is_owner") or len(sso.org_access(u)) > 1)
    names = {o["id"]: o["name"] for o in get_db().all("SELECT id, name FROM orgs")} if multi else {}
    for x in items:
        x["org"] = names.get(x.pop("org_id", None), "")
    return jsonify(items=items, multi=multi)
