"""Текущий пользователь, его учреждение и права: роль (администратор, оператор, гость) и открытые ему страницы."""
from functools import wraps

from flask import abort, g, jsonify, make_response, redirect, render_template, request, session, url_for

from portal import sso

from .constants import OPERATOR_EDITS, PAGES
from .db import get_db
from .services import categories as cats, orgs


def identity():
    """Кто вошёл в портал (core.users) — по общей cookie единого входа."""
    return sso.identity(request)


def current_user():
    """Профиль вошедшего в «Заявках» (zayavki.users): роль, страницы, учреждение. None — не вошёл в портал
    или «Заявки» ему не открыты. Выход, смена пароля, отключение в портале закрывают сессию сразу.
    Учреждения и как в них работать — из карточки пользователя портала (одни права на все разделы): в учреждении
    «только смотреть» роль на время — «гость»."""
    if "user" not in g:
        ident = identity()
        g.user = get_db().one("SELECT * FROM users WHERE core_user_id = :c AND active AND deleted_at IS NULL",
                              c=ident["id"]) if ident else None
        if g.user:  # имя и способ входа — из портала
            g.user = dict(g.user, name=ident["name"], login=ident["login"], source=ident["source"],
                          portal_admin=ident["is_admin"],
                          # общая роль «Руководитель»: администратор «Заявок», но без «Настроек»
                          portal_lead=bool(ident.get("is_lead") and not ident["is_admin"]), org_access=sso.app_org_access(ident, "zayavki"))
            org = current_org()
            g.user["org_level"] = g.user["org_access"].get(org["id"]) if org else None
            if g.user["org_level"] == "view" and g.user["role"] != "guest":
                g.user = dict(g.user, role="guest", role_own=g.user["role"])
    return g.user


def current_org():
    """Учреждение, в котором сейчас работает пользователь (проверяется на сервере при каждом запросе)."""
    if "org" not in g:
        u = current_user()
        # учреждение — общее для портала (portal/orgpref.py: выбрали в шапке любого раздела), иначе своё из сессии;
        # только что переключились сами (org_select, запись другого учреждения) — оно
        want = g.get("portal_org") or _portal_org()
        acc = (u or {}).get("org_access") or {}
        if want not in acc:
            want = session.get("org")
        g.org = orgs.for_user(get_db(), u, want)
    return g.org


def _portal_org():
    try:
        from portal import orgpref
        return orgpref.app_id(request, "zayavki")
    except ImportError:  # «Заявки» без портала
        return None


def allowed_org(oid):
    """Учреждение открыто пользователю (карточка пользователя портала)?"""
    u = current_user()
    return bool(u and oid in (u.get("org_access") or {}))


def org_id():
    return current_org()["id"]


def same_org(row_org_id):
    """Запись другого учреждения: главный администратор переключается на него (ссылка из API, письма и т.п. открывается),
    остальным — 404, как будто записи нет."""
    if row_org_id == org_id():
        return
    if allowed_org(row_org_id) and orgs.get(get_db(), row_org_id):
        session["org"] = row_org_id
        g.portal_org = row_org_id  # и для всех разделов портала (cookie — в ответе, __init__.py)
        for k in ("org", "cats", "user"):
            g.pop(k, None)
        return
    abort(404)


def _api():
    return request.path.startswith("/api/")


def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        ident = identity()
        if not ident:
            if _api():
                return jsonify(error="Нужно войти"), 401
            return redirect(sso.login_url(sso.back_path(request)))
        if ident["must_change_password"]:
            if _api():
                return jsonify(error="Смените пароль в портале"), 403
            return redirect("/password")
        if not current_user():
            msg = "Приложение «Mercury» вам не открыто — доступ выдаёт администратор портала"
            if _api():
                return jsonify(error=msg), 403
            return render_template("error.html", title="Нет доступа", text=msg, portal_link=True), 403
        if not current_org():
            msg = "Вы не прикреплены ни к одному учреждению — обратитесь к администратору портала"
            if _api():
                return jsonify(error=msg), 403
            return render_template("error.html", title="Нет доступа", text=msg, portal_link=True), 403
        return fn(*a, **kw)
    return wrapper


