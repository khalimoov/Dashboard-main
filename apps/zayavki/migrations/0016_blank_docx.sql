-- Свой бланк можно не собирать в конструкторе, а загрузить готовым файлом Word с подстановками {…}:
-- поля программа находит в нём сама (categories.blank: mode = 'docx'), печатает — заполняя этот файл.
-- Файл — отдельно от categories, чтобы списки категорий не тянули его за собой.
CREATE TABLE category_blanks (
    category_id bigint PRIMARY KEY REFERENCES categories(id) ON DELETE CASCADE,
    filename    text NOT NULL,
    data        bytea NOT NULL,
    uploaded_by bigint REFERENCES users(id) ON DELETE SET NULL,
    uploaded_at timestamptz NOT NULL DEFAULT now()
);
