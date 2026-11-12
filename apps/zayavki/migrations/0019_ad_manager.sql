-- Руководитель сотрудника из AD (карточка учётки -> «Организация» -> «Руководитель», атрибут manager).
-- При выгрузке из AD у руководителя берутся должность (title) и Ф.И.О. (как у всех: «Фамилия И.О.»);
-- форма заявки подставляет их в «Руководитель» вместо справочника подразделений.
ALTER TABLE persons ADD COLUMN manager_dn       text NOT NULL DEFAULT '';
ALTER TABLE persons ADD COLUMN manager_position text NOT NULL DEFAULT '';
ALTER TABLE persons ADD COLUMN manager_name     text NOT NULL DEFAULT '';

-- persons_v — p.* запоминает столбцы при создании: пересоздаём, чтобы новые попали в представление
DROP VIEW persons_v;
CREATE VIEW persons_v AS
SELECT p.*,
       COALESCE(s.name, '') AS subdivision,
       COALESCE(d.name, '') AS department,
       (SELECT count(DISTINCT e.request_id) FROM request_employees e WHERE e.person_id = p.id) AS nreq,
       (p.ad_state = 'removed' AND NOT p.revoke_ack AND EXISTS (
            SELECT 1 FROM request_employees e JOIN requests r ON r.id = e.request_id
            WHERE e.person_id = p.id AND r.action = 'grant' AND r.kind <> 'store'
              AND NOT EXISTS (
                  SELECT 1 FROM request_employees e2 JOIN requests r2 ON r2.id = e2.request_id
                  WHERE e2.person_id = p.id AND r2.action = 'revoke' AND r2.kind <> 'store'
                    AND r2.id > r.id))) AS revoke_pending
FROM persons p
LEFT JOIN subdivisions s ON s.id = p.subdivision_id
LEFT JOIN departments d ON d.id = p.department_id;
