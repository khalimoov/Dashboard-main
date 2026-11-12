"""Связь с «Заявками ИТ»: какие заявки сделаны на сотрудника и исполнены ли они.

Внутри портала IT-NGMK оба приложения работают в одном процессе: запросы к API «Заявок» (GET /api/v1/...)
идут прямо в их Flask-приложение (APP задаёт run.py), без сети и без ключа API — метку «свой» ставит
окружение запроса, из сети её не подделать.

Сотрудника ищем сначала по objectGUID из AD (он есть и у нас, и там), затем по ФИО,
затем по логину из почты.
"""
import json
import os
import re
import threading
import time
import urllib.parse

LIST_TTL = 300          # список сотрудников «Заявок» перечитываем раз в 5 минут
LOOPBACK = {"127.0.0.1", "localhost", "::1", "0.0.0.0"}
# Пока у сотрудника есть такие полномочия, удалить его у нас нельзя: сначала их снимают
# заявкой в «Заявках». «На снятии» (revoking) не держит — заявка на снятие уже сделана.
KEEPS_PERSON = ("active", "requested")

_cache = {"at": 0.0, "key": None, "persons": []}
_lock = threading.Lock()


class Error(Exception):
    pass


APP = None   # Flask-приложение «Заявок» — задаёт run.py
INTERNAL = "itngmk.internal"


def settings():
    """(откуда, ключ) — для кеша и признака «связь настроена»."""
    return ("internal", "internal") if APP is not None else ("", "")


def _base_url():
    """Адрес «Заявок» для ссылок в ответе — тот, по которому браузер пришёл к нам."""
    try:
        from flask import has_request_context, request
        if has_request_context():
            return request.host_url.rstrip("/") + "/zayavki"
    except ImportError:
        pass
    return "http://localhost/zayavki"


def _get(path):
    if APP is None:
        raise Error("«Заявки ИТ» не подключены")
    try:
        with APP.test_client() as c:
            r = c.get(path, base_url=_base_url(), environ_overrides={INTERNAL: True},
                      headers={"Accept": "application/json"})
    except Exception as e:  # noqa: BLE001 — сбой «Заявок» не должен ронять «Учёт»
        raise Error("ошибка в программе заявок: %s" % e)
    if r.status_code == 404:
        return None
    if r.status_code != 200:
        raise Error("программа заявок ответила ошибкой %s" % r.status_code)
    try:
        return json.loads(r.get_data(as_text=True))
    except ValueError:
        raise Error("программа заявок прислала непонятный ответ")


def _persons():
    """Все сотрудники «Заявок» кратко — чтобы найти нужного по GUID или ФИО."""
    key = settings()
    with _lock:
        if _cache["key"] == key and time.time() - _cache["at"] < LIST_TTL:
            return _cache["persons"]
        out, page = [], 1
        while True:
            d = _get("/api/v1/persons?per_page=500&page=%d" % page) or {}
            out += d.get("items") or []
            if not d.get("items") or len(out) >= (d.get("total") or 0):
                break
            page += 1
        _cache.update(at=time.time(), key=key, persons=out)
        return out


def _norm(s):
    return re.sub(r"\s+", " ", str(s or "").lower().replace("ё", "е").replace(".", ". ")).strip()


def _find(person):
    """Сотрудник «Заявок» для нашего: по GUID, по ФИО, по логину из почты. Действующий — вперёд."""
    people = sorted(_persons(), key=lambda p: (p.get("ad_state") == "removed", -(p.get("id") or 0)))
    guid = (person.get("ad_guid") or "").strip().strip("{}").lower()
    if guid:
        for p in people:
            if (p.get("ad_guid") or "").lower() == guid:
                return p
    name = _norm(person.get("name"))
    if name:
        for p in people:
            if name in (_norm(p.get("fio")), _norm(p.get("short_fio"))):
                return p
    login = (person.get("email") or "").split("@")[0].strip().lower()
    if login:
        for p in people:
            if (p.get("login") or "").lower() == login:
                return p
    return None


