-- Заявка «Перевод» (portal/transfer.py): kind = 'request', transfer = true, «для кого» — переводимый сотрудник.
-- Шаги: учётка AD (и её компьютеры) — в папку нового отдела, отдел и должность в карточке AD; техника «Athena» — с ним
-- в новый отдел, на склад или другому; полномочия «Mercury» — пересмотреть. Закрыть заявку — когда шаги выполнены.
ALTER TABLE issues ADD COLUMN IF NOT EXISTS transfer boolean NOT NULL DEFAULT false;
ALTER TABLE issues DROP CONSTRAINT IF EXISTS issues_request_fields;
ALTER TABLE issues ADD CONSTRAINT issues_request_fields CHECK (kind <> 'request' OR offboard OR onboard OR transfer
    OR (requester_id IS NOT NULL AND equipment_id IS NOT NULL AND problem_id IS NOT NULL));

CREATE TABLE IF NOT EXISTS transfer_cases (
    issue_id         bigint PRIMARY KEY REFERENCES issues(id) ON DELETE CASCADE,
    employee_id      bigint NOT NULL,
    -- откуда (как было, когда завели заявку)
    from_ou          text NOT NULL DEFAULT '',     -- папка учётки в AD
    from_path        text NOT NULL DEFAULT '',     -- она же, как её показывает «AD»
    from_subdivision text NOT NULL DEFAULT '',
    from_department  text NOT NULL DEFAULT '',
    from_position    text NOT NULL DEFAULT '',
    -- куда
    to_ou            text NOT NULL DEFAULT '',     -- папка нового отдела (пусто — сотрудник без AD)
    to_path          text NOT NULL DEFAULT '',
    to_department    text NOT NULL DEFAULT '',     -- «Отдел» в карточке AD (по нему «Athena» узнаёт отдел)
    to_position      text NOT NULL DEFAULT '',     -- пусто — должность та же
    move_date        date,                         -- с какого дня (он же срок заявки)
    moved_at         timestamptz,                  -- учётку перевели из заявки
    moved_by         text NOT NULL DEFAULT '',
    skip             text[] NOT NULL DEFAULT '{}'  -- шаги «не нужно»: 'items', 'rights'
);
CREATE INDEX IF NOT EXISTS transfer_cases_emp ON transfer_cases (employee_id);

ALTER TABLE events DROP CONSTRAINT IF EXISTS events_kind_check;
ALTER TABLE events ADD CONSTRAINT events_kind_check CHECK (kind IN (
    'created', 'title', 'descr', 'state', 'priority', 'assignee', 'requester', 'labels', 'project', 'milestone', 'parent',
    'due', 'estimate', 'team', 'relation', 'archived', 'unarchived', 'restored', 'deleted',
    'pc', 'equipment', 'item', 'program', 'problem', 'repair', 'accepted', 'progress', 'offboard', 'onboard', 'sla',
    'transfer'));

ALTER TABLE notifications DROP CONSTRAINT IF EXISTS notifications_kind_check;
ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check CHECK (kind IN ('assigned', 'unassigned', 'mentioned',
    'commented', 'state', 'priority', 'due_soon', 'overdue', 'project_update', 'repair', 'repair_done', 'accepted',
    'progress', 'offboard', 'onboard', 'sla_warn', 'sla_breach', 'sla_escalate', 'transfer'));
