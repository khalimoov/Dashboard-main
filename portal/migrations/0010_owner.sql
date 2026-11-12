-- Главный администратор портала — один. Только ему: «Переписка» (контроль чата), «Вид главного экрана»,
-- «Обслуживание»; его учётку меняет только он сам (portal/auth.py owner_required, views/admin.py).
-- Сначала — самый первый администратор; передать — python manage.py set-owner <логин>.
ALTER TABLE users ADD COLUMN is_owner boolean NOT NULL DEFAULT false;
UPDATE users SET is_owner = true
WHERE id = (SELECT min(id) FROM users WHERE is_admin AND active AND deleted_at IS NULL);
CREATE UNIQUE INDEX users_one_owner ON users (is_owner) WHERE is_owner;
