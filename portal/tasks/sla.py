"""Нормы сроков заявок (SLA) и эскалация.

Норма — у группы заявок (teams.sla, «Настройки группы» → «Нормы сроков»): часы на заявку по приоритету, по желанию —
только рабочее время (дни недели, с/до) и статусы-паузы («Ждёт пользователя», «В ремонте»): пока заявка в таком
статусе, время не идёт. От нормы у заявки три отметки (issues.sla_*):
  warn  — 75 % нормы: «срок на исходе» — исполнителю (нет исполнителя — руководителям группы);
  due   — норма вышла: «просрочена» — исполнителю и руководителям группы;
  esc   — прошло две нормы: «эскалация» — руководителям группы и общей роли «Руководитель» портала.
Отметки считаются от создания заявки: норма + сколько простояла на паузе. Сменили приоритет, группу или нормы —
отметки пересчитываются (recalc). Проверка (process) — фоновый поток раз в минуту (run.py), уведомление по каждой
отметке — один раз (sla_level). Увольнение и приём на работу — без норм: у них свои шаги.
"""
import json
import traceback
from datetime import datetime, time as dtime, timedelta

from . import PRIORITY, Error, bump, inbox

LEVELS = {1: "sla_warn", 2: "sla_breach", 3: "sla_escalate"}
LEVEL_TEXT = {1: "срок по норме на исходе", 2: "срок по норме прошёл", 3: "эскалация: две нормы без решения"}
WARN_PART = 0.75
ESC_TIMES = 2
DEFAULT = {"hours": {}, "pause": [], "work": False, "from": "08:00", "to": "17:00", "days": [0, 1, 2, 3, 4]}


# ---------------------------------------------------------------- настройка группы

def config(team):
    """Нормы группы (словарь как DEFAULT) или None — норм нет."""
    raw = (team or {}).get("sla")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raw = None
    if not raw or not any(_hours(v) for v in (raw.get("hours") or {}).values()):
        return None
    return {**DEFAULT, **raw}


def _hours(v):
    try:
        h = float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return 0
    return h if 0 < h <= 24 * 90 else 0


def _hm(v, default):
    try:
        h, m = str(v or default).split(":")
        return dtime(int(h), int(m))
    except (ValueError, TypeError):
        h, m = default.split(":")
        return dtime(int(h), int(m))


def parse_form(form, states):
    """Нормы из формы настроек группы -> словарь для teams.sla (или None — норм нет)."""
    hours = {}
    for p in PRIORITY:
        raw = (form.get(f"sla_h{p}") or "").strip()
        if raw and not _hours(raw):
            raise Error(f"Норма «{PRIORITY[p]}» — число часов больше нуля (до 2160)")
        if raw:
            hours[str(p)] = round(_hours(raw), 2)
    if not hours:
        return None
    work = bool(form.get("sla_work"))
    t1, t2 = _hm(form.get("sla_from"), "08:00"), _hm(form.get("sla_to"), "17:00")
    days = sorted({int(d) for d in form.getlist("sla_days") if str(d).isdigit() and 0 <= int(d) <= 6})
    if work and not days:
        raise Error("Отметьте рабочие дни недели")
    if work and t2 <= t1:
        raise Error("Рабочее время: «до» должно быть позже «с»")
    ok_states = {s["id"] for s in states}
    pause = sorted({int(s) for s in form.getlist("sla_pause") if str(s).isdigit() and int(s) in ok_states})
    return dict(hours=hours, pause=pause, work=work, days=days or DEFAULT["days"],
                **{"from": t1.strftime("%H:%M"), "to": t2.strftime("%H:%M")})


def save(db, team, cfg):
    """Сохранить нормы группы и пересчитать открытые заявки (уже прошедшие отметки — без уведомлений)."""
    with db.tx():
        db.run("UPDATE teams SET sla = CAST(:s AS jsonb) WHERE id = :id",
               s=json.dumps(cfg, ensure_ascii=False) if cfg else None, id=team["id"])
        ids = [r["id"] for r in db.all(
            "SELECT i.id FROM issues i JOIN states s ON s.id = i.state_id WHERE i.team_id = :t AND i.kind = 'request' "
            "AND NOT i.offboard AND NOT i.onboard AND NOT i.transfer AND i.deleted_at IS NULL AND s.type NOT IN ('completed', 'canceled')",
            t=team["id"])]
        for iid in ids:
            recalc(db, iid, quiet=True)
        if ids:
            db.run("UPDATE issues SET rev = :r WHERE id = ANY(:ids)", r=bump(db), ids=ids)
    return len(ids)


# ---------------------------------------------------------------- рабочее время

def _local(dt):
    return dt.astimezone() if dt.tzinfo else dt.replace(tzinfo=datetime.now().astimezone().tzinfo)


