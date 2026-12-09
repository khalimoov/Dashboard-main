-- 1. Заявка «Приём на работу» (portal/onboard.py): kind = 'request', onboard = true. Сотрудника в AD ещё может не быть —
--    «для кого» (requester_id) появляется, когда учётку заведут и она загрузится из AD. Шаги: учётка AD, техника со
--    склада «Athena», заявка на полномочия в «Mercury». Закрыть заявку можно, только когда шаги выполнены или «не нужны».
ALTER TABLE issues ADD COLUMN IF NOT EXISTS onboard boolean NOT NULL DEFAULT false;
ALTER TABLE issues DROP CONSTRAINT IF EXISTS issues_request_fields;
ALTER TABLE issues ADD CONSTRAINT issues_request_fields CHECK (kind <> 'request' OR offboard OR onboard
    OR (requester_id IS NOT NULL AND equipment_id IS NOT NULL AND problem_id IS NOT NULL));

CREATE TABLE IF NOT EXISTS onboard_cases (
    issue_id    bigint PRIMARY KEY REFERENCES issues(id) ON DELETE CASCADE,
    fio         text NOT NULL CHECK (fio <> ''),
    position    text NOT NULL DEFAULT '',
    department  text NOT NULL DEFAULT '',
    phone       text NOT NULL DEFAULT '',
    start_date  date,                              -- первый рабочий день (он же срок заявки)
    ad_guid     text NOT NULL DEFAULT '',          -- учётку завели из заявки («AD» → «Новая учётка»)
    ad_login    text NOT NULL DEFAULT '',
    skip        text[] NOT NULL DEFAULT '{}'       -- шаги «не нужно»: 'items', 'rights'
);

-- 2. Нормы сроков заявок (SLA) группы: {"hours": {"0": 24, "1": 4, …}, "pause": [id статусов], "work": true,
--    "from": "08:00", "to": "17:00", "days": [0, 1, 2, 3, 4]}. NULL — норм нет.
ALTER TABLE teams ADD COLUMN IF NOT EXISTS sla jsonb;
-- у заявки: норма (минуты), сколько простояла на паузе (минуты), с какого момента пауза и три отметки —
-- «срок на исходе» (75 % нормы), «срок» и «эскалация» (две нормы); sla_level — до какой отметки уже уведомили.
ALTER TABLE issues ADD COLUMN IF NOT EXISTS sla_minutes integer;
ALTER TABLE issues ADD COLUMN IF NOT EXISTS sla_paused_min integer NOT NULL DEFAULT 0;
ALTER TABLE issues ADD COLUMN IF NOT EXISTS sla_paused_at timestamptz;
ALTER TABLE issues ADD COLUMN IF NOT EXISTS sla_warn_at timestamptz;
ALTER TABLE issues ADD COLUMN IF NOT EXISTS sla_due_at timestamptz;
ALTER TABLE issues ADD COLUMN IF NOT EXISTS sla_esc_at timestamptz;
ALTER TABLE issues ADD COLUMN IF NOT EXISTS sla_level smallint NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS issues_sla ON issues (sla_due_at)
    WHERE sla_due_at IS NOT NULL AND completed_at IS NULL AND canceled_at IS NULL AND deleted_at IS NULL;

-- события: шаги приёма; отметки норм срока
ALTER TABLE events DROP CONSTRAINT IF EXISTS events_kind_check;
ALTER TABLE events ADD CONSTRAINT events_kind_check CHECK (kind IN (
    'created', 'title', 'descr', 'state', 'priority', 'assignee', 'requester', 'labels', 'project', 'milestone', 'parent',
    'due', 'estimate', 'team', 'relation', 'archived', 'unarchived', 'restored', 'deleted',
    'pc', 'equipment', 'item', 'program', 'problem', 'repair', 'accepted', 'progress', 'offboard', 'onboard', 'sla'));

ALTER TABLE notifications DROP CONSTRAINT IF EXISTS notifications_kind_check;
ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check CHECK (kind IN ('assigned', 'unassigned', 'mentioned',
    'commented', 'state', 'priority', 'due_soon', 'overdue', 'project_update', 'repair', 'repair_done', 'accepted',
    'progress', 'offboard', 'onboard', 'sla_warn', 'sla_breach', 'sla_escalate'));
