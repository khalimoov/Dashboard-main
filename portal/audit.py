"""Журнал действий в портале (core.audit_log) и чтение журналов для страницы «Журналы»:
проекты — история «Mercury» и «Athena», администрирование — входы, действия в портале, загрузки из AD."""
from flask import has_request_context, request

AREAS = {"users": "Пользователи портала", "orgs": "Учреждения", "ad": "Active Directory", "account": "Учётная запись",
         "ui": "Оформление", "links": "Ссылки", "chat": "Чат",
         "news": "Новости", "kb": "База знаний", "adm": "AD"}


def log(db, area, action, target="", details="", user=None):
    """Записать действие. user — кто (core.users); по умолчанию — вошедший."""
    if user is None and has_request_context():
        from .auth import current_user
        user = current_user()
    db.run("INSERT INTO audit_log(user_id, who, area, action, target, details, ip) "
           "VALUES(:u, :w, :a, :act, :t, :d, :ip)",
           u=user["id"] if user else None, w=(user["name"] if user else "система")[:200], a=area,
           act=action[:300], t=str(target or "")[:300], d=str(details or "")[:2000],
           ip=(request.remote_addr or "") if has_request_context() else "")


def changes(old, new, labels):
    """Что поменялось: «Имя: Иванов → Петров; Роль: …» по полям labels {ключ: подпись}."""
    out = []
    for k, label in labels.items():
        a, b = (old or {}).get(k), (new or {}).get(k)
        if a != b:
            fmt = lambda v: "да" if v is True else "нет" if v is False else ("—" if v in (None, "") else str(v))  # noqa: E731
            out.append(f"{label}: {fmt(a)} → {fmt(b)}")
    return "; ".join(out)


# ---------------------------------------------------------------- чтение

def _period(days):
    return "" if not days else f" AND {{at}} > now() - interval '{int(days)} days'"


def _like(q):
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _params(q, org=None, **kw):
    """Только те параметры, что есть в запросе: :q — при поиске, :org — при выборе учреждения."""
    if q:
        kw["q"] = _like(q)
    if org:
        kw["org"] = org
    return kw


def zayavki(db, q="", days=30, org=None, limit=500):
    """История заявок: создание, правка, файлы, статус."""
    where = "TRUE" + _period(days).format(at="h.at")
    if org:
        where += " AND r.org_id = :org"
    if q:
        where += (" AND (h.action ILIKE :q OR u.name ILIKE :q OR EXISTS (SELECT 1 FROM zayavki.request_employees e "
                  "WHERE e.request_id = r.id AND e.fio ILIKE :q))")
    return db.all(f"""
        SELECT h.at, h.action, COALESCE(u.name, '') AS who, r.id AS rid, r.kind, o.name AS org, c.name AS cat,
               (SELECT string_agg(e.short_fio, ', ' ORDER BY e.sort) FROM zayavki.request_employees e
                 WHERE e.request_id = r.id) AS emps
          FROM zayavki.history h
          LEFT JOIN zayavki.users u ON u.id = h.user_id
          LEFT JOIN zayavki.requests r ON r.id = h.request_id
          LEFT JOIN zayavki.orgs o ON o.id = r.org_id
          LEFT JOIN zayavki.categories c ON c.id = r.category_id
         WHERE {where} ORDER BY h.at DESC, h.id DESC LIMIT :n""", **_params(q, org, n=limit))


def asset(db, q="", days=30, org=None, limit=500):
    """История учёта: записи по технике и удаления."""
    w1 = "TRUE" + _period(days).format(at="h.at")
    w2 = "TRUE" + _period(days).format(at="d.at")
    if org:
        w1 += " AND g.org_id = :org"
        w2 += " AND d.org_id = :org"
    if q:
        w1 += " AND (h.t ILIKE :q OR h.who ILIKE :q OR i.inv ILIKE :q OR t.name ILIKE :q)"
        w2 += " AND (d.reason ILIKE :q OR d.who ILIKE :q OR d.inv ILIKE :q OR d.type_name ILIKE :q)"
    return db.all(f"""
        SELECT * FROM (
          SELECT h.at, h.t AS action, h.who, COALESCE(i.inv, '') AS inv, COALESCE(t.name, '') AS type_name,
                 COALESCE(g.name, '') AS registry, o.name AS org, false AS deleted
            FROM asset.item_history h
            LEFT JOIN asset.item i ON i.id = h.item_id
            LEFT JOIN asset.item_type t ON t.id = i.type_id
            LEFT JOIN asset.registry g ON g.id = i.registry_id
            LEFT JOIN asset.org o ON o.id = g.org_id
           WHERE {w1}
          UNION ALL
          SELECT d.at, 'Удалено' || CASE WHEN d.reason <> '' THEN ': ' || d.reason ELSE '' END, d.who, d.inv,
                 d.type_name, d.registry_name, o.name, true
            FROM asset.deletion d LEFT JOIN asset.org o ON o.id = d.org_id
           WHERE {w2}
        ) x ORDER BY at DESC LIMIT :n""", **_params(q, org, n=limit))


