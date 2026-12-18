# -*- coding: utf-8 -*-
"""
Сервер «Athena-отдела» внутри портала IT-Portal: открывается по /asset/.

Вход, пароли, пользователи, учреждения и подключение к AD — в портале (пакет portal): здесь пользователь —
это профиль (staff) с ролью, а кто вошёл, узнаём по общей cookie единого входа (portal.sso).
База — общая с порталом, своя схема asset. Подключение задаёт run.py (переменная ASSET_DSN).
"""

import io
import os
import sys
import json
import re
import secrets
import hashlib
import datetime
import functools
import threading
import time
import traceback
from pathlib import Path

# Консоль Windows живёт в cp866: типографских кавычек и тире там нет.
# Пусть непечатаемое заменяется вопросом, а не роняет запуск.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass


import psycopg
from psycopg.rows import dict_row
from flask import Flask, request, jsonify, make_response, send_file, send_from_directory, redirect
from werkzeug.exceptions import NotFound

import actdoc
import adsync
import webpage
import netscan
import docscan
import zayavki_link as zayavki
from portal import shell, slowlog, sso, version
from portal.security import CSP, same_origin

BASE = Path(__file__).resolve().parent
ROOT = BASE.parent


def _static_key():
    """Отпечаток файлов страницы (web/): меняется с любой правкой CSS/JS/разметки."""
    h = hashlib.sha1()
    for f in sorted((ROOT / "web").rglob("*")):
        if f.is_file():
            st = f.stat()
            h.update(("%s:%d:%d" % (f.relative_to(ROOT).as_posix(), st.st_size, int(st.st_mtime))).encode())
    return h.hexdigest()[:8]


# Своей версии у Athena нет — версия одна на весь портал (portal/version.py, файл VERSION).
# APP_BUILD — ключ сборки страницы: версия портала + отпечаток файлов. Идёт в ?v= у CSS/JS (кэш за NPM
# сбрасывается с любой правкой) и в /api/state: вкладка, открытая до перезапуска, видит «обновите страницу».
APP_BUILD = version.NUMBER + "-" + _static_key()


# ------------------------------------------------------------------ настройки

# подключение к общей базе портала со схемой asset — задаёт run.py (portal.config.Config.dsn("asset"))
DSN = os.environ.get("ASSET_DSN") or "dbname=it_portal options='-c search_path=asset'"
SESSION_DAYS = 30
COOKIE = "asset_it_session"   # прежняя сессия «Учёта» — больше не выдаётся, вход общий (portal.sso)

app = Flask(__name__, static_folder=None)

# Вход, пользователи ИТ, LDAP и учреждения — в портале: прежние адреса API отвечают «переехало».
MOVED_API = ("/api/login", "/api/logout", "/api/setup", "/api/staff", "/api/ldap", "/api/orgs")


@app.before_request
def portal_guard():
    if request.path.startswith(MOVED_API) and not (request.method == "GET" and request.path == "/api/orgs/access"):
        return jsonify({"error": "moved", "message": "Это теперь в портале IT-Portal (/admin)"}), 410
    # изменяющий запрос — только со страниц самого сайта (Origin/Referer); чужая страница его не подделает
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and not same_origin():
        return jsonify({"error": "csrf", "message": "Запрос отклонён: он пришёл не со страницы сайта. "
                                                    "Обновите страницу и повторите."}), 403
    # учреждение, где в карточке пользователя портала «только смотреть», — ничего не меняется (выбрать другое — можно)
    if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.path.startswith("/api/")             and request.path not in ("/api/org/select",):
        user = current_user()
        acc = (user or {}).get("orgAccess")
        if user and acc is not None:
            oid = current_org(user)
            if acc.get(oid) == "view":
                return jsonify({"error": "forbidden", "message": "В этом учреждении у вас только просмотр — работать "
                                                                 "здесь может тот, кому это открыто в карточке "
                                                                 "пользователя портала."}), 403


@app.after_request
def security_headers(resp):
    """Те же защитные заголовки, что у портала и «Заявок»: CSP не даёт выполнить чужой скрипт, nosniff — выдать
    файл за скрипт, X-Frame-Options — встроить страницы в чужой сайт."""
    h = resp.headers
    h.setdefault("X-Content-Type-Options", "nosniff")
    h.setdefault("X-Frame-Options", "SAMEORIGIN")
    h.setdefault("Referrer-Policy", "same-origin")
    if resp.mimetype == "text/html":
        h.setdefault("Content-Security-Policy", CSP)
    return resp


class _TimedCursor(psycopg.Cursor):
    """Запрос дольше порога — в журнал медленного портала (portal/slowlog.py)."""

    def execute(self, query, params=None, **kw):
        with slowlog.timed("asset", query if isinstance(query, (str, bytes)) else repr(query)):
            return super().execute(query, params, **kw)


def db():
    return psycopg.connect(DSN, row_factory=dict_row, cursor_factory=_TimedCursor)


# ------------------------------------------------------------------ пароли

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return "scrypt$" + salt.hex() + "$" + key.hex()


def check_password(password: str, stored: str) -> bool:
    try:
        algo, salt_hex, key_hex = (stored or "").split("$")
        if algo != "scrypt":
            return False
        key = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex),
                             n=2 ** 14, r=8, p=1, dklen=32)
        return secrets.compare_digest(key.hex(), key_hex)
    except Exception:
        return False


# ------------------------------------------------------------------ права

# Права роли — две части.
#
# 1. Таблица доступа (role.reg_access): у каждого раздела учёта, у IP-адресов,
#    накладных и у каждого справочника свой уровень — просмотр или редактирование
#    (справочник можно и закрыть вовсе). Редактирование раздела — это всё внутри
#    него: записи, категории, подкатегории, типы, характеристики, наборы, ремонт,
#    списание; у «Расходных материалов» — приход и выдача. Отдельных галочек на
#    это нет. Строки, не связанные с разделом, хранятся под ключами с «@»
#    (AREAS), из них выводятся коды «ip.edit», «models.view» и т. п. — проверки
#    по коду остаются простыми.
# 2. Галочки (PERMS) — закрытые страницы и то, что шире одного учреждения.
#
# Учёт (разделы, IP, накладные) видят все вошедшие; справочник «Шаблоны актов»
# по умолчанию закрыт, остальные справочники по умолчанию открыты на просмотр.
PERMS = [
    ("admin",           "Полный доступ и админ-панель"),
    ("staff.view",      "Пользователи ИТ и роли: просмотр"),
    ("staff.manage",    "Пользователи ИТ и роли: редактирование"),
    ("ad.view",         "Active Directory: просмотр настроек"),
    ("ad.sync",         "Active Directory: настройки и загрузка"),
    ("org.manage",      "Учреждения: создание, правка и перевод пользователей ИТ"),
    # --- все учреждения ---
    ("org.viewall",     "Все учреждения: просмотр — сводка и выбор учреждения в учёте"),
    ("org.editall",     "Все учреждения: редактирование учёта в любом учреждении"),
    # --- журнал удалений ---
    ("deletions.view",  "История удалений: просмотр"),
    ("deletions.manage", "История удалений: удаление записей журнала"),
]
PERM_CODES = [p[0] for p in PERMS]

# Строки таблицы доступа, кроме самих разделов: (ключ, код права, название, группа).
# Уровень «view» даёт код «<код>.view», «edit» — ещё и «<код>.edit».
AREAS = [
    ("@ip",          "ip",          "IP-адреса",              "ledger"),
    ("@docs",        "docs",        "Приходные накладные",    "ledger"),
    ("@transfers",   "transfers",   "Накладные по передаче",  "ledger"),
    ("@employees",   "employees",   "Сотрудники",             "dict"),
    ("@warehouses",  "warehouses",  "Склады",                 "dict"),
    ("@divisions",   "divisions",   "Подразделения",          "dict"),
    ("@departments", "departments", "Отделы",                 "dict"),
    ("@places",      "places",      "Место и план зданий",    "dict"),
    ("@models",      "models",      "Модели",                 "dict"),
    ("@acttpl",      "acttpl",      "Шаблоны актов",          "dict"),
]
# уровень, если в роли строки нет: учёт и справочники открыты на просмотр,
# шаблоны актов — закрыты, их выдают отдельно
AREA_DEFAULT = {"@acttpl": "none"}
AREA_CODES = [a[1] + s for a in AREAS for s in (".view", ".edit")]
ALL_CODES = PERM_CODES + AREA_CODES


def area_level(acc, key, group):
    """none | view | edit — уровень строки таблицы доступа; учёт не закрывается."""
    lvl = (acc or {}).get(key)
    if lvl not in ("none", "view", "edit"):
        lvl = AREA_DEFAULT.get(key, "view")
    if group == "ledger" and lvl == "none":
        lvl = "view"
    return lvl


# Составные права раскрываются в частные: «правка» включает «просмотр».
PERM_IMPLIES = {
    "staff.manage": ["staff.view"],
    "ad.sync":     ["ad.view"],
    "org.editall": ["org.viewall"],
    "deletions.manage": ["deletions.view"],
}

_DICT_EDIT = {"@employees": "edit", "@warehouses": "edit", "@divisions": "edit",
              "@departments": "edit", "@places": "edit"}
# (id, название, описание, галочки, уровень разделов, сортировка, прочие строки доступа)
SEED_ROLES = [
    ("role_admin", "Администратор", "Полный доступ ко всему", ["admin"], "edit", 0, {}),
    ("role_master", "Мастер", "Права как у «Сотрудника ИТ» + в списке мастеров при ремонте («TO DO»)",
     [], "edit", 1, dict(_DICT_EDIT, **{"@transfers": "edit"})),
    ("role_it", "Сотрудник ИТ", "Ведёт учёт, отправляет в ремонт",
     [], "edit", 2, dict(_DICT_EDIT, **{"@transfers": "edit"})),
    ("role_view", "Только просмотр", "Видит данные, ничего не меняет", [], "view", 3, {}),
]

SEED_REGISTRIES = [
    ("equipment", "ПК",                         "▣", "assets", 0),
    ("orgtech",   "Оргтехника",                 "⎙", "assets", 1),
    ("network",   "Сетевое оборудование",       "⇆", "assets", 2),
    ("server",    "Серверное оборудование",     "▦", "assets", 3),
    ("ipphone",   "IP-телефоны",                "☎", "assets", 4),
    ("supplies",  "Расходные материалы",        "❏", "supplies", 5),
    ("radio",     "Рации",                      "≈", "assets", 6),
]
# 30.11.2026: «ПК и сетевое оборудование» разделён — записи остались в «ПК» (id equipment),
# рядом — оргтехника, сетевое и серверное; права ролей на них — как были на прежнем разделе
SPLIT_FROM = "equipment"
SPLIT_NEW = ("orgtech", "network", "server")
# «На списание» — техника ждёт решения комиссии, месяцами; списанной её
# называть ещё нельзя, а в эксплуатации её уже нет.
DEF_STATUSES = ["В эксплуатации", "На складе", "В ремонте", "Готово к эксплуатации",
                "На списание", "Списано"]
DEF_LAYOUT = {"subs": True, "specs": True, "presets": True, "dash": True}
DEF_UNITS = ["шт", "компл", "уп", "л", "мл", "кг", "м"]


# ------------------------------------------------------------------ номера в учёте
# Номер бывает двух видов: номенклатурный — 7 цифр, общий для одинаковых единиц,
# и инвентарный — 10 цифр, свой у каждой. Единицы с номенклатурным номером
# различаем хвостом «/1», «/2»…: без хвоста сервер дописывает следующий за самым
# большим (дыры от удалённых не занимаем), свой хвост можно вписать и вручную.
NOM_LEN, INV_LEN = 7, 10

def inv_base(inv):
    """Номер без хвоста «/N»."""
    s = (inv or "").strip()
    i = s.rfind("/")
    if i > 0 and s[i + 1:].isdigit():
        s = s[:i]
    return s


def inv_problem(inv):
    """Почему номер не годится — или пустая строка, если всё в порядке.

    Разные промахи получают разные слова: так человеку сразу ясно, что править.
    """
    base = inv_base(inv)
    if not base:
        return ""
    if not base.isdigit():
        return "Номер состоит только из цифр: 7 — номенклатурный, 10 — инвентарный"
    n = len(base)
    if n < NOM_LEN:
        return "Неправильный номенклатурный номер: в нём 7 цифр, а здесь %d" % n
    if NOM_LEN < n < INV_LEN:
        return "Что вы хотели написать: номенклатурный (7 цифр) или инвентарный (10 цифр)?"
    if n > INV_LEN:
        return "Извините, такого инвентарного номера в вашей конторе нет: их 10 цифр, а здесь %d" % n
    return ""


def inv_tail(inv):
    """Хвост «/N» номера числом (нет хвоста — None)."""
    s = (inv or "").strip()
    i = s.rfind("/")
    return int(s[i + 1:]) if i > 0 and s[i + 1:].isdigit() else None


def next_inv(cur, org_id, inv, skip_id=None):
    """Номер единицы с номенклатурным номером — всегда с хвостом: 1888221/1, /2, /3…

    Без хвоста — следующий за самым большим уже выданным (удалили /3 из /1…/5 —
    новая получит /6, а не /3). Свой хвост («1888221/7») остаётся, если он свободен;
    занят — ошибка с подсказкой. Старый номер без хвоста считается «/1».
    Инвентарные (10 цифр) не трогаем. Считаем по всем разделам учреждения:
    номенклатура одна на всё предприятие.
    """
    base = inv_base(inv)
    if not (base.isdigit() and len(base) == NOM_LEN):
        return (inv or "").strip()
    cur.execute("""select i.inv from item i join registry r on r.id = i.registry_id
                    where r.org_id = %s and i.id is distinct from %s
                      and (i.inv = %s or i.inv like %s)""",
                (org_id, skip_id, base, base + "/%"))
    used = set()
    for row in cur.fetchall():
        t = inv_tail(row["inv"]) if row["inv"] != base else 1
        if t is not None:
            used.add(t)
    want = inv_tail(inv)
    if want is not None:
        if want < 1:
            raise ValueError("После «/» — номер единицы с 1: %s/1, %s/2…" % (base, base))
        if want in used:
            raise ValueError("Номер %s/%d уже есть в учреждении. Оставьте %s без «/цифры» — "
                             "номер выдастся сам: %s/%d" % (base, want, base, base, max(used) + 1))
        return "%s/%d" % (base, want)
    return "%s/%d" % (base, max(used, default=0) + 1)


def nom_tail_one(cur):
    """Один раз: единицы с номенклатурным номером без хвоста получают «/1» (как и новые), в истории — запись."""
    cur.execute("select value from setting where key = 'nom_tail_one'")
    if cur.fetchone():
        return
    cur.execute(r"""select i.id, i.inv from item i join registry r on r.id = i.registry_id
                     where i.inv ~ '^[0-9]{7}$'
                       and not exists (select 1 from item x join registry rx on rx.id = x.registry_id
                                        where rx.org_id = r.org_id and x.inv = i.inv || '/1')""")
    today = datetime.date.today().strftime("%d.%m.%Y")
    for r in cur.fetchall():
        cur.execute("update item set inv = %s where id = %s", (r["inv"] + "/1", r["id"]))
        cur.execute("insert into item_history (item_id, d, t, who) values (%s, %s, %s, %s)",
                    (r["id"], today, "Номер %s → %s/1: номенклатурные номера теперь всегда с «/1»" % (r["inv"], r["inv"]),
                     "портал"))
    cur.execute("insert into setting (key, value) values ('nom_tail_one', '1') on conflict (key) do nothing")


def perms_of(row) -> set:
    """Набор прав сотрудника: галочки роли плюс коды из таблицы доступа.

    admin открывает всё, составные раскрываются.
    """
    p = set(row.get("perms") or []) & set(PERM_CODES)
    if "admin" in p:
        return set(ALL_CODES)
    for code, more in PERM_IMPLIES.items():
        if code in p:
            p.update(more)
    acc = row.get("reg_access") or {}
    for key, code, _title, group in AREAS:
        lvl = area_level(acc, key, group)
        if lvl in ("view", "edit"):
            p.add(code + ".view")
        if lvl == "edit":
            p.add(code + ".edit")
    return p


def need_any(*codes):
    """Достаточно любого из прав — для страниц с отдельными «просмотр» и «правка»."""
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            user = current_user()
            if not user:
                return _unauth()
            if not any(c in user["perms"] for c in codes):
                return jsonify({"error": "forbidden", "need": codes[0]}), 403
            request.user = user
            return fn(*a, **kw)
        return wrapper
    return deco


_REG_ORG = {}


def reg_org_of(registry_id):
    """Учреждение раздела; кэш сбрасывается при изменении разделов."""
    if registry_id not in _REG_ORG:
        with db() as conn, conn.cursor() as cur:
            cur.execute("select org_id from registry where id = %s", (registry_id,))
            r = cur.fetchone()
            _REG_ORG[registry_id] = (r["org_id"] if r else None) or "org_main"
    return _REG_ORG[registry_id]


ORG_COOKIE = "asset_it_org"


def sees_all_orgs(user):
    """Кому видна сводка «Все учреждения»: тем, кому в карточке пользователя портала открыты все учреждения
    (или роль даёт это право — org.viewall / org.manage)."""
    p = user["perms"]
    acc = user.get("orgAccess")
    if acc is not None:
        with db() as conn, conn.cursor() as cur:
            cur.execute("select id from org")
            every = {r["id"] for r in cur.fetchall()}
        if every and every <= set(acc):
            return True
        return "org.viewall" in p or "org.manage" in p
    return "admin" in p or "org.viewall" in p or "org.manage" in p


def orgs_of(user):
    """Учреждения, доступные сотруднику.

    Обычный сотрудник обслуживает ровно одно — оно записано в его карточке.
    Администратору и тем, кому выдано «видеть все учреждения», видны все.
    """
    with db() as conn, conn.cursor() as cur:
        acc = user.get("orgAccess")
        if acc is not None and not ({"org.viewall", "org.manage"} & set(user["perms"])):
            # открытые в карточке пользователя портала (одни права на все разделы)
            cur.execute("select * from org where id = any(%s) order by sort, name", (list(acc),))
        elif sees_all_orgs(user):
            cur.execute("select * from org order by sort, name")
        else:
            cur.execute("""select o.* from org o
                             join staff s on s.org_id = o.id
                            where s.id = %s""", (user["id"],))
        return cur.fetchall()


def current_org(user, orgs=None):
    """Выбранное учреждение: из cookie, если оно доступно, иначе первое.

    Проверять обязательно: cookie подделывается тривиально, а от неё зависит,
    чьи данные человек увидит.
    """
    orgs = orgs if orgs is not None else orgs_of(user)
    ids = [o["id"] for o in orgs]
    # учреждение — общее для портала IT-Portal (portal/orgpref.py: выбрали в шапке любого раздела), иначе своё
    try:
        from portal import orgpref
        pref = orgpref.app_id(request, "asset")
    except ImportError:  # «Учёт» без портала
        pref = None
    if pref and pref in ids:
        return pref
    want = request.cookies.get(ORG_COOKIE)
    if want and want in ids:
        return want
    if user and user.get("org_id") in ids:  # основное учреждение человека
        return user["org_id"]
    return ids[0] if ids else None


def reg_access_of(row) -> dict:
    return dict(row.get("reg_access") or {})


def can(user, code: str) -> bool:
    return code in user["perms"]


def reg_base(registry_id: str) -> str:
    """Исходное имя раздела: «org_ff594d31_equipment» -> «equipment». Учреждение — «org_<код>» (с «_»),
    а в id самих разделов «_» не бывает (заводские и uid()), поэтому имя — последняя часть."""
    return (registry_id or "").rsplit("_", 1)[-1]


def reg_level(user, registry_id: str) -> str:
    """view | edit — уровень доступа к разделу; решает только роль.

    Разделы других учреждений заводятся с приставкой «<учреждение>_», поэтому
    уровень из роли ищем и по исходному имени раздела — роли общие на всю базу.
    Править чужое учреждение можно только с org.editall.
    """
    if "admin" in user["perms"]:
        acc = user.get("orgAccess")
        return "view" if acc is not None and acc.get(reg_org_of(registry_id)) == "view" else "edit"
    lvl = user["reg_access"].get(registry_id)
    if lvl is None:
        lvl = user["reg_access"].get(reg_base(registry_id), "none")
    # разделы учёта видят все: «нет доступа» здесь значит просмотр
    if lvl not in ("view", "edit"):
        lvl = "view"
    # учреждение раздела: в карточке пользователя портала «только смотреть» — просмотр; «работать» — по роли;
    # не указано (или без портала) — как раньше: своё учреждение по роли, чужое — только с org.editall
    ro = reg_org_of(registry_id)
    acc = user.get("orgAccess")
    if lvl == "edit" and acc is not None and ro in acc:
        return lvl if acc[ro] == "work" else "view"
    if lvl == "edit" and ro != (user.get("org_id") or ""):
        if "org.editall" not in user["perms"]:
            return "view"
    return lvl


# ------------------------------------------------------------------ сессии

