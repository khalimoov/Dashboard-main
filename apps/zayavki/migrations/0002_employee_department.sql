-- Отдел сотрудника в заявке (подставляется из AD вместе с подразделением и должностью)
ALTER TABLE request_employees ADD COLUMN department text NOT NULL DEFAULT '';
