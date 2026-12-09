-- Подразделы: раздел может лежать внутри другого раздела (дерево любой глубины, ограничение — portal/links.py MAX_DEPTH).
-- Удалили раздел — его подразделы и ссылки поднимаются к родителю (views/links.py); SET NULL — только на крайний случай.
ALTER TABLE sections ADD COLUMN parent_id bigint REFERENCES sections(id) ON DELETE SET NULL;
CREATE INDEX sections_parent ON sections (parent_id, sort, id);

-- одинаковые названия теперь можно в разных разделах («Документация» у КИПиА и у ОИТ), но не рядом
DROP INDEX sections_name;
CREATE UNIQUE INDEX sections_name ON sections (COALESCE(parent_id, 0), lower(name));