def current_user():
    """Вошедший (по cookie единого входа портала) и его профиль в «Учёте»: роль, права, учреждение.
    None — не вошёл или «Athena» ему не открыт."""
    ident = sso.identity(request)
    if not ident or ident["must_change_password"]:  # сначала — свой пароль (портал сам отправит на его смену)
        return None
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            select st.id, st.full_name, st.position, st.login, st.is_master, st.active, st.role_id, st.org_id,
                   st.all_orgs, r.name as role_name, r.perms, r.reg_access
              from staff st
              left join role r on r.id = st.role_id
             where st.core_user_id = %s and st.active
        """, (ident["id"],))
        row = cur.fetchone()
    if not row:
        return None
    return {
        "id": row["id"], "name": ident["name"], "position": row["position"],
        "login": ident["login"], "isMaster": row["is_master"],
        "roleId": row["role_id"], "roleName": row["role_name"] or "",
        # учреждения и как в них работать — из карточки пользователя портала (одни права на все разделы)
        # общая роль «Руководитель» (портал): права администратора, но без настроек — пользователей ИТ и ролей,
        # подключения к AD/LDAP и учреждений (LEAD_DENY; LDAP-маршруты с «admin» — ещё и no_lead)
        "perms": perms_of(row) - (LEAD_DENY if _is_lead(ident) else set()), "reg_access": reg_access_of(row),
        "lead": _is_lead(ident), "orgAccess": sso.app_org_access(ident, "asset"),
        "org_id": row.get("org_id") or "",
        "portalAdmin": bool(ident["is_admin"]),
        # главный администратор портала: только он удаляет разделы «Athena» (/api/registries/delete)
        "owner": bool(ident.get("is_owner") and ident["is_admin"]),
        # ремонты ведутся в «TO DO» (portal/tasks): ссылка «Ремонты» ведёт туда, если раздел открыт
        "canTasks": bool(ident["is_admin"] or ident.get("is_lead") or ident.get("can_tasks")),
    }


def _unauth():
    """Не вошёл в портал — 401 (страница уведёт на вход); вошёл, но «Учёт» не открыт — 403."""
    ident = sso.identity(request)
    if ident and not ident["must_change_password"]:
        return jsonify({"error": "no_access", "message": "Приложение «Athena» вам не открыто — доступ выдаёт "
                                                          "администратор портала"}), 403
    return jsonify({"error": "not_authenticated"}), 401


def need_auth(fn):
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        user = current_user()
        if not user:
            return _unauth()
        request.user = user
        return fn(*a, **kw)
    return wrapper


def need_view_all(fn):
    """Сводки по всем учреждениям: администратор, начальник отдела, управляющий."""
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        user = current_user()
        if not user:
            return _unauth()
        if not sees_all_orgs(user):
            return jsonify({"error": "forbidden", "need": "org.viewall"}), 403
        request.user = user
        return fn(*a, **kw)
    return wrapper


LEAD_DENY = {"staff.view", "staff.manage", "ad.view", "ad.sync", "org.manage"}


def _is_lead(ident):
    return bool(ident.get("is_lead") and not ident.get("is_admin"))


def no_lead(fn):
    """Настройка (подключение LDAP) — руководителю закрыта, хоть у него и есть «admin»."""
    @functools.wraps(fn)
    def wrapper(*a, **kw):
        user = current_user()
        if user and user.get("lead"):
            return jsonify({"error": "forbidden", "message": "Настройки «Athena» руководителю закрыты"}), 403
        return fn(*a, **kw)
    return wrapper


def need_perm(code):
    def deco(fn):
        @functools.wraps(fn)
        def wrapper(*a, **kw):
            user = current_user()
            if not user:
                return _unauth()
            if code not in user["perms"]:
                return jsonify({"error": "forbidden", "need": code}), 403
            request.user = user
            return fn(*a, **kw)
        return wrapper
    return deco


# ------------------------------------------------------------------ первичное заполнение

# ручные данные резервного IP-адреса (миграция 031, колонка ip_reserved.data)
RES_FIELDS = ("name", "kind", "os", "host", "owner", "divisionId", "departmentId", "mac")


def apply_migrations():
    """Доводит схему до текущей при каждом запуске.

    Обновление на сервере обычно делают просто: распаковали файлы поверх старых
    и перезапустили. Если при этом забыть install.bat, новых таблиц в базе не
    появится и половина разделов сломается. Все миграции написаны идемпотентно
    (create ... if not exists, add column if not exists), поэтому прогнать их
    лишний раз ничего не стоит.
    """
    # своя схема в общей базе портала; на пустой — сначала исходная схема (раньше её ставил install.bat)
    with db() as conn:
        # схему — только если её нет: у своего пользователя «Учёта» (manage.py setup-roles) нет права создавать схемы
        if conn.execute("select to_regnamespace('asset') as n").fetchone()["n"] is None:
            conn.execute("create schema asset")
        if conn.execute("select to_regclass('staff') as t").fetchone()["t"] is None:
            conn.execute((BASE / "schema.sql").read_text(encoding="utf-8"))
            print("  «Athena»: таблицы созданы (schema.sql)")
    folder = BASE / "migrations"
    if not folder.exists():
        return
    for f in sorted(folder.glob("*.sql")):
        try:
            with db() as conn:
                conn.execute(f.read_text(encoding="utf-8"))
        except Exception as e:
            print("  миграция %s: %s" % (f.name, e))
    # одинаковые подразделения и отделы (разные кавычки, «.» в конце) — в одно; каждое учреждение отдельно,
    # чтобы сбой в одном не мешал остальным и запуску
    try:
        with db() as conn:
            orgs = [r["id"] for r in conn.execute("select id from org").fetchall()]
    except Exception as e:
        print("  объединение подразделений: %s" % e)
        orgs = []
    for oid in orgs:
        try:
            with db() as conn, conn.cursor() as cur:
                for line in adsync.dedupe(cur, oid):
                    print("  «Athena»: " + line)
        except Exception as e:
            print("  объединение подразделений (%s): %s" % (oid, e))


def seed():
    apply_migrations()
    with db() as conn, conn.cursor() as cur:
        # Учреждение должно существовать раньше разделов: без него заводские
        # разделы легли бы с пустым org_id и не попали бы ни в одну выборку.
        cur.execute("select id from org order by sort, name limit 1")
        row = cur.fetchone()
        if row:
            org_id = row["id"]
        else:
            org_id = "org_main"
            cur.execute("""insert into org (id, name, sort) values (%s, 'Основное', 0)
                           on conflict (id) do nothing""", (org_id,))

        for rid, name, descr, perms, level, sort, areas in SEED_ROLES:
            access = {r[0]: level for r in SEED_REGISTRIES} if level else {}
            access.update(areas)
            cur.execute("""
                insert into role (id, name, descr, perms, reg_access, builtin, sort)
                values (%s,%s,%s,%s,%s,true,%s)
                on conflict (id) do nothing
            """, (rid, name, descr, json.dumps(perms), json.dumps(access), sort))

        gone = deleted_regs(cur)        # удалённые главным администратором заводские разделы не возвращаем
        for rid, name, icon, kind, sort in SEED_REGISTRIES:
            if rid in gone:
                continue
            statuses = [] if kind == "supplies" else DEF_STATUSES
            cur.execute("""
                insert into registry (id, name, icon, kind, builtin, statuses, layout, sort, org_id)
                values (%s,%s,%s,%s,true,%s,%s,%s,%s)
                on conflict (id) do nothing
            """, (rid, name, icon, kind, json.dumps(statuses), json.dumps(DEF_LAYOUT), sort, org_id))

        cur.execute("""
            insert into setting (key, value) values ('units', %s)
            on conflict (key) do nothing
        """, (json.dumps(DEF_UNITS),))

        migrate_roles(cur)
        master_like_it(cur)
        split_roles(cur)
        nom_tail_one(cur)
        # разовые шаги обновления — каждый в своей точке сохранения: сбой одного (неожиданные данные на сервере)
        # не роняет запуск портала — шаг откатывается, ошибка в журнале, остальное работает как раньше
        for step in (split_equipment, equipment_is_pc, personal_roles):
            try:
                with conn.transaction():
                    step(cur)
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                print("  разовый шаг «%s» не выполнен — портал работает дальше, нужно разобраться" % step.__name__)

        # Вход и учётные записи — в портале (portal.sso): доступ в «Учёт» выдаёт администратор портала,
        # главному администратору — сам (portal.orgs.ensure_owner). Своего экрана первого запуска больше нет.


# ------------------------------------------------------------------ чтение состояния

# права до 02.10.2026: отдельные галочки на части раздела и на справочники
_LEGACY = {"ledger.edit", "registry.manage", "ip.manage", "docs.scan", "supply.receive",
           "supply.issue", "repair.send", "repair.close", "repair.assign", "item.writeoff",
           "dict.edit", "users.manage"}


def master_like_it(cur):
    """Один раз: роль «Мастер» получает те же права, что «Сотрудник ИТ» (отличие — только список мастеров
    при ремонте в «TO DO»). Дальше права ролей правят в «Роли и доступ» — повторно не перезаписываем."""
    cur.execute("select value from setting where key = 'master_like_it'")
    if cur.fetchone():
        return
    cur.execute("select perms, reg_access from role where id = 'role_it'")
    it = cur.fetchone()
    if it:
        cur.execute("""update role set perms = %s, reg_access = %s, descr = %s where id = 'role_master'""",
                    (json.dumps(it["perms"] or []), json.dumps(it["reg_access"] or {}),
                     "Права как у «Сотрудника ИТ» + в списке мастеров при ремонте («TO DO»)"))
        cur.execute("update staff set is_master = (role_id = 'role_master')")
    cur.execute("insert into setting (key, value) values ('master_like_it', '1') on conflict (key) do nothing")


REG_DELETED = "registry_deleted"


def deleted_regs(cur):
    """id разделов, удалённых главным администратором (/api/registries/delete): заводские не заводятся заново при
    запуске, а устаревшая вкладка не вернёт раздел, сохранив настройки (/api/cfg)."""
    cur.execute("select value from setting where key = %s", (REG_DELETED,))
    r = cur.fetchone()
    v = r["value"] if r else []
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = []
    return set(v) if isinstance(v, list) else set()


def split_equipment(cur):
    """Один раз (30.11.2026): раздел «ПК и сетевое оборудование» — на четыре: «ПК» (прежний раздел со всеми
    записями, справочниками и моделями), «Оргтехника», «Сетевое оборудование», «Серверное оборудование» —
    в каждом учреждении. Права ролей на новые разделы — как на прежний; порядок разделов — как в SEED_REGISTRIES."""
    cur.execute("select value from setting where key = 'equipment_split'")
    if cur.fetchone():
        return
    _REG_ORG.clear()
    seed = {rid: (name, icon, kind, sort) for rid, name, icon, kind, sort in SEED_REGISTRIES}
    cur.execute("select id, org_id, name from registry where id = %s or id like %s", (SPLIT_FROM, r"%\_" + SPLIT_FROM))
    for r in cur.fetchall():
        prefix = r["id"][:-len(SPLIT_FROM)]          # "" или "<учреждение>_"
        if r["name"] == "ПК и сетевое оборудование":
            cur.execute("update registry set name = %s where id = %s", (seed[SPLIT_FROM][0], r["id"]))
        for rid in SPLIT_NEW:
            name, icon, kind, sort = seed[rid]
            cur.execute("""insert into registry (id, name, icon, kind, builtin, statuses, layout, sort, org_id)
                           values (%s,%s,%s,%s,true,%s,%s,%s,%s) on conflict (id) do nothing""",
                        (prefix + rid, name, icon, kind, json.dumps(DEF_STATUSES), json.dumps(DEF_LAYOUT), sort, r["org_id"]))
        for rid, (name, icon, kind, sort) in seed.items():
            cur.execute("update registry set sort = %s where id = %s", (sort, prefix + rid))
    cur.execute("select id, descr, reg_access from role")
    for ro in cur.fetchall():
        acc = dict(ro["reg_access"] or {})
        for k, lvl in list(acc.items()):
            if k == SPLIT_FROM or k.endswith("_" + SPLIT_FROM):
                for rid in SPLIT_NEW:
                    acc.setdefault(k[:-len(SPLIT_FROM)] + rid, lvl)
        descr = (ro["descr"] or "").replace("ПК и сетевое оборудование", "ПК, оргтехника, сетевое и серверное оборудование")
        cur.execute("update role set reg_access = %s, descr = %s where id = %s", (json.dumps(acc), descr, ro["id"]))
    cur.execute("insert into setting (key, value) values ('equipment_split', '1') on conflict (key) do nothing")


# Права в «Athena» выдаются в карточке пользователя портала — у каждого свои (галочки по разделам), своих ролей
# внутри «Athena» больше нет. Технически это та же таблица role: у каждого пользователя своя строка role_u_<staff>,
# её и читают все проверки (reg_level, perms_of). «Администратор» (role_admin) — общая, для администратора портала.
PERSONAL = "role_u_"


def personal_role_id(staff_id):
    return PERSONAL + staff_id


def personal_role_name(full_name, staff_id):
    """Название строки прав — уникальное (role_name_key): тёзки (два «Мавлонов Д.А.» — старая и новая запись) не
    сталкиваются, поэтому с номером сотрудника ИТ."""
    return "Права: %s · %s" % ((full_name or "").strip() or "—", staff_id)


def personal_roles(cur):
    """Один раз (30.11.2026): каждому пользователю с общей ролью («Программист», «Мастер»…) — своя строка прав с
    теми же правами; дальше права правятся только в карточке пользователя портала."""
    cur.execute("select value from setting where key = 'personal_roles'")
    if cur.fetchone():
        return
    cur.execute(r"""select s.id, s.full_name, r.perms, r.reg_access from staff s join role r on r.id = s.role_id
                     where s.role_id <> 'role_admin' and s.role_id not like 'role\_u\_%'""")
    for st in cur.fetchall():
        rid = personal_role_id(st["id"])
        cur.execute("""insert into role (id, name, descr, perms, reg_access, builtin, sort)
                       values (%s, %s, 'Права из карточки пользователя портала', %s, %s, false, 100)
                       on conflict (id) do nothing""",
                    (rid, personal_role_name(st["full_name"], st["id"]), json.dumps(st["perms"] or []),
                     json.dumps(st["reg_access"] or {})))
        cur.execute("update staff set role_id = %s where id = %s", (rid, st["id"]))
    cur.execute("insert into setting (key, value) values ('personal_roles', '1') on conflict (key) do nothing")


def equipment_is_pc(cur):
    """Один раз (после V1.0.0): прежний раздел «ПК и сетевое оборудование» (id equipment и «<учреждение>_equipment»)
    называется «ПК» — с любым прежним написанием («…сетевые оборудование» и т. п.), даже если split_equipment
    уже прошёл и не узнал название. Записи, справочники и модели в нём не трогаются."""
    cur.execute("select value from setting where key = 'equipment_is_pc'")
    if cur.fetchone():
        return
    _REG_ORG.clear()
    cur.execute(r"""update registry set name = %s
                     where (id = %s or id like %s) and lower(name) like %s""",
                ("ПК", SPLIT_FROM, r"%\_" + SPLIT_FROM, "%сет%"))
    cur.execute("insert into setting (key, value) values ('equipment_is_pc', '1') on conflict (key) do nothing")


def split_roles(cur):
    """Один раз (27.11.2026): разделы учёта — у разных специалистов. Права — как у «Сотрудника ИТ», но:
    «Мастер» — правит «Рации», «ПК и сетевое оборудование» и «IP-телефоны» только смотрит;
    «Программист» — правит «ПК и сетевое оборудование», «IP-телефоны» и «Рации» только смотрит;
    «Связист» — правит «ПК и сетевое оборудование» и «IP-телефоны», «Рации» только смотрит.
    Дальше права ролей правят в «Роли и доступ» — повторно не перезаписываем."""
    cur.execute("select value from setting where key = 'roles_split'")
    if cur.fetchone():
        return
    cur.execute("select perms, reg_access from role where id = 'role_it'")
    it = cur.fetchone() or {}
    base = dict(it.get("reg_access") or {})
    for reg in ("equipment", "ipphone", "radio", "supplies"):
        base.setdefault(reg, "edit")
    base.update(_DICT_EDIT, **{"@transfers": "edit"})
    perms = json.dumps(it.get("perms") or [])
    roles = [
        ("role_master", "Мастер", "Рации: правит; ПК и сетевое оборудование, IP-телефоны — только смотрит. "
                                  "В списке мастеров при ремонте («TO DO»)", 1, {"equipment": "view", "ipphone": "view", "radio": "edit"}),
        ("role_prog", "Программист", "ПК и сетевое оборудование: правит; IP-телефоны и рации — только смотрит",
         2, {"equipment": "edit", "ipphone": "view", "radio": "view"}),
        ("role_svyaz", "Связист", "ПК и сетевое оборудование, IP-телефоны: правит; рации — только смотрит",
         3, {"equipment": "edit", "ipphone": "edit", "radio": "view"}),
    ]
    for rid, name, descr, sort, over in roles:
        acc = json.dumps(dict(base, **over))
        cur.execute("""insert into role (id, name, descr, perms, reg_access, builtin, sort) values (%s, %s, %s, %s, %s, false, %s)
                       on conflict (id) do update set reg_access = excluded.reg_access, descr = excluded.descr""",
                    (rid, name, descr, perms, acc, sort))
    cur.execute("update role set sort = 4 where id = 'role_it'")
    cur.execute("update role set sort = 5 where id = 'role_view'")
    cur.execute("insert into setting (key, value) values ('roles_split', '1') on conflict (key) do nothing")


def migrate_roles(cur):
    """Переводит роли на таблицу доступа — один раз, отметка в setting.perm_model.

    Что человек мог раньше, он может и после: ledger.edit становится правкой
    всех разделов, IP и накладных; ip.manage и docs.scan — правкой своих строк;
    приход и выдача материалов — правкой разделов материалов; users.manage —
    правкой справочников, dict.edit — ещё и моделей с шаблонами актов. Кто
    правил хоть один раздел, тот передавал технику — получает «Накладные по
    передаче». Галочка «разрешено редактирование» у сотрудника больше не
    действует: правку решает роль.
    """
    cur.execute("select value from setting where key = 'perm_model'")
    if cur.fetchone():
        return
    cur.execute("select id, kind from registry")
    regs = cur.fetchall()
    cur.execute("select id, perms, reg_access from role")
    for r in cur.fetchall():
        perms = set(r["perms"] or [])
        acc = dict(r["reg_access"] or {})
        if "ledger.edit" in perms:
            for g in regs:
                acc[g["id"]] = "edit"
            acc.update({"@ip": "edit", "@docs": "edit", "@transfers": "edit"})
        if perms & {"supply.receive", "supply.issue"}:
            for g in regs:
                if g["kind"] == "supplies":
                    acc[g["id"]] = "edit"
        if "ip.manage" in perms:
            acc["@ip"] = "edit"
        if "docs.scan" in perms:
            acc["@docs"] = "edit"
        if any(v == "edit" for k, v in acc.items() if not k.startswith("@")):
            acc.setdefault("@transfers", "edit")
        if perms & {"users.manage", "dict.edit"}:
            acc.update(_DICT_EDIT)
        if "dict.edit" in perms:
            acc.update({"@models": "edit", "@acttpl": "edit"})
        cur.execute("update role set perms = %s, reg_access = %s where id = %s",
                    (json.dumps(sorted(perms - _LEGACY)), json.dumps(acc), r["id"]))
    cur.execute("""insert into setting (key, value) values ('perm_model', '2')
                   on conflict (key) do nothing""")


def js_date(v):
    return v.isoformat() if isinstance(v, (datetime.date, datetime.datetime)) else (v or "")


def js_num(v):
    """Деньги из базы в JSON: numeric приезжает как Decimal, а его jsonify не умеет."""
    return None if v is None else float(v)


def to_num(v):
    """Деньги из браузера в базу: пустое поле — это «не указано», а не ноль."""
    if v is None or v == "":
        return None
    try:
        return round(float(str(v).replace(",", ".").replace(" ", "").replace(" ", "")), 2)
    except (TypeError, ValueError):
        return None


def load_state(user, org_id):
    """Собирает дерево данных одного учреждения.

    Чужие учреждения сюда не попадают вовсе — фильтр стоит в запросах, а не
    в интерфейсе, иначе данные уезжали бы в браузер и «прятались» бы только на вид.
    """
    allowed = None
    if "admin" not in user["perms"] and not sees_all_orgs(user):
        # считаем через reg_level: там же учитывается приставка учреждения
        allowed = "by-level"

    with db() as conn, conn.cursor() as cur:
        def rows(sql, args=()):
            cur.execute(sql, args)
            return cur.fetchall()

        def by_org(table, order=""):
            return rows("select * from " + table + " where org_id = %s " + order, (org_id,))

        regs = [r for r in by_org("registry", "order by sort, name")
                if allowed is None or reg_level(user, r["id"]) != "none"]
        reg_ids = [r["id"] for r in regs]

        registries = [{"id": r["id"], "name": r["name"], "icon": r["icon"], "kind": r["kind"],
                       "builtin": r["builtin"], "statuses": r["statuses"], "layout": r["layout"]}
                      for r in regs]

        def in_regs(table):
            if not reg_ids:
                return []
            return rows("select * from " + table + " where registry_id = any(%s)", (reg_ids,))

        categories = [{"id": r["id"], "name": r["name"], "registryId": r["registry_id"]}
                      for r in in_regs("category")]
        subcategories = [{"id": r["id"], "name": r["name"], "categoryId": r["category_id"] or "",
                          "registryId": r["registry_id"]} for r in in_regs("subcategory")]
        types = [{"id": r["id"], "name": r["name"], "categoryId": r["category_id"] or "",
                  "subcategoryId": r["subcategory_id"] or "", "registryId": r["registry_id"],
                  "hiddenSpecs": r["hidden_specs"] or [], "specDefaults": r.get("spec_defaults") or {}}
                 for r in in_regs("item_type")]
        # фото не тащим в состояние — оно отдаётся отдельным запросом по надобности
        models = [{"id": r["id"], "name": r["name"], "note": r["note"],
                   "registryId": r["registry_id"], "hasPhoto": bool(r["has_photo"]),
                   "scopes": []}
                  for r in (rows("""select id, name, note, registry_id, photo is not null as has_photo
                                      from model where registry_id = any(%s) order by name""", (reg_ids,))
                            if reg_ids else [])]
        # области применения: модель может годиться нескольким разделам,
        # категориям и подкатегориям сразу
        if models:
            by_model = {m["id"]: m for m in models}
            for r in rows("""select * from model_scope where model_id = any(%s)""",
                          ([m["id"] for m in models],)):
                m = by_model.get(r["model_id"])
                if m is not None:
                    m["scopes"].append({"id": r["id"], "registryId": r["registry_id"] or "",
                                        "categoryId": r["category_id"] or "",
                                        "subcategoryId": r["subcategory_id"] or ""})
        places = [{"id": r["id"], "name": r["name"], "note": r["note"],
                   "buildingId": r["building_id"] or "", "floorId": r["floor_id"] or "",
                   "x": r["x"], "y": r["y"], "w": r["w"], "h": r["h"]}
                  for r in by_org("place", "order by name")]
        # план зданий: здания учреждения и их этажи
        buildings = [{"id": r["id"], "parentId": r["parent_id"] or "", "divisionId": r["division_id"] or "",
                      "name": r["name"], "note": r["note"],
                      "x": r["x"], "y": r["y"], "w": r["w"], "h": r["h"],
                      "cols": r["cols"], "rows": r["rows"], "marks": r["marks"] or []}
                     for r in by_org("building", "order by name")]
        floors = [{"id": r["id"], "buildingId": r["building_id"], "name": r["name"],
                   "sort": r["sort"], "cols": r["cols"], "rows": r["rows"],
                   "marks": r["marks"] or []}
                  for r in rows("""select f.* from floor f join building b on b.id = f.building_id
                                    where b.org_id = %s order by f.sort, f.name""", (org_id,))]
        terr_marks = org_setting_get(cur, org_id, "plan_marks") or []
        plan_fs = _fs(org_setting_get(cur, org_id, "plan_fs"))
        net_names = (org_setting_get(cur, org_id, "netscan_names") or {}).get("names") or {}

        specs = [{"id": r["id"], "name": r["name"], "kind": r["kind"], "unit": r["unit"],
                  "options": r["options"], "req": r["req"], "uniq": r["uniq"], "opt": r["opt"],
                  "multi": r["multi"],
                  "reqStatuses": r["req_statuses"], "group": r["grp"], "poolId": r["pool_id"] or "",
                  "subcategoryId": r["subcategory_id"] or "", "typeId": r["type_id"] or ""}
                 for r in rows("""select s.* from spec s
                                   left join subcategory g on g.id = s.subcategory_id
                                   left join item_type t on t.id = s.type_id
                                  where coalesce(g.registry_id, t.registry_id) = any(%s)
                                  order by s.sort, s.name""",
                              (reg_ids or [""],))]

        presets = [{"id": r["id"], "name": r["name"], "specs": r["specs"],
                    "registryId": r["registry_id"] or ""}
                   for r in by_org("preset", "order by name")]

        persons = [{"id": r["id"], "name": r["name"], "position": r["position"],
                    "phone": r["phone"], "email": r["email"],
                    "fromAd": bool(r["ad_guid"]), "adGuid": r["ad_guid"] or "",
                    "company": r.get("company") or "", "empType": r.get("emp_type") or "",
                    "divisionId": r["division_id"] or "", "departmentId": r["department_id"] or "",
                    "placeId": r["place_id"] or ""}
                   for r in by_org("person", "order by name")]

        # сотрудники ИТ общие на всю базу, но в списке видно, кто где работает
        staff = [{"id": r["id"], "name": r["full_name"], "position": r["position"],
                  "login": r["login"] or "", "role": r["role_id"] or "",
                  "orgId": r["org_id"] or "",
                  "isMaster": r["is_master"], "active": r["active"],
                  "auth": r["auth"] or "local", "first": r["id"] == FIRST_STAFF}
                 for r in rows("select * from staff order by full_name")]

        roles = [{"id": r["id"], "name": r["name"], "descr": r["descr"], "perms": r["perms"],
                  "regAccess": r["reg_access"], "builtin": r["builtin"]}
                 for r in rows("select * from role order by sort, name")]

        warehouses = [{"id": r["id"], "code": r["code"], "name": r["name"], "note": r["note"],
                       "orgId": r["org_id"] or ""}
                      for r in by_org("warehouse", "order by code, name")]
        divisions = [{"id": r["id"], "name": r["name"], "aliases": r.get("aliases") or []}
                     for r in by_org("division", "order by name")]
        departments = [{"id": r["id"], "name": r["name"], "divisionId": r["division_id"] or ""}
                       for r in by_org("department", "order by name")]

        pools = [{"id": r["id"], "name": r["name"], "prefix": r["prefix"], "from": r["host_from"],
                  "to": r["host_to"], "note": r["note"], "registryId": r["registry_id"] or "",
                  "categoryId": r["category_id"] or ""} for r in by_org("ip_pool", "order by prefix")]
        # у резерва могут быть данные, заведённые вручную (виртуальные серверы
        # и прочее, чего нет в учёте оборудования) — они лежат в data
        reserved = [dict({k: (r["data"] or {}).get(k, "") for k in RES_FIELDS},
                         id=r["id"], ip=r["ip"], note=r["note"])
                    for r in by_org("ip_reserved", "order by ip")]

        # моделей у материала может быть несколько; `model` оставлен первой из
        # списка — на него смотрит всё, что писалось до этой правки
        supplies = [{"id": r["id"], "name": r["name"], "unit": r["unit"], "note": r["note"],
                     "models": (r["model_ids"] or ([r["model_id"]] if r["model_id"] else [])),
                     "model": r["model_id"] or "", "qty": 0}
                    for r in by_org("supply", "order by name")]
        receipts = [{"id": r["id"], "supplyId": r["supply_id"], "qty": r["qty"],
                     "sku": r["sku"] or "", "cost": js_num(r["cost"]),
                     "date": js_date(r["d"]), "note": r["note"]}
                    for r in rows("""select r.* from supply_receipt r
                                              join supply s on s.id = r.supply_id
                                             where s.org_id = %s
                                          order by r.d desc nulls last""", (org_id,))]
        issues = [{"id": r["id"], "supplyId": r["supply_id"], "userId": r["person_id"] or "",
                   "itemId": r["item_id"] or "",
                   "sku": r["sku"] or "", "cost": js_num(r["cost"]),
                   "qty": r["qty"], "date": js_date(r["d"]), "note": r["note"]}
                  for r in rows("""select i.* from supply_issue i
                                            join supply s on s.id = i.supply_id
                                           where s.org_id = %s
                                        order by i.d desc nulls last""", (org_id,))]
        # документальный склад: списания «по бумагам», на фактические остатки не влияют
        writeoffs = [{"id": r["id"], "supplyId": r["supply_id"], "sku": r["sku"] or "",
                      "cost": js_num(r["cost"]), "qty": r["qty"], "date": js_date(r["d"]),
                      "divisionId": r["division_id"] or "", "departmentId": r["department_id"] or "",
                      "warehouseId": r["warehouse_id"] or "",
                      "act": r["act"] or "", "actId": r["act_id"] or "",
                      "note": r["note"], "who": r["who"] or "",
                      "at": r["at"].isoformat() if r["at"] else ""}
                     for r in by_org("stock_writeoff", "order by d desc nulls last, at desc")]
        got = {}
        for rc in receipts:
            got[rc["supplyId"]] = got.get(rc["supplyId"], 0) + (rc["qty"] or 0)
        for m in supplies:
            m["qty"] = got.get(m["id"], 0)

        repairs = [{"id": r["id"], "itemId": r["item_id"] or "", "registryId": r["registry_id"] or "",
                    "inv": r["inv"], "typeName": r["type_name"], "masterId": r["master_id"] or "",
                    "masterName": r["master_name"], "from": js_date(r["from_date"]),
                    "to": js_date(r["to_date"]), "result": r["result"], "note": r["note"],
                    "doneNote": r["done_note"]}
                   for r in by_org("repair", "order by from_date desc nulls last")]

        notices = [{"id": r["id"], "at": r["at"].isoformat(), "type": r["type"],
                    "itemId": r["item_id"] or "", "registryId": r["registry_id"] or "",
                    "inv": r["inv"], "typeName": r["type_name"], "masterId": r["master_id"] or "",
                    "text": r["text"], "forStaffId": r["for_staff_id"] or "", "seen": r["seen"]}
                   for r in rows("""select * from notice where org_id = %s
                                        order by at desc limit 300""", (org_id,))]

        cur.execute("select value from setting where key = 'units'")
        u = cur.fetchone()
        units = u["value"] if u else DEF_UNITS

        hist = {}
        if reg_ids:
            for r in rows("""select h.item_id, h.d, h.t, h.who, h.transfer_id, h.at,
                                    (t.path <> '') as has_file
                               from item_history h
                               join item i on i.id = h.item_id
                               left join transfer t on t.id = h.transfer_id
                              where i.registry_id = any(%s) order by h.id""", (reg_ids,)):
                # ссылка на накладную — только у той передачи, где файл прикладывали
                hist.setdefault(r["item_id"], []).append(
                    {"d": r["d"], "t": r["t"], "who": r["who"] or "",
                     "at": r["at"].isoformat() if r["at"] else "",
                     "transferId": r["transfer_id"] if r["has_file"] else ""})

        items = []
        if reg_ids:
            for r in rows("select * from item where registry_id = any(%s) order by inv", (reg_ids,)):
                items.append({
                    "id": r["id"], "registryId": r["registry_id"], "inv": r["inv"],
                    "cost": js_num(r["cost"]), "receivedAt": js_date(r["received_at"]),
                    "warrantyUntil": js_date(r["warranty_until"]),
                    "type": r["type_id"] or "", "status": r["status"],
                    "owner": r["owner_id"] or "", "division": r["division_id"] or "",
                    "department": r["department_id"] or "", "notes": r["notes"],
                    "specs": r["specs"], "specsNone": r["specs_none"],
                    "specSlots": r["spec_slots"] or {},
                    "warehouse": r["warehouse_id"] or "",
                    "transferred": bool(r["transferred_at"]),
                    "model": r["model_id"] or "", "holder": r["holder"] or "person",
                    "place": r["place_id"] or "", "parent": r["parent_id"] or "",
                    "hideAttached": bool(r["hide_attached"]),
                    "masterId": r["master_id"] or "", "statusDate": js_date(r["status_date"]),
                    "statusNote": r["status_note"], "history": hist.get(r["id"], []),
                    "updatedBy": r["updated_by_name"] or "",
                    "updatedAt": r["updated_at"].isoformat() if r["updated_at"] else "",
                })

        net_status = {
            r["ip"]: {"alive": r["alive"], "method": r["method"],
                      "hostName": r["host_name"] or "",
                      "vendor": r["vendor"] or "", "mac": r["mac"] or "",
                      "lastSeen": r["last_seen"].isoformat() if r["last_seen"] else "",
                      "lastCheck": r["last_check"].isoformat() if r["last_check"] else ""}
            for r in by_org("ip_status")}

    cfg = {
        "registries": registries, "categories": categories, "subcategories": subcategories,
        "types": types, "specs": specs, "presets": presets, "users": persons,
        "staff": staff, "roles": roles, "divisions": divisions, "departments": departments,
        "ipPools": pools, "ipReserved": reserved, "supplies": supplies, "receipts": receipts,
        "issues": issues, "writeoffs": writeoffs, "repairs": repairs, "notices": notices, "units": units,
        "netStatus": net_status, "netNames": net_names, "warehouses": warehouses,
        "models": models, "places": places, "buildings": buildings, "floors": floors,
        "terrMarks": terr_marks, "planFs": plan_fs,
    }

    me = dict(user)
    me["perms"] = sorted(user["perms"])
    me["seesAllOrgs"] = sees_all_orgs(user)
    return {"cfg": cfg, "items": items, "me": me, "build": APP_BUILD,
            "permList": [{"code": c, "title": t} for c, t in PERMS],
            "areaList": [{"key": k, "title": t, "group": g,
                          "def": area_level({}, k, g)} for k, _c, t, g in AREAS]}


# ------------------------------------------------------------------ запись состояния

def _sync_table(cur, table, key_cols, rows_in, scope=None, known=None):
    """Приводит таблицу к присланному списку: upsert всех и удаление лишних.

    scope — («условие sql», [аргументы]): удаление ограничивается этим подмножеством,
    чтобы пользователь с доступом к части разделов не стёр чужие строки.
    known — id, которые клиент видел, когда загружал данные (cfg._known): удаляется только то, что он
    видел и убрал. Строки, которые завёл кто-то другой после его загрузки, он не знает — и не стирает
    (раньше устаревшая вкладка удаляла чужие новые типы и модели, у записей они обнулялись).
    """
    ids = [r["id"] for r in rows_in]
    cols = list(key_cols.keys())
    for r in rows_in:
        values = [r["id"]] + [key_cols[c](r) for c in cols]
        placeholders = ", ".join(["%s"] * (len(cols) + 1))
        updates = ", ".join([c + " = excluded." + c for c in cols])
        cur.execute(
            "insert into " + table + " (id, " + ", ".join(cols) + ") values (" + placeholders + ")"
            " on conflict (id) do update set " + updates,
            values)
    where, args = "true", []
    if scope:
        where, args = scope[0], list(scope[1])
    if known is not None:
        gone = [k for k in known if k not in set(ids)]
        if gone:
            cur.execute("delete from " + table + " where " + where + " and id = any(%s)", args + [gone])
        return
    if ids:
        cur.execute("delete from " + table + " where " + where + " and id <> all(%s)", args + [ids])
    else:
        cur.execute("delete from " + table + " where " + where, args)


def _own_rows(cur, table, rows, allowed):
    """Строки, которые можно писать: раздел строки разрешён на правку, и если
    строка уже есть в базе — её прежний раздел тоже (иначе её можно было бы
    «перетащить» из чужого раздела в свой)."""
    ids = [r.get("id") for r in rows if r.get("id")]
    was = {}
    if ids:
        cur.execute("select id, registry_id from " + table + " where id = any(%s)", (ids,))
        was = {x["id"]: x["registry_id"] for x in cur.fetchall()}
    return [r for r in rows
            if (r.get("registryId") or "") in allowed
            and (r.get("id") not in was or (was[r.get("id")] or "") in allowed)]


def _cell(v, least=0):
    """Координата или размер на схеме плана, в точках: целое не меньше least."""
    try:
        return max(least, int(v))
    except (TypeError, ValueError):
        return least


def _marks(v):
    """Надписи на плане (коридор, дорога): [{id, text, x, y, w, h}], без пустых."""
    out = []
    for m in v if isinstance(v, list) else []:
        if isinstance(m, dict) and str(m.get("text") or "").strip():
            out.append({"id": str(m.get("id") or ""), "text": str(m["text"]).strip()[:200],
                        "x": _cell(m.get("x")), "y": _cell(m.get("y")),
                        "w": _cell(m.get("w"), 1), "h": _cell(m.get("h"), 1)})
    return out


def _fs(v):
    """Размер шрифта надписей на плане — один на всё учреждение, px: 0 — обычный, иначе 8 … 72."""
    try:
        v = int(v or 0)
    except (TypeError, ValueError):
        return 0
    return min(max(v, 8), 72) if v > 0 else 0


def _bld_order(rows):
    """Здания плана в порядке «родитель раньше детей» — иначе вставка ребёнка
    упрётся во внешний ключ. Родитель — только из того же списка (то есть своего
    учреждения), не сам и без петель; иначе здание встаёт на верхнюю территорию."""
    by = {r.get("id"): r for r in rows if r.get("id")}

    def parent(r):
        p = r.get("parentId") or None
        seen = {r.get("id")}
        q = p
        while q:
            if q in seen or q not in by:
                return None
            seen.add(q)
            q = by[q].get("parentId") or None
        return p

    out, done = [], set()

    def put(r):
        if r["id"] in done:
            return
        r = dict(r, _parent=parent(r))
        if r["_parent"]:
            put(by[r["_parent"]])
        done.add(r["id"])
        out.append(r)

    for r in by.values():
        put(r)
    return out


def save_cfg(cfg, user, org_id):
    """Сохраняет справочники одного учреждения.

    Порядок важен: сначала то, на что ссылаются остальные. И ещё важнее область
    удаления: sync_table стирает всё, чего нет в присланном списке, а клиент
    присылает только своё учреждение — без scope он снёс бы справочники соседнего.
    """
    g = lambda r, k, d="": r.get(k, d)
    org = lambda r: org_id
    in_org = ("org_id = %s", [org_id])
    # что клиент видел при загрузке: удалять можно только из этого (см. sync_table). Старая страница
    # без _known ничего не удаляет — лучше не удалить, чем стереть чужое.
    known = {str(x) for x in cfg.get("_known") or [] if x} if isinstance(cfg.get("_known"), list) else set()
    sync_table = functools.partial(_sync_table, known=known)

    # Удалить сотрудника можно, только когда в «Mercury» с него сняты полномочия.
    # Проверяем до транзакции: «Заявки» отвечают по сети, держать на этом базу незачем.
    if "users" in cfg and can(user, "employees.edit"):
        keep_ids = [g(r, "id") for r in cfg["users"] if g(r, "id")]
        with db() as conn, conn.cursor() as cur:
            cur.execute("select id, name, email, ad_guid from person where org_id = %s and id <> all(%s) "
                        "and id = any(%s)", (org_id, keep_ids or [""], list(known)))
            gone = cur.fetchall()
        for p in gone:
            try:
                why = zayavki.delete_block(p)
            except zayavki.Error as e:
                raise ValueError("Сотрудник «%s» не удалён: не удалось проверить его полномочия "
                                 "в «Mercury» — %s." % (p["name"], e))
            if why:
                raise ValueError(why)

    with db() as conn, conn.cursor() as cur:
        # что принадлежит этому учреждению: нужно, чтобы ограничить удаление
        cur.execute("select id, kind from registry where org_id = %s", (org_id,))
        reg_rows = cur.fetchall()
        my_regs = [r["id"] for r in reg_rows] or [""]
        # Правка раздела — это всё внутри него, поэтому дерево справочников
        # пишется по разделам: только те, что открыты на правку.
        edit_regs = [r["id"] for r in reg_rows if reg_level(user, r["id"]) == "edit"]
        full = bool(reg_rows) and len(edit_regs) == len(reg_rows)
        # приход и выдача материалов — правка раздела «Расходные материалы»
        sup_edit = any(r["kind"] == "supplies" and r["id"] in edit_regs for r in reg_rows)
        cur.execute("select id from supply where org_id = %s", (org_id,))
        my_supplies = [r["id"] for r in cur.fetchall()] or [""]
        in_regs = ("registry_id = any(%s)", [my_regs])
        in_supplies = ("supply_id = any(%s)", [my_supplies])
        # --- разделы учёта ---
        # настройки самих разделов — только у администратора (руководителю — нет: это настройка «Учёта»)
        if "registries" in cfg and can(user, "admin") and not user.get("lead"):
            _REG_ORG.clear()
            gone = deleted_regs(cur)
            if gone:
                cfg["registries"] = [r for r in cfg["registries"] if not (isinstance(r, dict) and r.get("id") in gone)]
            sync_table(cur, "registry", {
                "name": lambda r: g(r, "name"), "icon": lambda r: g(r, "icon", "\u25a3"),
                "kind": lambda r: g(r, "kind", "assets"), "builtin": lambda r: bool(g(r, "builtin", False)),
                "statuses": lambda r: json.dumps(g(r, "statuses", [])),
                "layout": lambda r: json.dumps(g(r, "layout", DEF_LAYOUT)),
                "org_id": org,
            }, cfg["registries"], scope=in_org)

        if "warehouses" in cfg and can(user, "warehouses.edit"):
            # Администратор может отдать склад другому учреждению — тогда техника,
            # переданная на этот склад, появится в учёте того учреждения. Остальным
            # склад всегда принадлежит текущему.
            cur.execute("select id from org")
            all_orgs = {r["id"] for r in cur.fetchall()}

            def wh_org(r):
                want = (g(r, "orgId") or "").strip()
                return want if (can(user, "admin") and want in all_orgs) else org_id
            for r in cfg["warehouses"]:
                if wh_org(r) != org_id:
                    cur.execute("""select count(*) as n from item i join registry g on g.id = i.registry_id
                                    where i.warehouse_id = %s and g.org_id = %s""", (r.get("id"), org_id))
                    if cur.fetchone()["n"]:
                        raise ValueError("На складе «%s» числится техника этого учреждения — "
                                         "сначала передайте её, потом меняйте учреждение склада"
                                         % (g(r, "code") or g(r, "name")))
            sync_table(cur, "warehouse", {
                "code": lambda r: g(r, "code"), "name": lambda r: g(r, "name"),
                "note": lambda r: g(r, "note"), "org_id": wh_org},
                cfg["warehouses"], scope=in_org)

        # --- модели: справочник, его заполняет тот, кому выдано models.edit ---
        # фото через sync не ходит: оно грузится отдельным запросом, а upsert
        # по имени/примечанию его не трогает
        if "models" in cfg and can(user, "models.edit"):
            sync_table(cur, "model", {
                "name": lambda r: g(r, "name"), "note": lambda r: g(r, "note"),
                "registry_id": lambda r: g(r, "registryId") or None},
                cfg["models"], scope=in_regs)
            # области переписываем целиком по каждой присланной модели: строк
            # мало, а сводить их по одной сложнее, чем перезалить
            for m in cfg["models"]:
                mid = g(m, "id")
                if not mid:
                    continue
                cur.execute("delete from model_scope where model_id = %s", (mid,))
                for sc in (m.get("scopes") or []):
                    reg = g(sc, "registryId") or None
                    if not reg:
                        continue
                    cur.execute("""insert into model_scope (id, model_id, registry_id,
                                                            category_id, subcategory_id)
                                   values (%s,%s,%s,%s,%s)""",
                                (g(sc, "id") or ("ms" + secrets.token_hex(6)), mid, reg,
                                 g(sc, "categoryId") or None, g(sc, "subcategoryId") or None))

        # --- план зданий: здания и этажи раньше мест, места ссылаются на этаж ---
        # Правит его тот же, кто правит справочник мест.
        if can(user, "places.edit"):
            if "buildings" in cfg:
                blds = _bld_order(cfg["buildings"])
                # подразделения пишутся позже: здесь — только уже заведённые свои
                cur.execute("select id from division where org_id = %s", (org_id,))
                my_divs = {r["id"] for r in cur.fetchall()}
                sync_table(cur, "building", {
                    "parent_id": lambda r: r["_parent"],
                    "division_id": lambda r: g(r, "divisionId") if g(r, "divisionId") in my_divs else None,
                    "name": lambda r: g(r, "name"), "note": lambda r: g(r, "note"),
                    "x": lambda r: _cell(g(r, "x", 0)), "y": lambda r: _cell(g(r, "y", 0)),
                    "w": lambda r: _cell(g(r, "w", 160), 1), "h": lambda r: _cell(g(r, "h", 120), 1),
                    "cols": lambda r: min(_cell(g(r, "cols", 960), 200), 6000),
                    "rows": lambda r: min(_cell(g(r, "rows", 560), 120), 4000),
                    "marks": lambda r: json.dumps(_marks(g(r, "marks", [])), ensure_ascii=False),
                    "org_id": org}, blds, scope=in_org)
            if "floors" in cfg:
                cur.execute("select id from building where org_id = %s", (org_id,))
                my_bld = {r["id"] for r in cur.fetchall()}
                # этаж чужого здания не пишем: иначе его можно было бы «перевесить» к себе
                fl = [r for r in cfg["floors"] if g(r, "buildingId") in my_bld]
                sync_table(cur, "floor", {
                    "building_id": lambda r: g(r, "buildingId"), "name": lambda r: g(r, "name"),
                    "sort": lambda r: int(g(r, "sort", 0) or 0),
                    "cols": lambda r: min(_cell(g(r, "cols", 960), 200), 6000),
                    "rows": lambda r: min(_cell(g(r, "rows", 560), 120), 4000),
                    "marks": lambda r: json.dumps(_marks(g(r, "marks", [])), ensure_ascii=False)},
                    fl, scope=("building_id in (select id from building where org_id = %s)", [org_id]))
            if "terrMarks" in cfg:
                org_setting_set(cur, org_id, "plan_marks", _marks(cfg["terrMarks"]))
            if "planFs" in cfg:
                org_setting_set(cur, org_id, "plan_fs", _fs(cfg["planFs"]))

        # Ссылка на подразделение / отдел — только на существующий. Удалили подразделение в этом же сохранении,
        # а отделы, люди, списания со ссылкой на него пришли в том же cfg — пишем пусто, а не роняем сохранение
        # на внешнем ключе (раньше: «Сервер недоступен» при удалении подразделения с отделами).
        alive = {}

        def live(table, v):
            if not v:
                return None
            if table not in alive:
                cur.execute("select id from " + table)
                alive[table] = {r["id"] for r in cur.fetchall()}
            return v if v in alive[table] else None

        # --- подразделения, отделы и места раньше людей ---
        for name, table in (("divisions", "division"), ("departments", "department"),
                            ("places", "place")):
            if name in cfg and can(user, name + ".edit"):
                # примечание есть только у мест, подразделение — только у отделов
                cols = {"name": lambda r: g(r, "name"), "org_id": org}
                if table == "place":
                    cols["note"] = lambda r: g(r, "note")
                    # здание и этаж — только свои: чужой id обнуляем, а не пишем.
                    # Этаж задаёт здание: место не может стоять на этаже чужого корпуса.
                    cur.execute("select id from building where org_id = %s", (org_id,))
                    my_blds = {r["id"] for r in cur.fetchall()}
                    cur.execute("""select f.id, f.building_id from floor f join building b on b.id = f.building_id
                                    where b.org_id = %s""", (org_id,))
                    my_floors = {r["id"]: r["building_id"] for r in cur.fetchall()}
                    cols["building_id"] = lambda r: (my_floors.get(g(r, "floorId"))
                                                     or (g(r, "buildingId") if g(r, "buildingId") in my_blds else None))
                    cols["floor_id"] = lambda r: g(r, "floorId") if g(r, "floorId") in my_floors else None
                    cols["x"] = lambda r: _cell(g(r, "x", 0))
                    cols["y"] = lambda r: _cell(g(r, "y", 0))
                    cols["w"] = lambda r: _cell(g(r, "w", 0))
                    cols["h"] = lambda r: _cell(g(r, "h", 0))
                if table == "department":
                    cols["division_id"] = lambda r: live("division", g(r, "divisionId"))
                sync_table(cur, table, cols, cfg[name], scope=in_org)
                alive.pop(table, None)

        if "users" in cfg and can(user, "employees.edit"):
            # кабинет — только место своего учреждения
            cur.execute("select id from place where org_id = %s", (org_id,))
            my_places = {r["id"] for r in cur.fetchall()}
            sync_table(cur, "person", {
                "name": lambda r: g(r, "name"), "position": lambda r: g(r, "position"),
                "division_id": lambda r: live("division", g(r, "divisionId")),
                "department_id": lambda r: live("department", g(r, "departmentId")),
                "phone": lambda r: g(r, "phone"), "email": lambda r: g(r, "email"),
                "place_id": lambda r: g(r, "placeId") if g(r, "placeId") in my_places else None,
                "org_id": org},
                cfg["users"], scope=in_org)

        # --- дерево справочников раздела: только разделы, открытые на правку ---
        if edit_regs:
            in_edit = ("registry_id = any(%s)", [edit_regs])
            for name, table, cols in (
                ("categories", "category", {
                    "name": lambda r: g(r, "name"),
                    "registry_id": lambda r: g(r, "registryId") or None}),
                ("subcategories", "subcategory", {
                    "name": lambda r: g(r, "name"),
                    "category_id": lambda r: g(r, "categoryId") or None,
                    "registry_id": lambda r: g(r, "registryId") or None}),
                ("types", "item_type", {
                    "name": lambda r: g(r, "name"),
                    "category_id": lambda r: g(r, "categoryId") or None,
                    "subcategory_id": lambda r: g(r, "subcategoryId") or None,
                    "hidden_specs": lambda r: json.dumps(g(r, "hiddenSpecs", [])),
                    "registry_id": lambda r: g(r, "registryId") or None}),

                ("specs", "spec", {
                    "name": lambda r: g(r, "name"), "kind": lambda r: g(r, "kind", "text"),
                    "unit": lambda r: g(r, "unit"), "options": lambda r: json.dumps(g(r, "options", [])),
                    "req": lambda r: bool(g(r, "req", False)), "uniq": lambda r: bool(g(r, "uniq", False)),
                    "opt": lambda r: bool(g(r, "opt", False)),
                    "multi": lambda r: bool(g(r, "multi", False)),
                    "req_statuses": lambda r: json.dumps(g(r, "reqStatuses", [])),
                    "grp": lambda r: g(r, "group"), "pool_id": lambda r: g(r, "poolId") or None,
                    "subcategory_id": lambda r: g(r, "subcategoryId") or None,
                    "type_id": lambda r: g(r, "typeId") or None,
                    # порядок задают стрелками: номер строки в присланном списке
                    "sort": lambda r: int(r.get("_sort") or 0)}),
                ("presets", "preset", {
                    "name": lambda r: g(r, "name"), "org_id": org,
                    "registry_id": lambda r: g(r, "registryId") or None,
                    "specs": lambda r: json.dumps(g(r, "specs", []))}),
            ):
                if name not in cfg:
                    continue
                rows_in = cfg[name]
                if table == "spec":
                    for i, r in enumerate(rows_in):
                        if isinstance(r, dict):
                            r["_sort"] = i + 1
                if table == "preset":
                    # набор без раздела общий на учреждение — его правит тот,
                    # кому открыты на правку все разделы
                    if full:
                        scope = in_org
                    else:
                        scope = ("org_id = %s and registry_id = any(%s)", [org_id, edit_regs])
                        rows_in = _own_rows(cur, table, rows_in, edit_regs)
                elif table == "spec":
                    # характеристики висят не на разделе, а на подкатегории или типе;
                    # подкатегории и типы к этому месту уже записаны
                    cur.execute("""select id, registry_id from subcategory where registry_id = any(%s)
                                   union all
                                   select id, registry_id from item_type where registry_id = any(%s)""",
                                (my_regs, my_regs))
                    owner = {x["id"]: x["registry_id"] for x in cur.fetchall()}
                    cur.execute("""select s.id from spec s
                                     left join subcategory g on g.id = s.subcategory_id
                                     left join item_type t on t.id = s.type_id
                                    where coalesce(g.registry_id, t.registry_id) <> all(%s)""",
                                (edit_regs,))
                    locked = {x["id"] for x in cur.fetchall()}
                    rows_in = [r for r in rows_in if r.get("id") not in locked and
                               owner.get(g(r, "subcategoryId") or g(r, "typeId")) in edit_regs]
                    scope = ("""(subcategory_id in (select id from subcategory
                                                     where registry_id = any(%s))
                                 or type_id in (select id from item_type
                                                 where registry_id = any(%s)))""",
                             [edit_regs, edit_regs])
                else:
                    rows_in = _own_rows(cur, table, rows_in, edit_regs)
                    scope = in_edit
                sync_table(cur, table, cols, rows_in, scope=scope)

        # --- IP ---
        if "ipPools" in cfg and can(user, "ip.edit"):
            sync_table(cur, "ip_pool", {
                "name": lambda r: g(r, "name"), "prefix": lambda r: g(r, "prefix"),
                "host_from": lambda r: int(g(r, "from", 1) or 1),
                "host_to": lambda r: int(g(r, "to", 254) or 254),
                "note": lambda r: g(r, "note"),
                "registry_id": lambda r: g(r, "registryId") or None,
                "category_id": lambda r: g(r, "categoryId") or None,
                "org_id": org}, cfg["ipPools"], scope=in_org)
        if "ipReserved" in cfg and can(user, "ip.edit"):
            sync_table(cur, "ip_reserved", {
                "ip": lambda r: g(r, "ip"), "note": lambda r: g(r, "note"),
                "data": lambda r: json.dumps({k: str(g(r, k) or "") for k in RES_FIELDS},
                                             ensure_ascii=False),
                "org_id": org}, cfg["ipReserved"], scope=in_org)

        # --- расходные материалы: справочник, приходы, выдачи ---
        if "supplies" in cfg and sup_edit:
            if not can(user, "admin"):
                cur.execute("select value from setting where key = 'units'")
                u = cur.fetchone()
                known = {x.lower() for x in (u["value"] if u else DEF_UNITS)}
                for r in cfg["supplies"]:
                    un = (r.get("unit") or "").strip()
                    if un and un.lower() not in known:
                        raise ValueError("Единицы «%s» нет в списке. Новую единицу "
                                         "измерения может добавить только администратор" % un)
            sync_table(cur, "supply", {
                "name": lambda r: g(r, "name"), "unit": lambda r: g(r, "unit", "\u0448\u0442"),
                "note": lambda r: g(r, "note"),
                "model_ids": lambda r: json.dumps([x for x in g(r, "models", []) if x]),
                # первая модель дублируется в model_id: так прежние запросы,
                # которые читают одну модель материала, продолжают работать
                "model_id": lambda r: ([x for x in g(r, "models", []) if x] or [None])[0],
                "org_id": org},
                cfg["supplies"], scope=in_org)
        if "receipts" in cfg and sup_edit:
            sync_table(cur, "supply_receipt", {
                "supply_id": lambda r: g(r, "supplyId"), "qty": lambda r: int(g(r, "qty", 0) or 0),
                "sku": lambda r: g(r, "sku"), "cost": lambda r: to_num(r.get("cost")),
                "d": lambda r: g(r, "date") or None, "note": lambda r: g(r, "note")},
                cfg["receipts"], scope=in_supplies)
        if "issues" in cfg and sup_edit:
            sync_table(cur, "supply_issue", {
                "supply_id": lambda r: g(r, "supplyId"),
                "person_id": lambda r: g(r, "userId") or None,
                "item_id": lambda r: g(r, "itemId") or None,
                "qty": lambda r: int(g(r, "qty", 1) or 1),
                "sku": lambda r: g(r, "sku"), "cost": lambda r: to_num(r.get("cost")),
                "d": lambda r: g(r, "date") or None, "note": lambda r: g(r, "note")},
                cfg["issues"], scope=in_supplies)
        if "writeoffs" in cfg and sup_edit:
            # документальные списания: тот же приём, что и у выдачи, но отдельной таблицей —
            # «Таблица склада» ведёт свой счёт и фактических остатков не трогает
            sync_table(cur, "stock_writeoff", {
                "supply_id": lambda r: g(r, "supplyId"),
                "sku": lambda r: g(r, "sku"), "cost": lambda r: to_num(r.get("cost")),
                "qty": lambda r: int(g(r, "qty", 0) or 0),
                "division_id": lambda r: live("division", g(r, "divisionId")),
                "department_id": lambda r: live("department", g(r, "departmentId")),
                "warehouse_id": lambda r: g(r, "warehouseId") or None,
                "act": lambda r: g(r, "act"), "act_id": lambda r: g(r, "actId"),
                "d": lambda r: g(r, "date") or None, "note": lambda r: g(r, "note"),
                "who": lambda r: g(r, "who"), "org_id": org},
                cfg["writeoffs"], scope=in_org)

        # --- ремонты и уведомления пишет всякий, кто может менять статус ---
        if "repairs" in cfg:
            sync_table(cur, "repair", {
                "item_id": lambda r: g(r, "itemId") or None,
                "registry_id": lambda r: g(r, "registryId") or None,
                "inv": lambda r: g(r, "inv"), "type_name": lambda r: g(r, "typeName"),
                "master_id": lambda r: g(r, "masterId") or None,
                "master_name": lambda r: g(r, "masterName"),
                "from_date": lambda r: g(r, "from") or None,
                "to_date": lambda r: g(r, "to") or None,
                "result": lambda r: g(r, "result"), "note": lambda r: g(r, "note"),
                "done_note": lambda r: g(r, "doneNote"), "org_id": org},
                cfg["repairs"], scope=in_org)

        if "notices" in cfg:
            sync_table(cur, "notice", {
                "type": lambda r: g(r, "type"), "item_id": lambda r: g(r, "itemId") or None,
                "registry_id": lambda r: g(r, "registryId") or None, "inv": lambda r: g(r, "inv"),
                "type_name": lambda r: g(r, "typeName"),
                "master_id": lambda r: g(r, "masterId") or None, "text": lambda r: g(r, "text"),
                "for_staff_id": lambda r: g(r, "forStaffId") or None,
                "seen": lambda r: bool(g(r, "seen", False)), "org_id": org},
                cfg["notices"], scope=in_org)

        if "units" in cfg and full:
            cur.execute("""insert into setting (key, value) values ('units', %s)
                           on conflict (key) do update set value = excluded.value""",
                        (json.dumps(cfg["units"]),))


def _follow_parent(cur, parent_id, user, depth=0):
    """Прикреплённое повторяет основное: статус, склад, ремонт, отметка передачи.

    Ответственный, подразделение и отдел у прикреплённого не хранятся — они берутся
    от корня цепочки при показе. А вот статус и склад копируем в базу: так «Списано»
    у компьютера списывает и его диск, и сводки считают их одинаково. Изменение
    отмечается в истории прикреплённого строкой «Вслед за инв. N». Цепочка не
    глубже пяти шагов — от случайных колец.
    """
    if depth > 5:
        return
    cur.execute("select * from item where id = %s", (parent_id,))
    p = cur.fetchone()
    if not p:
        return
    cur.execute("select * from item where parent_id = %s and holder = 'item'", (parent_id,))
    for c in cur.fetchall():
        changes = []
        if (c["status"] or "") != (p["status"] or ""):
            changes.append("статус %s → %s" % (c["status"] or "—", p["status"] or "—"))
        if (c["warehouse_id"] or "") != (p["warehouse_id"] or ""):
            changes.append("склад " + (_wh_label(cur, p["warehouse_id"]) or "—"))
        if (c["master_id"] or "") != (p["master_id"] or "") and p["status"] == "В ремонте":
            changes.append("в ремонт вместе с основным")
        cur.execute("""update item set status = %s, status_date = %s, status_note = %s,
                                       master_id = %s, warehouse_id = %s,
                                       transferred_at = %s,
                                       owner_id = null, division_id = null, department_id = null
                        where id = %s""",
                    (p["status"], p["status_date"], p["status_note"], p["master_id"],
                     p["warehouse_id"], p["transferred_at"], c["id"]))
        if changes:
            cur.execute("""insert into item_history (item_id, d, t, staff_id, who)
                           values (%s,%s,%s,%s,%s)""",
                        (c["id"], datetime.date.today().strftime("%d.%m.%Y"),
                         "Вслед за инв. %s: %s" % (p["inv"] or "—", ", ".join(changes)),
                         user["id"], user["name"]))
        _follow_parent(cur, c["id"], user, depth + 1)


def _detach_children(cur, parent, to_label, user):
    """Открепляет технику от передаваемой единицы и возвращает её подписи.

    Прикреплённая запись не хранит ответственного, подразделение и отдел — они
    берутся от основного. Когда основное уезжает, брать их неоткуда, поэтому
    прикреплённое становится самостоятельным: остаётся на своём складе со
    статусом «На складе», снова показывается в общем списке (пометка «скрыто
    в списке» снимается) и получает строку в историю — так же, как при передаче.
    Цепочка ниже не разбирается: у открепления свой корень, дальше за ним
    идёт _follow_parent.
    """
    cur.execute("""select i.*, t.name as type_name from item i
                     left join item_type t on t.id = i.type_id
                    where i.parent_id = %s and i.holder = 'item'""", (parent["id"],))
    kids = cur.fetchall()
    today = datetime.date.today().strftime("%d.%m.%Y")
    out = []
    for c in kids:
        cur.execute("""update item set parent_id = null, holder = 'person', place_id = null,
                                       hide_attached = false, status = 'На складе',
                                       owner_id = null, division_id = null, department_id = null,
                                       status_date = null, status_note = '',
                                       updated_by = %s, updated_by_name = %s, updated_at = now()
                        where id = %s""", (user["id"], user["name"], c["id"]))
        cur.execute("""insert into item_history (item_id, d, t, staff_id, who)
                       values (%s,%s,%s,%s,%s)""",
                    (c["id"], today,
                     "Откреплено от инв. %s — основное передано на склад %s. "
                     "Осталось на складе %s, статус: %s → На складе"
                     % (parent["inv"] or "—", to_label or "—",
                        _wh_label(cur, c["warehouse_id"]) or "—", c["status"] or "—"),
                     user["id"], user["name"]))
        _follow_parent(cur, c["id"], user)
        out.append({"id": c["id"], "inv": c["inv"] or "", "typeName": c["type_name"] or "",
                    "registryId": c["registry_id"] or "",
                    "label": (("инв. " + c["inv"]) if c["inv"] else "без инвентарного номера") +
                             (" · " + c["type_name"] if c["type_name"] else "")})
    return out


def save_items(items, user, org_id):
    """Пишет записи и дописывает события истории от имени текущего пользователя.

    Клиент присылает новые события в historyAdd; готовую историю из него не берём,
    иначе автора можно было бы подделать или затереть чужие строки.
    """
    with db() as conn, conn.cursor() as cur:
        cur.execute("select id from registry where org_id = %s", (org_id,))
        my_regs = {r["id"] for r in cur.fetchall()}
        alive = {}

        def live(table, v):
            """Подразделение / отдел записи — только существующий: удалённый (в другой вкладке) — пусто."""
            if not v:
                return None
            if table not in alive:
                cur.execute("select id from " + table)
                alive[table] = {r["id"] for r in cur.fetchall()}
            return v if v in alive[table] else None
        for it in items:
            reg = it.get("registryId") or "equipment"
            if reg not in my_regs:
                return {"error": "foreign_registry", "registry": reg}
            if reg_level(user, reg) != "edit":
                return {"error": "forbidden", "registry": reg}
            cur.execute("select inv from item where id = %s", (it["id"],))
            was = cur.fetchone()
            is_new = was is None
            # проверяем только новый или изменённый номер: старые записи
            # с номерами другого вида остаются как есть
            inv = (it.get("inv") or "").strip()
            if inv and (is_new or (was["inv"] or "").strip() != inv):
                why = inv_problem(inv)
                if why:
                    # исключение, а не return: транзакция откатится целиком,
                    # и из партии не запишется половина
                    raise ValueError(why)
                inv = next_inv(cur, org_id, inv, it["id"])
            it["inv"] = inv

            holder = it.get("holder") or "person"
            if holder not in ("person", "place", "item"):
                holder = "person"
            parent = (it.get("parent") or "") if holder == "item" else ""
            if parent == it["id"]:
                parent = ""                      # к самой себе не прикрепить
            cur.execute("""
                insert into item (id, registry_id, inv, cost, received_at, warranty_until,
                                  type_id, status, owner_id,
                                  division_id,
                                  department_id, notes, specs, specs_none, spec_slots, master_id,
                                  status_date, status_note, warehouse_id,
                                  model_id, holder, place_id, parent_id, hide_attached,
                                  updated_by, updated_by_name, updated_at)
                values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now())
                on conflict (id) do update set
                  registry_id = excluded.registry_id, inv = excluded.inv,
                  cost = excluded.cost, received_at = excluded.received_at,
                  warranty_until = excluded.warranty_until, type_id = excluded.type_id,
                  status = excluded.status, owner_id = excluded.owner_id,
                  division_id = excluded.division_id, department_id = excluded.department_id,
                  notes = excluded.notes, specs = excluded.specs, specs_none = excluded.specs_none,
                  spec_slots = excluded.spec_slots,
                  master_id = excluded.master_id, status_date = excluded.status_date,
                  status_note = excluded.status_note, warehouse_id = excluded.warehouse_id,
                  model_id = excluded.model_id, holder = excluded.holder,
                  place_id = excluded.place_id, parent_id = excluded.parent_id,
                  hide_attached = excluded.hide_attached,
                  updated_by = excluded.updated_by,
                  updated_by_name = excluded.updated_by_name, updated_at = now(),
                  transferred_at = case when excluded.status = 'На складе'
                                        then item.transferred_at else null end
            """, (it["id"], reg, it.get("inv", ""),
                  to_num(it.get("cost")), it.get("receivedAt") or None,
                  it.get("warrantyUntil") or None,
                  it.get("type") or None, it.get("status", ""),
                  it.get("owner") or None, live("division", it.get("division")),
                  live("department", it.get("department")),
                  it.get("notes", ""), json.dumps(it.get("specs", {})),
                  json.dumps(it.get("specsNone", {})), json.dumps(it.get("specSlots", {})),
                  it.get("masterId") or None,
                  it.get("statusDate") or None, it.get("statusNote", ""),
                  it.get("warehouse") or None,
                  it.get("model") or None, holder,
                  (it.get("place") or None) if holder in ("place", "person") else None,
                  parent or None, bool(it.get("hideAttached")) and holder == "item",
                  user["id"], user["name"]))

            # само прикреплённое подтягивается к основному, а его прикреплённое — к нему
            if holder == "item" and parent:
                _follow_parent(cur, parent, user)
            else:
                _follow_parent(cur, it["id"], user)

            events = it.get("historyAdd") or []
            if is_new and not events and it.get("history"):
                # запись создана старым клиентом — переносим её историю один раз
                events = [{"d": h.get("d", ""), "t": h.get("t", "")} for h in it["history"]]
            for h in events:
                cur.execute("""insert into item_history (item_id, d, t, staff_id, who)
                               values (%s,%s,%s,%s,%s)""",
                            (it["id"], h.get("d", ""), h.get("t", ""), user["id"], user["name"]))
    return {"ok": True}


# ------------------------------------------------------------------ API

# Первая учётная запись — та, что заведена на экране первого запуска. Она входит
# всегда и только своим паролем, что бы ни стояло в настройках AD: если домен
# недоступен или настройки входа сбиты, это единственный способ их поправить.
FIRST_STAFF = "st_admin"


def _ad_login(cur, login, password, row):
    """Вход через домен. Возвращает строку staff или None.

    Входят только те, кого администратор сам добавил в «Пользователи ИТ» с
    источником LDAP: наличия учётки в домене мало. Локальные учётки (с паролем у
    нас) через домен не пускаем — иначе доменная учётка с таким же логином
    открывала бы чужой доступ.
    """
    if row is None or (row["auth"] or "local") != "ad" or not row["active"]:
        return None
    if row["id"] == FIRST_STAFF:
        return None
    # отдельной галочки «вход через домен» нет: вход работает, пока включено
    # подключение LDAP (выключенное connect() не откроет)
    ldap_cfg = adsync.merge_config(_ldap_conn(cur))
    try:
        who = adsync.authenticate(ldap_cfg, row["login"] or login, password)
    except Exception:
        traceback.print_exc()
        return None
    if not who:
        return None
    # ФИО и должность держим свежими — домену виднее
    cur.execute("update staff set full_name = %s, position = %s where id = %s",
                (who["name"] or row["full_name"], who.get("position") or row["position"], row["id"]))
    cur.execute("select * from staff where id = %s", (row["id"],))
    return cur.fetchone()


def has_accounts(cur):
    """Есть ли хоть одна учётная запись с логином — иначе установка ещё не настроена."""
    cur.execute("select count(*) as n from staff where login is not null")
    return cur.fetchone()["n"] > 0


def _open_session(cur, staff_id):
    """Заводит сессию и отдаёт ответ с cookie — общее для входа и первого запуска."""
    token = secrets.token_urlsafe(32)
    expires = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=SESSION_DAYS)
    cur.execute("insert into session (token, staff_id, expires_at) values (%s,%s,%s)",
                (token, staff_id, expires))
    resp = make_response(jsonify({"ok": True}))
    resp.set_cookie(COOKIE, token, httponly=True, samesite="Lax",
                    max_age=SESSION_DAYS * 24 * 3600, path="/")
    return resp


@app.get("/api/login-info")
def api_login_info():
    """Что показать до входа: включён ли вход через домен и не первый ли это запуск."""
    with db() as conn, conn.cursor() as cur:
        c = _ldap_conn(cur)
        return jsonify({"ad": bool(c.get("enabled") and c.get("server")),
                        "setup": not has_accounts(cur)})


RE_LOGIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._@-]{2,63}$")


@app.post("/api/setup")
def api_setup():
    """Первый запуск: администратор сам задаёт логин и пароль.

    Работает только пока в базе нет ни одного логина — как только первая учётная
    запись создана, повторный вызов отвечает 409. Таблица блокируется на время
    проверки, чтобы два одновременных запроса не завели двух администраторов.
    """
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    login = (data.get("login") or "").strip()
    password = data.get("password") or ""
    if not name:
        return jsonify({"error": "bad_value", "message": "Укажите имя"}), 400
    if not RE_LOGIN.match(login):
        return jsonify({"error": "bad_value",
                        "message": "Логин — от 3 до 64 знаков: латиница, цифры, точка, дефис"}), 400
    if len(password) < 6:
        return jsonify({"error": "bad_value", "message": "Пароль — не короче 6 знаков"}), 400
    with db() as conn, conn.cursor() as cur:
        cur.execute("lock table staff in share row exclusive mode")
        if has_accounts(cur):
            return jsonify({"error": "already_set_up"}), 409
        cur.execute("select id from org order by sort, name limit 1")
        row = cur.fetchone()
        org_id = row["id"] if row else None
        cur.execute("""
            insert into staff (id, full_name, position, login, pass_hash, role_id,
                               is_master, active, org_id, can_edit, auth)
            values ('st_admin', %s, 'Администратор системы', %s, %s, 'role_admin',
                    false, true, %s, true, 'local')
            on conflict (id) do update set
              full_name = excluded.full_name, login = excluded.login,
              pass_hash = excluded.pass_hash, role_id = 'role_admin', active = true,
              org_id = excluded.org_id, can_edit = true, auth = 'local'
        """, (name, login, hash_password(password), org_id))
        print("  Создана учётная запись администратора: " + login)
        return _open_session(cur, "st_admin")


@app.post("/api/login")
def api_login():
    data = request.get_json(silent=True) or {}
    login = (data.get("login") or "").strip()
    password = data.get("password") or ""
    with db() as conn, conn.cursor() as cur:
        cur.execute("select * from staff where lower(login) = lower(%s)", (login,))
        row = cur.fetchone()
        if row is None and ("@" in login or "\\" in login):
            # доменный логин набрали целиком: CORP\i.ivanov или i.ivanov@corp.local
            cur.execute("select * from staff where lower(login) = lower(%s)",
                        (login.split("@")[0].split("\\")[-1],))
            row = cur.fetchone()
        first = bool(row and row["id"] == FIRST_STAFF)
        local_ok = bool(row and (first or (row["active"] and (row["auth"] or "local") == "local"))
                        and check_password(password, row["pass_hash"] or ""))
        if local_ok and first:
            # первая учётка входит всегда: что бы с ней ни сделали, возвращаем
            # ей доступ, свой пароль и роль администратора
            cur.execute("""update staff set active = true, auth = 'local', role_id = 'role_admin'
                            where id = %s""", (FIRST_STAFF,))
        if not local_ok:
            row = _ad_login(cur, login, password, row)
            if not row:
                return jsonify({"error": "bad_credentials"}), 401
        return _open_session(cur, row["id"])


@app.post("/api/logout")
def api_logout():
    token = request.cookies.get(COOKIE)
    if token:
        with db() as conn, conn.cursor() as cur:
            cur.execute("delete from session where token = %s", (token,))
    resp = make_response(jsonify({"ok": True}))
    resp.delete_cookie(COOKIE, path="/")
    return resp


@app.get("/api/state")
@need_auth
def api_state():
    orgs = orgs_of(request.user)
    org_id = current_org(request.user, orgs)
    if not org_id:
        return jsonify({"error": "no_org",
                        "message": "Вам не открыт доступ ни к одному учреждению. "
                                   "Обратитесь к администратору."}), 403
    data = load_state(request.user, org_id)
    data["orgs"] = [{"id": o["id"], "name": o["name"], "note": o["note"]} for o in orgs]
    data["orgId"] = org_id
    resp = make_response(jsonify(data))
    # запоминаем выбор, чтобы после перезагрузки страницы остаться там же
    resp.set_cookie(ORG_COOKIE, org_id, httponly=True, samesite="Lax", path=request.script_root + "/",
                    max_age=SESSION_DAYS * 24 * 3600)
    return resp


@app.get("/api/search")
@need_auth
def api_search():
    """Общий поиск портала (Ctrl+K в шапке, portal/static/shell.js): техника текущего учреждения — по инвентарному
    номеру, модели, владельцу, заметке и любой характеристике (IP, MAC, серийный номер…). Ссылка открывает карточку
    записи: /reg/<раздел>?item=<id> (nav.js / core.js)."""
    q = " ".join((request.args.get("q") or "").split())[:100]
    if len(q) < 2:
        return jsonify({"items": []})
    org_id = current_org(request.user)
    if not org_id:
        return jsonify({"items": []})
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            select i.id, i.inv, i.registry_id, i.specs, i.notes, i.status, r.name as reg_name,
                   t.name as type_name, p.name as owner,
                   (i.inv ilike %(q)s) as by_inv
              from item i
              join registry r on r.id = i.registry_id
              left join item_type t on t.id = i.type_id
              left join person p on p.id = i.owner_id
             where r.org_id = %(org)s
               and (i.inv ilike %(q)s or t.name ilike %(q)s or p.name ilike %(q)s or i.notes ilike %(q)s
                    or exists (select 1 from jsonb_each_text(i.specs) e where e.value ilike %(q)s))
             order by (i.inv ilike %(q)s) desc, (i.inv ilike %(start)s) desc, i.updated_at desc
             limit 8""", {"q": like, "start": like[1:], "org": org_id})
        rows = cur.fetchall()
        spec_ids = {k for r in rows for k in (r["specs"] or {})}
        names = {}
        if spec_ids:
            cur.execute("select id, name from spec where id = any(%s)", (list(spec_ids),))
            names = {s["id"]: s["name"] for s in cur.fetchall()}
    low = q.lower()
    out = []
    for r in rows:
        hit = ""
        if not r["by_inv"]:  # чем запись подошла: «IP: 10.0.5.12»
            for k, v in (r["specs"] or {}).items():
                if low in str(v).lower():
                    hit = f"{names.get(k, 'характеристика')}: {v}"
                    break
        sub = [x for x in (r["reg_name"], r["owner"], hit or (r["notes"][:60] if low in (r["notes"] or "").lower() else ""))
               if x]
        out.append({"t": (r["type_name"] or "Запись") + (f" · инв. {r['inv']}" if r["inv"] else ""),
                    "s": " · ".join(sub),
                    "u": f"{request.script_root}/reg/{r['registry_id']}?item={r['id']}"})
    return jsonify({"items": out})


