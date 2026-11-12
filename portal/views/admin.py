"""Админ-панель портала: пользователи (и их права в каждом приложении), учреждения, Active Directory, журнал входов.
Только для администратора портала (users.is_admin)."""
import os
import re
from datetime import datetime

from flask import Blueprint, Response, abort, flash, jsonify, redirect, render_template, request, session, url_for

from .. import ad, apps, audit, ldap, orgs, passwords, sso, tools
from ..apps import AppError
from ..auth import admin_required, current_user, is_owner, owner_required
from ..db import get_db

bp = Blueprint("admin", __name__, url_prefix="/admin")

RE_LOGIN = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{1,63}")


# ================================================= пользователи =====================================================

@bp.route("/users")
@admin_required
def users():
    db = get_db()
    rows = db.all("SELECT u.*, o.name AS org_name FROM users u LEFT JOIN orgs o ON o.id = u.org_id "
                  "WHERE u.deleted_at IS NULL ORDER BY u.active DESC, lower(u.login)")
    access = {}  # (пользователь, приложение) -> роль или None (доступа нет)
    for a in apps.all_apps():
        for u in rows:
            p = a.profile(u["id"])
            access[(u["id"], a.key)] = a.role_of(p) if p and p["active"] else None
    return render_template("users.html", users=rows, access=access)


def _user_form_ctx(db, u, org_id):
    """Блоки приложений на карточке пользователя."""
    blocks = []
    for a in apps.all_apps():
        aid = orgs.app_org_id(db, org_id, a.key) if org_id else None
        blocks.append(dict(app=a, data=a.form_data(u, aid)))
    return dict(blocks=blocks, orgs_list=orgs.all_orgs(db))


@bp.route("/users/new", methods=["GET", "POST"])
@bp.route("/users/<int:uid>", methods=["GET", "POST"])
@admin_required
def user_edit(uid=None):
    db = get_db()
    me = current_user()
    u = db.one("SELECT * FROM users WHERE id = :id AND deleted_at IS NULL", id=uid) if uid else None
    if uid and not u:
        flash("Такого пользователя нет", "error")
        return redirect(url_for(".users"))
    if request.method == "POST" and u and u["is_owner"] and not is_owner(me):
        flash("Учётную запись главного администратора меняет только он сам", "error")
        return redirect(url_for(".user_edit", uid=u["id"]))
    if request.method == "POST":
        act = request.form.get("act", "save")
        if act == "delete" and u:
            if u["id"] == me["id"]:
                flash("Себя удалить нельзя", "error")
            else:
                for a in apps.all_apps():
                    a.delete_profile(u["id"])
                db.run("UPDATE users SET deleted_at = now(), active = false, login = login || '~' || id "
                       "WHERE id = :id", id=u["id"])
                sso.destroy_user(db, u["id"])
                audit.log(db, "users", "Удалён пользователь", u["login"], u["name"])
                flash(f"Пользователь «{u['login']}» удалён", "ok")
            return redirect(url_for(".users"))
        err = _save_user(db, u, me, request.form)
        if err:
            flash(err, "error")
            if not u:
                return render_template("user_form.html", u=None, form=request.form,
                                       **_user_form_ctx(db, None, request.form.get("org_id", type=int)))
        else:
            flash("Сохранено", "ok")
        uid = u["id"] if u else db.value("SELECT id FROM users WHERE lower(login) = lower(:l) AND deleted_at IS NULL",
                                         l=_login_of(request.form))
        return redirect(url_for(".user_edit", uid=uid) if uid else url_for(".users"))
    ctx = _user_form_ctx(db, u, u["org_id"] if u else me["org_id"])
    return render_template("user_form.html", u=u, form={}, **ctx)


def _login_of(f):
    login = f.get("login", "").strip()
    return ldap.login_key(login) if f.get("source") == "ad" else login


def _app_form(f, key):
    return dict(on=bool(f.get(f"{key}_on")), role=f.get(f"{key}_role"), pages=f.getlist(f"{key}_pages"),
                all_orgs=bool(f.get(f"{key}_all_orgs")), is_master=bool(f.get(f"{key}_is_master")),
                position=f.get(f"{key}_position", ""))


