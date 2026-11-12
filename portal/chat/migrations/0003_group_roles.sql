-- Группы как в Telegram: создать может каждый; у группы владелец (создатель) и администраторы, которых он назначает.
-- Владелец: всё, в том числе администраторы и удаление группы; администратор: фото, название, участники, чужие
-- сообщения; участник: пишет и смотрит. Права проверяет portal/chat/store.py rights().
ALTER TABLE members ADD COLUMN role text NOT NULL DEFAULT 'member' CHECK (role IN ('owner', 'admin', 'member'));

-- у уже созданных каналов владелец — тот, кто создал (если он в канале)
UPDATE members m SET role = 'owner' FROM convs c
WHERE c.id = m.conv_id AND c.kind = 'channel' AND m.user_id = c.created_by;

CREATE UNIQUE INDEX members_one_owner ON members(conv_id) WHERE role = 'owner';