@app.post("/api/org/select")
@need_auth
def api_org_select():
    """Переключение на другое учреждение. Чужое не примем."""
    want = (request.get_json(silent=True) or {}).get("id") or ""
    ids = [o["id"] for o in orgs_of(request.user)]
    if want not in ids:
        return jsonify({"error": "forbidden"}), 403
    resp = make_response(jsonify({"ok": True, "id": want}))
    resp.set_cookie(ORG_COOKIE, want, httponly=True, samesite="Lax", path=request.script_root + "/",
                    max_age=SESSION_DAYS * 24 * 3600)
    try:  # и для всех разделов портала
        from portal import orgpref
        orgpref.put(resp, orgpref.core_of("asset", want))
    except ImportError:
        pass
    return resp


@app.post("/api/orgs")
@need_perm("org.manage")
def api_orgs_save():
    _REG_ORG.clear()          # у нового учреждения появятся свои разделы
    o = request.get_json(silent=True) or {}
    oid = (o.get("id") or "").strip()
    name = (o.get("name") or "").strip()
    if not oid or not name:
        return jsonify({"error": "bad_request"}), 400
    with db() as conn, conn.cursor() as cur:
        create_org(cur, oid, name, o.get("note", ""), int(o.get("sort") or 0))
    return jsonify({"ok": True, "id": oid})


