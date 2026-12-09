"""Группы (в базе — teams), их участники, статусы (workflow) и метки."""
import re

from . import COLORS, DEFAULT_STATES, REQUEST_STATES, STATE_TYPE, Error, bump

KEY = re.compile(r"^[A-Z][A-Z0-9]{1,5}$")
_LAT = str.maketrans("АВЕКМНОРСТУХ", "ABEKMHOPCTYX")  # русские буквы, похожие на латинские, — в латиницу


def norm_key(key):
    return (key or "").strip().upper().translate(_LAT)


def _color(v):
    try:
        return max(0, min(COLORS - 1, int(v)))
    except (TypeError, ValueError):
        return 0


def create(db, org_id, key, name, descr="", is_private=False, lead_id=None, requests=False):
    """Новая группа. requests — принимает заявки пользователей: статусы «Новая … Выполнена», а не «Бэклог … Готово»."""
    key, name = norm_key(key), " ".join((name or "").split())
    if not KEY.match(key):
        raise Error("Ключ группы — 2–6 латинских букв и цифр, первая — буква: SET, ODN, SUP")
    if not name:
        raise Error("Введите название группы")
    if db.value("SELECT 1 FROM teams WHERE key = :k", k=key):
        raise Error(f"Ключ {key} уже занят другой группой")
    with db.tx():
        tid = db.insert("INSERT INTO teams(org_id, key, name, descr, is_private, requests, sort) "
                        "VALUES(:o, :k, :n, :d, :p, :r, coalesce((SELECT max(sort) + 1 FROM teams WHERE org_id = :o), 0)) "
                        "RETURNING id", o=org_id, k=key, n=name, d=descr or "", p=bool(is_private), r=bool(requests))
        for i, (sname, stype, color, default) in enumerate(REQUEST_STATES if requests else DEFAULT_STATES):
            db.run("INSERT INTO states(team_id, name, type, color, sort, is_default) VALUES(:t, :n, :ty, :c, :s, :d)",
                   t=tid, n=sname, ty=stype, c=color, s=i, d=default)
        if lead_id:
            db.run("INSERT INTO team_members(team_id, user_id, role) VALUES(:t, :u, 'lead')", t=tid, u=lead_id)
    return tid


def update(db, team, name, descr, is_private, color, key=None, requests=None, offboard=None):
    name = " ".join((name or "").split())
    if not name:
        raise Error("Введите название группы")
    new_key = norm_key(key) if key else team["key"]
    if new_key != team["key"]:
        if not KEY.match(new_key):
            raise Error("Ключ группы — 2–6 латинских букв и цифр, первая — буква")
        if db.value("SELECT 1 FROM teams WHERE key = :k AND id <> :id", k=new_key, id=team["id"]):
            raise Error(f"Ключ {new_key} уже занят")
    with db.tx():
        if new_key != team["key"]:
            # прежние номера SET-42 остаются ссылками на те же задачи
            db.run("INSERT INTO issue_aliases(ident, issue_id) SELECT :k || '-' || number, id FROM issues "
                   "WHERE team_id = :t ON CONFLICT (ident) DO UPDATE SET issue_id = EXCLUDED.issue_id",
                   k=team["key"], t=team["id"])
        db.run("UPDATE teams SET name = :n, descr = :d, is_private = :p, color = :c, key = :k, requests = :r WHERE id = :id",
               n=name, d=descr or "", p=bool(is_private), c=_color(color), k=new_key, id=team["id"],
               r=team["requests"] if requests is None else bool(requests))
        if offboard is not None and bool(offboard) != bool(team.get("offboard")):
            # заявки на увольнение (portal/offboard.py) — в одну группу учреждения: отметили эту — с других снимается
            if offboard:
                db.run("UPDATE teams SET offboard = false WHERE org_id = :o AND id <> :id", o=team["org_id"], id=team["id"])
            db.run("UPDATE teams SET offboard = :v WHERE id = :id", v=bool(offboard), id=team["id"])
        db.run("UPDATE issues SET rev = :r WHERE team_id = :t", r=bump(db), t=team["id"])


def archive(db, team, on=True):
    db.run("UPDATE teams SET archived_at = CASE WHEN :on THEN now() END WHERE id = :id", on=bool(on), id=team["id"])


# ---------------------------------------------------------------- участники

def members(db, team_id):
    return db.all("SELECT user_id, role, added_at FROM team_members WHERE team_id = :t ORDER BY role, added_at", t=team_id)


def set_member(db, team_id, user_id, role):
    if role not in ("lead", "member"):
        raise Error("Роль: руководитель или участник")
    db.run("INSERT INTO team_members(team_id, user_id, role) VALUES(:t, :u, :r) "
           "ON CONFLICT (team_id, user_id) DO UPDATE SET role = EXCLUDED.role", t=team_id, u=user_id, r=role)


def remove_member(db, team_id, user_id):
    db.run("DELETE FROM team_members WHERE team_id = :t AND user_id = :u", t=team_id, u=user_id)


# ---------------------------------------------------------------- статусы

def states(db, team_ids):
    if not team_ids:
        return []
    return db.all("SELECT s.*, (SELECT count(*) FROM issues i WHERE i.state_id = s.id AND i.deleted_at IS NULL) AS n "
                  "FROM states s WHERE s.team_id = ANY(:t) ORDER BY s.team_id, s.sort, s.id", t=list(team_ids))


