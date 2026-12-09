"""Подписки и «Входящие»: кому что показать после изменения задачи.

Кто следит за задачей (subscribers): автор, исполнитель, упомянутые, комментаторы и подписавшиеся сами.
Уведомление получает тот, кого это касается, кроме самого автора изменения:
  assigned / unassigned  исполнитель назначен / снят
  state                  сменился статус — всем подписчикам
  priority               задача стала срочной — исполнителю
  commented / mentioned  новый комментарий — подписчикам; @упоминание — упомянутому
  due_soon / overdue     срок завтра / прошёл — исполнителю (создаются при открытии входящих, без планировщика)
  sla_warn / sla_breach / sla_escalate  нормы сроков заявок (sla.py): на исходе / прошла / эскалация
  offboard / onboard / transfer  увольнение / приём / перевод — тем, кто оформляет
  project_update         обновление статуса проекта — руководителю и участникам проекта
"""
from datetime import datetime, time, timedelta

KINDS = {
    "assigned": "назначил(а) вам", "unassigned": "снял(а) вас с задачи", "state": "сменил(а) статус",
    "priority": "отметил(а) срочной", "commented": "прокомментировал(а)", "mentioned": "упомянул(а) вас",
    "due_soon": "срок завтра", "overdue": "срок прошёл", "project_update": "обновил(а) статус проекта",
    "repair": "отправил(а) вам в ремонт", "repair_done": "вернул(а) из ремонта", "accepted": "принял(а) задачу",
    "offboard": "сотрудник уволился — нужно оформить", "onboard": "новый сотрудник — нужно подготовить", "transfer": "сотрудника переводят — нужно оформить",
    "sla_warn": "срок по норме на исходе", "sla_breach": "срок по норме прошёл",
    "sla_escalate": "эскалация: заявка две нормы без решения",
}


def subscribe(db, issue_id, user_id, reason="manual"):
    if user_id:
        db.run("INSERT INTO subscribers(issue_id, user_id, reason) VALUES(:i, :u, :r) ON CONFLICT DO NOTHING",
               i=issue_id, u=user_id, r=reason)


def unsubscribe(db, issue_id, user_id):
    db.run("DELETE FROM subscribers WHERE issue_id = :i AND user_id = :u", i=issue_id, u=user_id)


def subscribers(db, issue_id):
    return [r["user_id"] for r in db.all("SELECT user_id FROM subscribers WHERE issue_id = :i", i=issue_id)]


def notify(db, user_ids, kind, actor_id, issue_id=None, project_id=None, comment_id=None):
    """Уведомить людей (кроме автора изменения). Непрочитанное того же вида по той же задаче не дублируется."""
    for uid in {u for u in user_ids if u and u != actor_id}:
        if issue_id and kind in ("state", "commented") and db.value(
                "SELECT 1 FROM notifications WHERE user_id = :u AND issue_id = :i AND kind = :k AND read_at IS NULL",
                u=uid, i=issue_id, k=kind):
            db.run("UPDATE notifications SET actor_id = :a, comment_id = coalesce(CAST(:c AS bigint), comment_id), "
                   "created_at = now() WHERE user_id = :u AND issue_id = :i AND kind = :k AND read_at IS NULL",
                   a=actor_id, c=comment_id, u=uid, i=issue_id, k=kind)
            continue
        db.run("INSERT INTO notifications(user_id, kind, issue_id, project_id, comment_id, actor_id) "
               "VALUES(:u, :k, :i, :p, :c, :a)", u=uid, k=kind, i=issue_id, p=project_id, c=comment_id, a=actor_id)


def read_issue(db, issue_id, user_id=None):
    """Уведомления по задаче — прочитаны: открыли её (user_id — свои) или закрыли увольнение (None — у всех)."""
    if user_id:
        db.run("UPDATE notifications SET read_at = now() WHERE issue_id = :i AND user_id = :u AND read_at IS NULL",
               i=issue_id, u=user_id)
    else:
        db.run("UPDATE notifications SET read_at = now() WHERE issue_id = :i AND read_at IS NULL", i=issue_id)


def ensure_due(db, user_id):
    """Сроки: «завтра» и «прошёл» по своим открытым задачам — не чаще раза в сутки на задачу."""
    db.run("""INSERT INTO notifications(user_id, kind, issue_id)
              SELECT i.assignee_id, CASE WHEN i.due_date < current_date THEN 'overdue' ELSE 'due_soon' END, i.id
              FROM issues i JOIN states s ON s.id = i.state_id
              WHERE i.assignee_id = :u AND i.deleted_at IS NULL AND i.archived_at IS NULL
                AND s.type NOT IN ('completed', 'canceled') AND i.due_date <= current_date + 1
                AND NOT EXISTS (SELECT 1 FROM notifications n WHERE n.user_id = :u AND n.issue_id = i.id
                                AND n.kind = CASE WHEN i.due_date < current_date THEN 'overdue' ELSE 'due_soon' END
                                AND n.created_at > now() - interval '1 day')""", u=user_id)


def count(db, user_id):
    ensure_due(db, user_id)
    return db.value("SELECT count(*) FROM notifications WHERE user_id = :u AND read_at IS NULL "
                    "AND (snooze_until IS NULL OR snooze_until <= now())", u=user_id)


