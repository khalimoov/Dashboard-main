"""Данные чата: схема chat (своё подключение — пул current_app.extensions["chat_pool"]).

Номера изменений (rev): всё, что меняет переписку, пишется внутри write() — под общей блокировкой и со следующим
номером из rev_seq; номер получают и сообщение, и переписка (convs.rev), а прочтение — строка участника (members.rev).
Окно чата помнит последний номер и спрашивает sync(«после N») — так оно получает ровно то, что изменилось, включая
исправленные и удалённые сообщения и «прочитано» у собеседника.
"""
import json
import os
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from flask import current_app, g

CHANNEL = "it_ngmk_chat"       # NOTIFY/LISTEN: портал -> events.py
LOCK = 0x43484154              # pg_advisory_xact_lock: изменения чата — по одному («CHAT»)
FILES_DIR = "chat-files"
MAX_BODY = 4000
MAX_FILES = 10
PAGE = 50
COLORS = 8
IMAGE_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "GIF": "image/gif", "WEBP": "image/webp"}
THUMB = 640


# ---------------------------------------------------------------- подключение

def get_db():
    if "chat_db" not in g:
        g.chat_db = current_app.extensions["chat_pool"].get()
    return g.chat_db


def release_db(exc=None):
    from ..db import InterfaceError
    db = g.pop("chat_db", None)
    if db is not None:
        current_app.extensions["chat_pool"].put(db, broken=isinstance(exc, (InterfaceError, OSError)))


@contextmanager
def write(db):
    """Транзакция изменения: with write(db) as rev: n = rev() — следующий номер изменения."""
    with db.tx():
        db.run("SELECT pg_advisory_xact_lock(:k)", k=LOCK)
        yield lambda: db.value("SELECT nextval('rev_seq')")


def notify(db, **payload):
    """Событие для events.py (уйдёт после COMMIT): c=переписка — всем её участникам; u=[id] — этим людям;
    all=1 — всем (сменились ФИО, фото, статус)."""
    db.run("SELECT pg_notify(:ch, :p)", ch=CHANNEL, p=json.dumps(payload))


# ---------------------------------------------------------------- переписки

def join_everyone(db, uid):
    """В каналы «для всех» человек попадает сам; старое в них считается прочитанным."""
    if db.value("SELECT 1 FROM convs c WHERE c.everyone AND NOT EXISTS "
                "(SELECT 1 FROM members m WHERE m.conv_id = c.id AND m.user_id = :u) LIMIT 1", u=uid):
        with write(db):
            db.run("INSERT INTO members(conv_id, user_id, last_read) SELECT c.id, :u, coalesce(c.last_msg_id, 0) "
                   "FROM convs c WHERE c.everyone ON CONFLICT DO NOTHING", u=uid)


def member(db, uid, cid):
    """Переписка, если uid в ней участвует: + last_read, role (owner | admin | member) и has_owner."""
    return db.one("SELECT c.*, m.last_read, m.role, EXISTS (SELECT 1 FROM members o WHERE o.conv_id = c.id AND o.role = 'owner') AS has_owner "
                  "FROM convs c JOIN members m ON m.conv_id = c.id AND m.user_id = :u WHERE c.id = :c", u=uid, c=cid)


def rights(conv, portal_admin=False):
    """Что можно в группе участнику conv (строка member()). Владелец — всё; администратор группы — настройки,
    участники (кроме владельца и администраторов), чужие сообщения. Администратор портала — как владелец, но только
    в группах «для всех» и в группах без владельца (учётку владельца удалили): иначе группа осталась бы без хозяина."""
    if not conv or conv["kind"] != "channel":
        return dict(manage=False, owner=False, role="")
    role = conv.get("role") or "member"
    keeper = bool(portal_admin and (conv["everyone"] or not conv.get("has_owner")))
    return dict(manage=role in ("owner", "admin") or keeper, owner=role == "owner" or keeper, role=role)


