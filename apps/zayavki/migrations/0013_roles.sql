-- Роли пользователей:
--   admin    — меняет всё в своём учреждении: заявки, ресурсы, сотрудников, справочники, пользователей, папку AD;
--              с отметкой all_orgs (главный администратор) — во всех учреждениях, плюс сами учреждения,
--              ключи API и общее подключение к AD;
--   operator — ведёт заявки (ПК и камеры) и ресурсы, остальное только смотрит;
--   guest    — только смотрит.
-- pages — какие страницы видит оператор или гость; администратор видит все, «Пользователи» и AD — только он.
-- Прежние администраторы (они работали во всех учреждениях) становятся главными, остальные — операторами.
ALTER TABLE users RENAME COLUMN is_admin TO all_orgs;
ALTER TABLE users ADD COLUMN role text NOT NULL DEFAULT 'operator' CHECK (role IN ('admin', 'operator', 'guest'));
ALTER TABLE users ADD COLUMN pages text[] NOT NULL DEFAULT '{pc,resources,cameras,zones,persons,directories}';
UPDATE users SET role = 'admin' WHERE all_orgs;