def _save_user(db, u, me, f):
    """Сохранить пользователя и его права в приложениях. Возвращает текст ошибки или None."""
    source = "ad" if f.get("source") == "ad" else "local"
    login = _login_of(f)
    name = " ".join(f.get("name", "").split())
    position = " ".join(f.get("position", "").split())[:120]
    org = orgs.get(db, f.get("org_id", type=int))
    password = f.get("password", "")
    is_admin = bool(f.get("is_admin"))
    links_access = bool(f.get("links_access"))
    can_news = bool(f.get("can_news"))
    active = bool(f.get("active")) if u else True
    if u and u["id"] == me["id"]:
        is_admin, active = True, True  # себя не разжаловать и не отключить — иначе портал останется без хозяина
    if not RE_LOGIN.fullmatch(login):
        return "Логин — латиница, цифры, точка, дефис, подчёркивание"
    other = db.value("SELECT id FROM users WHERE lower(login) = lower(:l) AND deleted_at IS NULL", l=login)
    if other and (not u or other != u["id"]):
        return f"Логин «{login}» уже занят"
    if source == "local" and not u and not password:
        return "Задайте пароль — или выберите вход через AD"
    if source == "local" and password and passwords.weak_reason(password, login):
        return passwords.weak_reason(password, login)
    if source == "local" and u and u["source"] == "ad" and not password:
        return "Пользователь входил через AD — задайте ему пароль"
    if source == "ad" and (not u or u["source"] != "ad" or u["login"].lower() != login.lower()):
        try:
            acc = ldap.find_account(ad.get_settings(db), login)
        except ldap.ADError as e:
            return f"Не удалось проверить учётку в AD: {e}"
        if not acc:
            return f"В AD нет учётки «{login}» — выберите её из подсказок"
        if acc["disabled"]:
            return f"Учётка «{login}» отключена в AD — войти ею нельзя"
        name = name or acc["name"]
        position = position or acc.get("position") or ""
    name = name or login
    vals = dict(l=login, n=name, s=source, a=is_admin, o=org["id"] if org else None, act=active, la=links_access,
                pos=position, cn=can_news)
    before = _access(u["id"]) if u else {}
    with db.tx():
        if u:
            db.run("UPDATE users SET login = :l, name = :n, source = :s, is_admin = :a, org_id = :o, active = :act, "
                   "links_access = :la, can_news = :cn, position = :pos "
                   "WHERE id = :id", id=u["id"], **vals)
            uid = u["id"]
        else:
            uid = db.insert("INSERT INTO users(login, name, source, is_admin, org_id, active, must_change_password, "
                            "links_access, can_news, position) VALUES(:l, :n, :s, :a, :o, :act, :m, :la, :cn, :pos) RETURNING id",
                            m=source == "local", **vals)
        if source == "ad":
            db.run("UPDATE users SET password_hash = '', password_hash_alt = '', must_change_password = false "
                   "WHERE id = :id", id=uid)
        elif password:
            # пароль, выданный администратором, — временный: при входе человек придумает свой
            db.run("UPDATE users SET password_hash = :h, password_hash_alt = '', must_change_password = :m "
                   "WHERE id = :id", h=passwords.make(password), m=uid != me["id"], id=uid)
    if u and (not active or password or source != u["source"]):
        sso.destroy_user(db, uid, keep_request=request if uid == me["id"] else None)
    cu = db.one("SELECT * FROM users WHERE id = :id", id=uid)
    errors = []
    for a in apps.all_apps():
        aid = orgs.app_org_id(db, cu["org_id"], a.key) if cu["org_id"] else None
        try:
            a.save_profile(cu, aid, _app_form(f, a.key))
            a.update_identity(cu, aid)
        except AppError as e:
            errors.append(str(e))
    _log_user(db, u, cu, before, _access(uid), bool(password))
    return "; ".join(errors) or None


USER_FIELDS = {"login": "Логин", "name": "Имя", "position": "Должность", "source": "Вход", "org": "Учреждение", "is_admin": "Админ портала",
               "links_access": "Раздел «Ссылки»", "can_news": "Публикует новости", "active": "Активен"}


