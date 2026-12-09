"""Вложения задач: документы и картинки (таблицы files / file_data — migrations/0001_tasks.sql).

Файл грузится сразу, ещё в окне новой задачи: пока задачу не сохранили, issue_id пуст; при создании задача забирает
свои загрузки (attach). Брошенные загрузки старше суток удаляются. Картинку готовит та же функция, что у базы знаний
(portal/kb make_file): большую — ещё и уменьшенной копией для показа. Содержимое лежит в file_data: ночная копия базы
его не берёт, хранилище копий забирает один раз (portal/backup.py, «tasks»).
"""
import mimetypes
import os

from . import Error, bump

MAX_FILE = 50 * 1024 * 1024     # одно вложение — как в базе знаний
MAX_PER_ISSUE = 30


def make(name, data):
    """Загруженный файл -> поля files/file_data. Error — пустой или слишком большой."""
    try:
        from portal.kb import make_file
    except ImportError:  # «TO DO» без портала: без уменьшенных картинок
        make_file = None
    if make_file:
        try:
            return make_file(name, data)
        except ValueError as e:
            raise Error(str(e))
    name = os.path.basename((name or "").replace("\\", "/")).strip(" .")[-180:] or "файл"
    if not data:
        raise Error(f"«{name}» — пустой файл")
    if len(data) > MAX_FILE:
        raise Error(f"«{name}» больше {MAX_FILE // 1024 // 1024} МБ")
    return dict(name=name, mime=mimetypes.guess_type(name)[0] or "application/octet-stream", size=len(data), data=data,
                view=None, w=None, h=None)


def public(r):
    return dict(id=r["id"], name=r["name"], size=r["size"], mime=r["mime"], img=r["w"] is not None,
                uploader_id=r["uploader_id"], created=r["created_at"].isoformat() if r.get("created_at") else None)


def save(db, f, uploader_id, issue_id=None):
    """Файл в базу; issue_id пуст — загрузка из окна новой задачи, её заберёт attach()."""
    if issue_id and db.value("SELECT count(*) FROM files WHERE issue_id = :i", i=issue_id) >= MAX_PER_ISSUE:
        raise Error(f"У задачи уже {MAX_PER_ISSUE} вложений — уберите лишние")
    with db.tx():
        fid = db.insert("INSERT INTO files(issue_id, uploader_id, name, mime, size, w, h) "
                        "VALUES(:i, :u, :n, :m, :s, :w, :h) RETURNING id", i=issue_id, u=uploader_id, n=f["name"],
                        m=f["mime"], s=f["size"], w=f["w"], h=f["h"])
        db.run("INSERT INTO file_data(file_id, data, view) VALUES(:f, :d, :v)", f=fid, d=f["data"], v=f["view"])
    return db.one("SELECT * FROM files WHERE id = :id", id=fid)


def attach(db, issue_id, ids, uploader_id):
    """Загрузки этого человека из окна новой задачи — к задаче. Брошенные (задачу так и не создали) старше суток —
    удалить. -> сколько прикреплено"""
    ids = [int(x) for x in (ids or []) if str(x).isdigit()][:MAX_PER_ISSUE]
    n = 0
    if ids:
        n = db.run("UPDATE files SET issue_id = :i WHERE id = ANY(:ids) AND issue_id IS NULL AND comment_id IS NULL "
                   "AND project_id IS NULL AND uploader_id = :u", i=issue_id, ids=ids, u=uploader_id)
    db.run("DELETE FROM files WHERE issue_id IS NULL AND comment_id IS NULL AND project_id IS NULL "
           "AND created_at < now() - interval '1 day'")
    return n


def of_issue(db, issue_id):
    return [public(r) for r in db.all("SELECT * FROM files WHERE issue_id = :i ORDER BY id", i=issue_id)]


def get(db, fid):
    return db.one("SELECT * FROM files WHERE id = :id", id=fid)


def content(db, f, full=False):
    """Байты для отдачи: картинка — уменьшенная копия, если есть (full — исходная), остальное — как есть."""
    col = "data" if (full or f["w"] is None) else "coalesce(view, data)"
    d = db.one(f"SELECT {col} AS data, view IS NOT NULL AS has_view FROM file_data WHERE file_id = :id", id=f["id"])
    return (bytes(d["data"]), d["has_view"]) if d else (None, False)


def touch(db, issue_id):
    """Задача изменилась — списки и открытые карточки подхватят (опрос /changes)."""
    with db.tx():
        db.run("UPDATE issues SET rev = :r, updated_at = now() WHERE id = :i", r=bump(db), i=issue_id)
