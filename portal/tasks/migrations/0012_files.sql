-- Вложения задач (portal/tasks/files.py): в ленте «Активность» — «прикрепил(а) файл» / «убрал(а) файл».
-- Таблицы files / file_data есть с 0001; здесь только новый вид события — список шире прежнего, старые строки проходят.
ALTER TABLE events DROP CONSTRAINT IF EXISTS events_kind_check;
ALTER TABLE events ADD CONSTRAINT events_kind_check CHECK (kind IN (
    'created', 'title', 'descr', 'state', 'priority', 'assignee', 'requester', 'labels', 'project', 'milestone', 'parent',
    'due', 'estimate', 'team', 'relation', 'archived', 'unarchived', 'restored', 'deleted',
    'pc', 'equipment', 'item', 'program', 'problem', 'repair', 'accepted', 'progress', 'offboard', 'onboard', 'sla',
    'transfer', 'file'));
