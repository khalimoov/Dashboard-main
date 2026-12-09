"""Поиск для окна Ctrl+K — в том же формате, что общий поиск портала (portal/views/search.py):
{groups: [{key, title, items: [{t — что, s — пояснение, u — адрес}]}]} — в портале это ещё один источник окна."""
import re

from . import issues as iss

_WORD = re.compile(r"[0-9A-Za-zА-Яа-яЁё]+")
LIMIT = 8


def tsquery(q):
    """Строка поиска -> запрос PostgreSQL: каждое слово — по началу («принт» найдёт «принтер»). None — искать нечего."""
    words = _WORD.findall((q or "").lower().replace("ё", "е"))[:8]
    return " & ".join(f"{w}:*" for w in words) or None


def run(db, u, org_id, team_ids, q, base="/tasks"):
    q = " ".join(str(q or "").split())[:100]
    groups = []
    if not q:
        return groups
    rows = iss.query(db, team_ids, u["id"], dict(q=q, archived=1), limit=LIMIT)
    if rows:
        groups.append(dict(key="tasks", title="Задачи", items=[
            dict(t=f"{iss.ident(r)}  {r['title']}", s=" · ".join(x for x in (r["state_name"], r["project_name"],
                                                                              r["requester_name"]) if x),
                 u=f"{base}/issue/{iss.ident(r)}", st=r["state_type"], sc=r["state_color"]) for r in rows]))
    if len(q) >= 2:
        like = "%" + q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        prj = db.all("SELECT id, name, status FROM projects WHERE org_id = :o AND archived_at IS NULL AND lower(name) LIKE :q "
                     "ORDER BY name LIMIT :n", o=org_id, q=like, n=5)
        if prj:
            groups.append(dict(key="projects", title="Проекты", items=[
                dict(t=p["name"], s="Проект", u=f"{base}/project/{p['id']}") for p in prj]))
        from . import people
        ppl = people.search(db, org_id, q, limit=5)
        if ppl:
            groups.append(dict(key="people", title="Сотрудники", items=[
                dict(t=p["name"], s=" · ".join(x for x in (p["position"], p["department"], f"задач: {p['n']}") if x),
                     u=f"{base}/person/{p['id']}") for p in ppl]))
    return groups
