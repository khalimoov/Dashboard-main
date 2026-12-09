-- Порядок характеристик задаётся вручную (стрелки ↑↓ на вкладке «Характеристики»): номер по порядку
-- в подкатегории или типе. Прежде порядок держался случайно — в каком порядке строки лежали в таблице;
-- при появлении колонки заполняем её именно этим порядком, чтобы у заведённых ничего не переставилось.
do $$
begin
  if not exists (select 1 from information_schema.columns
                  where table_schema = current_schema() and table_name = 'spec' and column_name = 'sort') then
    alter table spec add column sort integer not null default 0;
    update spec s set sort = x.n
      from (select id, row_number() over (order by ctid) as n from spec) x
     where x.id = s.id;
  end if;
end $$;
