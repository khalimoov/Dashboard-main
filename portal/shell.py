"""Общий каркас всех приложений IT-Portal: тёмная шапка портала сверху, светлое меню приложения слева, страница справа.

Шапка одна на весь сайт: логотип IT-Portal (на главный экран), вкладки приложений, открытых пользователю (у «Чата» —
счётчик непрочитанного), место приложения под его переключатель (учреждение), фото, имя и статус человека с меню
(«Мой профиль», «Сменить пароль», «Выйти»), тема. Меню и счётчик — /static/shell.js. Рисует её портал — header(), а
приложения вставляют готовый HTML:
  портал       — portal/templates/base.html
  «Mercury»  — apps/zayavki/templates/base.html
  «Athena»    — собранная страница (asset_app._page подставляет её вместо <!-- portal-header -->)

Оформление — /static/shell.css (файл портала, подключают все приложения после своих стилей). Меню слева —
.ps-side с пунктами .ps-ni (тоже shell.css), пункты рисует само приложение. Классы каркаса — с приставкой ps-.

Новое приложение: вкладка — apps.register(...) или register_tab(...), страница — header() + .ps-body > .ps-side + .ps-main.
"""
import os

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

_env = Environment(loader=FileSystemLoader(os.path.join(os.path.dirname(__file__), "templates")),
                   autoescape=select_autoescape(["html"]))
ORDER = ["zayavki", "asset", "adm", "tasks", "chat", "files", "kb", "links"]
_TABS = []  # вкладки, которые не приложения из apps (у них нет профилей пользователей и учреждений)


def register_tab(key, title, url, icon, has_access):
    """Вкладка в шапке. icon — адрес значка 20×20, has_access(user) -> bool."""
    _TABS.append(dict(key=key, title=title, url=url, icon=icon, has_access=has_access))


def tabs(user):
    """Вкладки приложений, открытых пользователю, — в порядке регистрации."""
    from . import apps
    if not user or user.get("must_change_password"):
        return []
    out = [dict(key=a.key, title=a.title, url=a.url, icon=f"/static/{a.key}.svg")
           for a in apps.all_apps() if a.has_access(user["id"])]
    out += [dict(key=t["key"], title=t["title"], url=t["url"], icon=t["icon"]) for t in _TABS if t["has_access"](user)]
    # порядок в шапке: рабочие разделы, «TO DO» — сразу после AD; остальные (новые) — в конце, в порядке регистрации
    return sorted(out, key=lambda t: ORDER.index(t["key"]) if t["key"] in ORDER else len(ORDER))


def header(user, active="", slot=""):
    """HTML шапки. user — кто вошёл (sso.identity) или None; active — ключ открытого приложения;
    slot — готовый HTML приложения справа в шапке (переключатель учреждения)."""
    from . import profile, version
    me = profile.public(user) if user else None
    return Markup(_env.get_template("_shell_top.html").render(user=user, me=me, tabs=tabs(user), active=active,
                                                               slot=Markup(slot or ""), version=version.LABEL))
