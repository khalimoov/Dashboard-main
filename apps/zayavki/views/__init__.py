"""Страницы программы — по одному blueprint на раздел."""
from . import api, auth, cameras, catalog, directories, glpi, persons, requests, users


def register(app):
    for module in (auth, requests, glpi, cameras, catalog, directories, persons, users, api):
        app.register_blueprint(module.bp)