def _public(link, browser_host):
    """Ссылки «Заявки» строит от адреса, по которому к ней пришёл наш сервер. Если это
    127.0.0.1 — в браузере на другом компьютере она не откроется: подставляем адрес,
    по которому браузер пришёл к нам (программы стоят на одном сервере)."""
    if not link:
        return ""
    u = urllib.parse.urlsplit(link)
    pub = (os.environ.get("ZAYAVKI_PUBLIC_URL") or "").strip().rstrip("/")
    if pub:
        p = urllib.parse.urlsplit(pub)
        return urllib.parse.urlunsplit((p.scheme, p.netloc, u.path, u.query, ""))
    if u.hostname in LOOPBACK and browser_host and browser_host not in LOOPBACK:
        netloc = browser_host + (":%d" % u.port if u.port else "")
        return urllib.parse.urlunsplit((u.scheme, netloc, u.path, u.query, ""))
    return link


def _resources(nodes):
    """Ресурсы заявки одной строкой на каждый: «Система: подпункт» или просто ресурс."""
    out = []
    for n in nodes or []:
        kids = n.get("children") or []
        if kids:
            out += [{"system": n.get("name") or "", "name": c.get("name") or "",
                     "permission": c.get("permission") or ""} for c in kids]
        else:
            out.append({"system": "", "name": n.get("name") or "", "permission": n.get("permission") or ""})
    return out


def person_info(person, browser_host=""):
    """Заявки и полномочия нашего сотрудника (dict с полями name, email, ad_guid)."""
    url, key = settings()
    if not key:
        return {"configured": False}
    brief = _find(person)
    if not brief:
        return {"configured": True, "found": False}
    full = _get("/api/v1/persons/%d" % brief["id"])
    if not full:
        return {"configured": True, "found": False}

    def link(x):
        return _public(x, browser_host)

    def right(r):
        req = r.get("request") or {}
        return {"system": r.get("system") or "", "resource": r.get("resource") or "",
                "permission": r.get("permission") or "", "info": r.get("info") or "",
                "state": r.get("state") or "", "stateName": r.get("state_name") or "",
                "requestDate": req.get("date") or "", "url": link(req.get("url")),
                "keep": (r.get("state") or "") in KEEPS_PERSON}

    return {
        "configured": True, "found": True,
        "fio": full.get("fio") or "", "login": full.get("login") or "",
        "adState": full.get("ad_state") or "", "adStateName": full.get("ad_state_name") or "",
        "url": link(full.get("url")),
        "requests": [{
            "id": r.get("id"), "date": r.get("date") or "", "number": r.get("number") or "",
            "kind": r.get("kind") or "", "kindName": r.get("kind_name") or "",
            "action": r.get("action") or "", "actionName": r.get("action_name") or "",
            "status": r.get("status") or "", "statusName": r.get("status_name") or "",
            "label": r.get("label") or "", "resources": _resources(r.get("resources")),
            "note": r.get("note") or "", "url": link(r.get("url")),
        } for r in full.get("requests") or []],
        "rights": [right(r) for r in full.get("rights") or []],
        "removed": [right(r) for r in full.get("removed_rights") or []],
    }


def delete_block(person):
    """Почему сотрудника нельзя удалить: текст отказа или "" — можно.
    Не настроена связь или в «Заявках» его нет — удалять не мешаем; нет связи — Error."""
    d = person_info(person)
    keep = [r for r in d.get("rights") or [] if r["keep"]]
    if not keep:
        return ""
    # названия систем бывают в абзац длиной — в отказе хватит ресурсов
    names = [r["resource"] for r in keep]
    return ("Нельзя удалить «%s»: в «Заявках ИТ» у него действуют полномочия — %d (%s). "
            "Сначала сделайте в «Заявках» заявку на снятие полномочий, потом удалите сотрудника."
            % (person.get("name") or "", len(keep), "; ".join(names[:3]) + ("…" if len(names) > 3 else "")))
