"""«TO DO» — трекер в стиле Linear для ИТ-отдела: группы со своими статусами, задачи (SET-42), Kanban-доска,
проекты и roadmap, входящие, горячие клавиши и палитра команд (Ctrl+K).

Своя схема tasks и своё подключение (пул tasks_pool, run.py). От портала модулю нужны пользователи, учреждения и
записи «Athena» — вся связь в одном файле host.py. Подключение — register(app); сотрудники — общий
список портала core.employees (portal/employees.py). Раньше модуль жил отдельным проектом (it-tasks) со своей временной оболочкой.

    __init__.py   подключение, права, справочники (приоритеты, типы статусов)
    host.py       связь с порталом: кто вошёл, имена людей, учреждения, техника и ремонты «Athena»
    teams.py      группы, участники, статусы, метки
    issues.py     задачи: номер, создание, изменение с историей и уведомлениями, доска, список с фильтрами
    comments.py   комментарии и @упоминания, лента активности
    projects.py   проекты, этапы, обновления статуса, roadmap
    inbox.py      подписки и входящие
    people.py     сотрудники (core.employees) — поле «Для кого» / учётная запись в заявке
    requests.py   заявки пользователей: справочники, техника, сводка, экспорт
    repairs.py    ремонты техники (раньше — в «Athena»)
    xlsx.py       выгрузка в Excel без сторонних библиотек
    search.py     поиск для Ctrl+K
    markup.py     простая разметка текста задач и комментариев
    views/        страницы (pages.py) и JSON API (api.py)
"""
import os

from flask import current_app, g

POOL = None  # пул схемы tasks — для фоновых работ вне запроса; ставит register()
MIGRATIONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations")
LOCK = 7_351_301  # pg_advisory_xact_lock: изменения пишутся по одному — номера rev идут строго по порядку

PRIORITIES = [(0, "Без приоритета"), (1, "Срочно"), (2, "Высокий"), (3, "Средний"), (4, "Низкий")]
PRIORITY = dict(PRIORITIES)
STATE_TYPES = [("backlog", "Бэклог"), ("unstarted", "Не начата"), ("started", "В работе"),
               ("completed", "Завершена"), ("canceled", "Отменена")]
STATE_TYPE = dict(STATE_TYPES)
# статусы новой группы: имя, тип, цвет (0…7), по умолчанию
DEFAULT_STATES = [("Бэклог", "backlog", 7, False), ("К выполнению", "unstarted", 7, True), ("В работе", "started", 2, False),
                  ("На проверке", "started", 6, False), ("Готово", "completed", 4, False), ("Отменено", "canceled", 7, False)]
# статусы группы, которая принимает заявки пользователей
REQUEST_STATES = [("Новая", "unstarted", 1, True), ("В работе", "started", 2, False),
                  ("Ждёт пользователя", "started", 3, False), ("В ремонте", "started", 5, False),
                  ("Выполнена", "completed", 4, False), ("Отменена", "canceled", 7, False)]
REPAIR_STATE = "В ремонте"  # статус заявки, пока техника в ремонте (если такой есть у группы)
REPAIR_RESULTS = ["Исправлено", "Списано", "Возвращено без ремонта"]
PROJECT_STATUSES = [("backlog", "Идея"), ("planned", "Запланирован"), ("started", "В работе"), ("paused", "На паузе"),
                    ("completed", "Завершён"), ("canceled", "Отменён")]
PROJECT_STATUS = dict(PROJECT_STATUSES)
HEALTH = {"on_track": "Идёт по плану", "at_risk": "Есть риск", "off_track": "Отстаёт"}
COLORS = 8
ARCHIVE_DAYS = 30   # завершённые и отменённые старше — в архив (из списков и с доски уходят, в поиске остаются)
TRASH_DAYS = 30     # удалённые — в корзине столько дней


class Error(ValueError):
    """Ошибка, которую можно показать человеку: текст по-русски и код ответа."""

    def __init__(self, text, status=400):
        super().__init__(text)
        self.status = status


# ================================================================ подключение к схеме tasks

def get_db():
    if "tasks_db" not in g:
        g.tasks_db = current_app.extensions["tasks_pool"].get()
    return g.tasks_db


def release_db(exc=None):
    db = g.pop("tasks_db", None)
    if db is not None:
        from pg8000.native import InterfaceError
        current_app.extensions["tasks_pool"].put(db, broken=isinstance(exc, (InterfaceError, OSError)))


