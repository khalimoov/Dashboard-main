-- Отказ руководства и в заявках категорий хранения («Камеры», «Пропуска»…): отметка у каждого объекта заявки
-- ('' — как в заявке, refused — отказано, removed — убран из заявки). Итог — requests.refusal (см. 0020).
ALTER TABLE request_zones ADD COLUMN outcome text NOT NULL DEFAULT ''
    CHECK (outcome IN ('', 'refused', 'removed'));