def create_org(cur, oid, name, note="", sort=0):
    """Завести (или переименовать) учреждение. Новое — с заводскими разделами. Его же вызывает портал."""
    _REG_ORG.clear()
    cur.execute("select 1 from org where id = %s", (oid,))
    is_new = cur.fetchone() is None
    cur.execute("""insert into org (id, name, note, sort) values (%s,%s,%s,%s)
                   on conflict (id) do update set name = excluded.name,
                                                  note = excluded.note,
                                                  sort = excluded.sort""",
                (oid, name, note, sort))
    if is_new:
        # новое учреждение начинает не с пустоты: те же четыре заводских раздела
        for rid, rname, icon, kind, rsort in SEED_REGISTRIES:
            statuses = [] if kind == "supplies" else DEF_STATUSES
            cur.execute("""
                insert into registry (id, name, icon, kind, builtin, statuses, layout, sort, org_id)
                values (%s,%s,%s,%s,true,%s,%s,%s,%s)
                on conflict (id) do nothing
            """, (oid + "_" + rid, rname, icon, kind, json.dumps(statuses),
                  json.dumps(DEF_LAYOUT), rsort, oid))


@app.post("/api/orgs/delete")
@need_perm("org.manage")
def api_orgs_delete():
    oid = (request.get_json(silent=True) or {}).get("id")
    with db() as conn, conn.cursor() as cur:
        cur.execute("select count(*) as n from org")
        if cur.fetchone()["n"] <= 1:
            return jsonify({"error": "last_org"}), 400
        cur.execute("select count(*) as n from item i join registry r on r.id = i.registry_id "
                    "where r.org_id = %s", (oid,))
        if cur.fetchone()["n"]:
            return jsonify({"error": "not_empty"}), 400
        cur.execute("delete from org where id = %s", (oid,))
    return jsonify({"ok": True})


@app.get("/api/orgs/access")
@need_auth
def api_orgs_access():
    """Список учреждений и кто в каком работает."""
    with db() as conn, conn.cursor() as cur:
        cur.execute("select * from org order by sort, name")
        orgs = [{"id": r["id"], "name": r["name"], "note": r["note"], "sort": r["sort"]}
                for r in cur.fetchall()]
        cur.execute("""select s.id, s.full_name, s.org_id, r.name as role_name,
                              coalesce(r.perms, '[]'::jsonb) as perms
                         from staff s left join role r on r.id = s.role_id
                     order by s.full_name""")
        staff = [{"id": r["id"], "name": r["full_name"], "orgId": r["org_id"] or "",
                  "roleName": r["role_name"] or "",
                  "isAdmin": "admin" in (r["perms"] or [])} for r in cur.fetchall()]
    return jsonify({"orgs": orgs, "staff": staff})


@app.post("/api/orgs/access")
@need_perm("org.manage")
def api_orgs_access_save():
    """Перевод сотрудника в другое учреждение."""
    d = request.get_json(silent=True) or {}
    sid, oid = d.get("staffId"), d.get("orgId") or None
    if not sid:
        return jsonify({"error": "bad_request"}), 400
    with db() as conn, conn.cursor() as cur:
        cur.execute("update staff set org_id = %s where id = %s", (oid, sid))
    return jsonify({"ok": True})


@app.get("/api/cross")
@need_view_all
def api_cross():
    """Данные по всем учреждениям сразу — для дашборда, ремонтов, уведомлений
    и журнала удалений администратора.

    Отдельный запрос, а не расширение /api/state: состояние приложения должно
    остаться строго в рамках одного учреждения, иначе правка записей стала бы
    опасной — непонятно, в чьи данные пишем.
    """
    with db() as conn, conn.cursor() as cur:
        def rows(sql, args=()):
            cur.execute(sql, args)
            return cur.fetchall()

        orgs = [{"id": r["id"], "name": r["name"]}
                for r in rows("select * from org order by sort, name")]

        items = [{"id": r["id"], "orgId": r["org_id"], "orgName": r["org_name"],
                  "regId": r["registry_id"], "regName": r["reg_name"],
                  "inv": r["inv"], "typeName": r["type_name"] or "",
                  "catName": r["cat_name"] or "", "status": r["status"],
                  "ownerName": r["owner_name"] or "", "divName": r["div_name"] or "",
                  "depName": r["dep_name"] or "", "masterId": r["master_id"] or "",
                  "statusDate": js_date(r["status_date"])}
                 for r in rows("""
                    select i.id, i.registry_id, i.inv, i.status, i.master_id, i.status_date,
                           g.org_id, o.name as org_name, g.name as reg_name,
                           t.name as type_name, c.name as cat_name, p.name as owner_name,
                           d.name as div_name, dep.name as dep_name
                      from item i
                      join registry g on g.id = i.registry_id
                      join org o on o.id = g.org_id
                      left join item_type t on t.id = i.type_id
                      left join category c on c.id = t.category_id
                      left join person p on p.id = i.owner_id
                      left join division d on d.id = i.division_id
                      left join department dep on dep.id = i.department_id
                  order by o.sort, o.name, i.inv""")]

        repairs = [{"id": r["id"], "orgId": r["org_id"] or "", "orgName": r["org_name"] or "",
                    "itemId": r["item_id"] or "", "registryId": r["registry_id"] or "",
                    "inv": r["inv"], "typeName": r["type_name"],
                    "masterId": r["master_id"] or "", "masterName": r["master_name"],
                    "from": js_date(r["from_date"]), "to": js_date(r["to_date"]),
                    "result": r["result"], "note": r["note"], "doneNote": r["done_note"]}
                   for r in rows("""select rp.*, o.name as org_name from repair rp
                                     left join org o on o.id = rp.org_id
                                 order by rp.from_date desc nulls last""")]

        notices = [{"id": r["id"], "orgId": r["org_id"] or "", "orgName": r["org_name"] or "",
                    "at": r["at"].isoformat(), "type": r["type"],
                    "itemId": r["item_id"] or "", "registryId": r["registry_id"] or "",
                    "inv": r["inv"], "typeName": r["type_name"],
                    "masterId": r["master_id"] or "", "text": r["text"],
                    "forStaffId": r["for_staff_id"] or "", "seen": r["seen"]}
                   for r in rows("""select nt.*, o.name as org_name from notice nt
                                     left join org o on o.id = nt.org_id
                                 order by nt.at desc limit 500""")]

        dels = [{"id": str(r["id"]), "orgId": r["org_id"] or "", "orgName": r["org_name"] or "",
                 "at": r["at"].isoformat() if r["at"] else "", "who": r["who"],
                 "reason": r["reason"], "itemId": r["item_id"], "registryId": r["registry_id"],
                 "regName": r["registry_name"], "inv": r["inv"], "typeName": r["type_name"],
                 "catName": r["cat_name"], "subName": r["sub_name"], "status": r["status"],
                 "ownerName": r["owner_name"], "divName": r["division_name"],
                 "depName": r["department_name"], "notes": r["notes"],
                 "specs": (r["snapshot"] or {}).get("specs", []),
                 "history": (r["snapshot"] or {}).get("history", [])}
                for r in rows("""select dl.*, o.name as org_name from deletion dl
                                  left join org o on o.id = dl.org_id
                              order by dl.at desc limit 1000""")]

        staff = [{"id": r["id"], "name": r["full_name"], "orgId": r["org_id"] or ""}
                 for r in rows("select * from staff order by full_name")]

    return jsonify({"orgs": orgs, "items": items, "repairs": repairs,
                    "notices": notices, "deletions": dels, "staff": staff})