def _access(uid):
    """Доступ пользователя в приложениях: {«Заявки ИТ»: роль или «нет доступа»}."""
    out = {}
    for a in apps.all_apps():
        p = a.profile(uid)
        out[a.title] = a.role_of(p) if p and p["active"] else "нет доступа"
    return out


def _user_view(db, u):
    if not u:
        return {}
    org = orgs.get(db, u["org_id"])
    return dict(login=u["login"], name=u["name"], position=u.get("position") or "",
                source="AD" if u["source"] == "ad" else "пароль",
                org=org["name"] if org else "", is_admin=u["is_admin"], links_access=u["links_access"],
                can_news=u["can_news"], active=u["active"])


def _log_user(db, old, new, before, after, password):
    """В журнал: заведён / изменён пользователь и что именно поменялось (поля, пароль, доступ в приложениях)."""
    parts = [audit.changes(_user_view(db, old), _user_view(db, new), USER_FIELDS)] if old else         [f"вход: {'AD' if new['source'] == 'ad' else 'пароль'}"]
    if old and password:
        parts.append("пароль сброшен")
    parts.append(audit.changes(before, after, {k: k for k in after}) if old else
                 "; ".join(f"{k}: {v}" for k, v in after.items()))
    details = "; ".join(x for x in parts if x)
    if old and not details:
        return  # сохранили без изменений
    audit.log(db, "users", "Изменён пользователь" if old else "Заведён пользователь", new["login"], details)


@bp.route("/api/ad/accounts")
@admin_required
def ad_accounts():
    """Подсказки учёток AD для формы пользователя."""
    db = get_db()
    try:
        found = ldap.search_accounts(ad.get_settings(db), request.args.get("q", ""))
    except ldap.ADError as e:
        return jsonify(error=f"AD недоступен: {e}"), 503
    have = {r["l"] for r in db.all("SELECT lower(login) AS l FROM users WHERE deleted_at IS NULL")}
    return jsonify([dict(a, added=ldap.login_key(a["login"]) in have) for a in found])


# ================================================= учреждения =======================================================

@bp.route("/orgs", methods=["GET", "POST"])
@admin_required
def orgs_page():
    db = get_db()
    if request.method == "POST":
        f = request.form
        act, oid = f.get("act"), f.get("id", type=int)
        try:
            if act == "add":
                orgs.create(db, f.get("name"), f.get("note", "").strip())
                audit.log(db, "orgs", "Заведено учреждение", " ".join(f.get("name", "").split()))
                flash("Учреждение заведено во всех приложениях. Папку AD для него укажите на странице "
                      "«Active Directory»", "ok")
            elif act == "save":
                old = orgs.get(db, oid)
                orgs.rename(db, oid, f.get("name"), f.get("note", "").strip())
                new = orgs.get(db, oid)
                audit.log(db, "orgs", "Изменено учреждение", new["name"],
                          audit.changes(old, new, {"name": "Название", "note": "Примечание"}))
                flash("Сохранено", "ok")
            elif act == "delete":
                old = orgs.get(db, oid)
                orgs.delete(db, oid)
                audit.log(db, "orgs", "Удалено учреждение", old["name"] if old else oid)
                flash("Учреждение удалено", "ok")
        except orgs.OrgError as e:
            flash(str(e), "error")
        return redirect(url_for(".orgs_page"))
    return render_template("orgs.html", orgs_list=orgs.all_orgs(db), edit=request.args.get("edit", type=int))


# ================================================= Active Directory =================================================

def _form_settings(cfg, f):
    for k in ("ad_server", "ad_port", "ad_user", "ad_root", "ad_interval", "ad_timeout"):
        cfg[k] = f.get(k, "").strip()
    cfg["ad_tls"] = f.get("ad_tls") if f.get("ad_tls") in ad.TLS_MODES else "none"
    cfg["ad_fio_attr"] = f.get("ad_fio_attr") if f.get("ad_fio_attr") in ad.FIO_ATTRS else "description"
    cfg["ad_disabled_removed"] = "1" if f.get("ad_disabled_removed") else "0"
    cfg["ad_interval"] = cfg["ad_interval"] or "0"
    cfg["ad_timeout"] = cfg["ad_timeout"] or "10"
    if f.get("ad_password"):
        cfg["ad_password"] = f["ad_password"]
    return (re.fullmatch(r"\d{0,5}", cfg["ad_port"]) and re.fullmatch(r"\d{1,5}", cfg["ad_interval"])
            and re.fullmatch(r"\d{1,3}", cfg["ad_timeout"]))


