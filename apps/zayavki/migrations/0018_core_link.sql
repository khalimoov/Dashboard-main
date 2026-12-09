-- Портал IT-Portal: вход, пароли, учреждения и AD — общие (схема core). Пользователь «Заявок» — это профиль
-- пользователя портала в этом приложении: роль, открытые страницы, учреждение. Пароль здесь больше не хранится.
ALTER TABLE users ADD COLUMN core_user_id bigint UNIQUE REFERENCES core.users(id) ON DELETE SET NULL;
