-- Отказ руководства. Заявку подписывают, но руководство может отказать в части ресурсов (или во всех)
-- либо вычеркнуть ресурс из заявки. Отметка — у каждой строки ресурса:
--   ''       — как в заявке (выдаётся);
--   refused  — отказано;
--   removed  — убран из заявки.
ALTER TABLE request_resources ADD COLUMN outcome text NOT NULL DEFAULT ''
    CHECK (outcome IN ('', 'refused', 'removed'));

-- Итог по заявке — для статуса и фильтра в списке: '' — отказа нет, partial — отказано частично,
-- full — отказано полностью. Считается по строкам ресурсов; у заявки без ресурсов (E-Xat) ставится целиком.
ALTER TABLE requests ADD COLUMN refusal text NOT NULL DEFAULT ''
    CHECK (refusal IN ('', 'partial', 'full'));
ALTER TABLE requests ADD COLUMN refusal_note text NOT NULL DEFAULT '';  -- причина, кто отказал

-- «Нужна заявка на удаление»: заявка, в которой отказали полностью, ничего не выдала
DROP VIEW persons_v;
CREATE VIEW persons_v AS
SELECT p.*,
       COALESCE(s.name, '') AS subdivision,
       COALESCE(d.name, '') AS department,
       (SELECT count(DISTINCT e.request_id) FROM request_employees e WHERE e.person_id = p.id) AS nreq,
       (p.ad_state = 'removed' AND NOT p.revoke_ack AND EXISTS (
            SELECT 1 FROM request_employees e JOIN requests r ON r.id = e.request_id
            WHERE e.person_id = p.id AND r.action = 'grant' AND r.kind <> 'store' AND r.refusal <> 'full'
              AND NOT EXISTS (
                  SELECT 1 FROM request_employees e2 JOIN requests r2 ON r2.id = e2.request_id
                  WHERE e2.person_id = p.id AND r2.action = 'revoke' AND r2.kind <> 'store'
                    AND r2.id > r.id))) AS revoke_pending
FROM persons p
LEFT JOIN subdivisions s ON s.id = p.subdivision_id
LEFT JOIN departments d ON d.id = p.department_id;
