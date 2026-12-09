"""Общий поиск портала — окно по Ctrl+K в шапке (static/shell.js) на любой странице, во всех приложениях.

/search/api?q= — то, что знает сам портал: разделы и действия, сотрудники, статьи базы знаний, новости, ссылки.
Технику ищет «Athena» (/asset/api/search), заявки и сотрудников «Заявок» — сами «Заявки» (/zayavki/api/search):
окно спрашивает их одновременно, если вкладка приложения открыта человеку, — у каждого приложения свои права и своё
учреждение. Ответ — группы {key, title, items: [{t — что, s — пояснение, u — адрес, x — открыть в новой вкладке,
av — {id, v, i} фото человека}]}.
"""
from flask import Blueprint, jsonify, request, url_for

from .. import kb, shell
from ..auth import can_health, current_user, is_owner, login_required
from ..db import get_db

bp = Blueprint("search", __name__, url_prefix="/search")

LIMIT = 6


def _norm(s):
    return " ".join(str(s or "").lower().replace("ё", "е").split())


def _like(q):
    return "%" + _norm(q).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _sql_norm(col):
    return f"translate(lower({col}), 'ё', 'е')"


def pages(u):
    """Разделы и действия, открытые человеку: (что, пояснение, адрес, слова для поиска)."""
    from .news import can_edit as can_news
    out = [(t["title"], "Приложение", t["url"], t["key"]) for t in shell.tabs(u)]
    out += [("Главный экран", "Портал", "/", "главная домой"),
            ("Новости", "Портал", "/news/", "объявления поздравления мероприятия опросы"),
            ("Мой профиль", "Фото, должность, статус", "/profile", "профиль фото статус отпуск"),
            ("Уведомления на компьютер", "Программа для Windows", "/notify/", "уведомления notify"),
            ("Программы", "Установка на ПК", "/programs", "программы скачать установить exe lotus уведомления"),
            ("Чат", "Переписка с коллегами", "/chat/", "чат сообщения написать")]
    if u.get("source") != "ad":
        out.append(("Сменить пароль", "Учётная запись", "/password", "пароль"))
    if can_news(u):
        out.append(("Новая новость", "Опубликовать", url_for("news.edit"), "добавить новость объявление"))
        out.append(("Новый опрос", "Опрос или голосование в новостях", url_for("news.edit", cat="poll"),
                    "опрос голосование"))
    if kb.can_edit(u):
        out.append(("Новая статья", "База знаний", url_for("kb.edit"), "написать инструкцию статью"))
        out.append(("Разделы базы знаний", "База знаний", url_for("kb.sections_page"), "разделы"))
    if u.get("is_admin"):
        from .home import admin_items
        for it in admin_items(u):
            out.append((it["title"], "Администрирование", it["url"], it["short"]))
        if is_owner(u):
            out.append(("Вид главного экрана", "Оформление", "/admin/icons", "оформление плитки"))
    if can_health(u):
        out.append(("Обслуживание", "Резервные копии, медленные страницы", "/admin/health", "копии backup база"))
    if u.get("can_reset_owner") and not is_owner(u):
        out.append(("Сброс пароля главного администратора", "На крайний случай", "/admin/owner-reset", "пароль сброс"))
    return out