def add_time(start, minutes, cfg):
    """Момент через minutes минут от start: календарных или только рабочих (cfg['work'])."""
    start = _local(start)
    if not cfg.get("work"):
        return start + timedelta(minutes=minutes)
    t1, t2 = _hm(cfg.get("from"), "08:00"), _hm(cfg.get("to"), "17:00")
    days = set(cfg.get("days") or DEFAULT["days"])
    cur, left = start, float(minutes)
    for _ in range(3700):  # не дольше ~10 лет перебора дней — защита от ошибки в настройке
        day_start = cur.replace(hour=t1.hour, minute=t1.minute, second=0, microsecond=0)
        day_end = cur.replace(hour=t2.hour, minute=t2.minute, second=0, microsecond=0)
        if cur.weekday() in days and cur < day_end:
            cur = max(cur, day_start)
            room = (day_end - cur).total_seconds() / 60
            if left <= room:
                return cur + timedelta(minutes=left)
            left -= room
        cur = (cur + timedelta(days=1)).replace(hour=t1.hour, minute=t1.minute, second=0, microsecond=0)
    return cur


def between(a, b, cfg):
    """Сколько минут прошло между a и b: календарных или только рабочих."""
    a, b = _local(a), _local(b)
    if b <= a:
        return 0
    if not cfg.get("work"):
        return int((b - a).total_seconds() // 60)
    t1, t2 = _hm(cfg.get("from"), "08:00"), _hm(cfg.get("to"), "17:00")
    days = set(cfg.get("days") or DEFAULT["days"])
    total, cur = 0.0, a
    for _ in range(3700):
        if cur >= b:
            break
        day_start = cur.replace(hour=t1.hour, minute=t1.minute, second=0, microsecond=0)
        day_end = cur.replace(hour=t2.hour, minute=t2.minute, second=0, microsecond=0)
        if cur.weekday() in days:
            s, e = max(cur, day_start), min(b, day_end)
            if e > s:
                total += (e - s).total_seconds() / 60
        cur = (cur + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(total)


# ---------------------------------------------------------------- отметки заявки

def _marks(created, minutes, paused, cfg):
    return dict(sla_warn_at=add_time(created, minutes * WARN_PART + paused, cfg),
                sla_due_at=add_time(created, minutes + paused, cfg),
                sla_esc_at=add_time(created, minutes * ESC_TIMES + paused, cfg))


def level_at(row, now=None):
    """До какой отметки заявка дошла сейчас: 0 — ни до какой, 1 — на исходе, 2 — просрочена, 3 — эскалация."""
    now = now or datetime.now().astimezone()
    if not row.get("sla_due_at"):
        return 0
    if row.get("sla_paused_at"):  # на паузе время не идёт — считаем на момент паузы
        now = row["sla_paused_at"]
    for lvl, col in ((3, "sla_esc_at"), (2, "sla_due_at"), (1, "sla_warn_at")):
        if row.get(col) and now >= row[col]:
            return lvl
    return 0


def recalc(db, issue_id, quiet=False):
    """Пересчитать отметки заявки по нормам её группы и приоритету (создали, сменили приоритет, группу, нормы).
    quiet — уже прошедшие отметки считать уведомлёнными (включили нормы — старые заявки не засыпают уведомлениями).
    Иначе уровень не растёт сам: дошедшие отметки уведомит process()."""
    row = db.one("SELECT i.*, t.sla FROM issues i JOIN teams t ON t.id = i.team_id WHERE i.id = :i", i=issue_id)
    if not row or row["kind"] != "request" or row["offboard"] or row.get("onboard") or row.get("transfer"):
        return
    cfg = config(row)
    h = _hours((cfg or {}).get("hours", {}).get(str(row["priority"]))) if cfg else 0
    if not h:
        db.run("UPDATE issues SET sla_minutes = NULL, sla_warn_at = NULL, sla_due_at = NULL, sla_esc_at = NULL, "
               "sla_paused_at = NULL, sla_level = 0 WHERE id = :i", i=issue_id)
        return
    minutes = int(round(h * 60))
    st = db.one("SELECT id, type FROM states WHERE id = :s", s=row["state_id"])
    in_pause = bool(st and st["id"] in set(cfg.get("pause") or []))
    paused_at = row["sla_paused_at"] if in_pause else None
    if in_pause and not paused_at:
        paused_at = datetime.now().astimezone()
    m = _marks(row["created_at"], minutes, row["sla_paused_min"] or 0, cfg)
    new = dict(row, **m, sla_paused_at=paused_at)
    lvl = level_at(new)
    level = lvl if quiet else min(row["sla_level"] or 0, lvl)
    db.run("""UPDATE issues SET sla_minutes = :mn, sla_warn_at = :w, sla_due_at = :d, sla_esc_at = :e,
                  sla_paused_at = :p, sla_level = :l WHERE id = :i""",
           mn=minutes, w=m["sla_warn_at"], d=m["sla_due_at"], e=m["sla_esc_at"], p=paused_at, l=level, i=issue_id)


def on_state(db, issue_id, old_state_id, new_state_id):
    """Сменился статус: вошли в паузу — время остановилось; вышли — простой прибавляется к отметкам."""
    row = db.one("SELECT i.*, t.sla FROM issues i JOIN teams t ON t.id = i.team_id WHERE i.id = :i", i=issue_id)
    if not row or not row["sla_minutes"]:
        return
    cfg = config(row)
    if not cfg:
        return
    pause = set(cfg.get("pause") or [])
    was, now_in = old_state_id in pause or bool(row["sla_paused_at"]), new_state_id in pause
    if now_in and not row["sla_paused_at"]:
        db.run("UPDATE issues SET sla_paused_at = now() WHERE id = :i", i=issue_id)
    elif was and not now_in and row["sla_paused_at"]:
        add = between(row["sla_paused_at"], datetime.now().astimezone(), cfg)
        db.run("UPDATE issues SET sla_paused_min = sla_paused_min + :a, sla_paused_at = NULL WHERE id = :i",
               a=add, i=issue_id)
        recalc(db, issue_id)


# ---------------------------------------------------------------- проверка и уведомления

def _leads(db, team_id):
    return [r["user_id"] for r in db.all("SELECT user_id FROM team_members WHERE team_id = :t AND role = 'lead'", t=team_id)]


def _portal_leads(cdb, org_id=None):
    """Роль «Руководитель» портала — только те, кто отвечает за учреждение группы («работать» в нём)."""
    if cdb is None:
        return []
    try:
        return [r["id"] for r in cdb.all("SELECT id FROM users WHERE active AND deleted_at IS NULL AND is_lead "
                                         "AND (CAST(:o AS int) IS NULL OR id IN (SELECT user_id FROM user_orgs "
                                         "WHERE org_id = :o AND level = 'work'))", o=org_id)]
    except Exception:  # noqa: BLE001 — без портала (отдельный запуск) — только руководители групп
        traceback.print_exc()
        return []


def recipients(db, cdb, row, level):
    leads = _leads(db, row["team_id"])
    if level == 1:
        return [row["assignee_id"]] if row["assignee_id"] else leads
    if level == 2:
        return [row["assignee_id"], *leads]
    org = db.value("SELECT org_id FROM teams WHERE id = :t", t=row["team_id"])
    return [*leads, *_portal_leads(cdb, org)]


def process(db, cdb=None):
    """Открытые заявки, дошедшие до новой отметки: уведомление (по самой высокой новой отметке) и строка в истории.
    -> сколько уведомили."""
    rows = db.all("""SELECT i.id, i.team_id, i.assignee_id, i.sla_warn_at, i.sla_due_at, i.sla_esc_at, i.sla_paused_at,
                            i.sla_level
                     FROM issues i JOIN states s ON s.id = i.state_id
                     WHERE i.kind = 'request' AND i.sla_due_at IS NOT NULL AND i.sla_paused_at IS NULL
                       AND i.deleted_at IS NULL AND i.archived_at IS NULL AND i.sla_level < 3
                       AND s.type NOT IN ('completed', 'canceled')
                       AND i.sla_warn_at <= now()""")
    done = 0
    for r in rows:
        lvl = level_at(r)
        if lvl <= (r["sla_level"] or 0):
            continue
        try:
            with db.tx():
                cur = db.one("SELECT sla_level FROM issues WHERE id = :i FOR UPDATE", i=r["id"])
                if not cur or (cur["sla_level"] or 0) >= lvl:
                    continue
                db.run("UPDATE issues SET sla_level = :l, rev = :r WHERE id = :i", l=lvl, r=bump(db), i=r["id"])
                db.run("INSERT INTO events(issue_id, actor_id, kind, new) VALUES(:i, NULL, 'sla', CAST(:n AS jsonb))",
                       i=r["id"], n=json.dumps(dict(level=lvl, text=LEVEL_TEXT[lvl]), ensure_ascii=False))
                who = [u for u in dict.fromkeys(recipients(db, cdb, r, lvl)) if u]
                for uid in who:
                    inbox.subscribe(db, r["id"], uid, "manual")
                inbox.notify(db, who, LEVELS[lvl], None, issue_id=r["id"])
            done += 1
        except Exception:  # noqa: BLE001 — сбой одной заявки не останавливает остальные
            traceback.print_exc()
    return done


def public(row):
    """Норма заявки для JSON: {minutes, warn, due, esc, paused, level} или None."""
    if not row.get("sla_due_at"):
        return None
    iso = lambda v: v.isoformat() if v else None  # noqa: E731
    return dict(minutes=row["sla_minutes"], warn=iso(row["sla_warn_at"]), due=iso(row["sla_due_at"]),
                esc=iso(row["sla_esc_at"]), paused=iso(row["sla_paused_at"]), level=row["sla_level"])
