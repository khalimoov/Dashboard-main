-- Содержимое файлов (сканы, файлы Lotus, ключи E-Xat) хранится в базе, а не в data/uploads:
-- программе не нужен свой диск, резервная копия базы содержит всё.
-- Содержимое — в отдельных таблицах: списки и карточки читают только имя и размер, файл — только при скачивании.

CREATE TABLE attachment_data (
    attachment_id bigint PRIMARY KEY REFERENCES attachments(id) ON DELETE CASCADE,
    data          bytea NOT NULL
);

CREATE TABLE person_file_data (
    file_id bigint PRIMARY KEY REFERENCES person_files(id) ON DELETE CASCADE,
    data    bytea NOT NULL
);

-- сканы уже сжаты — не тратить время на повторное сжатие
ALTER TABLE attachment_data ALTER COLUMN data SET STORAGE EXTERNAL;
ALTER TABLE person_file_data ALTER COLUMN data SET STORAGE EXTERNAL;

-- stored_name — имя файла в data/uploads, загруженного раньше; при запуске программы файл переносится в базу
-- и stored_name очищается. У новых файлов он пустой.
ALTER TABLE attachments ALTER COLUMN stored_name DROP NOT NULL;
ALTER TABLE person_files ALTER COLUMN stored_name DROP NOT NULL;
