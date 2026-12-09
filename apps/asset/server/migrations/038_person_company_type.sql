-- Сотрудник из AD: «Тип» (атрибут employeeType: udf, snp…) — своё поле; company — как пришло из AD
-- (подразделение по-прежнему из company).
alter table person add column if not exists company text not null default '';
alter table person add column if not exists emp_type text not null default '';
