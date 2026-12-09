"""Сотрудники учреждения — для поля «Для кого» задачи и «за кем числится» техника. В модуль они не входят:
это общий список портала core.employees (portal/employees.py), «TO DO» на него только ссылается.

Откуда берутся:
  * загрузка из AD — portal/ad.py run_sync (одна на весь портал);
  * import_rows() — CSV (manage.py import-people): логин;Ф.И.О.;должность;подразделение
  * вручную — страница «Сотрудники учреждений»
"""
from portal import employees as emp

from . import Error

FIELDS = emp.FIELDS


def search(db, org_id, q="", limit=20, active=True):
    q = " ".join(str(q or "").lower().replace("ё", "е").split())
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return db.all("SELECT p.*, (SELECT count(*) FROM issues i WHERE i.requester_id = p.id AND i.deleted_at IS NULL) AS n "
                  "FROM core.employees p WHERE p.org_id = :o AND (:all OR p.active) AND (:q = '' OR "
                  "translate(lower(p.name), 'ё', 'е') LIKE :like OR lower(p.login) LIKE :like OR "
                  "translate(lower(p.department), 'ё', 'е') LIKE :like) "
                  "ORDER BY (translate(lower(p.name), 'ё', 'е') LIKE :start) DESC, p.name LIMIT :n",
                  o=org_id, all=not active, q=q, like=like, start=like[1:], n=limit)


def get(db, pid, org_id=None):
    return emp.get(db, pid, None if org_id is None else [org_id])


def save(db, org_id, data, pid=None):
    try:
        return emp.save(db, org_id, data, pid)
    except emp.Error as e:
        raise Error(str(e)) from e


def import_rows(db, org_id, rows):
    return emp.import_rows(db, org_id, rows)
