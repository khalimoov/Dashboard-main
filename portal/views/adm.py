"""«AD» — /adm/: найти сотрудника или компьютер в домене, сбросить пароль, снять блокировку, отключить и
включить, перевести в другой отдел. Логика — portal/adm.py; данные (что вернуть при включении) — core.adm_disabled.

Права — галочки у пользователя портала (views/admin.py ADM_RIGHTS), администратору портала — всё; настройки раздела —
только администратору. Каждое изменение — в «Журналы» (core.audit_log, раздел adm). Пароли не пишутся никуда."""
from flask import Blueprint, current_app, jsonify, render_template, request

from .. import ad, adm, audit, shell
from ..auth import current_user, login_required
from ..db import get_db
from ..ldap import ADError

bp = Blueprint("adm", __name__, url_prefix="/adm")


def rights(u):
    """v — видит раздел, p — пароли и блокировка, e — отключает и включает, m — переводит, c — заводит новые
    учётки, компьютеры и папки, s — настройки."""
    if not u:
        return dict(v=False, p=False, e=False, m=False, c=False, s=False)
    if u["is_admin"]:
        return dict(v=True, p=True, e=True, m=True, c=True, s=True)
    if u.get("is_lead"):  # руководитель — всё, кроме настроек раздела
        return dict(v=True, p=True, e=True, m=True, c=True, s=False)
    r = dict(p=bool(u.get("adm_password")), e=bool(u.get("adm_enable")), m=bool(u.get("adm_move")),
             c=bool(u.get("adm_create")), s=False)
    return dict(v=bool(u.get("adm_view")) or any(r.values()), **r)


def can_view(u):
    return rights(u)["v"]


shell.register_tab("adm", "AD", "/adm/", "/static/adm.svg", can_view)


def _guard(right="v"):
    r = rights(current_user())
    if not r["v"]:
        return jsonify(error="Раздел «AD» вам не открыт — доступ выдаёт администратор портала"), 403
    if not r[right]:
        what = {"p": "сбрасывать пароли", "e": "отключать и включать учётки", "m": "переводить сотрудников",
                "c": "заводить новые учётки, компьютеры и папки",
                "s": "менять настройки раздела"}[right]
        return jsonify(error=f"Вам не разрешено {what} — права выдаёт администратор портала"), 403
    return None


def _cfg():
    return adm.settings(get_db())


def _who(u):
    return f"{u['login']} ({u['fio'] or u['name']})" if u.get("kind") == "user" else u.get("name", "")


def _log(action, target, details=""):
    audit.log(get_db(), "adm", action, target, details)


def _ok(**kw):
    resp = jsonify(**kw)
    resp.headers["Cache-Control"] = "no-store"
    return resp


def _steps_text(steps):
    return "; ".join(s["text"] if s["ok"] else "НЕ ВЫШЛО: " + s["text"] for s in steps)


def _load_one(steps, guid, new=False):
    """Заведённую или исправленную учётку — сразу в «Athena» и «Mercury» (только её, portal/ad.py sync_one).
    Изменение в AD уже сделано: сбой загрузки — строка в отчёте, а не ошибка. Не подошла под правила загрузки —
    говорим только о новой: правят и служебные учётки, которым в разделах делать нечего."""
    try:
        r = ad.sync_one(get_db(), guid)
    except Exception as e:  # noqa: BLE001
        current_app.logger.exception("учётка не загружена в разделы")
        r = dict(ok=False, loaded=True, text=f"в Athena и Mercury сразу не загружено ({e}) — появится по расписанию")
    if new or r["loaded"]:
        steps.append(dict(ok=r["ok"], text=r["text"]))


def _body():
    return request.get_json(silent=True) or {}


@bp.errorhandler(ADError)
def _ad_error(e):
    return jsonify(error=str(e)), 400


@bp.route("/")
@login_required
def page():
    u = current_user()
    if not can_view(u):
        return render_template("error.html", code=403, title="Нет доступа",
                               text="Раздел «AD» вам не открыт — доступ выдаёт администратор портала"), 403
    cfg = _cfg()
    state = dict(rights=rights(u), problems=adm.problems(cfg), disabled_ou=adm.path(cfg, cfg["disabled_ou"]) if
                 cfg["disabled_ou"] else "", me=(u.get("login") or "").lower(),
                 marks=[dict(v=m["v"], name=m["name"]) for m in cfg["marks"]], mark_attr=cfg["mark_attr"],
                 fio_attr=adm.fio_attr(cfg))
    return render_template("adm.html", state=state, active_app="adm")


