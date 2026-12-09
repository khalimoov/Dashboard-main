"""Страницы портала — по одному blueprint на раздел."""
from . import adm, admin, auth, chat, files, home, kb, links, news, notify, people, profile, search, setup  # noqa: F401


def register(app):
    for module in (auth, home, admin, links, adm, kb, chat, files, profile, news, notify, people, search, setup):
        app.register_blueprint(module.bp)
