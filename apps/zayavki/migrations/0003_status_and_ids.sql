-- 1) Статус заявки ставится сам: «создана», а как только приложен скан — «исполнена».
-- 2) ID Lotus и ключ E-Xat принадлежат сотруднику, а не заявке — переносятся в карточку.

ALTER TABLE persons ADD COLUMN lotus_id text NOT NULL DEFAULT '';
ALTER TABLE persons ADD COLUMN exat_id  text NOT NULL DEFAULT '';

-- из заявок — последнее заполненное значение каждому сотруднику заявки
UPDATE persons p SET lotus_id = s.v
FROM (SELECT DISTINCT ON (e.person_id) e.person_id, r.lotus_id AS v
      FROM request_employees e JOIN requests r ON r.id = e.request_id
      WHERE e.person_id IS NOT NULL AND r.lotus_id <> ''
      ORDER BY e.person_id, r.doc_date DESC, r.id DESC) s
WHERE s.person_id = p.id AND p.lotus_id = '';

UPDATE persons p SET exat_id = s.v
FROM (SELECT DISTINCT ON (e.person_id) e.person_id, r.exat_id AS v
      FROM request_employees e JOIN requests r ON r.id = e.request_id
      WHERE e.person_id IS NOT NULL AND r.exat_id <> ''
      ORDER BY e.person_id, r.doc_date DESC, r.id DESC) s
WHERE s.person_id = p.id AND p.exat_id = '';

ALTER TABLE requests DROP CONSTRAINT requests_status_check;
UPDATE requests r SET status = CASE
    WHEN r.status = 'done' OR EXISTS (SELECT 1 FROM attachments a WHERE a.request_id = r.id AND a.kind = 'scan')
    THEN 'done' ELSE 'created' END;
ALTER TABLE requests ALTER COLUMN status SET DEFAULT 'created';
ALTER TABLE requests ADD CONSTRAINT requests_status_check CHECK (status IN ('created', 'done'));

-- p.* во view раскрывается при создании — пересоздаём, чтобы появились новые поля карточки
DROP VIEW persons_v;
ALTER TABLE requests DROP COLUMN lotus_id, DROP COLUMN exat_id;

CREATE VIEW persons_v AS
SELECT p.*,
       COALESCE(s.name, '') AS subdivision,
       COALESCE(d.name, '') AS department,
       (SELECT count(DISTINCT e.request_id) FROM request_employees e WHERE e.person_id = p.id) AS nreq,
       (p.ad_state = 'removed' AND NOT p.revoke_ack AND EXISTS (
            SELECT 1 FROM request_employees e JOIN requests r ON r.id = e.request_id
            WHERE e.person_id = p.id AND r.action = 'grant'
              AND NOT EXISTS (
                  SELECT 1 FROM request_employees e2 JOIN requests r2 ON r2.id = e2.request_id
                  WHERE e2.person_id = p.id AND r2.action = 'revoke' AND r2.id > r.id))) AS revoke_pending
FROM persons p
LEFT JOIN subdivisions s ON s.id = p.subdivision_id
LEFT JOIN departments d ON d.id = p.department_id;
