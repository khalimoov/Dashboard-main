-- Типовые значения характеристик наименования: {"specs": {id характеристики: значение}, "none": {id: true}}.
-- Подставляются в карточку новой записи, когда выбрали это наименование (web/static/js/type-defaults.js).
alter table item_type add column if not exists spec_defaults jsonb not null default '{}'::jsonb;