def cursor(db):
    """Последний записанный номер изменения (до чтения самих изменений — см. sync)."""
    return db.value("SELECT greatest((SELECT max(rev) FROM convs), (SELECT max(rev) FROM members), 0)")


CONV_SQL = """
SELECT c.id, c.kind, c.title, c.descr, c.color, c.everyone, c.photo_v, c.last_msg_id, c.last_at, c.created_at, c.created_by,
       m.last_read, m.role AS my_role, EXISTS (SELECT 1 FROM members o WHERE o.conv_id = c.id AND o.role = 'owner') AS has_owner, pm.user_id AS peer, pm.last_read AS peer_read,
       (SELECT count(*) FROM messages x WHERE x.conv_id = c.id AND x.id > m.last_read AND x.deleted_at IS NULL
          AND x.user_id IS DISTINCT FROM :u) AS unread,
       lm.body AS l_body, lm.user_id AS l_user, lm.deleted_at IS NOT NULL AS l_del,
       (SELECT f.name FROM files f WHERE f.message_id = lm.id ORDER BY f.id LIMIT 1) AS l_file,
       (SELECT count(*) FROM members mm WHERE mm.conv_id = c.id) AS n_members
FROM members m JOIN convs c ON c.id = m.conv_id
LEFT JOIN members pm ON c.kind = 'dm' AND pm.conv_id = c.id AND pm.user_id <> :u
LEFT JOIN messages lm ON lm.id = c.last_msg_id
WHERE m.user_id = :u AND greatest(c.rev, m.rev, coalesce(pm.rev, 0)) > :since
  AND (c.kind = 'channel' OR c.last_msg_id IS NOT NULL OR c.created_by = :u)
"""


def _iso(t):
    return t.isoformat() if t else None


def conv_view(r):
    return dict(id=r["id"], k=r["kind"], t=r["title"], d=r["descr"], c=r["color"], ev=r["everyone"], ph=r["photo_v"],
                r=r["my_role"], ow=r["has_owner"],
                peer=r["peer"], pr=r["peer_read"] or 0, lr=r["last_read"], un=r["unread"], nm=r["n_members"],
                at=_iso(r["last_at"] or r["created_at"]), lid=r["last_msg_id"] or 0,
                last=None if not r["last_msg_id"] else dict(u=r["l_user"], b=(r["l_body"] or "")[:120], d=r["l_del"],
                                                             f=r["l_file"] or ""))


def convs(db, uid, since=0):
    return [conv_view(r) for r in db.all(CONV_SQL, u=uid, since=since)]


def unread_total(db, uid):
    return db.value("SELECT count(*) FROM members m JOIN messages x ON x.conv_id = m.conv_id AND x.id > m.last_read "
                    "WHERE m.user_id = :u AND x.deleted_at IS NULL AND x.user_id IS DISTINCT FROM :u", u=uid) or 0


def last_unread(db, uid):
    """Самое новое непрочитанное сообщение от других (для уведомления на любой странице портала) или None."""
    return db.one("SELECT x.id, x.conv_id, x.user_id, x.body, x.created_at, c.kind, c.title, "
                  "(SELECT f.name FROM files f WHERE f.message_id = x.id ORDER BY f.id LIMIT 1) AS file "
                  "FROM members m JOIN convs c ON c.id = m.conv_id "
                  "JOIN messages x ON x.conv_id = m.conv_id AND x.id > m.last_read "
                  "WHERE m.user_id = :u AND x.deleted_at IS NULL AND x.user_id IS DISTINCT FROM :u "
                  "ORDER BY x.id DESC LIMIT 1", u=uid)


# ---------------------------------------------------------------- сообщения

MSG_SQL = """
SELECT x.id, x.conv_id, x.user_id, x.body, x.reply_to, x.created_at, x.edited_at, x.deleted_at, x.rev,
       r.user_id AS r_user, r.body AS r_body, r.deleted_at IS NOT NULL AS r_del,
       (SELECT f.name FROM files f WHERE f.message_id = r.id ORDER BY f.id LIMIT 1) AS r_file
FROM messages x LEFT JOIN messages r ON r.id = x.reply_to
WHERE x.conv_id = :c AND {where}
"""


