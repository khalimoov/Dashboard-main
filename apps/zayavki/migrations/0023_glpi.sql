-- Заявки в GLPI (services/glpi.py). Кнопка «Создать заявку в GLPI» в карточке заявки ПК: заявка GLPI создаётся
-- личным ключом API того, кто нажал (как если бы он завёл её сам), со сканами по выбору; её номер и статус
-- хранятся здесь, статус GLPI портал подтягивает сам (раз в несколько минут и при открытии заявки).
--
-- Статусы заявки ПК: «создана» (скана нет) → «готова к исполнению» (скан приложен) → «исполнена» (в GLPI решена
-- или закрыта, либо отмечено вручную). Прежние исполненные такими и остаются.
ALTER TABLE requests DROP CONSTRAINT IF EXISTS requests_status_check;
ALTER TABLE requests ADD CONSTRAINT requests_status_check CHECK (status IN ('created', 'ready', 'done'));

ALTER TABLE requests ADD COLUMN IF NOT EXISTS glpi_id         integer;      -- номер заявки в GLPI
ALTER TABLE requests ADD COLUMN IF NOT EXISTS glpi_status     smallint;     -- 1 новая … 5 решена, 6 закрыта
ALTER TABLE requests ADD COLUMN IF NOT EXISTS glpi_by         bigint REFERENCES users(id) ON DELETE SET NULL;
ALTER TABLE requests ADD COLUMN IF NOT EXISTS glpi_at         timestamptz;  -- когда создана (или идёт создание)
ALTER TABLE requests ADD COLUMN IF NOT EXISTS glpi_checked_at timestamptz;  -- когда последний раз спросили GLPI
CREATE INDEX IF NOT EXISTS requests_glpi ON requests (glpi_checked_at) WHERE glpi_id IS NOT NULL;

-- личный ключ API GLPI сотрудника ИТ (GLPI → «Мои настройки» → «Ключи удалённого доступа»), зашифрован
-- ключом портала data/vault.key (portal/vault.py)
ALTER TABLE users ADD COLUMN IF NOT EXISTS glpi_token bytea;