@bp.route("/api/search")
@login_required
def api_search():
    if (bad := _guard()):
        return bad
    if request.args.get("ou"):  # поиск по дереву AD: содержимое одной папки
        return _ok(items=adm.in_ou(_cfg(), request.args["ou"]))
    return _ok(items=adm.search(_cfg(), request.args.get("q", ""), request.args.get("flag", "")))


@bp.route("/api/user/<guid>")
@login_required
def api_user(guid):
    if (bad := _guard()):
        return bad
    db = get_db()
    u = adm.user_card(adm.settings(db), db, guid)
    u["history"] = _history(db, u["login"])
    return _ok(user=u)


@bp.route("/api/pc/<guid>")
@login_required
def api_pc(guid):
    if (bad := _guard()):
        return bad
    db = get_db()
    p = adm.pc_card(adm.settings(db), guid)
    p["history"] = _history(db, p["name"])
    return _ok(pc=p)


def _history(db, key):
    """Что делали в портале с этой учёткой или компьютером — последние 20 записей журнала."""
    rows = db.all("SELECT at, who, action, details FROM audit_log WHERE area = 'adm' AND (target = :k OR "
                  "starts_with(lower(target), lower(:p))) ORDER BY id DESC LIMIT 20", k=key, p=key + " (")
    return [dict(at=r["at"].isoformat(), who=r["who"], action=r["action"], details=r["details"]) for r in rows]


@bp.route("/api/ous")
@login_required
def api_ous():
    if (bad := _guard()):
        return bad
    return _ok(ous=adm.ous(_cfg()))


@bp.route("/api/people")
@login_required
def api_people():
    """Выбрать руководителя — поиск в папках раздела, как у обычного поиска."""
    if (bad := _guard()):
        return bad
    return _ok(items=adm.people(_cfg(), request.args.get("q", "")))


@bp.route("/api/user/<guid>/edit", methods=["POST"])
@login_required
def api_edit(guid):
    """Поправить данные учётки (те же права, что у перевода: отдел, должность — его часть)."""
    if (bad := _guard("m")):
        return bad
    f = _body()
    allowed = {k: f[k] for k in ("fio", "manager", "mark", *adm.EDIT_FIELDS) if k in f}
    u, steps = adm.update_user(_cfg(), guid, allowed, [str(p) for p in f.get("pcs") or []])
    if not (len(steps) == 1 and steps[0]["text"] == "ничего не изменилось"):
        _log("Изменены данные учётки", _who(u), _steps_text(steps))
        _load_one(steps, guid)
    return _ok(steps=steps)


@bp.route("/api/password")
@login_required
def api_gen_password():
    if (bad := _guard("p")):
        return bad
    return _ok(password=adm.gen_password())


@bp.route("/api/user/<guid>/password", methods=["POST"])
@login_required
def api_password(guid):
    if (bad := _guard("p")):
        return bad
    f, me = _body(), current_user()
    u, steps = adm.reset_password(_cfg(), guid, f.get("password"), bool(f.get("must_change", True)),
                                  bool(f.get("unlock", True)), me["login"])
    _log("Сброшен пароль", _who(u), "; ".join(steps[1:]))
    return _ok(steps=[dict(ok=True, text=s) for s in steps])


@bp.route("/api/user/<guid>/unlock", methods=["POST"])
@login_required
def api_unlock(guid):
    if (bad := _guard("p")):
        return bad
    u = adm.unlock(_cfg(), guid)
    _log("Снята блокировка", _who(u))
    return _ok(steps=[dict(ok=True, text="блокировка снята")])


@bp.route("/api/user/<guid>/disable", methods=["POST"])
@login_required
def api_disable(guid):
    if (bad := _guard("e")):
        return bad
    f, me, db = _body(), current_user(), get_db()
    u, steps = adm.disable(adm.settings(db), db, guid, me["name"], me["login"], f.get("reason", ""),
                           [str(g) for g in f.get("groups") or []], [str(p) for p in f.get("pcs") or []],
                           bool(f.get("move")), bool(f.get("note", True)))
    reason = " ".join(str(f.get("reason") or "").split())
    _log("Отключена учётка", _who(u), (f"причина: {reason}; " if reason else "") + _steps_text(steps))
    return _ok(steps=steps)