def logins(db, q="", days=30, limit=500):
    where = "TRUE" + _period(days).format(at="l.at")
    if q:
        where += " AND (l.login ILIKE :q OR u.name ILIKE :q OR l.ip ILIKE :q)"
    return db.all(f"SELECT l.*, u.name FROM login_log l LEFT JOIN users u ON u.id = l.user_id WHERE {where} "
                  "ORDER BY l.id DESC LIMIT :n", **_params(q, n=limit))


MODER = "NOT (area = 'chat' AND action LIKE 'администратор %')"  # старые записи бывшего раздела «Переписка» — видит только главный администратор


def actions(db, q="", days=30, limit=500, hide_moder=False):
    where = "TRUE" + _period(days).format(at="at") + (f" AND {MODER}" if hide_moder else "")
    if q:
        where += " AND (action ILIKE :q OR target ILIKE :q OR details ILIKE :q OR who ILIKE :q)"
    return db.all(f"SELECT * FROM audit_log WHERE {where} ORDER BY id DESC LIMIT :n", **_params(q, n=limit))


def ad_syncs(db, days=30, limit=200):
    where = "TRUE" + _period(days).format(at="l.at")
    return db.all(f"SELECT l.*, u.name AS who FROM ad_sync_log l LEFT JOIN users u ON u.id = l.user_id WHERE {where} "
                  "ORDER BY l.id DESC LIMIT :n", n=limit)


SOURCES = {"zayavki": "Mercury", "asset": "Athena", "logins": "Вход", "actions": "Портал", "ad": "Загрузка AD"}


def everything(db, q="", days=30, zayavki_org=None, asset_org=None, limit=500, hide_moder=False):
    """Общий журнал: все источники одной лентой по времени. Каждая запись: at, src, who, action, details, url, org,
    bad (отказ, ошибка, удаление). Учреждение отбирает только записи проектов; входы и действия портала — общие."""
    out = []
    for r in zayavki(db, q, days, zayavki_org, limit):
        out.append(dict(at=r["at"], src="zayavki", who=r["who"], action=r["action"], org=r["org"] or "",
                        details=" · ".join(x for x in (r["cat"], r["emps"]) if x),
                        url=f"/zayavki/{'store' if r['kind'] == 'store' else 'requests'}/{r['rid']}" if r["rid"] else "",
                        bad=False))
    for r in asset(db, q, days, asset_org, limit):
        out.append(dict(at=r["at"], src="asset", who=r["who"], action=r["action"], org=r["org"] or "",
                        details=" ".join(x for x in (r["type_name"], r["inv"], ("· " + r["registry"]) if r["registry"]
                                                     else "") if x), url="", bad=r["deleted"]))
    if not (zayavki_org or asset_org):
        for r in logins(db, q, days, limit):
            out.append(dict(at=r["at"], src="logins", who=r["name"] or r["login"], org="",
                            action="Вход" if r["ok"] else "Отказ во входе: " + r["reason"],
                            details=f"{r['login']} · {r['ip']}", url="", bad=not r["ok"]))
        for r in actions(db, q, days, limit, hide_moder):
            out.append(dict(at=r["at"], src="actions", who=r["who"], org="",
                            action=r["action"] + (" " + r["target"] if r["target"] else ""), details=r["details"],
                            url="", bad=r["action"].startswith("Удал")))
        if not q:
            for r in ad_syncs(db, days, limit):
                out.append(dict(at=r["at"], src="ad", who=r["who"] or "по расписанию", org="",
                                action="Загрузка сотрудников: " + ("успешно" if r["ok"] else "ошибка"),
                                details=r["summary"], url="", bad=not r["ok"]))
    out.sort(key=lambda x: x["at"], reverse=True)
    return out[:limit]
