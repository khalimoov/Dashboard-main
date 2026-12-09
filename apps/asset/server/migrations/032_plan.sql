-- План зданий: территория учреждения → здания → этажи → помещения (места).
-- У каждого учреждения своя схема. Помещение — это обычное место из справочника,
-- которому задали этаж и прямоугольник на схеме этажа; место без этажа на плане
-- не видно, но работает как раньше.
-- Где стоит техника: за местом — в этом месте; за сотрудником — в его кабинете
-- (person.place_id), если у самой единицы не указано другое место (item.place_id).
-- Применяется один раз: psql -U asset_it -d asset_it -f migrations/032_plan.sql

begin;

-- здание на плане территории; x, y, w, h — в точках (пиксель в масштабе 100 %),
-- клеток нет: на схеме всё двигается и тянется свободно
create table if not exists building (
  id     text primary key,
  org_id text references org(id) on delete cascade,
  name   text not null default '',
  note   text not null default '',
  x      int  not null default 0,
  y      int  not null default 0,
  w      int  not null default 160,
  h      int  not null default 120
);
create index if not exists building_org_idx on building(org_id);

-- здание внутри здания: завод Филиал-1 → Управляющий корпус, цеха. Вложенное лежит
-- на своей схеме родителя; cols × rows — размер этой схемы в точках
alter table building add column if not exists parent_id text references building(id) on delete cascade;
alter table building add column if not exists cols int not null default 960;
alter table building add column if not exists rows int not null default 560;
-- схема была в клетках (24 × 14) — у баз, где 032 уже прошла, правим умолчания
alter table building alter column w set default 160;
alter table building alter column h set default 120;
alter table building alter column cols set default 960;
alter table building alter column rows set default 560;
create index if not exists building_parent_idx on building(parent_id);

-- здание подразделения: при загрузке из AD «Каб. 101» человека из Филиал-1 ищется
-- в зданиях Филиал-1. Не задано — берётся у здания выше
alter table building add column if not exists division_id text references division(id) on delete set null;

-- надписи на своей схеме здания (дорога, ворота, проезд) — как у этажа.
-- Надписи верхней территории — в org_setting, ключ plan_marks
alter table building add column if not exists marks jsonb not null default '[]'::jsonb;

-- этаж здания: своя схема cols × rows точек; marks — надписи без техники
-- (коридор, лестница, холл): [{id, text, x, y, w, h}]
create table if not exists floor (
  id          text primary key,
  building_id text references building(id) on delete cascade,
  name        text not null default '',
  sort        int  not null default 0,
  cols        int  not null default 960,
  rows        int  not null default 560,
  marks       jsonb not null default '[]'::jsonb
);
alter table floor alter column cols set default 960;
alter table floor alter column rows set default 560;
create index if not exists floor_building_idx on floor(building_id);

-- здание места: «Каб. 101» есть в каждом корпусе, поэтому место знает своё
-- здание и без этажа и без схемы; этаж, если указан, — этаж этого же здания
alter table place add column if not exists building_id text references building(id) on delete set null;

-- помещение на этаже
alter table place add column if not exists floor_id text references floor(id) on delete set null;
alter table place add column if not exists x int not null default 0;
alter table place add column if not exists y int not null default 0;
alter table place add column if not exists w int not null default 0;
alter table place add column if not exists h int not null default 0;
update place p set building_id = f.building_id
  from floor f where f.id = p.floor_id and p.building_id is distinct from f.building_id;

-- кабинет сотрудника: там по умолчанию стоит закреплённая за ним техника
alter table person add column if not exists place_id text references place(id) on delete set null;

commit;
