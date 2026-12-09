"""Комментарии к задачам, @упоминания и лента «Активность» (комментарии и история одной лентой по времени)."""
from . import Error, bump, host, inbox, markup

MAX_BODY = 20_000


def add(db, u, issue, body):
    body = (body or "").strip()
    if not body:
        raise Error("Пустой комментарий")
    body = body[:MAX_BODY]
    with db.tx():
        rev = bump(db)
        cid = db.insert("INSERT INTO comments(issue_id, author_id, body, rev) VALUES(:i, :a, :b, :r) RETURNING id",
                        i=issue["id"], a=u["id"], b=body, r=rev)
        db.run("UPDATE issues SET rev = :r, updated_at = now() WHERE id = :i", r=rev, i=issue["id"])
        mentioned = [p["id"] for p in host.by_login(markup.mentions(body)).values()]
        for uid in mentioned:
            inbox.subscribe(db, issue["id"], uid, "mention")
        inbox.notify(db, mentioned, "mentioned", u["id"], issue_id=issue["id"], comment_id=cid)
        others = [s for s in inbox.subscribers(db, issue["id"]) if s not in mentioned]
        inbox.notify(db, others, "commented", u["id"], issue_id=issue["id"], comment_id=cid)
        inbox.subscribe(db, issue["id"], u["id"], "comment")
    return cid


def _own(db, u, cid):
    c = db.one("SELECT * FROM comments WHERE id = :id AND deleted_at IS NULL", id=cid)
    if not c:
        raise Error("Комментарий не найден", 404)
    return c


def edit(db, u, cid, body):
    c = _own(db, u, cid)
    if c["author_id"] != u["id"]:
        raise Error("Править можно только свой комментарий", 403)
    body = (body or "").strip()[:MAX_BODY]
    if not body:
        raise Error("Пустой комментарий")
    with db.tx():
        rev = bump(db)
        db.run("UPDATE comments SET body = :b, edited_at = now(), rev = :r WHERE id = :id", b=body, r=rev, id=cid)
        db.run("UPDATE issues SET rev = :r WHERE id = :i", r=rev, i=c["issue_id"])
    return c["issue_id"]


def delete(db, u, cid, can_moderate=False):
    c = _own(db, u, cid)
    if c["author_id"] != u["id"] and not can_moderate:
        raise Error("Удалить чужой комментарий может руководитель группы или администратор", 403)
    with db.tx():
        rev = bump(db)
        db.run("UPDATE comments SET deleted_at = now(), body = '', rev = :r WHERE id = :id", r=rev, id=cid)
        db.run("UPDATE issues SET rev = :r WHERE id = :i", r=rev, i=c["issue_id"])
    return c["issue_id"]


def issue_of(db, cid):
    return db.value("SELECT issue_id FROM comments WHERE id = :id", id=cid)


def activity(db, issue_id):
    """Комментарии и события задачи по времени: [{type: comment|event, at, actor, …}]."""
    from .issues import _iso
    comments = db.all("SELECT id, author_id, body, created_at, edited_at FROM comments "
                      "WHERE issue_id = :i AND deleted_at IS NULL ORDER BY id", i=issue_id)
    events = db.all("SELECT id, actor_id, kind, old, new, at FROM events WHERE issue_id = :i ORDER BY id", i=issue_id)
    people = host.users([c["author_id"] for c in comments] + [e["actor_id"] for e in events])
    out = [dict(type="event", id=e["id"], at=_iso(e["at"]), actor=people.get(e["actor_id"]), kind=e["kind"],
                old=e["old"], new=e["new"]) for e in events]
    out += [dict(type="comment", id=c["id"], at=_iso(c["created_at"]), actor=people.get(c["author_id"]),
                 author_id=c["author_id"], body=c["body"], html=str(markup.render(c["body"])),
                 edited=_iso(c["edited_at"])) for c in comments]
    out.sort(key=lambda x: (x["at"], 0 if x["type"] == "event" else 1, x["id"]))
    return out