@bp.route("/api/user/<guid>/enable", methods=["POST"])
@login_required
def api_enable(guid):
    if (bad := _guard("e")):
        return bad
    f, db = _body(), get_db()
    u, steps = adm.enable(adm.settings(db), db, guid, bool(f.get("groups", True)), bool(f.get("pcs", True)),
                          bool(f.get("move_back", True)), bool(f.get("info", True)))
    _log("Включена учётка", _who(u), _steps_text(steps))
    return _ok(steps=steps)


@bp.route("/api/user/<guid>/move", methods=["POST"])
@login_required
def api_move(guid):
    if (bad := _guard("m")):
        return bad
    f = _body()
    attrs = {k: f.get(k, "") for k in (*adm.ATTR_FIELDS, "mark") if k in f} if f.get("attrs") else None
    u, steps, where = adm.transfer(_cfg(), guid, f.get("ou", ""), [str(p) for p in f.get("pcs") or []], attrs)
    _log("Переведён сотрудник", _who(u), f"в «{where}» (было «{u['path']}»); " + _steps_text(steps))
    _load_one(steps, guid)
    return _ok(steps=steps)


@bp.route("/api/pc/<guid>/<action>", methods=["POST"])
@login_required
def api_pc_action(guid, action):
    if action not in ("enable", "disable", "move"):
        return jsonify(error="Нет такого действия"), 404
    if (bad := _guard("m" if action == "move" else "e")):
        return bad
    cfg = _cfg()
    if action == "move":
        p, where = adm.pc_move(cfg, guid, _body().get("ou", ""))
        _log("Перенесён компьютер", p["name"], f"в «{where}» (было «{p['path']}»)")
        return _ok(steps=[dict(ok=True, text=f"компьютер перенесён в «{where}»")])
    p = adm.pc_enable(cfg, guid, action == "enable")
    _log("Включён компьютер" if action == "enable" else "Отключён компьютер", p["name"], p["fio"])
    return _ok(steps=[dict(ok=True, text="компьютер включён" if action == "enable" else "компьютер отключён")])


@bp.route("/api/log")
@login_required
def api_log():
    if (bad := _guard()):
        return bad
    rows = get_db().all("SELECT at, who, action, target, details FROM audit_log WHERE area = 'adm' "
                        "ORDER BY id DESC LIMIT 200")
    return _ok(items=[dict(at=r["at"].isoformat(), who=r["who"], action=r["action"], target=r["target"],
                           details=r["details"]) for r in rows])


@bp.route("/api/settings", methods=["GET", "POST"])
@login_required
def api_settings():
    if (bad := _guard("s")):
        return bad
    db = get_db()
    cfg = adm.settings(db)
    if request.method == "POST":
        from .. import ldap
        f = _body()
        bases = [ldap.norm_dn(x) for x in str(f.get("bases") or "").splitlines() if ldap.norm_dn(x)]
        bad_dn = [b for b in bases if not ldap.dc_root(b)]
        if bad_dn:
            return jsonify(error=f"Папка должна быть полным адресом, с DC=…: {bad_dn[0]}"), 400
        dis = ldap.norm_dn(f.get("disabled_ou") or "")
        if dis and not ldap.dc_root(dis):
            return jsonify(error="Папка для отключённых — полным адресом, с DC=…"), 400
        marks, seen = [], set()
        org_ids = {r["id"] for r in db.all("SELECT id FROM orgs")}
        for m in f.get("marks") or []:
            v, org = str(m.get("v") or "").strip(), m.get("org")
            if not v:
                continue
            if not adm.RE_MARK.fullmatch(v):
                return jsonify(error=f"Признак «{v}» — латиница, цифры, точка, дефис; до 32 знаков"), 400
            if v.lower() in seen:
                return jsonify(error=f"Признак «{v}» повторяется"), 400
            if org not in org_ids:
                return jsonify(error=f"Для признака «{v}» выберите учреждение"), 400
            seen.add(v.lower())
            marks.append(dict(v=v, org=org))
        attr = str(f.get("mark_attr") or "").strip() or "employeeType"
        if not adm.RE_ATTR.fullmatch(attr):
            return jsonify(error="Атрибут признака — имя атрибута AD латиницей, например employeeType"), 400
        adm.save_settings(db, bases, dis, marks, attr)
        new = adm.settings(db)
        fmt = lambda c: ", ".join(f"{m['v']} — {m['name']}" for m in c["marks"])  # noqa: E731
        _log("Изменены настройки", "AD", audit.changes(
            dict(b=", ".join(cfg["bases_own"]), d=cfg["disabled_ou"], m=fmt(cfg), a=cfg["mark_attr"]),
            dict(b=", ".join(new["bases_own"]), d=dis, m=fmt(new), a=new["mark_attr"]),
            {"b": "Папки", "d": "Папка отключённых", "m": "Признаки «Athena»", "a": "Атрибут признака"}))
        cfg = new
    loads = {r["org_id"]: r["value"] for r in db.all("SELECT org_id, value FROM org_settings "
                                                       "WHERE key = 'asset_mark_value' AND value <> ''")}
    return _ok(bases="\n".join(cfg["bases_own"]), default="\n".join(cfg["bases"]) if not cfg["bases_own"] else "",
               disabled_ou=cfg["disabled_ou"], problems=adm.problems(cfg),
               marks=[dict(v=m["v"], org=m["org"]) for m in cfg["marks"]], mark_attr=cfg["mark_attr"],
               orgs=[dict(id=r["id"], name=r["name"], load=loads.get(r["id"], ""))
                     for r in db.all("SELECT id, name FROM orgs ORDER BY sort, name")])