def can(page, edit=False):
    """Видит ли пользователь страницу page и может ли там что-то менять. page — ключ из PAGES, категория заявок
    «cat:<id>», «cats» — хоть одна категория (подстановки в формах заявок), а также «users», «ad».
    Администратор — всё в своём учреждении; оператор меняет заявки и ресурсы; гость только смотрит."""
    u = current_user()
    if not u:
        return False
    if u["role"] == "admin":
        return not (page == "users" and u.get("portal_lead"))  # «Настройки» руководителю закрыты
    if page == "cats":
        have = any(p.startswith("cat:") for p in u["pages"])
    else:
        have = page.split(".")[0] in u["pages"]
    if not have:
        return False
    return not edit or (u["role"] == "operator" and (page in OPERATOR_EDITS or page.startswith("cat")))


def categories():
    """Категории заявок текущего учреждения, открытые пользователю, по порядку (скрытые — тоже: их заявки
    открываются по ссылке, только в строке категорий их нет)."""
    if "cats" not in g:
        g.cats = [c for c in cats.all_cats(get_db(), org_id()) if can(cats.page(c["id"]))]
    return g.cats


def current_category():
    """Категория, в которой пользователь работает: страница категории или её заявки ставит её сама
    (open_category), на общих страницах (сотрудники, справочники) — последняя открытая."""
    if not current_org():
        return None
    want = g.get("cat_id") or session.get("cat")
    return (next((c for c in categories() if c["id"] == want), None)
            or next((c for c in categories() if c["active"]), None))


def open_category(cid, edit=None):
    """Категория для страницы: своего учреждения (главного администратора переключает на её учреждение),
    открытая пользователю; менять (edit=None — любой запрос, кроме GET) — если ему можно."""
    c = cats.get(get_db(), cid)
    if not c:
        abort(404)
    same_org(c["org_id"])
    need(cats.page(c["id"]), edit)
    g.cat_id = session["cat"] = c["id"]
    return c


def default_category(type_, edit=False):
    """Категория нужного типа для ссылок «новая заявка» без указания категории: текущая или первая открытая."""
    pick = [c for c in categories() if c["type"] == type_ and can(cats.page(c["id"]), edit)]
    cur = current_category()
    return next((c for c in pick if cur and c["id"] == cur["id"]), None) or next(iter(pick), None)


def category_url(c):
    return url_for("requests.category", cid=c["id"])


def home_url():
    """Куда попадает пользователь со входа: текущая категория, иначе первая открытая страница."""
    c = current_category()
    if c:
        return category_url(c)
    return next((request.script_root + url for page, url in (("resources", "/resources"), ("persons", "/persons"),
                                                              ("directories", "/directories")) if can(page)), None)


def denied(edit):
    text = (("Здесь вам доступен только просмотр" if edit else "Эта страница вам не открыта")
            + " — права выдаёт администратор портала на странице «Пользователи»")
    if request.path.startswith("/api/"):
        return jsonify(error=text), 403
    return render_template("error.html", title="Нет прав", text=text), 403


def need(page, edit=None):
    """Проверка внутри обработчика, когда страница известна только по записи (категория заявки)."""
    edit = request.method not in ("GET", "HEAD") if edit is None else edit
    if not can(page, edit):
        abort(make_response(denied(edit)))


def access(*pages, edit=None):
    """Страница открыта, если пользователю доступна хоть одна из pages. Менять (edit=None — любой запрос,
    кроме GET) — только если ему можно менять там."""
    assert all(p.split(".")[0] in PAGES or p == "cats" for p in pages)

    def deco(fn):
        @wraps(fn)
        @login_required
        def wrapper(*a, **kw):
            need = request.method not in ("GET", "HEAD") if edit is None else edit
            if not any(can(p, need) for p in pages):
                return denied(need)
            return fn(*a, **kw)
        return wrapper
    return deco


def admin_required(fn):
    """Страницы только для администратора «Заявок» (своего учреждения или главного): ключи API."""
    @wraps(fn)
    @login_required
    def wrapper(*a, **kw):
        if current_user()["role"] != "admin" or current_user().get("portal_lead"):
            return denied(False)
        return fn(*a, **kw)
    return wrapper
