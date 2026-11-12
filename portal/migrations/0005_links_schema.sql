-- «Ссылки» — отдельный проект: его таблицы переезжают из core в свою схему links (как zayavki и asset).
-- Дальше структуру «Ссылок» меняют миграции portal/links_migrations (учёт — links.schema_migrations).
-- В core остаётся только users.links_access: кому раздел открыт — это права пользователя портала.
CREATE SCHEMA IF NOT EXISTS links;
ALTER TABLE link_sections SET SCHEMA links;
ALTER TABLE links SET SCHEMA links;
ALTER TABLE links.link_sections RENAME TO sections;
ALTER INDEX links.link_sections_name RENAME TO sections_name;