def _form_org(f):
    out = {k: f.get(k, "").strip() for k in ("ad_base", "asset_ou", "asset_mark_attr", "asset_mark_value")}
    for k in ("ad_exclude_ous", "ad_exclude_logins"):
        out[k] = "\n".join(ad.lines(f.get(k, "")))
    for k in ("asset_subtree", "asset_skip_disabled"):
        out[k] = "1" if f.get(k) else "0"
    return out


def _ad_org(db, org_list):
    """Учреждение, чьи настройки загрузки открыты: из адреса (?org=), иначе последнее выбранное."""
    ids = [o["id"] for o in org_list]
    want = request.values.get("org", type=int) or session.get("ad_org")
    oid = want if want in ids else (ids[0] if ids else None)
    if oid:
        session["ad_org"] = oid
    return oid


AD_FIELDS = {"ad_server": "Контроллер", "ad_tls": "Шифрование", "ad_port": "Порт", "ad_user": "Учётка",
             "ad_root": "Корень домена", "ad_timeout": "Таймаут", "ad_interval": "Автозагрузка, мин",
             "ad_fio_attr": "Ф.И.О. из", "ad_disabled_removed": "Отключённая = уволен"}
AD_ORG_FIELDS = {"ad_base": "Папка", "ad_exclude_ous": "Исключённые папки", "ad_exclude_logins": "Исключённые логины",
                 "asset_ou": "Своя папка «Учёта»", "asset_mark_attr": "Признак", "asset_mark_value": "Значение",
                 "asset_subtree": "Вложенные", "asset_skip_disabled": "Без отключённых"}


@bp.route("/ad/alert-ack", methods=["POST"])
@admin_required
def ad_alert_ack():
    """× на плашке «Ошибка загрузки из AD» на главном экране."""
    ad.ack_alert(get_db())
    return redirect("/")


@bp.route("/ad", methods=["GET", "POST"])
@admin_required
def ad_page():
    db = get_db()
    if request.method == "GET":
        ad.ack_alert(db)  # администратор видит журнал загрузок — плашка на главном экране больше не нужна
    cfg = ad.get_settings(db)
    saved = dict(cfg)
    org_list = orgs.all_orgs(db)
    oid = _ad_org(db, org_list)
    back = url_for(".ad_page", org=oid)
    if request.method == "POST":
        f, act = request.form, request.form.get("act")
        if act in ("save_conn", "test"):
            if not _form_settings(cfg, f):
                flash("Порт, интервал и таймаут — целые числа", "error")
                return redirect(back)
            if act == "save_conn":
                ad.save_settings(db, cfg)
                diff = audit.changes(saved, cfg, AD_FIELDS)
                if cfg.get("ad_password") != saved.get("ad_password"):
                    diff = "; ".join(x for x in (diff, "пароль служебной учётки изменён") if x)
                if diff:
                    audit.log(db, "ad", "Изменено подключение к AD", cfg.get("ad_server", ""), diff)
                flash("Подключение сохранено", "ok")
                return redirect(back)
            try:
                tested = ldap.test(cfg, [ad.get_org(db, oid)["ad_base"]] if oid else [])
                flash("Подключение работает" + "".join(f" · {dn}: учёток {n}" for dn, n in tested), "ok")
            except ldap.ADError as e:
                flash(str(e), "error")
            return redirect(back)
        if act == "save_org" and oid:
            oc = _form_org(f)
            other = ad.base_taken(db, oid, oc["ad_base"])
            if other:
                flash(f"Эта папка уже у учреждения «{other}»", "error")
            else:
                old = ad.get_org(db, oid)
                ad.save_org(db, oid, oc)
                diff = audit.changes(old, oc, AD_ORG_FIELDS)
                if diff:
                    audit.log(db, "ad", "Изменена загрузка сотрудников", orgs.get(db, oid)["name"], diff)
                flash("Сохранено", "ok")
            return redirect(back)
        if act == "sync":
            res = ad.run_sync(db, current_user(), force=f.get("force") == "1")
            audit.log(db, "ad", "Загрузка сотрудников" + (" с пометкой удалённых" if f.get("force") == "1" else ""),
                      "успешно" if res["ok"] else "ошибка", res["summary"])
            flash(res["summary"], "ok" if res["ok"] else "error")
            return redirect(back)
        if act == "login_test":
            try:
                who = ldap.authenticate(cfg, f.get("login", ""), f.get("password", ""))
                flash(f"Вход проходит: {who['login']} · {who['name'] or who['dn']}" if who else
                      "AD не пустил: неверный логин или пароль, учётка отключена или заблокирована",
                      "ok" if who else "error")
            except ldap.ADError as e:
                flash(str(e), "error")
            return redirect(back)
    oc, copied = ad.org_form(db, oid) if oid else ({}, None)
    za = apps.get("zayavki")
    return render_template("ad.html", cfg=cfg, orgs_list=org_list, oid=oid, oc=oc, copied=copied,
                           log=ad.log(db), TLS_MODES=ad.TLS_MODES, FIO_ATTRS=ad.FIO_ATTRS,
                           blocked=za.ad_blocked() if za else 0)


