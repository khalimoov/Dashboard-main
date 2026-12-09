-- Заявка «Увольнение сотрудника» (portal/offboard.py): kind = 'request', offboard = true. Вместо оборудования и вида
-- проблемы — шаги: техника (переоформить или на склад), полномочия (заявка на удаление), учётка AD. Закрыть её можно,
-- только когда шаги выполнены.
ALTER TABLE issues ADD COLUMN IF NOT EXISTS offboard boolean NOT NULL DEFAULT false;
ALTER TABLE issues DROP CONSTRAINT IF EXISTS issues_request_fields;
ALTER TABLE issues ADD CONSTRAINT issues_request_fields CHECK (kind <> 'request' OR offboard
    OR (requester_id IS NOT NULL AND equipment_id IS NOT NULL AND problem_id IS NOT NULL));
ALTER TABLE issues DROP CONSTRAINT IF EXISTS issues_offboard_requester;
ALTER TABLE issues ADD CONSTRAINT issues_offboard_requester CHECK (NOT offboard OR requester_id IS NOT NULL);
CREATE INDEX IF NOT EXISTS issues_offboard ON issues (requester_id) WHERE offboard AND deleted_at IS NULL;

-- группа, куда приходят заявки на увольнение (не отмечена ни одна — первая группа заявок учреждения)
ALTER TABLE teams ADD COLUMN IF NOT EXISTS offboard boolean NOT NULL DEFAULT false;

-- события: шаги увольнения (техника переоформлена, сдана на склад…)
ALTER TABLE events DROP CONSTRAINT IF EXISTS events_kind_check;
ALTER TABLE events ADD CONSTRAINT events_kind_check CHECK (kind IN (
    'created', 'title', 'descr', 'state', 'priority', 'assignee', 'requester', 'labels', 'project', 'milestone', 'parent',
    'due', 'estimate', 'team', 'relation', 'archived', 'unarchived', 'restored', 'deleted',
    'pc', 'equipment', 'item', 'program', 'problem', 'repair', 'accepted', 'progress', 'offboard'));

-- уведомление «сотрудник уволился» — тем, у кого есть «Учётки AD»
ALTER TABLE notifications DROP CONSTRAINT IF EXISTS notifications_kind_check;
ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check CHECK (kind IN ('assigned', 'unassigned', 'mentioned',
    'commented', 'state', 'priority', 'due_soon', 'overdue', 'project_update', 'repair', 'repair_done', 'accepted',
    'progress', 'offboard'));
