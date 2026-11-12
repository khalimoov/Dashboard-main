-- Содержимое вложений новостей — отдельно от их описания, как сканы «Заявок» (zayavki.attachment_data).
-- Зачем: ночная резервная копия базы не берёт содержимое файлов (pg_dump --exclude-table-data), каждый файл
-- кладётся в хранилище копий один раз (portal/backup.py) — иначе каждый файл лежал бы в каждой из 14 копий.
CREATE TABLE news_file_data (
    file_id bigint PRIMARY KEY REFERENCES news_files(id) ON DELETE CASCADE,
    data    bytea NOT NULL,      -- сам файл
    view    bytea,               -- картинки: JPEG до 1600 px
    thumb   bytea                -- картинки: JPEG 240 px
);
INSERT INTO news_file_data (file_id, data, view, thumb) SELECT id, data, view, thumb FROM news_files;
ALTER TABLE news_files DROP COLUMN data, DROP COLUMN view, DROP COLUMN thumb;