@app.get("/api/overview")
@need_view_all
def api_overview():
    """Сводка по всем учреждениям сразу — только для администратора."""
    out = []
    with db() as conn, conn.cursor() as cur:
        cur.execute("select * from org order by sort, name")
        orgs = cur.fetchall()
        for o in orgs:
            oid = o["id"]
            cur.execute("""select count(*) as n from item i join registry r on r.id = i.registry_id
                            where r.org_id = %s""", (oid,))
            items = cur.fetchone()["n"]
            cur.execute("""select i.status, count(*) as n from item i
                             join registry r on r.id = i.registry_id
                            where r.org_id = %s group by i.status""", (oid,))
            by_status = {r["status"]: r["n"] for r in cur.fetchall()}
            cur.execute("select count(*) as n from repair where org_id = %s and to_date is null", (oid,))
            open_rep = cur.fetchone()["n"]
            cur.execute("select count(*) as n from person where org_id = %s", (oid,))
            people = cur.fetchone()["n"]
            cur.execute("select count(*) as n from division where org_id = %s", (oid,))
            divs = cur.fetchone()["n"]
            cur.execute("select count(*) as n from staff where org_id = %s", (oid,))
            staff = cur.fetchone()["n"]
            out.append({"id": oid, "name": o["name"], "note": o["note"],
                        "items": items, "inUse": by_status.get("В эксплуатации", 0),
                        "stock": by_status.get("На складе", 0),
                        "repair": by_status.get("В ремонте", 0),
                        "off": by_status.get("Списано", 0),
                        "toOff": by_status.get("На списание", 0),
                        "openRepairs": open_rep, "people": people,
                        "divisions": divs, "staff": staff})
    return jsonify({"orgs": out})


@app.post("/api/cfg")
@need_auth
def api_cfg():
    cfg = request.get_json(silent=True) or {}
    org_id = current_org(request.user)
    if not org_id:
        return jsonify({"error": "no_org"}), 403
    if cfg.get("_org") and cfg["_org"] != org_id:
        # в другой вкладке выбрали другое учреждение: эта вкладка записала бы свои справочники в него
        return jsonify({"error": "bad_value", "message": "В другой вкладке выбрано другое учреждение — "
                        "обновите страницу (F5) и повторите"}), 409
    try:
        save_cfg(cfg, request.user, org_id)
    except ValueError as e:
        return jsonify({"error": "bad_value", "message": str(e)}), 400
    return jsonify({"ok": True})


@app.post("/api/items")
@need_auth
def api_items():
    data = request.get_json(silent=True) or {}
    org_id = current_org(request.user)
    if not org_id:
        return jsonify({"error": "no_org"}), 403
    try:
        res = save_items(data.get("items", []), request.user, org_id)
    except ValueError as e:
        return jsonify({"error": "bad_inv", "message": str(e)}), 400
    if res.get("error"):
        return jsonify(res), 403
    return jsonify(res)