@bp.route("/api")
@login_required
def api():
    u = current_user()
    q = " ".join(request.args.get("q", "").split())[:100]
    nq = _norm(q)
    if not nq:
        return jsonify(groups=[])
    groups = []

    # разделы и действия — по совпадению слова с началом названия или слов-подсказок
    hits = []
    for title, sub, url, words in pages(u):
        hay = _norm(title + " " + words)
        if nq in hay:
            hits.append((0 if _norm(title).startswith(nq) else 1, title, sub, url))
    if hits:
        hits.sort(key=lambda h: h[0])
        groups.append(dict(key="go", title="Перейти", items=[dict(t=t, s=s, u=url) for _k, t, s, url in hits[:LIMIT]]))

    if len(nq) < 2:
        return jsonify(groups=groups)
    db = get_db()
    like = _like(q)

    # сотрудники: ФИО, логин, должность — «Написать» в чате
    people = db.all(
        f"SELECT id, name, login, position, avatar_v, status_emoji, status_text, status_until FROM users "
        f"WHERE active AND deleted_at IS NULL AND ({_sql_norm('name')} LIKE :q OR lower(login) LIKE :q "
        f"OR {_sql_norm('position')} LIKE :q) ORDER BY ({_sql_norm('name')} LIKE :s) DESC, name LIMIT :n",
        q=like, s=like[1:], n=LIMIT)
    if people:
        from datetime import datetime, timezone

        from ..profile import initials
        now = datetime.now(timezone.utc)
        items = []
        for p in people:
            st = p["status_text"] if p["status_text"] and (not p["status_until"] or p["status_until"] > now) else ""
            items.append(dict(t=p["name"], s=" · ".join(x for x in (p["position"], (f"{p['status_emoji'] or ''} {st}".strip()
                                                                                        if st else "")) if x) or p["login"],
                              u=f"/chat/#u{p['id']}" if p["id"] != u["id"] else "/profile",
                              av=dict(id=p["id"], v=p["avatar_v"] or 0, i=initials(p["name"])),
                              hint="написать" if p["id"] != u["id"] else "это вы"))
        groups.append(dict(key="people", title="Пользователи портала", items=items))

    # сотрудники учреждений (из AD и заведённые вручную) — общая карточка: техника, заявки, полномочия, учётка
    from .. import people as staff
    if staff.can_view(u):
        try:
            found = staff.search(u, q, limit=LIMIT)
        except Exception:  # noqa: BLE001 — раздел недоступен — остальной поиск работает
            found = []
        if found:
            groups.append(dict(key="staff", title="Сотрудники учреждений", items=[
                dict(t=p["name"], s=" · ".join(x for x in (p["position"], p["department"], p["org"],
                                                           f"техника {p['items']}" if p["items"] else "") if x),
                     u=f"/people/?open={p['key']}") for p in found]))

    # база знаний
    try:
        found = kb.search(kb.get_db(), u, q, limit=LIMIT)
    except Exception:  # noqa: BLE001 — база знаний недоступна — остальной поиск работает
        found = []
    if found:
        from .kb import highlight
        groups.append(dict(key="kb", title="База знаний", items=[
            dict(t=r["title"], s=r["section"], snip=str(highlight(r["hl"]))[:400], u=url_for("kb.show", aid=r["id"]))
            for r in found]))

    # новости
    news = db.all(f"SELECT id, title, category, created_at FROM news WHERE {_sql_norm('title')} LIKE :q "
                  f"OR {_sql_norm('body')} LIKE :q ORDER BY ({_sql_norm('title')} LIKE :q) DESC, created_at DESC LIMIT :n",
                  q=like, n=LIMIT)
    if news:
        from .news import CAT, when
        groups.append(dict(key="news", title="Новости", items=[
            dict(t=r["title"], s=f"{CAT.get(r['category'], CAT['news'])['one']} · {when(r['created_at'])}",
                 u=url_for("news.show", nid=r["id"])) for r in news]))

    # ссылки
    from .links import can_view
    if can_view(u):
        from .. import links as lk
        rows = lk.get_db().all(f"SELECT l.title, l.url, l.descr, s.name AS section FROM links l "
                               f"JOIN sections s ON s.id = l.section_id WHERE {_sql_norm('l.title')} LIKE :q "
                               f"OR {_sql_norm('l.descr')} LIKE :q OR lower(l.url) LIKE :q "
                               f"ORDER BY ({_sql_norm('l.title')} LIKE :q) DESC, l.sort LIMIT :n", q=like, n=LIMIT)
        if rows:
            groups.append(dict(key="links", title="Ссылки", items=[
                dict(t=r["title"], s=" · ".join(x for x in (r["section"], r["descr"] or r["url"]) if x), u=r["url"], x=True)
                for r in rows]))
    return jsonify(groups=groups)
