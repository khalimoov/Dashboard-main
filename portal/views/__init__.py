"""Страницы портала — по одному blueprint на раздел."""
from . import admin, auth, chat, chat_admin, home, links, news, notify, profile  # noqa: F401 — chat_admin: маршруты в admin


def register(app):
    for module in (auth, home, admin, links, chat, profile, news, notify):
        app.register_blueprint(module.bp)