def _messages(db, cid, where, order="x.id DESC", limit=PAGE, **params):
    rows = db.all(MSG_SQL.format(where=where) + f" ORDER BY {order} LIMIT {int(limit)}", c=cid, **params)
    ids = [r["id"] for r in rows]
    files = {}
    if ids:
        for f in db.all("SELECT id, message_id, name, size, image, width, height, removed_at IS NOT NULL AS gone "
                        "FROM files WHERE message_id = ANY(CAST(:ids AS bigint[])) ORDER BY id", ids=ids):
            files.setdefault(f["message_id"], []).append(dict(id=f["id"], n=f["name"], s=f["size"], im=f["image"],
                                                              w=f["width"], h=f["height"], x=f["gone"]))
    out = []
    for r in rows:
        dead = r["deleted_at"] is not None
        out.append(dict(id=r["id"], u=r["user_id"], b="" if dead else r["body"], at=_iso(r["created_at"]),
                        ed=bool(r["edited_at"]), d=dead, rev=r["rev"], f=[] if dead else files.get(r["id"], []),
                        r=None if not r["reply_to"] else dict(id=r["reply_to"], u=r["r_user"], d=r["r_del"],
                                                              b="" if r["r_del"] else (r["r_body"] or "")[:160],
                                                              f=r["r_file"] or "")))
    return out