KIND_TEXT = {"assigned": "Назначили вам", "unassigned": "Сняли с вас", "mentioned": "Упомянули вас",
             "commented": "Новый комментарий", "state": "Сменился статус", "priority": "Сменился приоритет",
             "due_soon": "Срок — завтра", "overdue": "Срок прошёл", "project_update": "Обновление проекта",
             "accepted": "Задачу приняли", "offboard": "Сотрудник уволился",
             "onboard": "Новый сотрудник", "transfer": "Перевод сотрудника", "sla_warn": "Срок на исходе", "sla_breach": "Заявка просрочена",
             "sla_escalate": "Эскалация заявки"}


def last_unread(db, user_id, base="/tasks"):
    """Самое новое непрочитанное — для звука и уведомления Windows в шапке портала (shell.js) и программы
    уведомлений: {id, at, title, body, url} или None."""
    r = db.one("""SELECT n.id, n.kind, n.created_at, n.actor_id, n.project_id, i.number, t.key AS team_key, i.title,
                         p.name AS project_name, coalesce(left(c.body, 160), left(pu.upd_body, 160)) AS comment
                  FROM notifications n
                  LEFT JOIN issues i ON i.id = n.issue_id LEFT JOIN teams t ON t.id = i.team_id
                  LEFT JOIN projects p ON p.id = n.project_id LEFT JOIN comments c ON c.id = n.comment_id
                  LEFT JOIN LATERAL (SELECT pu.health AS upd_health, pu.body AS upd_body FROM project_updates pu
                                         WHERE n.kind = 'project_update' AND pu.project_id = n.project_id
                                           AND pu.author_id IS NOT DISTINCT FROM n.actor_id
                                           AND pu.created_at <= n.created_at + interval '1 minute'
                                         ORDER BY pu.id DESC LIMIT 1) pu ON true
                  WHERE n.user_id = :u AND n.read_at IS NULL AND (n.snooze_until IS NULL OR n.snooze_until <= now())
                    AND (i.id IS NULL OR i.deleted_at IS NULL)
                  ORDER BY n.id DESC LIMIT 1""", u=user_id)
    if not r:
        return None
    from . import host
    who = (host.users([r["actor_id"]]).get(r["actor_id"]) or {}).get("name", "") if r["actor_id"] else ""
    ref = f"{r['team_key']}-{r['number']}" if r["team_key"] else ""
    what = f"{ref} {r['title'] or ''}".strip() or (r["project_name"] or "")
    tail = f"{who}: {r['comment']}" if r["comment"] and who else who
    body = what + ("\n" + tail if tail else "")
    url = f"{base}/issue/{ref}" if ref else f"{base}/project/{r['project_id']}?tab=updates" if r["project_id"] else f"{base}/inbox"
    return dict(id=r["id"], at=r["created_at"].isoformat(), title=KIND_TEXT.get(r["kind"], "TO DO"), body=body, url=url)


def items(db, user_id, limit=200):
    ensure_due(db, user_id)
    return db.all("""SELECT n.id, n.kind, n.created_at, n.read_at, n.snooze_until, n.actor_id, n.comment_id,
                            n.issue_id, i.title, i.number, t.key AS team_key, s.name AS state_name, s.type AS state_type,
                            s.color AS state_color, i.priority, n.project_id, p.name AS project_name,
                            left(c.body, 200) AS comment, pu.upd_health, pu.upd_body
                     FROM notifications n
                     LEFT JOIN issues i ON i.id = n.issue_id LEFT JOIN teams t ON t.id = i.team_id
                     LEFT JOIN states s ON s.id = i.state_id LEFT JOIN projects p ON p.id = n.project_id
                     LEFT JOIN comments c ON c.id = n.comment_id
                     LEFT JOIN LATERAL (SELECT pu.health AS upd_health, pu.body AS upd_body FROM project_updates pu
                                         WHERE n.kind = 'project_update' AND pu.project_id = n.project_id
                                           AND pu.author_id IS NOT DISTINCT FROM n.actor_id
                                           AND pu.created_at <= n.created_at + interval '1 minute'
                                         ORDER BY pu.id DESC LIMIT 1) pu ON true
                     WHERE n.user_id = :u AND (n.snooze_until IS NULL OR n.snooze_until <= now())
                       AND (i.id IS NULL OR i.deleted_at IS NULL)
                     ORDER BY (n.read_at IS NULL) DESC, n.created_at DESC LIMIT :n""", u=user_id, n=limit)


def mark_read(db, user_id, ids=None, issue_id=None, unread=False):
    """Прочитано: список id, всё по задаче или (ничего не передано) всё сразу. unread=True — вернуть непрочитанным."""
    cond, params = "user_id = :u", dict(u=user_id)
    if ids:
        cond += " AND id = ANY(:ids)"
        params["ids"] = [int(i) for i in ids]
    elif issue_id:
        cond += " AND issue_id = :i"
        params["i"] = issue_id
    db.run(f"UPDATE notifications SET read_at = {'NULL' if unread else 'now()'} WHERE {cond}", **params)


def snooze(db, user_id, nid, until=None):
    """«Напомнить позже»: по умолчанию — завтра в 9:00."""
    until = until or datetime.combine(datetime.now().date() + timedelta(days=1), time(9, 0)).astimezone()
    db.run("UPDATE notifications SET snooze_until = :t, read_at = NULL WHERE id = :id AND user_id = :u",
           t=until, id=nid, u=user_id)


def clear_read(db, user_id):
    db.run("DELETE FROM notifications WHERE user_id = :u AND read_at IS NOT NULL", u=user_id)
