"""Страницы программы — по одному blueprint на раздел."""
from . import api, auth, cameras, catalog, directories, persons, requests, users


def register(app):
    for module in (auth, requests, cameras, catalog, directories, persons, users, api):
        app.register_blueprint(module.bp)
