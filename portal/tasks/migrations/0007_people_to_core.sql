-- Сотрудники «TO DO» переезжают в общий список портала core.employees (portal/migrations/0021_employees.sql).
-- id сохраняются — ссылки задач («Для кого») и техники («за кем числится») остаются прежними.
-- Счётчик id в core.employees подтягивает портал при запуске (portal/employees.py fix_seq).
INSERT INTO core.employees(id, org_id, ad_guid, login, name, position, department, in_ad, active, updated_at)
SELECT p.id, p.org_id, p.ad_guid, p.login, p.name, p.position, p.department, p.ad_guid IS NOT NULL AND p.active,
       p.active, p.updated_at
FROM people p
WHERE p.name <> ''
ON CONFLICT DO NOTHING;

ALTER TABLE issues DROP CONSTRAINT IF EXISTS issues_requester_id_fkey;
UPDATE issues SET requester_id = NULL
WHERE requester_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM core.employees e WHERE e.id = requester_id);
ALTER TABLE issues ADD CONSTRAINT issues_requester_id_fkey
    FOREIGN KEY (requester_id) REFERENCES core.employees(id) ON DELETE SET NULL;

ALTER TABLE devices DROP CONSTRAINT IF EXISTS devices_owner_id_fkey;
UPDATE devices SET owner_id = NULL
WHERE owner_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM core.employees e WHERE e.id = owner_id);
ALTER TABLE devices ADD CONSTRAINT devices_owner_id_fkey
    FOREIGN KEY (owner_id) REFERENCES core.employees(id) ON DELETE SET NULL;

DROP TABLE people;