def save_state(db, team_id, name, stype, color, state_id=None):
    name = " ".join((name or "").split())
    if not name:
        raise Error("Введите название статуса")
    if stype not in STATE_TYPE:
        raise Error("Неизвестный тип статуса")
    if db.value("SELECT 1 FROM states WHERE team_id = :t AND lower(name) = lower(:n) AND id IS DISTINCT FROM :id",
                t=team_id, n=name, id=state_id):
        raise Error(f"Статус «{name}» в группе уже есть")
    with db.tx():
        if state_id:
            old = db.one("SELECT * FROM states WHERE id = :id AND team_id = :t", id=state_id, t=team_id)
            if not old:
                raise Error("Статус не найден", 404)
            db.run("UPDATE states SET name = :n, type = :ty, color = :c WHERE id = :id",
                   n=name, ty=stype, c=_color(color), id=state_id)
            db.run("UPDATE issues SET rev = :r WHERE state_id = :s", r=bump(db), s=state_id)
            return state_id
        return db.insert("INSERT INTO states(team_id, name, type, color, sort) VALUES(:t, :n, :ty, :c, "
                         "coalesce((SELECT max(sort) + 1 FROM states WHERE team_id = :t), 0)) RETURNING id",
                         t=team_id, n=name, ty=stype, c=_color(color))


def default_state(db, team_id, state_id):
    with db.tx():
        db.run("UPDATE states SET is_default = false WHERE team_id = :t AND is_default", t=team_id)
        db.run("UPDATE states SET is_default = true WHERE team_id = :t AND id = :id", t=team_id, id=state_id)


def move_state(db, team_id, state_id, delta):
    """Сдвинуть статус на позицию вверх (-1) или вниз (+1) — порядок колонок доски."""
    rows = db.all("SELECT id FROM states WHERE team_id = :t ORDER BY sort, id", t=team_id)
    ids = [r["id"] for r in rows]
    if state_id not in ids:
        raise Error("Статус не найден", 404)
    i = ids.index(state_id)
    j = max(0, min(len(ids) - 1, i + delta))
    ids.insert(j, ids.pop(i))
    with db.tx():
        for k, sid in enumerate(ids):
            db.run("UPDATE states SET sort = :s WHERE id = :id", s=k, id=sid)


def delete_state(db, team_id, state_id, move_to):
    """Удалить статус. Задачи из него — в статус move_to той же группы."""
    st = db.one("SELECT * FROM states WHERE id = :id AND team_id = :t", id=state_id, t=team_id)
    if not st:
        raise Error("Статус не найден", 404)
    if db.value("SELECT count(*) FROM states WHERE team_id = :t", t=team_id) <= 1:
        raise Error("У группы должен остаться хотя бы один статус")
    n = db.value("SELECT count(*) FROM issues WHERE state_id = :s", s=state_id)
    if n and not db.value("SELECT 1 FROM states WHERE id = :m AND team_id = :t AND id <> :s", m=move_to, t=team_id, s=state_id):
        raise Error(f"В статусе {n} задач — выберите, куда их перенести")
    with db.tx():
        if n:
            db.run("UPDATE issues SET state_id = :m, rev = :r WHERE state_id = :s", m=move_to, r=bump(db), s=state_id)
        db.run("DELETE FROM states WHERE id = :id", id=state_id)
        if st["is_default"]:
            db.run("UPDATE states SET is_default = true WHERE id = (SELECT id FROM states WHERE team_id = :t "
                   "ORDER BY (type = 'unstarted') DESC, sort LIMIT 1)", t=team_id)


# ---------------------------------------------------------------- метки

def labels(db, team_ids):
    """Метки, доступные группам: общие (team_id пусто) и свои."""
    return db.all("SELECT l.*, (SELECT count(*) FROM issue_labels il WHERE il.label_id = l.id) AS n FROM labels l "
                  "WHERE l.archived_at IS NULL AND (l.team_id IS NULL OR l.team_id = ANY(:t)) ORDER BY l.name",
                  t=list(team_ids) or [0])


def save_label(db, name, color, team_id=None, label_id=None):
    name = " ".join((name or "").split())
    if not name:
        raise Error("Введите название метки")
    if db.value("SELECT 1 FROM labels WHERE coalesce(team_id, 0) = coalesce(CAST(:t AS bigint), 0) "
                "AND lower(name) = lower(:n) AND id IS DISTINCT FROM CAST(:id AS bigint)", t=team_id, n=name, id=label_id):
        raise Error(f"Метка «{name}» уже есть")
    if label_id:
        db.run("UPDATE labels SET name = :n, color = :c WHERE id = :id", n=name, c=_color(color), id=label_id)
        return label_id
    return db.insert("INSERT INTO labels(team_id, name, color) VALUES(:t, :n, :c) RETURNING id",
                     t=team_id, n=name, c=_color(color))


def delete_label(db, label_id):
    with db.tx():
        db.run("UPDATE issues SET rev = :r WHERE id IN (SELECT issue_id FROM issue_labels WHERE label_id = :l)",
               r=bump(db), l=label_id)
        db.run("DELETE FROM labels WHERE id = :id", id=label_id)
