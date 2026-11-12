-- Категории со своим бланком (тип form): заявка устроена как у хранения — сотрудники, объекты с учётом
-- «выдано / прекращено», скан, — а печатный бланк администратор собирает в конструкторе (categories.blank).
-- Значения полей бланка у заявки — requests.data ({id поля: значение}).
ALTER TABLE categories DROP CONSTRAINT categories_type_check;
ALTER TABLE categories ADD CONSTRAINT categories_type_check CHECK (type IN ('pc', 'store', 'form'));
ALTER TABLE categories ADD COLUMN blank jsonb NOT NULL DEFAULT '{}';
ALTER TABLE requests ADD COLUMN data jsonb NOT NULL DEFAULT '{}';
