-- Общая роль «Руководитель» (карточка пользователя портала, рядом с «Администратор портала»): во всех разделах и
-- всех учреждениях — права администратора, кроме настроек (меню администрирования портала, «Настройки» в «Заявках ИТ»
-- и «TO DO», роли и доступ в «Учёте ИТ», настройки «Учёток AD») и «Прочего» (новости, база знаний, обслуживание).
-- Заменяет роль «Руководитель» только в «TO DO» (0024, tasks_lead).
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_lead boolean NOT NULL DEFAULT false;
UPDATE users SET is_lead = true WHERE tasks_lead AND can_tasks AND NOT is_admin;
ALTER TABLE users DROP COLUMN IF EXISTS tasks_lead;