def bump(db):
    """Следующий номер изменения (rev). Только внутри db.tx(): блокировка держится до конца транзакции."""
    db.run("SELECT pg_advisory_xact_lock(:k)", k=LOCK)
    return db.value("SELECT nextval('rev_seq')")


def last_rev(db):
    return db.value("SELECT greatest((SELECT max(rev) FROM issues), (SELECT max(rev) FROM comments), "
                    "(SELECT max(rev) FROM projects), 0)") or 0


# ================================================================ права

def can_use(u):
    """Модуль открыт: администратор, руководитель (core.users.is_lead) или галочка «TO DO» (core.users.can_tasks)."""
    return bool(u and (u.get("is_admin") or u.get("is_lead") or u.get("can_tasks")))


def is_admin(u):
    """Права администратора в «TO DO»: администратор портала или общая роль «Руководитель» (core.users.is_lead) —
    все группы, «Сводка», управление задачами и заявками. Настройки «TO DO» — только can_settings()."""
    return bool(u and (u.get("is_admin") or u.get("is_lead")))


def can_settings(u):
    """Настройки «TO DO» (группы, общие метки, справочники заявок, архив групп) — только администратор портала."""
    return bool(u and u.get("is_admin"))


def orgs_for(db, u):
    """Учреждения, открытые человеку, — из его карточки пользователя портала (одни права на все разделы):
    [{id, name, level}], level — 'view' (только смотреть) или 'work'. Администратору портала — все."""
    from portal import sso
    from . import host
    acc = sso.org_access(u) if not host.STANDALONE else None
    every = host.orgs()
    if acc is None:  # отдельный запуск «Задач» — как раньше: всё своё
        return [dict(o, level="work") for o in every]
    return [dict(o, level=acc[o["id"]]) for o in every if o["id"] in acc]


def teams_for(db, u, org_id):
    """Группы учреждения, которые человек видит (закрытые — только участникам и администратору), с его ролью."""
    return db.all("SELECT t.*, m.role FROM teams t LEFT JOIN team_members m ON m.team_id = t.id AND m.user_id = :u "
                  "WHERE t.org_id = :o AND t.archived_at IS NULL AND (:adm OR NOT t.is_private OR m.user_id IS NOT NULL) "
                  "ORDER BY t.sort, t.name", u=u["id"], o=org_id, adm=is_admin(u))


def team_for(db, u, team_id=None, key=None):
    """Группа, если человек её видит (в любом своём учреждении), иначе None."""
    t = db.one("SELECT t.*, m.role FROM teams t LEFT JOIN team_members m ON m.team_id = t.id AND m.user_id = :u "
               "WHERE " + ("t.id = :v" if team_id is not None else "t.key = upper(:v)"),
               u=u["id"], v=team_id if team_id is not None else key)
    if not t:
        return None
    if not is_admin(u):
        if t["is_private"] and not t["role"]:
            return None
        if t["org_id"] not in {o["id"] for o in orgs_for(db, u)}:
            return None
    return t


def can_manage_team(u, team):
    """Управление задачами группы (удалить чужую, модерировать комментарии) — руководитель группы и администратор."""
    return is_admin(u) or (team and team.get("role") == "lead")


def can_team_settings(u, team):
    """Настройки группы: участники, статусы, метки — руководитель группы и администратор портала."""
    return can_settings(u) or bool(team and team.get("role") == "lead")


def visible_team_ids(db, u, org_id):
    return [t["id"] for t in teams_for(db, u, org_id)]


def register(app):
    """Подключить модуль к порталу: вкладка в шапке, страницы и API. Пул — app.extensions["tasks_pool"]."""
    global POOL
    POOL = app.extensions["tasks_pool"]
    from portal import shell
    from .views import api, pages
    from . import inbox  # noqa: F401 — tasks.inbox: программа уведомлений (views/notify.py)
    shell.register_tab("tasks", "TO DO", "/tasks/", "/static/tasks.svg", can_use)
    app.register_blueprint(pages.bp)
    app.register_blueprint(api.bp)
    app.teardown_appcontext(release_db)

    @app.after_request
    def _portal_org(resp):
        """Переключили учреждение (сами или открыв запись другого) — общий выбор портала (portal/orgpref.py)."""
        from flask import g
        if g.get("portal_org"):
            from portal import orgpref
            orgpref.put(resp, g.portal_org)
        return resp
