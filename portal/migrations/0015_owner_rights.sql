-- Права, которые выдаёт только главный администратор (карточка пользователя, views/admin.py):
-- «Обслуживание» (/admin/health: резервные копии, медленные страницы, размер базы) — кому он откроет;
ALTER TABLE users ADD COLUMN can_health boolean NOT NULL DEFAULT false;
-- на крайний случай — ОДИН пользователь может сбросить пароль главного администратора (views/admin.py owner_reset).
ALTER TABLE users ADD COLUMN can_reset_owner boolean NOT NULL DEFAULT false;
CREATE UNIQUE INDEX users_one_owner_reset ON users (can_reset_owner) WHERE can_reset_owner;