def history(db, cid, before=None, around=None, after=None):
    """Страница переписки (старые сверху): последние PAGE, или до сообщения before, после after, вокруг around (поиск).
    -> (сообщения, есть ли ещё старее, есть ли ещё новее)."""
    if after:
        rows = _messages(db, cid, "x.id > :a", order="x.id", a=after)
        return rows, False, len(rows) == PAGE
    if around:
        older = _messages(db, cid, "x.id <= :a", a=around, limit=PAGE // 2)
        newer = _messages(db, cid, "x.id > :a", order="x.id", a=around, limit=PAGE // 2)
        return list(reversed(older)) + newer, len(older) == PAGE // 2, len(newer) == PAGE // 2
    if before:
        rows = _messages(db, cid, "x.id < :b", b=before)
    else:
        rows = _messages(db, cid, "TRUE")
    return list(reversed(rows)), len(rows) == PAGE, False


def changed(db, cid, since):
    """Сообщения переписки, изменившиеся после номера since (новые, исправленные, удалённые)."""
    return list(reversed(_messages(db, cid, "x.rev > :s", s=since, limit=500)))


def sync(db, uid, since, open_cid=None, full=False):
    """Что изменилось для человека после номера since: переписки (с непрочитанным) и сообщения открытой.
    full — список переписок целиком (человека добавили в канал или убрали из него)."""
    cur = cursor(db)  # сначала номер, потом изменения: пришедшее между ними придёт ещё раз — не страшно
    out = dict(rev=cur, convs=convs(db, uid, 0 if full else since), full=bool(full))
    if open_cid and member(db, uid, open_cid):
        out["msgs"] = changed(db, open_cid, since)
    return out


def body_of(text):
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    return text[:MAX_BODY]


def send(db, uid, cid, body, reply_to=None, files=()):
    """Новое сообщение (files — уже сохранённые на диск: dict(token, name, size, mime, image, width, height))."""
    with write(db) as rev:
        n = rev()
        if reply_to and not db.value("SELECT 1 FROM messages WHERE id = :r AND conv_id = :c", r=reply_to, c=cid):
            reply_to = None
        mid = db.insert("INSERT INTO messages(conv_id, user_id, body, reply_to, rev) VALUES(:c, :u, :b, :r, :n) "
                        "RETURNING id", c=cid, u=uid, b=body, r=reply_to, n=n)
        for f in files:
            db.run("INSERT INTO files(token, conv_id, message_id, user_id, name, size, mime, image, width, height) "
                   "VALUES(:t, :c, :m, :u, :n, :s, :mi, :im, :w, :h)", t=f["token"], c=cid, m=mid, u=uid, n=f["name"],
                   s=f["size"], mi=f["mime"], im=f["image"], w=f.get("width"), h=f.get("height"))
        db.run("UPDATE convs SET last_msg_id = :m, last_at = now(), rev = :n WHERE id = :c", m=mid, n=n, c=cid)
        db.run("UPDATE members SET last_read = :m, rev = :n WHERE conv_id = :c AND user_id = :u", m=mid, n=n, c=cid, u=uid)
        notify(db, c=cid)
    return mid


# ---------------------------------------------------------------- архив (для администратора портала)

def _archive(db, where, how, by, **params):
    """Скопировать в архив ещё не удалённые сообщения (условие where по x — messages, c — convs) и описания их
    файлов. Вызывается внутри write() до самого удаления. -> сколько сообщений."""
    rows = db.all(
        "INSERT INTO archive(msg_id, conv_id, conv_kind, conv_title, people, author_id, body, sent_at, edited_at, how, done_by) "
        "SELECT x.id, c.id, c.kind, c.title, coalesce((SELECT array_agg(m.user_id ORDER BY m.user_id) FROM members m "
        "WHERE m.conv_id = c.id), '{}'), x.user_id, x.body, x.created_at, x.edited_at, :how, :by "
        f"FROM messages x JOIN convs c ON c.id = x.conv_id WHERE x.deleted_at IS NULL AND ({where}) RETURNING id",
        how=how, by=by, **params)
    if rows:
        db.run("INSERT INTO archive_files(archive_id, token, name, size, mime, image, sent_at, removed_at) "
               "SELECT a.id, f.token, f.name, f.size, f.mime, f.image, f.created_at, f.removed_at "
               "FROM archive a JOIN files f ON f.message_id = a.msg_id WHERE a.id = ANY(CAST(:ids AS bigint[]))",
               ids=[r["id"] for r in rows])
    return len(rows)


def edit(db, msg, body, by=None):
    """Исправить сообщение; прежний текст — в архив."""
    with write(db) as rev:
        n = rev()
        if msg["body"] != body:
            db.run("INSERT INTO archive(msg_id, conv_id, conv_kind, conv_title, people, author_id, body, sent_at, "
                   "edited_at, how, done_by) SELECT x.id, c.id, c.kind, c.title, coalesce((SELECT array_agg(m.user_id "
                   "ORDER BY m.user_id) FROM members m WHERE m.conv_id = c.id), '{}'), x.user_id, x.body, x.created_at, "
                   "x.edited_at, 'edited', :by FROM messages x JOIN convs c ON c.id = x.conv_id WHERE x.id = :id",
                   by=by if by is not None else msg["user_id"], id=msg["id"])
        db.run("UPDATE messages SET body = :b, edited_at = now(), rev = :n WHERE id = :id", b=body, n=n, id=msg["id"])
        db.run("UPDATE convs SET rev = :n WHERE id = :c", n=n, c=msg["conv_id"])
        notify(db, c=msg["conv_id"])


def delete(db, cfg, msg, by, how):
    """Удалить сообщение: в переписке остаётся «сообщение удалено», текст и файлы участникам больше не видны.
    Текст и описание файлов — в архив (how: author | group | admin, by — кто удалил); сами файлы лежат на диске
    обычный срок хранения (cleanup) — администратор портала может их открыть."""
    with write(db) as rev:
        n = rev()
        _archive(db, "x.id = :id", how, by, id=msg["id"])
        db.run("UPDATE messages SET body = '', deleted_at = now(), rev = :n WHERE id = :id", n=n, id=msg["id"])
        db.run("UPDATE files SET removed_at = coalesce(removed_at, now()) WHERE message_id = :m", m=msg["id"])
        db.run("UPDATE convs SET rev = :n WHERE id = :c", n=n, c=msg["conv_id"])
        notify(db, c=msg["conv_id"])


def clear_conv(db, cid, by):
    """Удалить все сообщения переписки (администратор портала); сама переписка и участники остаются. -> сколько."""
    with write(db) as rev:
        n = rev()
        k = _archive(db, "x.conv_id = :c", "conv_cleared", by, c=cid)
        db.run("UPDATE messages SET body = '', deleted_at = now(), rev = :n WHERE conv_id = :c AND deleted_at IS NULL",
               n=n, c=cid)
        db.run("UPDATE files SET removed_at = coalesce(removed_at, now()) WHERE conv_id = :c", c=cid)
        db.run("UPDATE convs SET rev = :n WHERE id = :c", n=n, c=cid)
        notify(db, c=cid)
    return k


def mark_read(db, uid, conv, mid):
    """Прочитано до сообщения mid. В личной переписке собеседник увидит ✓✓ — ему тоже событие."""
    mid = min(int(mid), conv["last_msg_id"] or 0)
    if mid <= conv["last_read"]:
        return
    with write(db) as rev:
        db.run("UPDATE members SET last_read = greatest(last_read, :m), rev = :n WHERE conv_id = :c AND user_id = :u",
               m=mid, n=rev(), c=conv["id"], u=uid)
        if conv["kind"] == "dm":
            notify(db, c=conv["id"])
        else:
            notify(db, u=[uid])  # свои другие окна: счётчик непрочитанного


def open_dm(db, uid, other):
    """Личная переписка двоих (заводится при первом обращении)."""
    a, b = sorted((int(uid), int(other)))
    key = f"{a}:{b}"
    cid = db.value("SELECT id FROM convs WHERE dm_key = :k", k=key)
    if cid:
        return cid
    with write(db) as rev:
        n = rev()
        cid = db.insert("INSERT INTO convs(kind, dm_key, created_by, rev) VALUES('dm', :k, :u, :n) "
                        "ON CONFLICT (dm_key) DO UPDATE SET dm_key = EXCLUDED.dm_key RETURNING id", k=key, u=uid, n=n)
        for p in {a, b}:
            db.run("INSERT INTO members(conv_id, user_id, rev) VALUES(:c, :p, :n) ON CONFLICT DO NOTHING", c=cid, p=p, n=n)
    return cid


# ---------------------------------------------------------------- каналы (создаёт администратор портала)

def save_channel(db, uid, cid, title, descr, color, everyone, people):
    """Создать или изменить канал. people — id участников (для канала «для всех» не нужен). -> id канала."""
    new = not cid
    with write(db) as rev:
        n = rev()
        if cid:
            db.run("UPDATE convs SET title = :t, descr = :d, color = :co, everyone = :e, rev = :n WHERE id = :c",
                   t=title, d=descr, co=color, e=everyone, n=n, c=cid)
        else:
            cid = db.insert("INSERT INTO convs(kind, title, descr, color, everyone, created_by, rev) "
                            "VALUES('channel', :t, :d, :co, :e, :u, :n) RETURNING id",
                            t=title, d=descr, co=color, e=everyone, u=uid, n=n)
        last = db.value("SELECT coalesce(last_msg_id, 0) FROM convs WHERE id = :c", c=cid)
        before = {r["user_id"] for r in db.all("SELECT user_id FROM members WHERE conv_id = :c", c=cid)}
        want = set(people) | {uid}
        add, drop = want - before, (set() if everyone else before - want)  # из канала «для всех» не убирают
        for p in add:  # новенькому старое — прочитано; создатель новой группы — её владелец
            db.run("INSERT INTO members(conv_id, user_id, last_read, rev, role) VALUES(:c, :p, :l, :n, :r) "
                   "ON CONFLICT DO NOTHING", c=cid, p=p, l=last, n=n, r="owner" if new and p == uid else "member")
        if drop:
            db.run("DELETE FROM members WHERE conv_id = :c AND user_id = ANY(CAST(:d AS bigint[]))", c=cid, d=list(drop))
        if everyone:
            db.run("INSERT INTO members(conv_id, user_id, last_read, rev) SELECT :c, u.id, :l, :n FROM core.users u "
                   "WHERE u.active AND u.deleted_at IS NULL ON CONFLICT DO NOTHING", c=cid, l=last, n=n)
        notify(db, c=cid)
        if drop:
            notify(db, u=list(drop))
    return cid


def set_photo(db, cid, data):
    """Фото канала: data — JPEG (profile.avatar_jpeg) или None — убрать. Участники видят новое сразу (notify)."""
    with write(db) as rev:
        n = rev()
        if data is None:
            db.run("DELETE FROM conv_photos WHERE conv_id = :c", c=cid)
            db.run("UPDATE convs SET photo_v = 0, rev = :n WHERE id = :c", n=n, c=cid)
        else:
            db.run("INSERT INTO conv_photos(conv_id, data) VALUES(:c, :d) ON CONFLICT (conv_id) DO UPDATE "
                   "SET data = EXCLUDED.data, updated_at = now()", c=cid, d=data)
            db.run("UPDATE convs SET photo_v = photo_v + 1, rev = :n WHERE id = :c", n=n, c=cid)
        notify(db, c=cid)


def delete_channel(db, cfg, cid, by, how="group_deleted"):
    """Удалить группу (или личную переписку — how=conv_deleted) целиком. Сообщения — в архив, файлы — на диске
    до конца срока хранения (cleanup по archive_files). -> сколько сообщений ушло в архив."""
    people = [r["user_id"] for r in db.all("SELECT user_id FROM members WHERE conv_id = :c", c=cid)]
    with write(db) as rev:
        rev()
        k = _archive(db, "x.conv_id = :c", how, by, c=cid)
        db.run("DELETE FROM convs WHERE id = :c", c=cid)
        notify(db, u=people)
    return k


def channel_people(db, cid):
    return [r["user_id"] for r in db.all("SELECT user_id FROM members WHERE conv_id = :c ORDER BY user_id", c=cid)]


def channel_roles(db, cid):
    """-> (id владельца или None, [id администраторов группы])."""
    rows = db.all("SELECT user_id, role FROM members WHERE conv_id = :c AND role <> 'member' ORDER BY user_id", c=cid)
    return (next((r["user_id"] for r in rows if r["role"] == "owner"), None),
            [r["user_id"] for r in rows if r["role"] == "admin"])


def set_role(db, cid, uid, admin):
    """Назначить (admin=True) или снять администратора группы. Владельца не трогает. -> изменилось ли."""
    with write(db) as rev:
        n = rev()
        changed = db.value("UPDATE members SET role = :r, rev = :n WHERE conv_id = :c AND user_id = :u AND role <> 'owner' "
                           "AND role <> :r RETURNING 1", r="admin" if admin else "member", n=n, c=cid, u=uid)
        if changed:
            notify(db, c=cid)
    return bool(changed)


def leave(db, cid, uid):
    """Выйти из группы (владелец не может — только удалить группу)."""
    with write(db) as rev:
        n = rev()
        db.run("DELETE FROM members WHERE conv_id = :c AND user_id = :u AND role <> 'owner'", c=cid, u=uid)
        db.run("UPDATE convs SET rev = :n WHERE id = :c", n=n, c=cid)  # у остальных — число участников
        notify(db, c=cid)
        notify(db, u=[uid])


# ---------------------------------------------------------------- поиск

def search(db, uid, q, limit=60):
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    rows = db.all("SELECT x.id, x.conv_id, x.user_id, x.body, x.created_at FROM messages x "
                  "JOIN members m ON m.conv_id = x.conv_id AND m.user_id = :u "
                  "WHERE x.deleted_at IS NULL AND (x.body ILIKE :q OR EXISTS (SELECT 1 FROM files f "
                  "WHERE f.message_id = x.id AND f.name ILIKE :q)) ORDER BY x.id DESC LIMIT :n", u=uid, q=like, n=limit)
    return [dict(id=r["id"], c=r["conv_id"], u=r["user_id"], b=r["body"][:200], at=_iso(r["created_at"])) for r in rows]


# ---------------------------------------------------------------- файлы на диске

def files_root(cfg):
    return os.path.join(cfg.data_dir, FILES_DIR)


def file_path(cfg, token, thumb=False):
    return os.path.join(files_root(cfg), token[:2], token + (".thumb.jpg" if thumb else ""))


def save_upload(cfg, storage, max_bytes):
    """Сохранить файл из формы на диск -> dict для send(). ValueError — слишком большой."""
    token = secrets.token_hex(16)
    path = file_path(cfg, token)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    size = 0
    try:
        with open(path, "wb") as out:
            while True:
                chunk = storage.stream.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise ValueError
                out.write(chunk)
    except BaseException:
        if os.path.exists(path):
            os.remove(path)
        raise
    name = os.path.basename((storage.filename or "файл").replace("\\", "/")).strip()[:200] or "файл"
    info = dict(token=token, name=name, size=size, mime="application/octet-stream", image=False)
    info.update(_image_info(path))
    return info


def _image_info(path):
    """Картинка (JPEG, PNG, GIF, WebP) -> её тип, размеры и уменьшенная копия для переписки; иначе {}."""
    try:
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = 60_000_000
        with Image.open(path) as im:
            fmt = im.format
            if fmt not in IMAGE_FORMATS:
                return {}
            im.load()
            im = ImageOps.exif_transpose(im)
            w, h = im.size
            th = im.convert("RGBA") if im.mode in ("P", "LA", "RGBA") else im.convert("RGB")
            if th.mode == "RGBA":
                bg = Image.new("RGB", th.size, (255, 255, 255))
                bg.paste(th, mask=th.split()[-1])
                th = bg
            th.thumbnail((THUMB, THUMB), Image.LANCZOS)
            th.save(path + ".thumb.jpg", "JPEG", quality=82, optimize=True)
            return dict(mime=IMAGE_FORMATS[fmt], image=True, width=w, height=h)
    except Exception:  # noqa: BLE001 — не картинка или битая: обычный файл
        return {}


def remove_file(cfg, token):
    for p in (file_path(cfg, token), file_path(cfg, token, thumb=True)):
        try:
            os.remove(p)
        except OSError:
            pass


def cleanup(cfg, db, log=None):
    """Файлы старше [chat] files_days дней — с диска долой (в переписке: «удалён по сроку хранения»)."""
    if cfg.chat_files_days <= 0:
        return 0
    edge = datetime.now(timezone.utc) - timedelta(days=cfg.chat_files_days)
    rows = db.all("SELECT id, token FROM files WHERE removed_at IS NULL AND created_at < :e", e=edge)
    for r in rows:
        remove_file(cfg, r["token"])
    if rows:
        db.run("UPDATE files SET removed_at = now() WHERE id = ANY(CAST(:ids AS bigint[]))", ids=[r["id"] for r in rows])
    # файлы удалённых сообщений (архив) — тот же срок, считая от отправки
    arch = db.all("SELECT id, token FROM archive_files WHERE removed_at IS NULL AND sent_at < :e", e=edge)
    for r in arch:
        remove_file(cfg, r["token"])
    if arch:
        db.run("UPDATE archive_files SET removed_at = now() WHERE id = ANY(CAST(:ids AS bigint[]))",
               ids=[r["id"] for r in arch])
    if (rows or arch) and log:
        log(f"Чат: удалено файлов по сроку хранения: {len(rows) + len(arch)}")
    return len(rows) + len(arch)


def start_cleanup(cfg, pool, log=print):
    """Раз в 6 часов — удалить файлы старше срока хранения (фоном, рядом с порталом)."""
    import threading
    import time

    def loop():
        time.sleep(60)
        while True:
            try:
                with pool.connection() as db:
                    cleanup(cfg, db, log=log)
            except Exception as e:  # noqa: BLE001 — нет базы: попробуем в следующий раз
                log(f"  [!] чат: очистка старых файлов не удалась: {e}")
            time.sleep(6 * 3600)
    threading.Thread(target=loop, name="chat-cleanup", daemon=True).start()


# ---------------------------------------------------------------- общие фоны (добавляет главный администратор)

WALL_MAX = 30 * 1024 * 1024   # одна картинка
WALL_SIDE = 2560              # больше на экране не нужно
WALL_THUMB = 320
WALL_LIMIT = 60               # всего общих фонов — окно выбора не должно превращаться в галерею


def wall_image(data):
    """Картинка -> (mime, данные, значок, w, h). Прозрачная — PNG, остальное — JPEG. ValueError — не картинка."""
    import io

    from PIL import Image, ImageOps
    if not data or len(data) > WALL_MAX:
        raise ValueError("Картинка — JPG, PNG или WebP до 30 МБ")
    Image.MAX_IMAGE_PIXELS = 80_000_000  # «бомба» из огромной картинки не развернётся в память
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
        im = ImageOps.exif_transpose(im)
    except Exception as e:  # noqa: BLE001
        raise ValueError("Не удалось открыть картинку — выберите JPG, PNG или WebP") from e
    if getattr(im, "is_animated", False):
        im.seek(0)
    alpha = im.mode in ("RGBA", "LA", "PA") or (im.mode == "P" and "transparency" in im.info)
    im = im.convert("RGBA" if alpha else "RGB")
    if alpha and im.getextrema()[3][0] == 255:  # прозрачность заявлена, но её нет — обычный JPEG легче
        im, alpha = im.convert("RGB"), False
    im.thumbnail((WALL_SIDE, WALL_SIDE), Image.LANCZOS)
    out = io.BytesIO()
    if alpha:
        im.save(out, "PNG", optimize=True)
    else:
        im.save(out, "JPEG", quality=85, optimize=True, progressive=True)
    th = im.copy()
    th.thumbnail((WALL_THUMB, WALL_THUMB), Image.LANCZOS)
    if alpha:
        bg = Image.new("RGB", th.size, (236, 240, 243))
        bg.paste(th, mask=th.split()[-1])
        th = bg
    tb = io.BytesIO()
    th.save(tb, "JPEG", quality=80, optimize=True)
    return ("image/png" if alpha else "image/jpeg"), out.getvalue(), tb.getvalue(), im.width, im.height


def walls(db):
    return [dict(r) for r in db.all("SELECT id, mime, w, h FROM walls ORDER BY id")]


def add_wall(db, data, by):
    """-> id нового фона. ValueError — не картинка или фонов уже слишком много."""
    if db.value("SELECT count(*) FROM walls") >= WALL_LIMIT:
        raise ValueError(f"Общих фонов уже {WALL_LIMIT} — сначала уберите ненужные")
    mime, img, thumb, w, h = wall_image(data)
    with db.tx():
        wid = db.insert("INSERT INTO walls(mime, w, h, size, added_by) VALUES(:m, :w, :h, :s, :u) RETURNING id",
                        m=mime, w=w, h=h, s=len(img), u=by)
        db.run("INSERT INTO wall_data(wall_id, data, thumb) VALUES(:i, :d, :t)", i=wid, d=img, t=thumb)
    return wid


def delete_wall(db, wid):
    """-> был ли такой фон. У кого он был выбран, станет «Без фона» (браузер не найдёт его в списке)."""
    with db.tx():
        return bool(db.value("DELETE FROM walls WHERE id = :i RETURNING id", i=wid))
