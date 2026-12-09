-- Задачи: исполнитель принимает задачу («Принять»), отмечает прогресс — процент и что сделано.
-- Сменили исполнителя — задача снова ждёт принятия (issues.py). Процент задачи идёт в прогресс этапа и проекта.
ALTER TABLE issues ADD COLUMN IF NOT EXISTS percent smallint CHECK (percent BETWEEN 0 AND 100);
ALTER TABLE issues ADD COLUMN IF NOT EXISTS accepted_at timestamptz;

ALTER TABLE events DROP CONSTRAINT IF EXISTS events_kind_check;
ALTER TABLE events ADD CONSTRAINT events_kind_check CHECK (kind IN (
    'created', 'title', 'descr', 'state', 'priority', 'assignee', 'requester', 'labels', 'project', 'milestone', 'parent',
    'due', 'estimate', 'team', 'relation', 'archived', 'unarchived', 'restored', 'deleted',
    'pc', 'equipment', 'item', 'program', 'problem', 'repair', 'accepted', 'progress'));

ALTER TABLE notifications DROP CONSTRAINT IF EXISTS notifications_kind_check;
ALTER TABLE notifications ADD CONSTRAINT notifications_kind_check CHECK (kind IN ('assigned', 'unassigned', 'mentioned',
    'commented', 'state', 'priority', 'due_soon', 'overdue', 'project_update', 'repair', 'repair_done', 'accepted'));