# ================================================================ завести новое: учётку, компьютер, папку

@bp.route("/api/suggest")
@login_required
def api_suggest():
    """Логин, латиница и имя компьютера по Ф.И.О. — и заняты ли они уже в домене."""
    if (bad := _guard("c")):
        return bad
    s = adm.suggest(request.args.get("fio", ""))
    login, pc = request.args.get("login") or s["login"], request.args.get("pc") or s["pc"]
    s["taken"] = adm.taken(_cfg(), login if adm.RE_LOGIN.fullmatch(login or "") else "",
                           pc.upper() if adm.RE_PC.fullmatch(pc or "") else "") if (login or pc) else {}
    return _ok(**s)


@bp.route("/api/groups/<guid>")
@login_required
def api_groups(guid):
    if (bad := _guard("c")):
        return bad
    return _ok(**adm.groups_of(_cfg(), guid))


@bp.route("/api/create/user", methods=["POST"])
@login_required
def api_create_user():
    if (bad := _guard("c")):
        return bad
    f, db = _body(), get_db()
    guid, login, steps = adm.create_user(adm.settings(db), f, [str(g) for g in f.get("groups") or []])
    fio = " ".join(str(f.get("fio") or "").split())
    _log("Заведена учётка", f"{login} ({fio})", _steps_text(steps))
    _load_one(steps, guid, new=True)
    if str(f.get("onboard") or "").isdigit():  # завели по шагу заявки «Приём на работу» (portal/onboard.py)
        steps.append(_onboard_attach(int(f["onboard"]), guid, login))
    return _ok(guid=guid, steps=steps)


def _onboard_attach(issue_id, guid, login):
    from .. import onboard
    pool = current_app.extensions.get("tasks_pool")
    if not pool:
        return dict(ok=False, text="заявка «Приём» не отмечена: «TO DO» не подключён")
    try:
        with pool.connection() as tdb:
            ok = onboard.attach_ad(tdb, issue_id, guid, login, current_user())
    except Exception as e:  # noqa: BLE001 — учётка заведена; заявка подхватит её сама по Ф.И.О.
        current_app.logger.exception("приём: учётка не записана в заявку")
        return dict(ok=False, text=f"в заявку «Приём» не записано ({e}) — она найдёт учётку сама по Ф.И.О.")
    return dict(ok=ok, text="учётка записана в заявку «Приём на работу»" if ok else "заявка «Приём» не найдена")


@bp.route("/api/create/pc", methods=["POST"])
@login_required
def api_create_pc():
    if (bad := _guard("c")):
        return bad
    f = _body()
    guid, where = adm.create_pc(_cfg(), f.get("name"), f.get("ou", ""), f.get("descr", ""))
    name = str(f.get("name") or "").strip().upper()
    _log("Заведён компьютер", name, f"в «{where}»" + (f"; описание: {f.get('descr')}" if f.get("descr") else ""))
    return _ok(guid=guid, steps=[dict(ok=True, text=f"компьютер {name} заведён в «{where}»"),
                                 dict(ok=True, text="теперь его можно ввести в домен под этим именем")])


@bp.route("/api/create/ou", methods=["POST"])
@login_required
def api_create_ou():
    if (bad := _guard("c")):
        return bad
    f = _body()
    dn, where = adm.create_ou(_cfg(), f.get("parent", ""), f.get("name", ""), f.get("descr", ""))
    _log("Создана папка", where, dn)
    return _ok(dn=dn, steps=[dict(ok=True, text=f"папка «{where}» создана")])