# ================================================= журнал входов ====================================================

@bp.route("/logins")
@admin_required
def logins():
    return redirect(url_for(".logs", tab="logins"))


# ================================================= оформление значков ===============================================

ICON_VARIANTS = [
    ("tiles", "Плитки", "Как сейчас"),
    ("wide", "Широкие карточки", "Значок, название, стрелка"),
    ("list", "Список", "Компактное меню"),
    ("apps", "Значки приложений", "Как экран телефона"),
    ("banner", "Баннеры", "Проекты крупно, админка строкой"),
]


@bp.route("/icons", methods=["GET", "POST"])
@owner_required
def icons():
    from .home import LAYOUTS, admin_items, layout_of, projects_of
    db = get_db()
    if request.method == "POST":
        v = request.form.get("style")
        if v in LAYOUTS:
            changed = layout_of(db) != v
            ad.put_setting(db, "ui_layout", v)
            if changed:
                audit.log(db, "ui", "Изменён вид главного экрана", dict((k, n) for k, n, _ in ICON_VARIANTS).get(v, v))
            flash("Вид применён", "ok")
        return redirect(url_for("home.index"))
    return render_template("icons.html", variants=ICON_VARIANTS, current=layout_of(db),
                           projects=projects_of(current_user()), admin_items=admin_items())


# ================================================= журналы ==========================================================

LOG_TABS = [("all", "Общий", ""), ("zayavki", "Заявки ИТ", "Проекты"), ("asset", "Учёт ИТ", "Проекты"),
            ("logins", "Входы", "Администрирование"), ("actions", "Действия", "Администрирование"),
            ("ad", "Загрузки AD", "Администрирование")]


@bp.route("/logs")
@admin_required
def logs():
    from .. import audit
    db = get_db()
    tab = request.args.get("tab") if request.args.get("tab") in dict((t[0], 1) for t in LOG_TABS) else "all"
    q = request.args.get("q", "").strip()
    days = request.args.get("days", 30, type=int)
    oid = request.args.get("org", type=int)
    o = orgs.get(db, oid) if oid else None
    if tab == "all":
        rows = audit.everything(db, q, days, o["zayavki_org_id"] if o else None, o["asset_org_id"] if o else None,
                                hide_moder=not is_owner(current_user()))
    elif tab == "zayavki":
        rows = audit.zayavki(db, q, days, o["zayavki_org_id"] if o else None)
    elif tab == "asset":
        rows = audit.asset(db, q, days, o["asset_org_id"] if o else None)
    elif tab == "logins":
        rows = audit.logins(db, q, days)
    elif tab == "actions":
        rows = audit.actions(db, q, days, hide_moder=not is_owner(current_user()))
    else:
        rows = audit.ad_syncs(db, days)
    return render_template("logs.html", tabs=LOG_TABS, tab=tab, rows=rows, q=q, days=days, oid=oid,
                           orgs_list=orgs.all_orgs(db), AREAS=audit.AREAS,
                           SOURCES=audit.SOURCES)


