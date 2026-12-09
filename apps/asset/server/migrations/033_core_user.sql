-- Портал IT-Portal: вход, пароли, пользователи и учреждения — общие (схема core). Сотрудник ИТ с доступом
-- к «Учёту» — профиль пользователя портала: роль, учреждение, «мастер». Пароль здесь больше не хранится.
begin;

alter table staff add column if not exists core_user_id bigint unique references core.users(id) on delete set null;

commit;
