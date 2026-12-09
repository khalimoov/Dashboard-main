-- Оборудование заявки ↔ категории и типы «Учёта ИТ»: какой вид оборудования у записи учёта (ПК, принтер…).
-- Тип важнее категории; не сопоставлено — по началу названия («Принтер» ↔ «Принтер лазерный»).
CREATE TABLE equipment_map (
    asset_id     text PRIMARY KEY,                         -- asset.category.id или asset.item_type.id
    kind         text NOT NULL CHECK (kind IN ('category', 'type')),
    equipment_id bigint NOT NULL REFERENCES equipment(id) ON DELETE CASCADE
);
