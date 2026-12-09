-- «Заявки ИТ» и «Учёт ИТ» ссылаются на общий список сотрудников (persons.employee_id / person.employee_id) и
-- добавляют в него своих сотрудников, которых там нет (заведённых вручную, уволенных) — portal/employees.py link_apps.
DO $$
DECLARE r text;
BEGIN
    FOREACH r IN ARRAY ARRAY['zayavki', 'asset'] LOOP
        r := regexp_replace(current_user, '_core$', '_' || r);
        IF r <> current_user AND EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
            EXECUTE format('GRANT USAGE ON SCHEMA core TO %I', r);
            EXECUTE format('GRANT SELECT, INSERT, REFERENCES ON employees TO %I', r);
        END IF;
    END LOOP;
END $$;