# ================================================= программы для компьютеров ========================================

@bp.route("/tools")
@admin_required
def tools_page():
    return render_template("tools.html", tools=tools.TOOLS, base=request.host_url.rstrip("/"))


def tool_file(key):
    """Файл программы для скачивания (общий для «Программ» и меню «Уведомления на компьютер»)."""
    t = tools.get(key)
    if not t:
        abort(404)
    try:
        data = t["build"](request.host_url)
    except FileNotFoundError as e:
        abort(404, str(e))
    resp = Response(data, mimetype="application/octet-stream",
                    headers={"Content-Disposition": f'attachment; filename="{t["file"]}"'})
    resp.headers["Cache-Control"] = "no-store"
    return resp


@bp.route("/tools/<key>/download")
@admin_required
def tool_download(key):
    return tool_file(key)


# ================================================= обслуживание =====================================================

@bp.route("/health")
@owner_required
def health():
    """Обслуживание: резервные копии, медленные страницы и запросы (portal/slowlog.py), размер базы по проектам,
    свои пользователи базы у приложений (manage.py setup-roles)."""
    from flask import current_app

    from .. import backup, slowlog
    from ..config import SCHEMAS
    cfg = current_app.config["IT_CONFIG"]
    db = get_db()
    kind = request.args.get("kind", "")
    rows = slowlog.read(cfg, limit=1000)
    now = datetime.now()
    day = [r for r in rows if (now - r["at"]).total_seconds() < 86400]
    week = [r for r in rows if (now - r["at"]).total_seconds() < 7 * 86400]
    summary = {k: (sum(1 for r in day if r["kind"] == k), sum(1 for r in week if r["kind"] == k))
               for k in ("page", "sql", "queue")}
    sizes = db.all("SELECT n.nspname AS schema, COALESCE(sum(pg_total_relation_size(c.oid)), 0)::bigint AS bytes "
                   "FROM pg_namespace n LEFT JOIN pg_class c ON c.relnamespace = n.oid AND c.relkind IN ('r', 'm') "
                   "WHERE n.nspname = ANY(:s) GROUP BY n.nspname ORDER BY bytes DESC", s=list(SCHEMAS))
    st = backup.last_status(cfg)
    off = backup.offsite_status(cfg)
    return render_template(
        "health.html", backup=st, backup_age_h=(now - st["at"]).total_seconds() / 3600 if st else None,
        offsite=off, offsite_age_h=(now - off["at"]).total_seconds() / 3600 if off else None,
        offsite_mass=backup.OFFSITE_MASS_CHANGE, main_host=request.host.split(":")[0],
        backup_dir=cfg.backup_dir, backup_keep=cfg.backup_keep,
        vault=os.path.exists(os.path.join(cfg.data_dir, "vault.key")),
        rows=[r for r in rows if not kind or r["kind"] == kind][:300], kind=kind, summary=summary,
        slow_page_ms=cfg.slow_page_ms, slow_sql_ms=cfg.slow_sql_ms,
        db_size=db.value("SELECT pg_database_size(current_database())"), sizes=sizes,
        roles={s: bool(cfg.schema_users.get(s, ("", ""))[0]) for s in SCHEMAS}, chat=_chat_events(cfg))


def _chat_events(cfg):
    """Доставка чата (portal/chat/events.py): работает ли, сколько людей с открытым чатом."""
    import json as _json
    import urllib.request
    if not cfg.chat_events_port:
        return dict(on=False, why="выключена ([chat] events_port = 0) — окна чата обновляются опросом")
    host = "127.0.0.1" if cfg.host in ("", "0.0.0.0") else cfg.host
    try:
        with urllib.request.urlopen(f"http://{host}:{cfg.chat_events_port}/chat/events/health", timeout=2) as r:
            return dict(on=True, **_json.loads(r.read().decode()))
    except Exception as e:  # noqa: BLE001
        return dict(on=False, why=f"не отвечает на порту {cfg.chat_events_port} ({e.__class__.__name__}) — "
                                  "окна чата обновляются опросом, раз в 5 секунд")
