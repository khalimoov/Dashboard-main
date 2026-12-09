-- «Задачи» (portal/tasks): кому открыт модуль, кроме администраторов портала.
-- Галочка «Задачи» в карточке пользователя (views/admin.py).
ALTER TABLE users ADD COLUMN can_tasks boolean NOT NULL DEFAULT false;
