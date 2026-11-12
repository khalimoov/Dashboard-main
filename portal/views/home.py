"""Главный экран после входа: проекты, открытые пользователю, (администратору) разделы администрирования,
справа — последние новости (views/news.py)."""
from flask import Blueprint, render_template, url_for

from .. import apps
from ..auth import current_user, is_owner, login_required
from ..db import get_db

bp = Blueprint("home", __name__)

# раскладка главного экрана — выбирается на /admin/icons
LAYOUTS = ("tiles", "wide", "list", "apps", "banner")


def layout_of(db):
    v = db.value("SELECT value FROM settings WHERE key = 'ui_layout'")
    return v if v in LAYOUTS else "tiles"


def projects_of(u):
    from .links import can_view
    out = [dict(key=a.key, title=a.title, short=a.short, url=a.url, logo=True, cls="app")
           for a in apps.all_apps() if a.has_access(u["id"])]
    if can_view(u):
        out.append(dict(key="links", title="Ссылки", short="Разработки по отделам", url="/links/", logo=True, cls="app"))
    out.append(dict(key="chat", title="Чат", short="Переписка с коллегами", url="/chat/", logo=True, cls="app"))
    return out


def admin_items(u=None):
    """Разделы администрирования (плитки главного экрана и меню слева). «Переписка» — только главному администратору."""
    from ..auth import is_owner
    items = [dict(key="users", title="Пользователи", short="Учётные записи", url=url_for("admin.users"), cls="c1"),
            dict(key="orgs", title="Учреждения", short="Общий список", url=url_for("admin.orgs_page"), cls="c2"),
            dict(key="ad", title="Active Directory", short="Загрузка сотрудников", url=url_for("admin.ad_page"),
                 cls="c3"),
            dict(key="logins", title="Журналы", short="История действий", url=url_for("admin.logs"),
                 cls="c4"),
            dict(key="tools", title="Программы", short="Установка на ПК", url=url_for("admin.tools_page"),
                 cls="c5"),
            dict(key="moder", title="Переписка", short="Контроль чата", url=url_for("admin.chat_list"), cls="c6")]
    return [i for i in items if i["key"] != "moder" or is_owner(u)]


@bp.route("/")
@login_required
def index():
    u = current_user()
    db = get_db()
    alert = None
    alert_hide = False  # плашку сбоя загрузки можно скрыть (×); «пропали учётки» — нет, там нужно решение
    if u["is_admin"]:
        from .. import ad
        za = apps.get("zayavki")
        if za and za.ad_blocked():
            alert = "Пропало много учёток в AD"
        elif ad.alert_needed(db):
            alert, alert_hide = "Ошибка загрузки из AD", True
    from . import news
    return render_template("home.html", projects=projects_of(u), admin_items=admin_items(u) if u["is_admin"] else [],
                           layout=layout_of(db), ad_alert=alert, ad_alert_hide=alert_hide, backup_alert=backup_alert() if is_owner(u) else None,
                           news=news.latest(db), news_edit=news.can_edit(u))


def backup_alert():
    """Администратору — если резервной копии нет, она не удалась или старше полутора суток."""
    from datetime import datetime

    from flask import current_app

    from .. import backup
    cfg = current_app.config["IT_CONFIG"]
    if not cfg.backup_warn:  # [backup] warn = no — тестовый компьютер, копии не нужны
        return None
    st = backup.last_status(cfg)
    if not st:
        return "Резервных копий ещё не было"
    if not st["ok"]:
        return "Последняя резервная копия не удалась"
    if (datetime.now() - st["at"]).total_seconds() > 36 * 3600:
        return f"Резервной копии не было с {st['at'].strftime('%d.%m.%Y')}"
    return backup.offsite_alert(cfg)  # копия на втором сервере
