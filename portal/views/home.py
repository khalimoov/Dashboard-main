"""Главный экран после входа: в центре проекты, открытые пользователю; колонкой слева — «Сервисы» (сотрудники
учреждений, программы) и (администратору) «Администрирование» мелкими значками; справа — новости (views/news.py)."""
import json

from flask import Blueprint, jsonify, render_template, request, url_for

from .. import apps
from ..auth import current_user, login_required
from ..db import get_db

bp = Blueprint("home", __name__)

# раскладка главного экрана — выбирается на /admin/icons
LAYOUTS = ("tiles", "wide", "list", "apps", "banner")


def layout_of(db):
    v = db.value("SELECT value FROM settings WHERE key = 'ui_layout'")
    return v if v in LAYOUTS else "tiles"


SECTIONS = (("projects", "Проекты"), ("services", "Сервисы"), ("admin", "Администрирование"))
SIDE = ("services", "admin")  # блоки колонки слева; «Проекты» — всегда в центре


def order_of(db):
    """Порядок главного экрана (/admin/icons → «Порядок»): {projects: [ключи], services: [ключи], admin: [ключи],
    sections: ["projects", "services", "admin"], news: "right" | "left"}. Не задан — всё как в коде.
    sections — порядок блоков колонки слева («Сервисы», «Администрирование»)."""
    try:
        v = json.loads(db.value("SELECT value FROM settings WHERE key = 'ui_order'") or "{}")
    except (TypeError, ValueError):
        v = {}
    v = v if isinstance(v, dict) else {}
    secs = [s for s in v.get("sections") or [] if s in dict(SECTIONS)]
    secs += [k for k, _ in SECTIONS if k not in secs]
    return dict(projects=list(v.get("projects") or []), services=list(v.get("services") or []),
                admin=list(v.get("admin") or []), sections=secs,
                news="left" if v.get("news") == "left" else "right")


def _ordered(items, keys):
    """Сначала — в сохранённом порядке, новые (которых в нём ещё нет) — следом, как в коде."""
    pos = {k: i for i, k in enumerate(keys)}
    return [it for _, it in sorted(enumerate(items), key=lambda x: (pos.get(x[1]["key"], len(pos) + x[0]), x[0]))]


def projects_of(u):
    from .links import can_view
    out = [dict(key=a.key, title=a.title, short=a.short, url=a.url, logo=True, cls="app")
           for a in apps.all_apps() if a.has_access(u["id"])]
    if can_view(u):
        out.append(dict(key="links", title="Ссылки", short="Разработки по отделам", url="/links/", logo=True, cls="app"))
    from .adm import can_view as adm_view
    if adm_view(u):
        out.append(dict(key="adm", title="AD", short="Пароли, отключение, переводы", url="/adm/", logo=True,
                        cls="app"))
    from .. import tasks
    if tasks.can_use(u):
        out.append(dict(key="tasks", title="TO DO", short="Задачи, заявки, ремонты", url="/tasks/", logo=True,
                        cls="app"))
    out.append(dict(key="chat", title="Чат", short="Переписка с коллегами", url="/chat/", logo=True, cls="app"))
    out.append(dict(key="kb", title="База знаний", short="Инструкции и решения", url="/kb/", logo=True, cls="app"))
    out.append(dict(key="files", title="Файлы", short="Все документы в одном месте", url="/files/", logo=True, cls="app"))
    return _ordered(out, order_of(get_db())["projects"])


def services_of(u):
    """«Сервисы» — мелкими значками в колонке слева, как «Администрирование»."""
    out = []
    from .. import people as staff
    if staff.can_view(u):  # сотрудники учреждений: техника, заявки, полномочия, учётка — одна карточка
        out.append(dict(key="staff", title="Сотрудники учреждений", short="Техника, заявки, полномочия",
                        url=url_for("people.page"), cls="c2"))
    # программы для компьютера (уведомления и др.) — каждому сотруднику, без прав администратора
    out.append(dict(key="tools", title="Программы", short="Установка на ПК", url=url_for("home.programs"), cls="c5"))
    return _ordered(out, order_of(get_db())["services"])


def admin_items(u=None):
    """Разделы администрирования (плитки главного экрана и меню слева)."""
    items = [dict(key="users", title="Пользователи портала", short="Кто работает в портале", url=url_for("admin.users"), cls="c1"),
            dict(key="orgs", title="Учреждения", short="Общий список", url=url_for("admin.orgs_page"), cls="c2"),
            dict(key="ad", title="Active Directory", short="Загрузка сотрудников", url=url_for("admin.ad_page"),
                 cls="c3"),
            dict(key="logins", title="Журналы", short="История действий", url=url_for("admin.logs"),
                 cls="c4")]
    return _ordered(items, order_of(get_db())["admin"])  # «Программы» — в «Сервисах», открыты всем (services_of)


@bp.route("/")
@login_required
def index():
    u = current_user()
    db = get_db()
    from . import news
    # системные уведомления (копии, AD) — в колокольчике шапки (portal/notices.py), не плашками на главном экране
    return render_template("home.html", projects=projects_of(u), services=services_of(u),
                           admin_items=admin_items(u) if u["is_admin"] else [],
                           layout=layout_of(db), news=news.latest(db), news_edit=news.can_edit(u), order=order_of(db))


@bp.route("/programs")
@login_required
def programs():
    """«Программы»: установочные файлы для компьютера с инструкциями — каждому вошедшему. Раздача всем сразу
    групповой политикой — только администратору."""
    from .. import tools
    u = current_user()
    return render_template("tools.html", tools=tools.TOOLS, base=request.host_url.rstrip("/"), is_admin=u["is_admin"])


@bp.route("/programs/<key>/download")
@login_required
def program_download(key):
    from .admin import tool_file
    return tool_file(key)


@bp.route("/notices/api")
@login_required
def notices_api():
    """Колокольчик в шапке (static/shell.js): что показать этому человеку."""
    from .. import notices
    u = current_user()
    return jsonify(items=notices.for_user(get_db(), u) if notices.wanted(u) else [])