@app.post("/api/items/delete")
@need_auth
def api_items_delete():
    """Удаляет записи и пишет журнал удалений.

    Снимок карточки собирается здесь же, из базы: клиенту в этом доверять нельзя,
    да и история записи уходит вместе с ней по cascade — сохранить её больше негде.
    """
    data = request.get_json(silent=True) or {}
    ids = data.get("ids", [])
    reason = (data.get("reason") or "").strip()
    if not ids:
        return jsonify({"ok": True})
    if len(reason) < 3:
        return jsonify({"error": "reason_required"}), 400

    user = request.user
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            select i.*, r.name as reg_name, t.name as type_name,
                   c.name as cat_name, g.name as sub_name, p.name as owner_name,
                   d.name as div_name, dep.name as dep_name
              from item i
              left join registry r    on r.id = i.registry_id
              left join item_type t   on t.id = i.type_id
              left join category c    on c.id = t.category_id
              left join subcategory g on g.id = t.subcategory_id
              left join person p      on p.id = i.owner_id
              left join division d    on d.id = i.division_id
              left join department dep on dep.id = i.department_id
             where i.id = any(%s)
        """, (ids,))
        rows = cur.fetchall()
        for r in rows:
            if reg_level(user, r["registry_id"]) != "edit":
                return jsonify({"error": "forbidden", "registry": r["registry_id"]}), 403

        # названия характеристик, чтобы снимок читался без справочников
        cur.execute("select id, name, unit from spec")
        spec_names = {r["id"]: r["name"] + (", " + r["unit"] if r["unit"] else "")
                      for r in cur.fetchall()}
        cur.execute("""select item_id, d, t, who, at from item_history
                        where item_id = any(%s) order by id""", (ids,))
        hist = {}
        for h in cur.fetchall():
            hist.setdefault(h["item_id"], []).append(
                {"d": h["d"], "t": h["t"], "who": h["who"] or "",
                 "at": h["at"].isoformat() if h["at"] else ""})

        for r in rows:
            specs = [{"name": spec_names.get(k, k), "value": v}
                     for k, v in (r["specs"] or {}).items() if v]
            for k in (r["specs_none"] or {}):
                specs.append({"name": spec_names.get(k, k), "value": "нет"})
            cur.execute("""
                insert into deletion (staff_id, who, reason, item_id, registry_id, registry_name,
                                      inv, type_name, cat_name, sub_name, status, owner_name,
                                      division_name, department_name, notes, snapshot)
                values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            """, (user["id"], user["name"], reason, r["id"], r["registry_id"],
                  r["reg_name"] or "", r["inv"] or "", r["type_name"] or "",
                  r["cat_name"] or "", r["sub_name"] or "", r["status"] or "",
                  r["owner_name"] or "", r["div_name"] or "", r["dep_name"] or "",
                  r["notes"] or "",
                  json.dumps({"specs": specs, "history": hist.get(r["id"], [])},
                             ensure_ascii=False)))

        cur.execute("delete from item where id = any(%s)", (ids,))
    return jsonify({"ok": True, "logged": len(rows)})


@app.post("/api/deletions/delete")
@need_perm("deletions.manage")
def api_deletions_delete():
    """Запись журнала убирает тот, кому выдано deletions.manage. Без следа:
    журнал — последняя инстанция, второго журнала под него нет."""
    d = request.get_json(silent=True) or {}
    try:
        did = int(d.get("id") or 0)
    except (TypeError, ValueError):
        did = 0
    with db() as conn, conn.cursor() as cur:
        cur.execute("delete from deletion where id = %s", (did,))
        return jsonify({"ok": True, "deleted": cur.rowcount})


@app.get("/api/deletions")
@need_perm("deletions.view")
def api_deletions():
    """Журнал удалений. Отдаём последние 2000 записей — дальше листать незачем."""
    out = []
    with db() as conn, conn.cursor() as cur:
        cur.execute("select * from deletion order by at desc limit 2000")
        got = cur.fetchall()
    for r in got:
        snap = r["snapshot"] or {}
        out.append({
            "id": str(r["id"]), "at": r["at"].isoformat() if r["at"] else "",
            "who": r["who"], "reason": r["reason"], "itemId": r["item_id"],
            "registryId": r["registry_id"], "regName": r["registry_name"],
            "inv": r["inv"], "typeName": r["type_name"], "catName": r["cat_name"],
            "subName": r["sub_name"], "status": r["status"], "ownerName": r["owner_name"],
            "divName": r["division_name"], "depName": r["department_name"],
            "notes": r["notes"], "specs": snap.get("specs", []),
            "history": snap.get("history", []),
        })
    return jsonify({"deletions": out})


@app.errorhandler(Exception)
def on_error(e):
    """Любая необработанная ошибка уходит в браузер текстом, а не пустой страницей.

    Без этого пользователь видел только «Не удалось сохранить настройки» и гадал,
    а разобраться можно было лишь по консоли сервера. Подробности — в консоль,
    короткая причина — на экран; это внутренний инструмент отдела, не публичный сайт.
    """
    code = getattr(e, "code", None)
    # Браузер зашёл по несуществующему адресу — показываем страницу 404, а не
    # голый JSON. Запросы к /api/ по-прежнему получают JSON: их разбирает страница.
    if code == 404 and not request.path.startswith("/api/") \
            and "text/html" in request.headers.get("Accept", "") \
            and (webpage.WEB / "404.html").is_file():
        resp = make_response(send_from_directory(webpage.WEB, "404.html"))
        resp.status_code = 404
        return resp
    if isinstance(code, int):           # 404, 405 и прочие штатные ответы Flask
        return jsonify({"error": "http", "message": getattr(e, "description", "")}), code
    traceback.print_exc()
    return jsonify({"error": "server",
                    "message": type(e).__name__ + ": " + str(e)}), 500


# ------------------------------------------------------------------ опрос сети

def org_setting_get(cur, org_id, key):
    cur.execute("select value from org_setting where org_id = %s and key = %s", (org_id, key))
    r = cur.fetchone()
    return r["value"] if r else None


def org_setting_set(cur, org_id, key, value):
    cur.execute("""insert into org_setting (org_id, key, value) values (%s,%s,%s)
                   on conflict (org_id, key) do update set value = excluded.value""",
                (org_id, key, json.dumps(value, ensure_ascii=False)))


def _net_cfg(cur, org_id):
    return netscan.merge_config(org_setting_get(cur, org_id, "netscan") or {})


_AD_PCS = {"at": 0.0, "list": [], "suffix": ""}   # компьютеры AD — на 10 минут: учреждений много, AD один
PC_LOGON_DAYS = 60                                  # ПК, в который не входили дольше, в DNS уже не ищем


def _ad_pcs():
    if time.time() - _AD_PCS["at"] > 600:
        try:
            from portal import adm
            with sso._state["pool"].connection() as cdb:
                acfg = adm.settings(cdb)
            _AD_PCS.update(list=adm.all_pcs(acfg), suffix=adm._domain_suffix(acfg))
        except Exception as e:  # noqa: BLE001 — Athena без портала, AD не настроен или не ответил
            print("опрос сети: компьютеры AD недоступны — " + str(e))
        _AD_PCS["at"] = time.time()
    return _AD_PCS["list"], _AD_PCS["suffix"]


def _scan_pcs(cur, org_id):
    """Чьи адреса опрос узнаёт в DNS: имена ПК из характеристик «Имя ПК в AD» записей учреждения и компьютеры AD,
    в которые входили за PC_LOGON_DAYS — чтобы на карте адресов подписать и тех, кого в учёте нет."""
    cur.execute("""select distinct upper(split_part(trim(kv.value), '.', 1)) as name
                     from item
                     join registry r on r.id = item.registry_id,
                          jsonb_each_text(item.specs) as kv(key, value)
                     join spec s on s.id = split_part(kv.key, '#', 1)
                    where r.org_id = %s and s.kind = 'adpc' and trim(kv.value) <> ''""", (org_id,))
    mine = {r["name"] for r in cur.fetchall() if r["name"]}
    pcs, suffix = _ad_pcs()
    since = (datetime.datetime.now() - datetime.timedelta(days=PC_LOGON_DAYS)).isoformat()
    out = {}
    for p in pcs:
        n = (p["name"] or "").upper()
        if n and (n in mine or (p["last_logon"] or "") >= since):
            out[n] = {"host": p["dns"] or (n + "." + suffix if suffix else n),
                      "logon": (p["last_logon"] or "")[:10], "item": n in mine}
    for n in mine - set(out):
        out[n] = {"host": n + "." + suffix if suffix else n, "logon": "", "item": True}
    return out


@app.post("/api/netscan/pcs")
@need_auth
def api_netscan_pcs():
    """Адреса компьютеров по именам — сейчас, не дожидаясь обхода: карточка техники (поле IP «из сети») и
    «Изменить… → Из AD и сети». {names: [...]} → {ips: {ИМЯ: [ip, …]}}; не нашлось в DNS — имени в ответе нет."""
    names = (request.get_json(silent=True) or {}).get("names") or []
    names = list(dict.fromkeys(str(n).strip().split(".")[0].upper() for n in names if n))
    names = [n for n in names if re.fullmatch(r"[A-Z0-9][A-Z0-9_-]{0,62}", n)][:2000]
    known = {(p["name"] or "").upper(): p["dns"] for p in _ad_pcs()[0] if p.get("dns")}
    suffix = _AD_PCS["suffix"]
    host = {n: known.get(n) or (n + "." + suffix if suffix else n) for n in names}
    found = netscan.resolve(list(host.values()), 64)
    return jsonify({"ips": {n: found[h] for n, h in host.items() if h in found}})


def _scan(cur, cfg, org_id, by):
    """Обход сети и адреса ПК по именам: сводку — в netscan_last, {ИМЯ ПК: {ip, logon}} — в netscan_names."""
    stats = netscan.run(cur, cfg, org_id, _scan_pcs(cur, org_id))
    names = stats.pop("pcNames", {})
    stats["by"] = by
    org_setting_set(cur, org_id, "netscan_last", stats)
    org_setting_set(cur, org_id, "netscan_names", {"at": stats["at"], "names": names})
    return stats


@app.get("/api/netscan")
@need_perm("ip.edit")
def api_netscan_get():
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cfg = _net_cfg(cur, org_id)
        last = org_setting_get(cur, org_id, "netscan_last")
        count = len(netscan.targets(cur, cfg, org_id))
    return jsonify({"config": cfg, "last": last, "targets": count})


@app.post("/api/netscan")
@need_perm("ip.edit")
def api_netscan_save():
    data = request.get_json(silent=True) or {}
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cfg = _net_cfg(cur, org_id)
        for k in ("enabled", "wholePools"):
            if k in data:
                cfg[k] = bool(data[k])
        for k in ("everyMin", "timeoutMs", "workers"):
            if k in data:
                try:
                    cfg[k] = int(data[k])
                except (TypeError, ValueError):
                    pass
        cfg = netscan.merge_config(cfg)
        org_setting_set(cur, org_id, "netscan", cfg)
        count = len(netscan.targets(cur, cfg, org_id))
    return jsonify({"ok": True, "config": cfg, "targets": count})


@app.get("/api/ip/history")
@need_auth
def api_ip_history():
    """История пингов одного адреса по дням — для календаря в карточке адреса.

    Отдаём сразу полгода: это максимум 183 строки, меньше килобайта, зато
    перелистывание месяцев идёт без похода на сервер.
    """
    ip = (request.args.get("ip") or "").strip()
    if not ip:
        return jsonify({"error": "bad_request"}), 400
    org_id = current_org(request.user)
    since = datetime.date.today() - datetime.timedelta(days=netscan.HISTORY_DAYS)
    with db() as conn, conn.cursor() as cur:
        cur.execute("""select d, alive, seen, checks from ip_day
                        where org_id = %s and ip = %s and d >= %s order by d""",
                    (org_id, ip, since))
        days = [{"d": js_date(r["d"]), "alive": r["alive"],
                 "seen": r["seen"], "checks": r["checks"]} for r in cur.fetchall()]
        cur.execute("select * from ip_status where org_id = %s and ip = %s", (org_id, ip))
        st = cur.fetchone()
    g = lambda k: ((st[k] if st else "") or "")
    return jsonify({"ip": ip, "days": days, "keepDays": netscan.HISTORY_DAYS,
                    "hostName": g("host_name"), "mac": g("mac"), "vendor": g("vendor"),
                    "alive": bool(st["alive"]) if st else False,
                    "method": g("method"),
                    "probedAt": st["probed_at"].isoformat() if st and st["probed_at"] else "",
                    "lastSeen": st["last_seen"].isoformat() if st and st["last_seen"] else "",
                    "lastCheck": st["last_check"].isoformat() if st and st["last_check"] else ""})


@app.post("/api/netscan/run")
@need_perm("ip.edit")
def api_netscan_run():
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cfg = _net_cfg(cur, org_id)
        try:
            stats = _scan(cur, cfg, org_id, request.user["name"])
        except Exception as e:
            conn.rollback()
            return jsonify({"error": "netscan", "message": str(e)}), 400
    return jsonify({"ok": True, "stats": stats})


def netscan_loop():
    """Фоновый обход по расписанию.

    Проверяем настройки перед каждым кругом: включили или поменяли интервал —
    подхватится само, перезапускать сервер не нужно.
    """
    while True:
        delay = 60
        try:
            with db() as conn, conn.cursor() as cur:
                cur.execute("select id from org order by sort, name")
                org_ids = [r["id"] for r in cur.fetchall()]
                waits = []
                for oid in org_ids:
                    cfg = _net_cfg(cur, oid)
                    if not cfg.get("enabled"):
                        continue
                    waits.append(int(cfg["everyMin"]) * 60)
                    last = org_setting_get(cur, oid, "netscan_last") or {}
                    # не гоняем чаще, чем просили: у каждого учреждения свой интервал
                    if last.get("at"):
                        try:
                            was = datetime.datetime.fromisoformat(last["at"])
                            if (datetime.datetime.now() - was).total_seconds() < int(cfg["everyMin"]) * 60:
                                continue
                        except ValueError:
                            pass
                    _scan(cur, cfg, oid, "по расписанию")
                delay = min(waits) if waits else 60
                delay = max(60, min(delay, 300))
        except Exception as e:
            print("опрос сети: " + str(e))
        time.sleep(delay)


def start_netscan():
    t = threading.Thread(target=netscan_loop, name="netscan", daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------ накладные

def _docs_cfg(cur):
    cur.execute("select value from setting where key = 'docs'")
    r = cur.fetchone()
    return docscan.merge_config(r["value"] if r else {})


def _doc_row(r):
    return {"id": r["id"], "orgId": r["org_id"] or "", "number": r["number"],
            "date": js_date(r["doc_date"]), "supplier": r["supplier"],
            "warehouse": r["warehouse"],
            "origName": r["orig_name"], "path": r["path"], "size": r["size_bytes"],
            "pages": r["pages"], "rows": r["rows_json"], "status": r["status"],
            "who": r["who"], "at": r["at"].isoformat() if r["at"] else "",
            "appliedAt": r["applied_at"].isoformat() if r["applied_at"] else ""}


@app.get("/api/docs")
@need_auth
def api_docs_list():
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cfg = _docs_cfg(cur)
        cur.execute("""select * from document where org_id = %s
                    order by at desc limit 200""", (org_id,))
        docs = [_doc_row(r) for r in cur.fetchall()]
    return jsonify({"docs": docs, "config": cfg, "ocr": docscan.ocr_status(cfg)})


@app.post("/api/docs/config")
@need_perm("docs.edit")
def api_docs_config():
    data = request.get_json(silent=True) or {}
    with db() as conn, conn.cursor() as cur:
        cfg = _docs_cfg(cur)
        for k in ("path", "lang"):
            if k in data:
                cfg[k] = str(data[k] or "").strip()
        if "dpi" in data:
            try:
                cfg["dpi"] = int(data["dpi"])
            except (TypeError, ValueError):
                pass
        cfg = docscan.merge_config(cfg)
        cur.execute("""insert into setting (key, value) values ('docs', %s)
                       on conflict (key) do update set value = excluded.value""",
                    (json.dumps(cfg, ensure_ascii=False),))
    return jsonify({"ok": True, "config": cfg, "ocr": docscan.ocr_status(cfg)})


@app.post("/api/docs/upload")
@need_perm("docs.edit")
def api_docs_upload():
    """Файл из браузера: кладём в архив, распознаём, разбираем на строки."""
    org_id = current_org(request.user)
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "no_file"}), 400
    data = f.read()

    with db() as conn, conn.cursor() as cur:
        cfg = _docs_cfg(cur)
        cur.execute("select name from org where id = %s", (org_id,))
        row = cur.fetchone()
        org_name = row["name"] if row else org_id
        try:
            rel, full = docscan.store(cfg, org_id, org_name, data, f.filename)
        except (ValueError, OSError) as e:
            return jsonify({"error": "store", "message": str(e)}), 400

        text, pages, how, angle, trows = "", 0, "none", 0, []
        try:
            # recognize подбирает поворот страницы сам и возвращает его пятым,
            # шестым — строки таблицы, прочитанные по ячейкам бланка
            text, pages, how, _alts, angle, trows = docscan.recognize(cfg, full)
        except Exception as e:
            traceback.print_exc()
            text, pages, how, angle, trows = "", 0, "none", 0, []
            note = str(e)
        else:
            note = ""

        # по ячейкам надёжнее (двухстрочные наименования), по тексту — запасной путь
        rows = trows or docscan.parse_rows(text)
        number, doc_date = docscan.parse_header(text)
        wh_code = docscan.parse_warehouse(text)

        # подсказываем, куда такая номенклатура уходила в прошлый раз
        if rows:
            cur.execute("""select sku, registry_id, type_id, supply_id from sku_hint
                            where org_id = %s and sku = any(%s)""",
                        (org_id, [r["sku"] for r in rows]))
            hint = {h["sku"]: h for h in cur.fetchall()}
            for r in rows:
                h = hint.get(r["sku"])
                if h:
                    r["target"] = h["registry_id"] or ""
                    r["typeId"] = h["type_id"] or ""
                    r["supplyId"] = h["supply_id"] or ""

        did = "doc" + secrets.token_hex(6)
        cur.execute("""
            insert into document (id, org_id, number, doc_date, orig_name, path, size_bytes,
                                  pages, ocr_text, rows_json, status, staff_id, who, warehouse)
            values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'parsed',%s,%s,%s)
        """, (did, org_id, number or "", doc_date, f.filename, rel, len(data), pages,
              text[:200000], json.dumps(rows, ensure_ascii=False),
              request.user["id"], request.user["name"], wh_code or ""))
        cur.execute("select * from document where id = %s", (did,))
        doc = _doc_row(cur.fetchone())
    return jsonify({"ok": True, "doc": doc, "ocr": docscan.ocr_status(cfg),
                    "how": how, "angle": angle, "note": note})


@app.post("/api/docs/apply")
@need_perm("docs.edit")
def api_docs_apply():
    """Номер из накладной уже занят (свой «/цифра») — накладная не проводится, человек видит почему."""
    try:
        return _docs_apply()
    except ValueError as e:
        return jsonify({"error": "bad_inv", "message": str(e)}), 400


def _docs_apply():
    """Заводит записи по размеченным строкам накладной.

    Оборудование — по отдельной записи на каждую единицу: у них разные
    инвентарные номера. Материалы — одним приходом на всё количество.
    """
    d = request.get_json(silent=True) or {}
    did, rows = d.get("id"), d.get("rows") or []
    # дату прихода могли поправить руками: в плохом скане шапка не читается
    want_date = (d.get("date") or "").strip()
    org_id = current_org(request.user)
    made = {"items": 0, "receipts": 0, "skipped": 0, "already": 0}
    log = []

    with db() as conn, conn.cursor() as cur:
        cur.execute("select * from document where id = %s and org_id = %s", (did, org_id))
        doc = cur.fetchone()
        if not doc:
            return jsonify({"error": "not_found"}), 404
        if doc["status"] == "applied":
            return jsonify({"error": "already_applied",
                            "message": "По этой накладной уже заводили записи. "
                                       "Чтобы дописать пропущенное, попросите "
                                       "администратора открыть её заново."}), 400
        if want_date and js_date(doc["doc_date"]) != want_date:
            cur.execute("update document set doc_date = %s where id = %s", (want_date, did))
            cur.execute("select * from document where id = %s", (did,))
            doc = cur.fetchone()
        # что уже заведено в прошлый раз — по нему и сверяем
        done = {r.get("sku", "") + "|" + (r.get("name") or "")
                for r in (doc["rows_json"] or []) if r.get("done")}
        cur.execute("select id, kind from registry where org_id = %s", (org_id,))
        regs = {r["id"]: r["kind"] for r in cur.fetchall()}

        # склад из документа: заводим по номеру, если такого ещё нет
        wh_id = None
        wh_code = (d.get("warehouse") or doc["warehouse"] or "").strip()
        if not wh_code:
            return jsonify({"error": "no_warehouse",
                            "message": "Укажите склад-получатель: без него техника "
                                       "заводится в никуда"}), 400
        # раздел и номер проверяем до записи, чтобы не завести половину накладной
        for n, r in enumerate(rows, 1):
            if r.get("done"):
                continue
            target = (r.get("target") or "").strip()
            if not target or target not in regs:
                return jsonify({"error": "no_target",
                                "message": "Строка %d: выберите, куда заводить" % n}), 400
            if regs[target] != "supplies":
                why = inv_problem(r.get("sku") or "")
                if not (r.get("sku") or "").strip():
                    why = "впишите номенклатурный номер"
                if why:
                    return jsonify({"error": "bad_inv",
                                    "message": "Строка %d: %s" % (n, why)}), 400
        if wh_code:
            cur.execute("""select id from warehouse where org_id = %s
                            and btrim(code) = btrim(%s)""", (org_id, wh_code))
            got = cur.fetchone()
            if got:
                wh_id = got["id"]
            else:
                wh_id = "wh" + secrets.token_hex(5)
                cur.execute("""insert into warehouse (id, org_id, code, name)
                               values (%s,%s,%s,%s)""",
                            (wh_id, org_id, wh_code, "Склад " + wh_code))
                log.append("новый склад: " + wh_code)

        for r in rows:
            target = (r.get("target") or "").strip()
            if not target or target not in regs:
                made["skipped"] += 1
                continue
            # строку, заведённую при прошлом открытии, второй раз не проводим
            key = (r.get("sku") or "") + "|" + (r.get("name") or "")
            if r.get("done") or key in done:
                r["done"] = True
                made["already"] = made.get("already", 0) + 1
                continue
            qty = int(float(r.get("qty") or 1) or 1)
            name = (r.get("name") or "").strip()
            sku = (r.get("sku") or "").strip()

            if regs[target] == "supplies":
                sid = (r.get("supplyId") or "").strip()
                if not sid:
                    cur.execute("""select id from supply where org_id = %s
                                    and lower(btrim(name)) = lower(btrim(%s))""", (org_id, name))
                    got = cur.fetchone()
                    if got:
                        sid = got["id"]
                    else:
                        sid = "sup" + secrets.token_hex(6)
                        cur.execute("""insert into supply (id, name, unit, note, org_id)
                                       values (%s,%s,'шт','',%s)""", (sid, name, org_id))
                        log.append("новый материал: " + name)
                cur.execute("""insert into supply_receipt (id, supply_id, qty, sku, cost,
                                                          d, note, document_id)
                               values (%s,%s,%s,%s,%s,%s,%s,%s)""",
                            ("rcp" + secrets.token_hex(6), sid, qty, sku, to_num(r.get("cost")),
                             doc["doc_date"], "накладная " + (doc["number"] or ""), did))
                made["receipts"] += 1
                log.append("%s — приход %d" % (name, qty))
                cur.execute("""insert into sku_hint (org_id, sku, registry_id, supply_id, name)
                               values (%s,%s,%s,%s,%s)
                               on conflict (org_id, sku) do update set registry_id = excluded.registry_id,
                                   supply_id = excluded.supply_id, name = excluded.name,
                                   type_id = null, seen_at = now()""",
                            (org_id, sku, target, sid, name))
            else:
                # «Наименование материала» из накладной становится типом
                # оборудования в выбранной категории — заводим, если такого нет
                tid = (r.get("typeId") or "").strip() or None
                cat_id, sub_id = None, None
                pick = (r.get("catId") or "").strip()
                if pick.startswith("sub:"):
                    sub_id = pick[4:]
                    cur.execute("select category_id from subcategory where id = %s", (sub_id,))
                    got = cur.fetchone()
                    cat_id = got["category_id"] if got else None
                elif pick.startswith("cat:"):
                    cat_id = pick[4:]
                if not tid and name:
                    cur.execute("""select id from item_type where registry_id = %s
                                    and lower(btrim(name)) = lower(btrim(%s))""", (target, name))
                    got = cur.fetchone()
                    if got:
                        tid = got["id"]
                    else:
                        tid = "typ" + secrets.token_hex(5)
                        cur.execute("""insert into item_type (id, name, category_id,
                                                              subcategory_id, registry_id)
                                       values (%s,%s,%s,%s,%s)""",
                                    (tid, name, cat_id, sub_id, target))
                        log.append("новый тип: " + name)
                for k in range(max(1, qty)):
                    item_id = "itm" + secrets.token_hex(6)
                    # одинаковая номенклатура на несколько единиц: 1234567/1, /2, /3…; свой хвост
                    # в накладной — у первой единицы, следующие — дальше по порядку. Свой хвост занят —
                    # ValueError: накладная не проводится целиком, человек видит почему
                    inv = next_inv(cur, org_id, sku if k == 0 else inv_base(sku))
                    cur.execute("""
                        insert into item (id, registry_id, inv, cost, received_at,
                                          type_id, status, notes,
                                          specs, specs_none, document_id, warehouse_id,
                                          updated_by, updated_by_name)
                        values (%s,%s,%s,%s,%s,%s,'На складе',%s,'{}','{}',%s,%s,%s,%s)
                    """, (item_id, target, inv, to_num(r.get("cost")), doc["doc_date"], tid,
                          "накладная " + doc["number"] if doc["number"] else "",
                          did, wh_id, request.user["id"], request.user["name"]))
                    # в истории записи должно быть видно, кто и по какому
                    # документу её завёл — иначе потом не разобраться
                    cur.execute("""insert into item_history (item_id, d, t, staff_id, who)
                                   values (%s,%s,%s,%s,%s)""",
                                (item_id, datetime.date.today().strftime("%d.%m.%Y"),
                                 "Заведено по накладной" +
                                 (" № " + doc["number"] if doc["number"] else "") +
                                 (" от " + doc["doc_date"].strftime("%d.%m.%Y")
                                  if doc["doc_date"] else "") +
                                 (", склад " + wh_code if wh_code else ""),
                                 request.user["id"], request.user["name"]))
                    made["items"] += 1
                log.append("%s — записей: %d" % (name, max(1, qty)))
                cur.execute("""insert into sku_hint (org_id, sku, registry_id, type_id, name)
                               values (%s,%s,%s,%s,%s)
                               on conflict (org_id, sku) do update set registry_id = excluded.registry_id,
                                   type_id = excluded.type_id, name = excluded.name,
                                   supply_id = null, seen_at = now()""",
                            (org_id, sku, target, tid, name))

            # строка проведена: при повторном открытии её пропустим
            r["done"] = True

        # Клиент мог прислать не все строки — например, сотрудник удалил лишнюю
        # из таблицы. Ранее разобранные строки при этом терять нельзя: именно их
        # потом дописывают, когда накладную открывают заново.
        merged, seen = [], set()
        for r in rows:
            key = (r.get("sku") or "") + "|" + (r.get("name") or "")
            seen.add(key)
            merged.append(r)
        for r in (doc["rows_json"] or []):
            key = (r.get("sku") or "") + "|" + (r.get("name") or "")
            if key not in seen:
                merged.append(r)

        cur.execute("""update document set rows_json = %s, status = 'applied',
                              applied_at = now() where id = %s""",
                    (json.dumps(merged, ensure_ascii=False), did))
    return jsonify({"ok": True, "made": made, "log": log})


@app.post("/api/docs/reopen")
@need_perm("admin")
def api_docs_reopen():
    """Открывает уже заведённую накладную, чтобы дописать пропущенное.

    Только администратор: иначе по одному документу заведут технику дважды.
    Строки, заведённые в прошлый раз, помечены и повторно не проводятся.
    """
    d = request.get_json(silent=True) or {}
    did = d.get("id")
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cur.execute("select * from document where id = %s and org_id = %s", (did, org_id))
        doc = cur.fetchone()
        if not doc:
            return jsonify({"error": "not_found"}), 404
        cur.execute("""update document set status = 'parsed', applied_at = null
                        where id = %s""", (did,))
    return jsonify({"ok": True})


@app.post("/api/docs/delete")
@need_perm("docs.edit")
def api_docs_delete():
    """Убирает ошибочно загруженный документ — с причиной и следом в журнале.

    Накладную, по которой уже заведены записи, не удаляем: иначе у техники
    пропадёт основание, откуда она взялась. Сначала удаляют записи.
    """
    d = request.get_json(silent=True) or {}
    did = d.get("id")
    reason = (d.get("reason") or "").strip()
    if len(reason) < 3:
        return jsonify({"error": "reason_required"}), 400

    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cur.execute("select * from document where id = %s and org_id = %s", (did, org_id))
        doc = cur.fetchone()
        if not doc:
            return jsonify({"error": "not_found"}), 404

        cur.execute("select count(*) as n from item where document_id = %s", (did,))
        used = cur.fetchone()["n"]
        cur.execute("select count(*) as n from supply_receipt where document_id = %s", (did,))
        used += cur.fetchone()["n"]
        if used:
            return jsonify({"error": "in_use", "count": used,
                            "message": "По этой накладной заведено записей: %d. "
                                       "Сначала удалите их." % used}), 400

        cfg = _docs_cfg(cur)
        rows = doc["rows_json"] or []
        # тот же журнал, что и для записей учёта: искать потом надо в одном месте
        cur.execute("""
            insert into deletion (org_id, staff_id, who, reason, item_id, registry_id,
                                  registry_name, inv, type_name, status, notes, snapshot)
            values (%s,%s,%s,%s,%s,'','Накладные',%s,%s,'документ',%s,%s)
        """, (org_id, request.user["id"], request.user["name"], reason, did,
              doc["number"] or "", doc["orig_name"] or "",
              "склад " + (doc["warehouse"] or "—") + ", строк: %d" % len(rows),
              json.dumps({"specs": [{"name": "Файл в архиве", "value": doc["path"] or ""},
                                    {"name": "Дата документа", "value": js_date(doc["doc_date"])},
                                    {"name": "Принял", "value": doc["who"] or ""}],
                          "history": [{"d": (doc["at"].strftime("%d.%m.%Y")
                                             if doc["at"] else ""),
                                       "t": "Накладная загружена", "who": doc["who"] or ""}]},
                         ensure_ascii=False)))

        # файл в архиве тоже убираем: документ загружен по ошибке
        removed = False
        try:
            f = Path(cfg["path"]) / doc["path"]
            if doc["path"] and f.exists():
                f.unlink()
                removed = True
        except OSError:
            pass

        cur.execute("delete from document where id = %s", (did,))
    return jsonify({"ok": True, "fileRemoved": removed})


@app.get("/api/docs/<doc_id>/file")
@need_perm("docs.edit")
def api_docs_file(doc_id):
    """Отдаёт сам файл накладной из архива."""
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cfg = _docs_cfg(cur)
        cur.execute("select * from document where id = %s and org_id = %s", (doc_id, org_id))
        doc = cur.fetchone()
    if not doc:
        return jsonify({"error": "not_found"}), 404
    # старые записи могли попасть в базу с обратными косыми — приводим к общему виду
    rel = (doc["path"] or "").replace(chr(92), "/")
    full = Path(cfg["path"]) / rel
    if not rel or not full.exists():
        # голый 404 заставляет гадать; чаще всего папку архива меняли после загрузки
        return jsonify({"error": "file_missing",
                        "message": "Файл не найден по пути «%s». Проверьте папку архива "
                                   "в настройках: если её меняли после загрузки, файл "
                                   "остался в прежней." % full}), 404
    return send_from_directory(cfg["path"], rel, as_attachment=False,
                               download_name=doc["orig_name"])


# ------------------------------------------------------------------ фото моделей

PHOTO_MAX_SIDE = 900          # хватает, чтобы узнать технику; в базе — десятки КБ
PHOTO_MAX_BYTES = 12 * 1024 * 1024


def _model_of_org(cur, model_id, org_id):
    cur.execute("""select m.* from model m join registry r on r.id = m.registry_id
                    where m.id = %s and r.org_id = %s""", (model_id, org_id))
    return cur.fetchone()


@app.post("/api/models/<model_id>/photo")
@need_perm("models.edit")
def api_model_photo_set(model_id):
    """Фотография модели: ужимаем до 900 px по большей стороне и храним в базе."""
    org_id = current_org(request.user)
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"error": "no_file"}), 400
    raw = f.read()
    if len(raw) > PHOTO_MAX_BYTES:
        return jsonify({"error": "too_big", "message": "Файл больше 12 МБ"}), 400
    try:
        from PIL import Image, ImageOps
        import io as _io
        im = Image.open(_io.BytesIO(raw))
        im = ImageOps.exif_transpose(im).convert("RGB")
        im.thumbnail((PHOTO_MAX_SIDE, PHOTO_MAX_SIDE))
        buf = _io.BytesIO()
        im.save(buf, "JPEG", quality=85, optimize=True)
        data = buf.getvalue()
    except Exception:
        return jsonify({"error": "bad_image", "message": "Это не изображение"}), 400
    with db() as conn, conn.cursor() as cur:
        if not _model_of_org(cur, model_id, org_id):
            return jsonify({"error": "not_found"}), 404
        cur.execute("update model set photo = %s, photo_type = 'image/jpeg' where id = %s",
                    (data, model_id))
    return jsonify({"ok": True, "size": len(data)})


@app.post("/api/models/<model_id>/photo/delete")
@need_perm("models.edit")
def api_model_photo_delete(model_id):
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        if not _model_of_org(cur, model_id, org_id):
            return jsonify({"error": "not_found"}), 404
        cur.execute("update model set photo = null, photo_type = '' where id = %s", (model_id,))
    return jsonify({"ok": True})


@app.get("/api/models/<model_id>/photo")
@need_auth
def api_model_photo(model_id):
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        m = _model_of_org(cur, model_id, org_id)
    if not m or not m["photo"]:
        return jsonify({"error": "not_found"}), 404
    resp = make_response(bytes(m["photo"]))
    resp.headers["Content-Type"] = m["photo_type"] or "image/jpeg"
    resp.headers["Cache-Control"] = "private, max-age=60"
    return resp


# ------------------------------------------------------------------ передача по складам

def _wh_label(cur, wh_id):
    if not wh_id:
        return ""
    cur.execute("select code, name from warehouse where id = %s", (wh_id,))
    w = cur.fetchone()
    if not w:
        return ""
    return " · ".join(x for x in ((w["code"] or "").strip(), (w["name"] or "").strip()) if x) or wh_id


def _transfer_row(r):
    return {"id": r["id"], "itemId": r["item_id"] or "", "inv": r["inv"],
            "typeName": r["type_name"], "fromWh": r["from_wh_id"] or "",
            "fromLabel": r["from_label"], "toWh": r["to_wh_id"] or "", "toLabel": r["to_label"],
            "orgId": r["org_id"] or "", "toOrgId": r["to_org_id"] or "",
            "note": r["note"], "origName": r["orig_name"], "hasFile": bool(r["path"]),
            "who": r["who"], "at": r["at"].isoformat() if r["at"] else ""}


def _find_or_make(cur, table, cols, key, make):
    """Строка справочника по названию без учёта регистра — или новая.

    cols/key — условие поиска, make — значения для вставки. Нужна при переезде
    техники в другое учреждение: там свои категории, подкатегории и типы.
    """
    where = " and ".join("%s = %%s" % c for c in cols)
    cur.execute("select id from %s where %s and lower(btrim(name)) = lower(btrim(%%s))"
                % (table, where), tuple(key) + (make["name"],))
    got = cur.fetchone()
    if got:
        return got["id"]
    names = ", ".join(make.keys())
    holes = ", ".join(["%s"] * len(make))
    cur.execute("insert into %s (%s) values (%s)" % (table, names, holes), tuple(make.values()))
    return make["id"]


def _move_item_to_org(cur, it, to_org):
    """Переносит запись в раздел другого учреждения.

    Разделы у каждого учреждения свои (`<учреждение>_<раздел>`), поэтому ищем
    одноимённый по исходному имени, а если его нет — по названию. Тип, категорию и
    подкатегорию заводим там по названиям, если таких ещё нет.

    Характеристики переезжают все. Одноимённая у типа-получателя или его
    подкатегории уже есть — берём её и ничего не заводим (у получателя такое
    оборудование уже описано, менять ему справочник незачем). Нет — заводим
    такую же **у самого типа**: это его собственная характеристика, подкатегория
    и остальные типы получателя не меняются, а дальше её правят как любую другую.
    Возвращает (registry_id, type_id, specs, specs_none, spec_slots, notes,
    model_id, названия заведённых характеристик).
    """
    src_reg = it["registry_id"]
    base = reg_base(src_reg)
    cur.execute("select id, name from registry where org_id = %s and (id = %s or id = %s)",
                (to_org, base, to_org + "_" + base))
    reg = cur.fetchone()
    if not reg:
        cur.execute("select name from registry where id = %s", (src_reg,))
        nm = cur.fetchone()["name"]
        cur.execute("""select id, name from registry where org_id = %s and kind <> 'supplies'
                        and lower(btrim(name)) = lower(btrim(%s))""", (to_org, nm))
        reg = cur.fetchone()
        if not reg:
            raise ValueError("В учреждении-получателе нет раздела «%s» — заведите его там" % nm)
    return _map_item_to_registry(cur, it, reg["id"])


def _map_item_to_registry(cur, it, dst_reg, note_head="Характеристики при передаче: "):
    """Запись -> раздел dst_reg (другого учреждения или свой соседний: «ПК» -> «Оргтехника»): тип, категория,
    подкатегория и модель — по названиям (нет — заводятся), характеристики — все (см. _move_item_to_org).
    -> (registry_id, type_id, specs, specs_none, spec_slots, notes, model_id, названия заведённых характеристик)"""
    type_id, notes, made = None, it["notes"] or "", []
    specs, specs_none = dict(it["specs"] or {}), dict(it["specs_none"] or {})
    slots = dict(it["spec_slots"] or {})
    if it["type_id"]:
        cur.execute("""select t.name, c.name as cat, sc.name as sub from item_type t
                         left join category c on c.id = t.category_id
                         left join subcategory sc on sc.id = t.subcategory_id
                        where t.id = %s""", (it["type_id"],))
        t = cur.fetchone()
        cat_id = sub_id = None
        if t and t["cat"]:
            cat_id = _find_or_make(cur, "category", ["registry_id"], [dst_reg],
                                   {"id": "cat" + secrets.token_hex(5), "name": t["cat"], "registry_id": dst_reg})
        if t and t["sub"] and cat_id:
            sub_id = _find_or_make(cur, "subcategory", ["registry_id", "category_id"], [dst_reg, cat_id],
                                   {"id": "sub" + secrets.token_hex(5), "name": t["sub"],
                                    "category_id": cat_id, "registry_id": dst_reg})
        if t:
            type_id = _find_or_make(cur, "item_type", ["registry_id"], [dst_reg],
                                    {"id": "typ" + secrets.token_hex(5), "name": t["name"],
                                     "category_id": cat_id, "subcategory_id": sub_id,
                                     "registry_id": dst_reg})
        # характеристики: по названию среди тех, что привязаны к найденному типу
        # или его подкатегории; чего там нет — заводим у типа (см. описание выше)
        cur.execute("select id, name from spec where type_id = %s or subcategory_id = %s",
                    (type_id, sub_id or "-"))
        dst = {sp["name"].strip().lower(): sp["id"] for sp in cur.fetchall()}
        # у характеристики, которой может быть несколько, ключ второй строки — «s1#2»
        keys = list(specs.keys()) + list(specs_none.keys()) + list(slots.keys())
        ids = sorted(set(k.split("#", 1)[0] for k in keys))
        cur.execute("select * from spec where id = any(%s) order by sort, name", (ids or [""],))
        src = {sp["id"]: sp for sp in cur.fetchall()}
        pair = {}                       # id характеристики у нас -> id у получателя
        for sid in src:                 # в порядке характеристик источника
            sp = src.get(sid)
            if not sp:                  # характеристику успели удалить — значение и так нигде не видно
                continue
            nm = sp["name"].strip().lower()
            if nm in dst:
                pair[sid] = dst[nm]
                continue
            if not type_id:             # тип у получателя не завёлся — вешать не на что
                continue
            new_id = "spc" + secrets.token_hex(5)
            # правила переезжают как есть, кроме двух вещей: обязательность
            # получателю не навязываем (она требовала бы значения от его прежних
            # записей этого типа), а пул адресов у него свой — привязку снимаем
            cur.execute("""insert into spec (id, name, kind, unit, options, req, uniq, opt,
                                             req_statuses, grp, multi, pool_id, type_id, sort)
                           values (%s,%s,%s,%s,%s,false,%s,%s,'[]'::jsonb,%s,%s,null,%s,
                                   (select coalesce(max(sort), 0) + 1 from spec))""",
                        (new_id, sp["name"], sp["kind"], sp["unit"], json.dumps(sp["options"]),
                         sp["uniq"], sp["opt"], sp["grp"], sp["multi"], type_id))
            dst[nm] = pair[sid] = new_id
            made.append(sp["name"])

        def remap(d):
            """Ключи значений — на характеристики получателя, номер строки сохраняем."""
            out = {}
            for k, v in d.items():
                base, sep, num = k.partition("#")
                if base in pair:
                    out[pair[base] + sep + num] = v
            return out
        # чему пары так и не нашлось (характеристика удалена, тип не завёлся) —
        # по-прежнему уходит в примечание, чтобы значение не пропало совсем
        lost = ["%s=%s" % ((src[k.split("#", 1)[0]]["name"] if k.split("#", 1)[0] in src
                            else k.split("#", 1)[0]), v)
                for k, v in specs.items() if k.split("#", 1)[0] not in pair]
        specs, specs_none, slots = remap(specs), remap(specs_none), remap(slots)
        if lost:
            notes = (notes + "\n" if notes else "") + note_head + "; ".join(lost)

        # у типа-получателя характеристика может быть отключённой (027): значение
        # приехало бы, а в карточке его не видно — возвращаем такие в показ
        cur.execute("select hidden_specs from item_type where id = %s", (type_id,))
        hid = cur.fetchone()["hidden_specs"] or []
        used = set(k.split("#", 1)[0] for k in list(specs) + list(specs_none))
        keep = [h for h in hid if h not in used]
        if len(keep) != len(hid):
            cur.execute("update item_type set hidden_specs = %s where id = %s",
                        (json.dumps(keep), type_id))
    else:
        specs, specs_none, slots = {}, {}, {}
    model_id = None
    if it.get("model_id"):
        cur.execute("select name, note from model where id = %s", (it["model_id"],))
        m = cur.fetchone()
        if m:
            model_id = _find_or_make(cur, "model", ["registry_id"], [dst_reg],
                                     {"id": "mdl" + secrets.token_hex(5), "name": m["name"],
                                      "note": m["note"] or "", "registry_id": dst_reg})
    return dst_reg, type_id, specs, specs_none, slots, notes, model_id, made


@app.post("/api/divisions/merge")
@need_auth
def api_division_merge():
    """«Объединить с…» в «Подразделениях»: всё, что записано на подразделение fromId (сотрудники, техника,
    отделы, здания, списания), переходит на intoId, а его название остаётся у intoId вторым именем — следующая
    загрузка из AD с этой «Организацией» попадёт сюда же (adsync.merge_division)."""
    d = request.get_json(silent=True) or {}
    src, dst = (d.get("fromId") or "").strip(), (d.get("intoId") or "").strip()
    if not can(request.user, "divisions.edit"):
        return jsonify({"error": "forbidden", "message": "Нет права править подразделения"}), 403
    if not src or not dst or src == dst:
        return jsonify({"error": "bad_request", "message": "Выберите, с каким подразделением объединить"}), 400
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cur.execute("select id, name from division where id = any(%s) and org_id = %s", ([src, dst], org_id))
        names = {r["id"]: r["name"] for r in cur.fetchall()}
        if src not in names or dst not in names:
            return jsonify({"error": "not_found", "message": "Подразделение не найдено"}), 404
        adsync.merge_division(cur, src, dst)
        conn.commit()
    return jsonify({"ok": True, "from": names[src], "into": names[dst]})


@app.post("/api/items/registry-move")
@need_auth
def api_item_registry_move():
    """Перенос записи в другой раздел своего учреждения («ПК» -> «Оргтехника», «Сетевое», «Серверное» и обратно).

    Запись та же (id, инв. номер, сотрудник, склад, место, прикреплённое, ремонты, история) — меняется только
    раздел; тип, категория, подкатегория, модель и характеристики — у раздела-получателя по названиям, чего там
    нет — заводится (_map_item_to_registry, как при передаче в другое учреждение). Править нужно оба раздела."""
    d = request.get_json(silent=True) or {}
    item_id, to_reg = (d.get("itemId") or "").strip(), (d.get("registryId") or "").strip()
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cur.execute("""select i.*, r.org_id, r.name as reg_name from item i join registry r on r.id = i.registry_id
                        where i.id = %s""", (item_id,))
        it = cur.fetchone()
        if not it or it["org_id"] != org_id:
            return jsonify({"error": "not_found", "message": "Запись не найдена"}), 404
        cur.execute("select id, name, kind, org_id from registry where id = %s", (to_reg,))
        dst = cur.fetchone()
        if not dst or dst["org_id"] != org_id or dst["kind"] == "supplies":
            return jsonify({"error": "bad_registry", "message": "Выберите раздел оборудования этого учреждения"}), 400
        if dst["id"] == it["registry_id"]:
            return jsonify({"error": "same_registry", "message": "Запись и так в этом разделе"}), 400
        if reg_level(request.user, it["registry_id"]) != "edit" or reg_level(request.user, dst["id"]) != "edit":
            return jsonify({"error": "forbidden", "message": "Нужна правка обоих разделов — «%s» и «%s»"
                            % (it["reg_name"], dst["name"])}), 403
        (_reg, type_id, specs, specs_none, slots, notes, model_id,
         made) = _map_item_to_registry(cur, it, dst["id"], note_head="Характеристики при переносе из «%s»: " % it["reg_name"])
        cur.execute("""update item set registry_id = %s, type_id = %s, specs = %s, specs_none = %s, spec_slots = %s,
                                       notes = %s, model_id = %s,
                                       updated_by = %s, updated_by_name = %s, updated_at = now()
                        where id = %s""",
                    (dst["id"], type_id, json.dumps(specs), json.dumps(specs_none), json.dumps(slots), notes, model_id,
                     request.user["id"], request.user["name"], item_id))
        today = datetime.date.today().strftime("%d.%m.%Y")
        who = (request.user["id"], request.user["name"])
        text = "Перенесено из раздела «%s» в раздел «%s»" % (it["reg_name"], dst["name"])
        if made:
            text += ". Заведены характеристики: " + ", ".join(made)
        cur.execute("insert into item_history (item_id, d, t, staff_id, who) values (%s,%s,%s,%s,%s)",
                    (item_id, today, text) + who)
        conn.commit()
    return jsonify({"ok": True, "registryId": dst["id"], "made": made})


@app.post("/api/types/<type_id>/defaults")
@need_auth
def api_type_defaults(type_id):
    """Типовые значения характеристик наименования: {specs: {id или «id#2»: значение}, none: {id: true}} — подставляются
    в карточку новой записи. Отдельно от /api/cfg, чтобы давно открытая вкладка не затирала их своими.
    Своё у каждой единицы (IP, MAC, из AD, «не повторяется») не храним."""
    d = request.get_json(silent=True) or {}
    specs, none = d.get("specs") or {}, d.get("none") or {}
    if not isinstance(specs, dict) or not isinstance(none, dict):
        return jsonify({"error": "bad_request", "message": "Неверные данные"}), 400
    with db() as conn, conn.cursor() as cur:
        cur.execute("""select t.subcategory_id, t.registry_id, r.org_id from item_type t
                         join registry r on r.id = t.registry_id where t.id = %s""", (type_id,))
        t = cur.fetchone()
        if not t or t["org_id"] != current_org(request.user):
            return jsonify({"error": "not_found", "message": "Наименование не найдено — обновите страницу"}), 404
        if reg_level(request.user, t["registry_id"]) != "edit":
            return jsonify({"error": "forbidden", "message": "Раздел открыт вам только на просмотр"}), 403
        cur.execute("""select id from spec where (type_id = %s or subcategory_id = %s) and not uniq
                          and kind not in ('ip', 'mac', 'adlogin', 'adpc')""", (type_id, t["subcategory_id"]))
        mine = {r["id"] for r in cur.fetchall()}
        out = {"specs": {k: str(v).strip()[:500] for k, v in specs.items()
                         if k.split("#", 1)[0] in mine and str(v or "").strip()},
               "none": {k: True for k, v in none.items() if k in mine and v}}
        if not out["specs"] and not out["none"]:
            out = {}
        cur.execute("update item_type set spec_defaults = %s where id = %s",
                    (json.dumps(out, ensure_ascii=False), type_id))
        conn.commit()
    return jsonify({"ok": True, "defaults": out})


@app.post("/api/registries/delete")
@need_auth
def api_registry_delete():
    """Удаление раздела учреждения — только главным администратором портала, и заводского тоже.

    Пустой раздел (записей нет) удаляется сразу; справочник можно по желанию перенести (intoId). Есть записи —
    нужен intoId, раздел того же учреждения и того же вида: туда переезжает всё — категории, подкатегории, типы с
    характеристиками, модели, наборы, записи (как «В другой раздел», _map_item_to_registry), ремонты, пулы IP,
    подсказки накладных. Потом раздел удаляется и помечается (REG_DELETED), чтобы не вернулся."""
    d = request.get_json(silent=True) or {}
    rid, into = (d.get("registryId") or "").strip(), (d.get("intoId") or "").strip()
    if not request.user.get("owner"):
        return jsonify({"error": "forbidden", "message": "Удалять разделы может только главный администратор"}), 403
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cur.execute("select id, name, kind, org_id from registry where id = any(%s)", ([rid, into],))
        regs = {r["id"]: r for r in cur.fetchall()}
        src = regs.get(rid)
        if not src or src["org_id"] != org_id:
            return jsonify({"error": "not_found", "message": "Раздел не найден"}), 404
        cur.execute("select count(*) as n from registry where org_id = %s", (org_id,))
        if cur.fetchone()["n"] <= 1:
            return jsonify({"error": "last_registry", "message": "Это последний раздел — удалить нельзя"}), 400
        dst = None
        if into:
            dst = regs.get(into)
            if (not dst or dst["org_id"] != org_id or dst["id"] == rid or dst["kind"] == "supplies"
                    or src["kind"] == "supplies"):
                return jsonify({"error": "bad_target", "message": "Выберите раздел оборудования этого учреждения"}), 400
        cur.execute("select * from item where registry_id = %s order by inv", (rid,))
        its = cur.fetchall()
        if its and not dst:
            return jsonify({"error": "need_target", "count": len(its),
                            "message": "В разделе %d записей — выберите, в какой раздел их перенести" % len(its)}), 400
        moved, made = 0, []
        if dst:
            dreg = dst["id"]
            hex5 = lambda: secrets.token_hex(5)  # noqa: E731
            # справочник — по названиям, как при переносе одной записи; чего у получателя нет — заводится
            cats, subs, types = {}, {}, {}
            cur.execute("select id, name from category where registry_id = %s", (rid,))
            for c in cur.fetchall():
                cats[c["id"]] = _find_or_make(cur, "category", ["registry_id"], [dreg],
                                              {"id": "cat" + hex5(), "name": c["name"], "registry_id": dreg})
            cur.execute("select id, name, category_id from subcategory where registry_id = %s", (rid,))
            for s in cur.fetchall():
                if s["category_id"] in cats:
                    subs[s["id"]] = _find_or_make(cur, "subcategory", ["registry_id", "category_id"],
                                                  [dreg, cats[s["category_id"]]],
                                                  {"id": "sub" + hex5(), "name": s["name"],
                                                   "category_id": cats[s["category_id"]], "registry_id": dreg})
            # модели — до записей, чтобы записи нашли их у получателя; одноимённая там уже есть — берём её
            cur.execute("select id, name from model where registry_id = %s", (rid,))
            for mo in cur.fetchall():
                cur.execute("""select id from model where registry_id = %s and lower(btrim(name)) = lower(btrim(%s))""",
                            (dreg, mo["name"]))
                same = cur.fetchone()
                if same:
                    cur.execute("update supply set model_id = %s where model_id = %s", (same["id"], mo["id"]))
                else:
                    cur.execute("update model set registry_id = %s where id = %s", (dreg, mo["id"]))
            # области моделей (любых), указывающие на удаляемый раздел, — на получателя
            cur.execute("""update model_scope set registry_id = %s,
                                  category_id = (%s::jsonb ->> category_id),
                                  subcategory_id = (%s::jsonb ->> subcategory_id)
                            where registry_id = %s""", (dreg, json.dumps(cats), json.dumps(subs), rid))
            # характеристики подкатегорий — на подкатегорию получателя (иначе каждый тип получил бы свою копию)
            cur.execute("select * from spec where subcategory_id = any(%s) order by sort, name", (list(subs) or [""],))
            for sp in cur.fetchall():
                to_sub = subs[sp["subcategory_id"]]
                cur.execute("""select 1 from spec where subcategory_id = %s and lower(btrim(name)) = lower(btrim(%s))""",
                            (to_sub, sp["name"]))
                if cur.fetchone():
                    continue
                cur.execute("""insert into spec (id, name, kind, unit, options, req, uniq, opt,
                                                 req_statuses, grp, multi, pool_id, subcategory_id, sort)
                               values (%s,%s,%s,%s,%s,false,%s,%s,'[]'::jsonb,%s,%s,null,%s,
                                       (select coalesce(max(sort), 0) + 1 from spec))""",
                            ("spc" + hex5(), sp["name"], sp["kind"], sp["unit"], json.dumps(sp["options"]),
                             sp["uniq"], sp["opt"], sp["grp"], sp["multi"], to_sub))
            # типы со всеми характеристиками (и те, у которых записей нет)
            cur.execute("select id, subcategory_id from item_type where registry_id = %s order by name", (rid,))
            for t in cur.fetchall():
                cur.execute("select id from spec where type_id = %s or subcategory_id = %s",
                            (t["id"], t["subcategory_id"] or "-"))
                fake = {"registry_id": rid, "type_id": t["id"], "notes": "", "model_id": None,
                        "specs": {sp["id"]: "" for sp in cur.fetchall()}, "specs_none": {}, "spec_slots": {}}
                res = _map_item_to_registry(cur, fake, dreg)
                types[t["id"]] = res[1]
                made += [n for n in res[7] if n not in made]
            # записи — как «В другой раздел»: id, инв. номер, сотрудник, история, ремонты остаются
            today = datetime.date.today().strftime("%d.%m.%Y")
            who = (request.user["id"], request.user["name"])
            text = "Перенесено из раздела «%s» в раздел «%s» (раздел «%s» удалён)" % (src["name"], dst["name"], src["name"])
            for it in its:
                (_r, type_id, specs, specs_none, slots, notes, model_id,
                 mk) = _map_item_to_registry(cur, it, dreg, note_head="Характеристики при переносе из «%s»: " % src["name"])
                made += [n for n in mk if n not in made]
                cur.execute("""update item set registry_id = %s, type_id = %s, specs = %s, specs_none = %s,
                                               spec_slots = %s, notes = %s, model_id = %s,
                                               updated_by = %s, updated_by_name = %s, updated_at = now()
                                where id = %s""",
                            (dreg, type_id, json.dumps(specs), json.dumps(specs_none), json.dumps(slots), notes,
                             model_id, request.user["id"], request.user["name"], it["id"]))
                cur.execute("insert into item_history (item_id, d, t, staff_id, who) values (%s,%s,%s,%s,%s)",
                            (it["id"], today, text) + who)
                moved += 1
            # остальное, что ссылается на раздел
            cur.execute("update preset set registry_id = %s where registry_id = %s", (dreg, rid))
            cur.execute("""update ip_pool set registry_id = %s, category_id = (%s::jsonb ->> category_id)
                            where registry_id = %s""", (dreg, json.dumps(cats), rid))
            cur.execute("""update sku_hint set registry_id = %s, type_id = (%s::jsonb ->> type_id)
                            where registry_id = %s""", (dreg, json.dumps(types), rid))
            for t in ("repair", "notice", "deletion"):
                cur.execute("update %s set registry_id = %%s where registry_id = %%s" % t, (dreg, rid))
        # права на удалённый раздел больше не нужны
        cur.execute("select id, reg_access from role where reg_access ? %s", (rid,))
        for ro in cur.fetchall():
            acc = dict(ro["reg_access"] or {})
            acc.pop(rid, None)
            cur.execute("update role set reg_access = %s where id = %s", (json.dumps(acc), ro["id"]))
        gone = deleted_regs(cur) | {rid}
        cur.execute("""insert into setting (key, value) values (%s, %s)
                       on conflict (key) do update set value = excluded.value""", (REG_DELETED, json.dumps(sorted(gone))))
        cur.execute("delete from registry where id = %s", (rid,))
        _REG_ORG.clear()
        conn.commit()
    print("Athena: раздел «%s» (%s) удалён — %s" % (
        src["name"], rid, ("записей перенесено в «%s»: %d" % (dst["name"], moved)) if dst else "пустой"), flush=True)
    return jsonify({"ok": True, "name": src["name"], "into": dst["name"] if dst else "", "moved": moved, "made": made})


@app.post("/api/transfer")
@need_auth
def api_transfer():
    """Передаёт единицу оборудования на другой склад.

    Отдельный запрос, а не часть сохранения карточки: вместе с передачей приходит
    файл накладной, а JSON файлов не носит. Порядок в карточке: сначала обычное
    сохранение, потом передача — чтобы сохранение не затёрло новый склад.
    """
    if not can(request.user, "transfers.edit"):
        return jsonify({"error": "forbidden", "need": "transfers.edit",
                        "message": "Передавать технику может тот, кому открыты на правку "
                                   "«Накладные по передаче»"}), 403
    org_id = current_org(request.user)
    item_id = (request.form.get("itemId") or "").strip()
    to_wh = (request.form.get("toWh") or "").strip()
    note = (request.form.get("note") or "").strip()
    f = request.files.get("file")

    with db() as conn, conn.cursor() as cur:
        cur.execute("""select i.*, r.org_id, t.name as type_name from item i
                         join registry r on r.id = i.registry_id
                         left join item_type t on t.id = i.type_id
                        where i.id = %s""", (item_id,))
        it = cur.fetchone()
        if not it or it["org_id"] != org_id:
            return jsonify({"error": "not_found"}), 404
        if reg_level(request.user, it["registry_id"]) != "edit":
            return jsonify({"error": "forbidden"}), 403
        # склад-получатель может быть в другом учреждении — тогда техника уедет туда
        cur.execute("""select w.id, w.org_id, o.name as org_name from warehouse w
                         left join org o on o.id = w.org_id where w.id = %s""", (to_wh,))
        dst = cur.fetchone()
        if not dst:
            return jsonify({"error": "no_warehouse", "message": "Выберите склад-получатель"}), 400
        if to_wh == (it["warehouse_id"] or ""):
            return jsonify({"error": "same_warehouse",
                            "message": "Техника и так на этом складе"}), 400
        to_org = dst["org_id"] or org_id
        cur.execute("select name from org where id = %s", (org_id,))
        _o = cur.fetchone()
        src_org_name = _o["name"] if _o else org_id

        rel, orig = "", ""
        if f and f.filename:
            cfg = _docs_cfg(cur)
            cur.execute("select name from org where id = %s", (org_id,))
            row = cur.fetchone()
            try:
                rel, _full = docscan.store(cfg, org_id, row["name"] if row else org_id,
                                           f.read(), f.filename, sub="передача")
            except (ValueError, OSError) as e:
                return jsonify({"error": "store", "message": str(e)}), 400
            orig = f.filename

        from_label, to_label = _wh_label(cur, it["warehouse_id"]), _wh_label(cur, to_wh)
        cross = to_org != org_id
        if cross:
            # в подписях — учреждения, чтобы в списке было видно, куда уехало
            from_label = (from_label or "—") + " (" + src_org_name + ")"
            to_label = (to_label or "—") + " (" + (dst["org_name"] or to_org) + ")"
            try:
                (dst_reg, dst_type, specs, specs_none, slots,
                 notes, dst_model, made_specs) = _move_item_to_org(cur, it, to_org)
            except ValueError as e:
                return jsonify({"error": "no_registry", "message": str(e)}), 400
        tid = "trf" + secrets.token_hex(6)
        cur.execute("""insert into transfer (id, org_id, to_org_id, item_id, inv, type_name,
                                             from_wh_id, from_label, to_wh_id, to_label, note,
                                             orig_name, path, staff_id, who)
                       values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (tid, org_id, to_org, item_id, it["inv"] or "", it["type_name"] or "",
                     it["warehouse_id"], from_label, to_wh, to_label, note, orig, rel,
                     request.user["id"], request.user["name"]))
        # Переданная техника всегда оказывается «На складе» и без ответственного:
        # сотрудник одного учреждения не работает на технике другого. Так же и
        # внутри учреждения — на новом складе её ещё никому не выдали.
        cur.execute("""update item set warehouse_id = %s, status = 'На складе',
                                       owner_id = null, division_id = null, department_id = null,
                                       holder = 'person', place_id = null, parent_id = null,
                                       hide_attached = false,
                                       master_id = null, status_date = null, status_note = '',
                                       transferred_at = now(),
                                       updated_by = %s, updated_by_name = %s, updated_at = now()
                        where id = %s""", (to_wh, request.user["id"], request.user["name"], item_id))
        detached = []
        if cross:
            cur.execute("""update item set registry_id = %s, type_id = %s, specs = %s,
                                           specs_none = %s, spec_slots = %s, notes = %s,
                                           model_id = %s where id = %s""",
                        (dst_reg, dst_type, json.dumps(specs), json.dumps(specs_none),
                         json.dumps(slots), notes, dst_model, item_id))
            # Прикреплённая техника за основной в другое учреждение не уезжает: это
            # отдельные записи на балансе нашего учреждения, и списать их с учёта
            # передачей одного системного блока нельзя. Поэтому открепляем: остаются
            # на своём складе, «На складе» и без ответственного — ответственного они
            # брали от основного, а его больше нет. Установленные материалы наоборот
            # остаются с техникой: они уже списаны и отдельной записи не имеют.
            detached = _detach_children(cur, it, to_label, request.user)
        else:
            _follow_parent(cur, item_id, request.user)

        today = datetime.date.today().strftime("%d.%m.%Y")
        who = (request.user["id"], request.user["name"])
        if it["owner_id"] or it["division_id"] or it["department_id"]:
            cur.execute("""select p.name as p, d.name as d, dep.name as dep
                             from (select 1) x
                             left join person p on p.id = %s
                             left join division d on d.id = %s
                             left join department dep on dep.id = %s""",
                        (it["owner_id"], it["division_id"], it["department_id"]))
            w = cur.fetchone()
            cur.execute("""insert into item_history (item_id, d, t, staff_id, who)
                           values (%s,%s,%s,%s,%s)""",
                        (item_id, today, "Снято с сотрудника при передаче: " +
                         ", ".join(x for x in ((w["p"] or "—"), w["d"] or "", w["dep"] or "") if x)) + who)
        if (it["status"] or "") != "На складе":
            cur.execute("""insert into item_history (item_id, d, t, staff_id, who)
                           values (%s,%s,%s,%s,%s)""",
                        (item_id, today, "Статус: %s → На складе" % (it["status"] or "—")) + who)
        text = "Передано со склада %s на склад %s" % (from_label or "—", to_label or "—")
        if note:
            text += ". Примечание: " + note
        if orig:
            text += " (накладная " + orig + ")"
        cur.execute("""insert into item_history (item_id, d, t, staff_id, who, transfer_id)
                       values (%s,%s,%s,%s,%s,%s)""",
                    (item_id, today, text) + who + (tid,))
        if cross and made_specs:
            # получателю этой характеристики не хватало — чтобы значение не пропало,
            # она заведена у его типа; в истории видно, что именно добавилось
            cur.execute("""insert into item_history (item_id, d, t, staff_id, who)
                           values (%s,%s,%s,%s,%s)""",
                        (item_id, today, "Характеристики заведены у типа получателя: " +
                         ", ".join(made_specs)) + who)
        if detached:
            cur.execute("""insert into item_history (item_id, d, t, staff_id, who)
                           values (%s,%s,%s,%s,%s)""",
                        (item_id, today, "Откреплено при передаче: " +
                         ", ".join(x["label"] for x in detached)) + who)
        cur.execute("select * from transfer where id = %s", (tid,))
        return jsonify({"ok": True, "transfer": _transfer_row(cur.fetchone()),
                        "detached": detached})


@app.get("/api/transfers")
@need_auth
def api_transfers():
    """Накладные по передаче текущего учреждения, новые сверху."""
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cur.execute("""select * from transfer where org_id = %s or to_org_id = %s
                        order by at desc limit 1000""", (org_id, org_id))
        return jsonify({"transfers": [_transfer_row(r) for r in cur.fetchall()]})


@app.post("/api/transfers/delete")
@need_perm("admin")
def api_transfer_delete():
    """Запись о передаче убирает только администратор и только с причиной.

    Сама техника остаётся там, куда её передали: удаляется документ и строка
    списка, а в журнал удалений ложится снимок, чтобы потом было с чем сверять.
    Строка в истории карточки остаётся, но ссылка на файл из неё пропадает.
    """
    d = request.get_json(silent=True) or {}
    tid = (d.get("id") or "").strip()
    reason = (d.get("reason") or "").strip()
    if len(reason) < 3:
        return jsonify({"error": "reason_required", "message": "Укажите причину удаления"}), 400
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cur.execute("select * from transfer where id = %s and (org_id = %s or to_org_id = %s)",
                    (tid, org_id, org_id))
        t = cur.fetchone()
        if not t:
            return jsonify({"error": "not_found"}), 404
        # из «Истории передач» передачу с накладной не удалить: документ
        # убирают там, где его видно — на экране «Накладные по передаче»
        if (d.get("source") or "") == "hist" and t["path"]:
            return jsonify({"error": "has_doc",
                            "message": "У этой передачи есть накладная — удаляйте её на "
                                       "экране «Накладные по передаче»"}), 400
        cfg = _docs_cfg(cur)
        cur.execute("""
            insert into deletion (org_id, staff_id, who, reason, item_id, registry_id,
                                  registry_name, inv, type_name, status, notes, snapshot)
            values (%s,%s,%s,%s,%s,'','Передачи',%s,%s,'передача',%s,%s)
        """, (org_id, request.user["id"], request.user["name"], reason, tid,
              t["inv"] or "", t["type_name"] or "",
              "со склада %s на склад %s" % (t["from_label"] or "—", t["to_label"] or "—") +
              (", накладная " + t["orig_name"] if t["orig_name"] else ", без накладной"),
              json.dumps({"specs": [{"name": "Откуда", "value": t["from_label"] or ""},
                                    {"name": "Куда", "value": t["to_label"] or ""},
                                    {"name": "Примечание к передаче", "value": t["note"] or ""},
                                    {"name": "Файл в архиве", "value": t["path"] or ""},
                                    {"name": "Запись учёта", "value": t["item_id"] or ""}],
                          "history": [{"d": t["at"].strftime("%d.%m.%Y %H:%M") if t["at"] else "",
                                       "t": "Передача выполнена", "who": t["who"] or ""}]},
                         ensure_ascii=False)))
        cur.execute("update item_history set transfer_id = null where transfer_id = %s", (tid,))
        cur.execute("delete from transfer where id = %s", (tid,))
    if t["path"]:
        try:
            full = Path(cfg["path"]) / t["path"].replace(chr(92), "/")
            if full.exists():
                full.unlink()
        except OSError:
            pass
    return jsonify({"ok": True})


@app.get("/api/warehouses/all")
@need_auth
def api_warehouses_all():
    """Склады всех учреждений — для выбора получателя при передаче."""
    with db() as conn, conn.cursor() as cur:
        cur.execute("""select w.id, w.code, w.name, w.org_id, o.name as org_name
                         from warehouse w left join org o on o.id = w.org_id
                        order by o.sort, o.name, w.code, w.name""")
        return jsonify({"warehouses": [{"id": r["id"], "code": r["code"], "name": r["name"],
                                        "orgId": r["org_id"] or "", "orgName": r["org_name"] or ""}
                                       for r in cur.fetchall()]})


@app.get("/api/transfers/<tid>/file")
@need_auth
def api_transfer_file(tid):
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cfg = _docs_cfg(cur)
        cur.execute("select * from transfer where id = %s and (org_id = %s or to_org_id = %s)",
                    (tid, org_id, org_id))
        t = cur.fetchone()
    if not t:
        return jsonify({"error": "not_found"}), 404
    rel = (t["path"] or "").replace(chr(92), "/")
    full = Path(cfg["path"]) / rel
    if not rel or not full.exists():
        return jsonify({"error": "file_missing",
                        "message": "Файл не найден по пути «%s». Проверьте папку архива "
                                   "в настройках: если её меняли после загрузки, файл "
                                   "остался в прежней." % full}), 404
    return send_from_directory(cfg["path"], rel, as_attachment=False, download_name=t["orig_name"])


@app.get("/api/files")
@need_auth
def api_files():
    """Общий раздел портала «Файлы» (portal/views/files.py): приходные накладные (тем, кто их ведёт — docs.edit,
    как и сам файл) и накладные по передаче текущего учреждения, новые сверху; q — по имени, номеру, поставщику,
    инв. номеру. Ответ: items [{src, name, kind, size, at, who, ctx, ctx_url, open, dl}]."""
    org_id = current_org(request.user)
    q = " ".join((request.args.get("q") or "").split())[:100].lower()
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    base, limit, items, more = request.script_root, 500, [], False
    with db() as conn, conn.cursor() as cur:
        if "docs.edit" in request.user["perms"]:
            cur.execute("""select id, number, doc_date, supplier, orig_name, size_bytes, who, at from document
                            where org_id = %s and path <> ''
                              and (%s = '' or lower(orig_name) like %s or lower(number) like %s
                                   or lower(supplier) like %s)
                            order by at desc limit %s""", (org_id, q, like, like, like, limit + 1))
            rows = cur.fetchall()
            more = len(rows) > limit
            for r in rows[:limit]:
                ctx = "Накладная" + (" № " + r["number"] if r["number"] else "") + \
                      (" — " + r["supplier"] if r["supplier"] else "")
                url = "%s/api/docs/%s/file" % (base, r["id"])
                items.append({"src": "adoc", "name": r["orig_name"] or ctx, "kind": "Приходная накладная",
                              "size": r["size_bytes"], "at": r["at"].isoformat() if r["at"] else "",
                              "who": r["who"] or "", "ctx": ctx,
                              "ctx_note": "от " + r["doc_date"].strftime("%d.%m.%Y") if r["doc_date"] else "",
                              "ctx_url": base + "/docs", "open": url, "dl": url})
        cur.execute("""select id, inv, type_name, from_label, to_label, orig_name, who, at from transfer
                        where (org_id = %s or to_org_id = %s) and path <> ''
                          and (%s = '' or lower(orig_name) like %s or lower(inv) like %s
                               or lower(type_name) like %s or lower(to_label) like %s)
                        order by at desc limit %s""", (org_id, org_id, q, like, like, like, like, limit + 1))
        rows = cur.fetchall()
        more = more or len(rows) > limit
        for r in rows[:limit]:
            url = "%s/api/transfers/%s/file" % (base, r["id"])
            items.append({"src": "axfer", "name": r["orig_name"] or "Накладная по передаче", "kind": "Накладная по передаче",
                          "size": None, "at": r["at"].isoformat() if r["at"] else "", "who": r["who"] or "",
                          "ctx": " ".join(x for x in (r["type_name"], r["inv"]) if x) or "Передача",
                          "ctx_note": " → ".join(x for x in (r["from_label"], r["to_label"]) if x),
                          "ctx_url": base + "/transfers", "open": url, "dl": url})
    return jsonify({"items": items, "more": more})


# ------------------------------------------------------------------ Active Directory

def target_org(user, want):
    """Учреждение, с которым работает запрос.

    Явный выбор нужен, чтобы загрузка из домена не уехала не туда: человек
    смотрит одно учреждение, а грузит в другое. Чужое не отдаём — проверяем
    по тому же списку доступных, что и везде.
    """
    allowed = [o["id"] for o in orgs_of(user)]
    want = (want or "").strip()
    if want:
        return want if want in allowed else None
    return current_org(user)


def _setting_get(cur, key):
    cur.execute("select value from setting where key = %s", (key,))
    r = cur.fetchone()
    return r["value"] if r else None


def _setting_set(cur, key, value):
    cur.execute("""insert into setting (key, value) values (%s, %s)
                   on conflict (key) do update set value = excluded.value""",
                (key, json.dumps(value, ensure_ascii=False)))


def _ldap_conn(cur):
    """Подключение LDAP — одно на всю установку (setting.ldap).

    Раньше сервер, база и служебная учётка жили в настройках каждого учреждения.
    Если общего подключения ещё нет, берём его оттуда — у учреждения, чьи
    настройки брал вход через домен, иначе у первого с заполненным сервером.
    """
    saved = _setting_get(cur, "ldap")
    if saved is not None:
        return adsync.merge_conn(saved)
    # прежние настройки входа помнят, чьё подключение брал вход
    prefer = (_setting_get(cur, "adauth") or {}).get("orgId") or ""
    cur.execute("select org_id, value from org_setting where key = 'ldap'")
    olds = [r for r in cur.fetchall() if (r["value"] or {}).get("server")]
    olds.sort(key=lambda r: (r["org_id"] != prefer, r["org_id"]))
    conn = adsync.conn_from_legacy(olds[0]["value"] if olds else {})
    if olds:
        _setting_set(cur, "ldap", conn)
    return conn


def _ldap_cfg(cur, org_id):
    """Подключение + настройки загрузки учреждения (подразделение, признак)."""
    conn = _ldap_conn(cur)
    load = dict(org_setting_get(cur, org_id, "ldap") or {})
    # прежняя своя база учреждения, если она уже общей, становится его подразделением
    old = (load.get("baseDn") or "").strip()
    if old and not (load.get("ou") or "").strip() and \
            old.lower() != (conn.get("baseDn") or "").strip().lower():
        load["ou"] = old
    return adsync.merge_config(conn, load)


def _ldap_status(ok, message="", extra=None):
    st = {"ok": bool(ok), "at": datetime.datetime.now().isoformat(timespec="seconds"),
          "message": message}
    st.update(extra or {})
    return st


@app.get("/api/ldap/conn")
@need_any("ad.view", "ad.sync", "staff.manage")
def api_ldap_conn_get():
    with db() as conn, conn.cursor() as cur:
        c = _ldap_conn(cur)
        status = _setting_get(cur, "ldap_status")
    return jsonify({"config": adsync.public_config(c), "status": status})


@app.post("/api/ldap/conn")
@need_perm("admin")
@no_lead
def api_ldap_conn_save():
    """Подключение LDAP — только администратор: от него зависит и вход."""
    d = request.get_json(silent=True) or {}
    with db() as conn, conn.cursor() as cur:
        c = _ldap_conn(cur)
        for k in ("server", "baseDn", "userBase", "user", "mode"):
            if k in d:
                c[k] = str(d[k] or "").strip()
        for k in ("port", "connectTimeout", "opTimeout"):
            if k in d:
                try:
                    c[k] = int(d[k] or 0)
                except (TypeError, ValueError):
                    c[k] = 0
        if "enabled" in d:
            c["enabled"] = bool(d["enabled"])
        # пустое поле пароля означает «оставить прежний», а не «стереть»
        if d.get("password"):
            c["password"] = str(d["password"])
        if d.get("clearPassword"):
            c["password"] = ""
        c = adsync.merge_conn(c)
        _setting_set(cur, "ldap", c)
    return jsonify({"ok": True, "config": adsync.public_config(c)})


@app.post("/api/ldap/conn/test")
@need_any("admin", "ad.sync")
@no_lead
def api_ldap_conn_test():
    """Проверка подключения: сервер, вход служебной учёткой, чтение Base DN."""
    with db() as conn, conn.cursor() as cur:
        c = adsync.merge_config(_ldap_conn(cur))
    try:
        res = adsync.test_connection(c)
        st = _ldap_status(True, "", res)
    except Exception as e:
        st = _ldap_status(False, str(e))
    with db() as conn, conn.cursor() as cur:
        _setting_set(cur, "ldap_status", st)
    if not st["ok"]:
        return jsonify({"error": "ldap", "message": st["message"], "check": st}), 400
    return jsonify({"ok": True, "check": st})


@app.get("/api/ldap/users")
@need_perm("staff.manage")
def api_ldap_users():
    """Подсказки для «Пользователей ИТ»: люди из AD по части логина, ФИО или почты."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify({"users": []})
    with db() as conn, conn.cursor() as cur:
        c = adsync.merge_config(_ldap_conn(cur))
        cur.execute("select id, full_name, lower(login) as login from staff where login is not null")
        used = {r["login"]: {"id": r["id"], "name": r["full_name"]} for r in cur.fetchall()}
    try:
        found = adsync.search_users(c, q, limit=20)
    except Exception as e:
        return jsonify({"error": "ldap", "message": str(e)}), 400
    for p in found:
        p["used"] = used.get(p["login"].lower())
        p.pop("guid", None)
    return jsonify({"users": found})


@app.get("/api/persons/<pid>/requests")
@need_auth
def api_person_requests(pid):
    """Заявки на сотрудника из программы «Mercury»: на что сделаны и исполнены ли."""
    org_ids = [o["id"] for o in orgs_of(request.user)]
    with db() as conn, conn.cursor() as cur:
        cur.execute("select name, email, ad_guid from person where id = %s and org_id = any(%s)",
                    (pid, org_ids or [""]))
        p = cur.fetchone()
    if not p:
        return jsonify({"error": "not_found"}), 404
    try:
        return jsonify(zayavki.person_info(p, request.host.rsplit(":", 1)[0].strip("[]")))
    except zayavki.Error as e:
        return jsonify({"error": "zayavki", "message": str(e)}), 502


def _persons_ad(pids):
    """Учётная запись и компьютеры сотрудников в AD — для характеристик вида «из AD» (item-card.js adFill, bulkAdFill).

    Логин — из общего списка сотрудников портала (core.employees: по связи person.employee_id, иначе по objectGUID).
    Компьютеры — у которых в «Описании» AD Ф.И.О. сотрудника, и названные по схеме из логина: II.Ivanov →
    IVANOV-II (portal/adm.py pcs_of) — так находятся и старые ПК без «Описания». Ответ — {person.id: {login, fio,
    pcs, guess}} только по своим организациям и message, если AD недоступен: логин тогда всё равно приходит.
    """
    org_ids = [o["id"] for o in orgs_of(request.user)]
    with db() as conn, conn.cursor() as cur:
        cur.execute("select id, name, ad_guid, employee_id from person where id = any(%s) and org_id = any(%s)",
                    (list(pids), org_ids or [""]))
        people = cur.fetchall()
    out = {p["id"]: {"login": "", "fio": p["name"], "pcs": [], "guess": []} for p in people}
    if not people:
        return out, ""
    try:
        from portal import adm
    except ImportError:  # Athena без портала
        return out, "AD доступен только внутри портала"
    with sso._state["pool"].connection() as cdb:
        for p in people:
            e = None
            if p["employee_id"]:
                e = cdb.one("SELECT name, login FROM employees WHERE id = :i", i=p["employee_id"])
            if not e and p["ad_guid"]:
                e = cdb.one("SELECT name, login FROM employees WHERE lower(ad_guid) = lower(:g) "
                            "ORDER BY active DESC, id DESC LIMIT 1", g=p["ad_guid"])
            if e:
                o = out[p["id"]]
                o["login"] = e["login"] or ""
                o["fio"] = e["name"] or o["fio"]
                o["guess"] = adm.pc_names_of_login(o["login"])[:1]
        cfg = adm.settings(cdb)
    ids = list(out)
    try:
        found = adm.pcs_for(cfg, [(out[i]["fio"], out[i]["login"]) for i in ids])
    except Exception as ex:  # noqa: BLE001 — AD недоступен или папки не заданы: логин всё равно отдаём
        return out, "AD не ответил: %s" % ex
    for i, pcs in zip(ids, found):
        out[i]["pcs"] = [{"name": x["name"], "os": x["os"], "disabled": x["disabled"], "lastLogon": x["last_logon"],
                          "by": x.get("by") or "fio"} for x in pcs]
    return out, ""


@app.get("/api/persons/<pid>/ad")
@need_auth
def api_person_ad(pid):
    """Одного сотрудника — карточка техники: {login, fio, pcs, guess, message}."""
    res, msg = _persons_ad([pid])
    if pid not in res:
        return jsonify({"error": "not_found"}), 404
    return jsonify(dict(res[pid], message=msg))


@app.post("/api/persons/ad")
@need_auth
def api_persons_ad():
    """Многих разом — «Изменить… → Из AD» над выбранными записями: {ids: [...]} → {people: {id: {...}}, message}."""
    ids = (request.get_json(silent=True) or {}).get("ids") or []
    ids = list(dict.fromkeys(str(x) for x in ids if x))[:2000]
    res, msg = _persons_ad(ids)
    return jsonify({"people": res, "message": msg})


def _staff_by_login(cur, login):
    cur.execute("""select id, full_name, auth, active from staff
                    where lower(login) = lower(%s)""", (login,))
    return cur.fetchone()


@app.post("/api/ldap/login-test")
@need_perm("admin")
@no_lead
def api_ldap_login_test():
    """Проверка входа: администратор вводит доменный логин и пароль."""
    d = request.get_json(silent=True) or {}
    with db() as conn, conn.cursor() as cur:
        ldap_cfg = adsync.merge_config(_ldap_conn(cur))
    try:
        who = adsync.authenticate(ldap_cfg, d.get("login") or "", d.get("password") or "")
    except Exception as e:
        return jsonify({"error": "ldap", "message": str(e)}), 400
    # 400, а не 401: на 401 страница считает, что сессия кончилась, и выкидывает
    # администратора на экран входа посреди проверки
    if not who:
        return jsonify({"error": "bad_credentials",
                        "message": "Домен не принял логин и пароль или учётная запись отключена"}), 400
    with db() as conn, conn.cursor() as cur:
        row = _staff_by_login(cur, who["login"])
    # домен-то принял, а войти всё равно не выйдет, если человека нет в «Пользователях
    # ИТ» или он заведён там со своим паролем, а не через LDAP
    staff = None
    if row:
        staff = {"name": row["full_name"], "auth": row["auth"] or "local",
                 "active": bool(row["active"]), "first": row["id"] == FIRST_STAFF}
    return jsonify({"ok": True, "who": who, "staff": staff})


@app.get("/api/ldap")
@need_any("ad.view", "ad.sync")
def api_ldap_get():
    """Настройки загрузки сотрудников выбранного учреждения."""
    org_id = target_org(request.user, request.args.get("orgId"))
    if not org_id:
        return jsonify({"error": "forbidden", "message": "Учреждение недоступно"}), 403
    with db() as conn, conn.cursor() as cur:
        cfg = _ldap_cfg(cur, org_id)
        last = org_setting_get(cur, org_id, "ldap_last")
    load = {k: cfg[k] for k in adsync.LOAD_DEFAULTS}
    return jsonify({"config": load, "baseDn": cfg.get("baseDn") or "",
                    "ready": bool(cfg.get("server") and cfg.get("enabled")),
                    "last": last, "orgId": org_id})


@app.post("/api/ldap")
@need_perm("ad.sync")
def api_ldap_save():
    data = request.get_json(silent=True) or {}
    org_id = target_org(request.user, data.get("orgId"))
    if not org_id:
        return jsonify({"error": "forbidden", "message": "Учреждение недоступно"}), 403
    with db() as conn, conn.cursor() as cur:
        cfg = _ldap_cfg(cur, org_id)
        load = {k: cfg[k] for k in adsync.LOAD_DEFAULTS}
        for k in ("ou", "markAttr", "markValue"):
            if k in data:
                load[k] = str(data[k] or "").strip()
        for k in ("skipDisabled", "subtree"):
            if k in data:
                load[k] = bool(data[k])
        load = adsync.merge_load(load)
        org_setting_set(cur, org_id, "ldap", load)
    return jsonify({"ok": True, "config": load, "orgId": org_id})


@app.post("/api/ldap/test")
@need_perm("ad.sync")
def api_ldap_test():
    """Проверка: подключиться, войти и показать первые несколько человек."""
    org_id = target_org(request.user, (request.get_json(silent=True) or {}).get("orgId"))
    if not org_id:
        return jsonify({"error": "forbidden", "message": "Учреждение недоступно"}), 403
    with db() as conn, conn.cursor() as cur:
        cfg = _ldap_cfg(cur, org_id)
    try:
        res = adsync.probe(cfg, limit=5)
    except Exception as e:
        return jsonify({"error": "ldap", "message": str(e)}), 400
    # base отдаём тот, который домен выдал на самом деле: название подразделения
    # из настроек разворачивается в полный DN, и это видно администратору
    return jsonify({"ok": True, "filter": res["filter"],
                    "base": res["base"], "sample": res["sample"]})


@app.post("/api/ldap/sync")
@need_perm("ad.sync")
def api_ldap_sync():
    """Своей загрузки у «Учёта» больше нет: одна загрузка на портал по общим правилам (portal/ad.py run_sync)."""
    return jsonify({"error": "moved", "message": "Сотрудники загружаются из AD одной загрузкой на весь портал: "
                                                 "«Администрирование» → «Active Directory» → «Загрузить сотрудников»"}), 409


@app.post("/api/staff")
@need_perm("staff.manage")
def api_staff():
    """Создание и правка учётных записей сотрудников ИТ."""
    s = request.get_json(silent=True) or {}
    sid = s.get("id")
    if not sid or not (s.get("name") or "").strip():
        return jsonify({"error": "bad_request"}), 400
    if sid == FIRST_STAFF:
        # первая учётка: входит своим паролем, всегда включена и остаётся администратором
        s["auth"], s["active"], s["role"] = "local", True, "role_admin"
        if not (s.get("login") or "").strip():
            return jsonify({"error": "bad_value",
                            "message": "У первой учётной записи должен быть логин"}), 400
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            insert into staff (id, full_name, position, login, role_id, is_master, active,
                               org_id)
            values (%s,%s,%s,%s,%s,%s,%s,%s)
            on conflict (id) do update set
              full_name = excluded.full_name, position = excluded.position,
              login = excluded.login, role_id = excluded.role_id,
              is_master = excluded.is_master, active = excluded.active,
              org_id = excluded.org_id
        """, (sid, s["name"].strip(), s.get("position", ""), (s.get("login") or "").strip() or None,
              s.get("role") or None, s.get("role") == "role_master", bool(s.get("active", True)),  # мастер = роль «Мастер»
              s.get("orgId") or None))
        # откуда пароль: «ad» — проверяет домен, свой пароль стирается.
        # Не прислали — оставляем как было, а не сбрасываем на «local».
        if "auth" in s:
            auth = "ad" if s.get("auth") == "ad" else "local"
            cur.execute("update staff set auth = %s where id = %s", (auth, sid))
        else:
            cur.execute("select coalesce(auth, 'local') as auth from staff where id = %s", (sid,))
            auth = cur.fetchone()["auth"]
        if auth == "ad":
            cur.execute("update staff set pass_hash = null where id = %s", (sid,))
        elif s.get("password"):
            cur.execute("update staff set pass_hash = %s where id = %s",
                        (hash_password(s["password"]), sid))
    return jsonify({"ok": True})


