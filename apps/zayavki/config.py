"""Настройки «Заявок ИТ» внутри портала IT-NGMK: берутся из общего config.ini (portal.config.Config).

База — общая, своя схема zayavki. Адрес, порт, HTTPS и прокси — у всего сайта (run.py), здесь только то,
что нужно самому приложению.
"""
import os

from portal.config import Config as SiteConfig

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(PKG_DIR)
SCHEMA = "zayavki"
URL_PREFIX = "/zayavki"


class Config:
    def __init__(self, site=None):
        site = site or SiteConfig()
        self.site = site
        self.path = site.path
        self.data_dir = os.path.join(site.data_dir, "zayavki")
        self.upload_dir = os.path.join(self.data_dir, "uploads")
        self.host, self.port = site.host, site.port
        self.proxies = 0          # X-Forwarded-* разбирает весь сайт (portal.security.wrap_site)
        self.https = site.https   # cookie — только по HTTPS
        self.secret = site.secret
        self.pdf = site.pdf
        self.database = site.db_params("zayavki")  # свой пользователь базы, если заведён (manage.py setup-roles)

    def describe_db(self):
        return self.site.describe_db() + f" (схема {SCHEMA})"