@app.post("/api/staff/delete")
@need_perm("staff.manage")
def api_staff_delete():
    sid = (request.get_json(silent=True) or {}).get("id")
    if sid == request.user["id"]:
        return jsonify({"error": "self"}), 400
    if sid == FIRST_STAFF:
        return jsonify({"error": "first", "message": "Первую учётную запись удалить нельзя: "
                        "она входит всегда, даже когда домен недоступен"}), 400
    with db() as conn, conn.cursor() as cur:
        cur.execute("delete from staff where id = %s", (sid,))
    return jsonify({"ok": True})


@app.post("/api/roles")
@need_perm("staff.manage")
def api_roles():
    r = request.get_json(silent=True) or {}
    rid = r.get("id")
    if not rid or not (r.get("name") or "").strip():
        return jsonify({"error": "bad_request"}), 400
    perms = [p for p in (r.get("perms") or []) if p in PERM_CODES]
    # «none» нужен только справочникам: у них по умолчанию просмотр
    access = {k: v for k, v in (r.get("regAccess") or {}).items()
              if v in ("view", "edit") or (v == "none" and k.startswith("@"))}
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            insert into role (id, name, descr, perms, reg_access, builtin)
            values (%s,%s,%s,%s,%s,false)
            on conflict (id) do update set
              name = excluded.name, descr = excluded.descr,
              perms = excluded.perms, reg_access = excluded.reg_access
        """, (rid, r["name"].strip(), r.get("descr", ""), json.dumps(perms), json.dumps(access)))
    return jsonify({"ok": True})


@app.post("/api/roles/delete")
@need_perm("staff.manage")
def api_roles_delete():
    rid = (request.get_json(silent=True) or {}).get("id")
    with db() as conn, conn.cursor() as cur:
        cur.execute("select builtin from role where id = %s", (rid,))
        row = cur.fetchone()
        if not row:
            return jsonify({"ok": True})
        if row["builtin"]:
            return jsonify({"error": "builtin"}), 400
        cur.execute("select count(*) as n from staff where role_id = %s", (rid,))
        if cur.fetchone()["n"]:
            return jsonify({"error": "in_use"}), 400
        cur.execute("delete from role where id = %s", (rid,))
    return jsonify({"ok": True})


DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _nom_rows(ids):
    """Данные наклеек «Номенк.» из базы — в том порядке, в каком пришли номера.

    Список приходит номерами записей, а содержимое берётся из базы: так в
    документ попадает то, что в учёте, а не то, что успело устареть на странице.
    Чужие учреждения отсекаются по registry.org_id.
    """
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cur.execute("""select i.id, i.inv, i.warehouse_id, t.name as type_name,
                              w.code as wh_code, w.name as wh_name
                         from item i
                         join registry r on r.id = i.registry_id
                         left join item_type t on t.id = i.type_id
                         left join warehouse w on w.id = i.warehouse_id
                        where i.id = any(%s) and r.org_id = %s""", (ids, org_id))
        by_id = {r["id"]: r for r in cur.fetchall()}
    rows = []
    for i in ids:
        r = by_id.get(i)
        if not r:
            continue
        wh = " ".join(x for x in ((r["wh_code"] or "").strip(), (r["wh_name"] or "").strip()) if x)
        rows.append({"inv": r["inv"] or "", "type": r["type_name"] or "", "warehouse": wh})
    return rows


def _nom_name(rows, ext):
    """Из карточки печатают одну запись — пусть и файл зовётся по её номеру."""
    if len(rows) == 1 and rows[0]["inv"]:
        return "Номенклатура %s.%s" % (re.sub(r"[\/:*?\"<>|]", "-", rows[0]["inv"]), ext)
    return "Номенклатура %s.%s" % (datetime.date.today().strftime("%d.%m.%Y"), ext)


@app.post("/api/items/nomenclature")
@need_auth
def api_items_nom():
    """Наклейки «Номенк.» в Word — по выбранным записям."""
    ids = (request.get_json(silent=True) or {}).get("ids") or []
    ids = [str(x) for x in ids][:2000]
    if not ids:
        return jsonify({"error": "empty", "message": "Нечего печатать"}), 400
    rows = _nom_rows(ids)
    if not rows:
        return jsonify({"error": "not_found", "message": "Записи не найдены"}), 404
    try:
        data = actdoc.build_nom(rows)
    except ValueError as e:
        return jsonify({"error": "no_template", "message": str(e)}), 500
    return send_file(io.BytesIO(data), as_attachment=True, mimetype=DOCX_MIME,
                     download_name=_nom_name(rows, "docx"))


def _nom_page_error(text, code):
    """Ошибка для вкладки браузера: там открыт адрес, а не страница приложения,
    и голый JSON человеку ничего бы не сказал."""
    html = ('<!doctype html><meta charset="utf-8"><title>Номенклатура</title>'
            '<body style="font:16px system-ui,sans-serif;padding:40px">'
            '<h2>Наклейку не получилось открыть</h2><p>%s</p></body>'
            % text.replace("&", "&amp;").replace("<", "&lt;"))
    return make_response(html, code, {"Content-Type": "text/html; charset=utf-8"})


@app.get("/api/items/nomenclature.pdf")
@need_auth
def api_items_nom_pdf():
    """Наклейки «Номенк.» в PDF — открываются во вкладке браузера и печатаются оттуда.

    Отдаём «на просмотр» (inline) и запрещаем кеш: файл не скачивается и нигде
    не остаётся — закрыли вкладку, и его нет.
    """
    ids = [x for x in (request.args.get("ids") or "").split(",") if x][:2000]
    if not ids:
        return _nom_page_error("Нечего печатать — не выбрана ни одна запись.", 400)
    rows = _nom_rows(ids)
    if not rows:
        return _nom_page_error("Записи не найдены — возможно, их уже удалили.", 404)
    try:
        data = actdoc.build_nom_pdf(rows)
    except ValueError as e:
        return _nom_page_error(str(e), 500)
    resp = send_file(io.BytesIO(data), mimetype="application/pdf", as_attachment=False,
                     download_name=_nom_name(rows, "pdf"))
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ------------------------------------------------- шаблоны акта на списание

def _tpl_row(r):
    return {"id": r["id"], "name": r["name"], "note": r["note"],
            "origName": r["orig_name"], "who": r["who"], "size": r["size"],
            "at": r["at"].isoformat() if r["at"] else ""}


@app.get("/api/acttpl")
@need_auth
def api_acttpl():
    """Шаблоны своего учреждения. Сам файл не отдаём — только описание."""
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cur.execute("""select id, name, note, orig_name, who, at,
                              octet_length(data) as size
                         from act_template where org_id = %s
                        order by lower(btrim(name))""", (org_id,))
        return jsonify({"templates": [_tpl_row(r) for r in cur.fetchall()]})


@app.post("/api/acttpl")
@need_perm("acttpl.edit")
def api_acttpl_save():
    """Добавить шаблон или поправить у заведённого название, примечание, файл.

    Приходит form-data: JSON файлов не носит. Файл обязателен только для
    нового шаблона — у старого без него меняются лишь подписи.
    """
    org_id = current_org(request.user)
    tid = (request.form.get("id") or "").strip()
    name = (request.form.get("name") or "").strip()
    note = (request.form.get("note") or "").strip()
    f = request.files.get("file")
    if not name:
        return jsonify({"error": "bad_value", "message": "Дайте шаблону название"}), 400
    data = f.read() if (f and f.filename) else None
    if data is not None:
        try:
            actdoc.check(data)
        except ValueError as e:
            return jsonify({"error": "bad_file", "message": str(e)}), 400
    with db() as conn, conn.cursor() as cur:
        if tid:
            cur.execute("select id from act_template where id = %s and org_id = %s",
                        (tid, org_id))
            if not cur.fetchone():
                return jsonify({"error": "not_found"}), 404
            if data is None:
                cur.execute("""update act_template set name = %s, note = %s where id = %s""",
                            (name, note, tid))
            else:
                cur.execute("""update act_template set name = %s, note = %s, data = %s,
                                      orig_name = %s, staff_id = %s, who = %s, at = now()
                                where id = %s""",
                            (name, note, data, f.filename, request.user["id"],
                             request.user["name"], tid))
        else:
            if data is None:
                return jsonify({"error": "no_file", "message": "Выберите файл шаблона"}), 400
            tid = "atpl" + secrets.token_hex(6)
            cur.execute("""insert into act_template (id, org_id, name, note, orig_name,
                                                     data, staff_id, who)
                           values (%s,%s,%s,%s,%s,%s,%s,%s)""",
                        (tid, org_id, name, note, f.filename, data,
                         request.user["id"], request.user["name"]))
        cur.execute("""select id, name, note, orig_name, who, at,
                              octet_length(data) as size
                         from act_template where id = %s""", (tid,))
        return jsonify({"ok": True, "template": _tpl_row(cur.fetchone())})


@app.post("/api/acttpl/delete")
@need_perm("acttpl.edit")
def api_acttpl_delete():
    org_id = current_org(request.user)
    tid = ((request.get_json(silent=True) or {}).get("id") or "").strip()
    with db() as conn, conn.cursor() as cur:
        cur.execute("delete from act_template where id = %s and org_id = %s", (tid, org_id))
        if not cur.rowcount:
            return jsonify({"error": "not_found"}), 404
    return jsonify({"ok": True})


@app.get("/api/acttpl/sample")
@need_auth
def api_acttpl_sample():
    """Встроенный образец — с него удобно начинать свой шаблон."""
    try:
        data = actdoc.sample()
    except ValueError as e:
        return jsonify({"error": "no_sample", "message": str(e)}), 500
    return send_file(io.BytesIO(data), as_attachment=True,
                     download_name="Образец акта.docx", mimetype=DOCX_MIME)


@app.get("/api/acttpl/<tid>/file")
@need_auth
def api_acttpl_file(tid):
    """Скачать заведённый шаблон — посмотреть или поправить в Word."""
    org_id = current_org(request.user)
    with db() as conn, conn.cursor() as cur:
        cur.execute("select name, orig_name, data from act_template where id = %s and org_id = %s",
                    (tid, org_id))
        t = cur.fetchone()
    if not t:
        return jsonify({"error": "not_found"}), 404
    return send_file(io.BytesIO(t["data"]), as_attachment=True,
                     download_name=(t["orig_name"] or (t["name"] + ".docx")),
                     mimetype=DOCX_MIME)


@app.get("/api/writeoffs/<path:act>/act")
@need_auth
def api_writeoff_act(act):
    """Акт на списание в Word: шаблон бланка плюс список материалов.

    Ключ тот же, что у акта в интерфейсе: `act_id`, а у старых одиночных
    списаний — «one-<id>» (актов у них ещё не было).
    """
    org_id = current_org(request.user)
    one = act.startswith("one-")
    key = act[4:] if one else act
    sql = """select w.*, s.name as sup_name, s.unit as unit,
                    d.name as div_name, dep.name as dep_name, wh.code as wh_code
               from stock_writeoff w
               left join supply s on s.id = w.supply_id
               left join division d on d.id = w.division_id
               left join department dep on dep.id = w.department_id
               left join warehouse wh on wh.id = w.warehouse_id
              where w.org_id = %s and w.{} = %s
              order by w.sku, s.name, d.name, dep.name, w.id""".format("id" if one else "act_id")
    with db() as conn, conn.cursor() as cur:
        cur.execute(sql, (org_id, key))
        rows = cur.fetchall()
    if not rows:
        return jsonify({"error": "not_found"}), 404

    # материалы в списке — по связке «материал + номенклатура», как и на экране:
    # одно название с разными номенклатурами считается по отдельности
    groups, order = {}, []
    for r in rows:
        k = (r["supply_id"], r["sku"] or "")
        if k not in groups:
            groups[k] = {"name": r["sup_name"] or "", "sku": r["sku"] or "",
                         "unit": r["unit"] or "", "total": 0, "places": []}
            order.append(k)
        g = groups[k]
        g["total"] += r["qty"] or 0
        g["places"].append({"place": actdoc.place_label(r["div_name"], r["dep_name"],
                                                        r["wh_code"]),
                            "qty": r["qty"] or 0})
    lines = [actdoc.material_line(g["name"], g["sku"], g["unit"], g["total"], g["places"])
             for g in (groups[k] for k in order)]

    number = next((r["act"] for r in rows if r["act"]), "")
    date = next((r["d"] for r in rows if r["d"]), None) or datetime.date.today()

    # по какому шаблону оформлять: выбранный в окне, иначе встроенный образец.
    # Шаблон берётся только свой — в чужом подписанты другого учреждения.
    tpl = (request.args.get("tpl") or "").strip()
    data_tpl = None
    if tpl:
        with db() as conn, conn.cursor() as cur:
            cur.execute("select data from act_template where id = %s and org_id = %s",
                        (tpl, org_id))
            row = cur.fetchone()
        if not row:
            return jsonify({"error": "no_template",
                            "message": "Шаблон не найден — обновите страницу"}), 404
        data_tpl = row["data"]
    try:
        data = actdoc.build(number, date, lines, data_tpl)
    except ValueError as e:
        return jsonify({"error": "no_template", "message": str(e)}), 500
    return send_file(io.BytesIO(data), as_attachment=True,
                     download_name=actdoc.file_name(number, date), mimetype=DOCX_MIME)


# ------------------------------------------------------------------ статика

# Страница одна, но у каждого раздела свой адрес: /ips, /reg/equipment/types,
# /reg/supplies/fact… На любой из них сервер отдаёт ту же страницу, а какой
# раздел открыть, она решает сама по адресу. Список первых частей адреса — тот
# же, что ROUTES в web/static/js/nav.js; чего в нём нет, получает страницу 404.
SPA_ROUTES = {"overview", "notices", "repairs", "deletions", "transfer-history", "ips",
              "invoices", "transfers", "employees", "warehouses", "roles",
              "divisions", "departments", "places", "models", "act-templates", "plan"}
# пользователи ИТ, LDAP и учреждения переехали в портал IT-Portal
PORTAL_ROUTES = {"it-staff": "/admin/users", "ldap": "/admin/ad", "orgs": "/admin/orgs", "ad": "/admin/ad"}


# выбор учреждения — в шапке портала; заполняет и переключает его orgs.js
ORG_PICK = '<select id="orgPick" class="orgpick" title="Учреждение"></select>'


def _page():
    """Страница, собранная из web/. Кешировать не даём: после обновления
    сервера браузер должен сразу взять новую сборку."""
    html = webpage.render(APP_BUILD, base=request.script_root, version=version.LABEL)
    # общий каркас портала: его шапка (с выбором учреждения) и стили (portal/shell.py)
    html = html.replace("</head>", '<link rel="stylesheet" href="/static/shell.css?v=12">\n</head>', 1)
    html = html.replace("<!-- portal-header -->", shell.header(sso.identity(request), "asset", ORG_PICK), 1)
    # сотрудники учреждений — общая карточка портала (техника, заявки, полномочия, учётка AD)
    html = html.replace("</body>", '<link rel="stylesheet" href="/static/staff-card.css?v=10">'
                                   '<script src="/static/people.js?v=12"></script></body>', 1)
    resp = make_response(html)
    resp.headers["Content-Type"] = "text/html; charset=utf-8"
    resp.headers["Cache-Control"] = "no-cache"
    return resp


@app.get("/")
def index():
    return _page()


@app.get("/reg/<reg_id>")
@app.get("/reg/<reg_id>/<tab>")
def page_registry(reg_id, tab=""):
    return _page()


@app.get("/ad")
@app.get("/ad/<path:rest>")
@app.get("/ldap")
@app.get("/ldap/<path:rest>")
def page_ad_old(rest=""):
    """Подключение к AD и загрузка сотрудников — в портале."""
    return redirect(PORTAL_ROUTES["ldap"])


@app.get("/plan/<building>")
@app.get("/plan/<building>/<floor>")
def page_plan(building, floor=""):
    return _page()


@app.get("/<route>")
def page_route(route):
    if route in PORTAL_ROUTES:
        return redirect(PORTAL_ROUTES[route])
    if route not in SPA_ROUTES:
        return on_error(NotFound())
    return _page()


# Из корня проекта раздавалась любая запрошенная дорожка — а рядом со страницей
# лежат `server/.env` с паролем базы, дампы в `backup/` и сами исходники, и всё
# это отдавалось кому угодно в сети, даже без входа. Наружу уходит только то,
# что лежит в web/static: стили и скрипты страницы.
@app.get("/favicon.ico")
def favicon():
    """Браузер спрашивает значок по корню сам — и на страницах без <link rel="icon">."""
    return send_from_directory(webpage.WEB / "static" / "favicon", "favicon.ico",
                               mimetype="image/vnd.microsoft.icon")


@app.get("/static/<path:filename>")
def static_files(filename):
    return send_from_directory(webpage.WEB / "static", filename)


if __name__ == "__main__":
    seed()
    start_netscan()
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    print("Сервер «Athena» — http://{}:{}".format(
        "localhost" if host == "0.0.0.0" else host, port))
    app.run(host=host, port=port, threaded=True)
