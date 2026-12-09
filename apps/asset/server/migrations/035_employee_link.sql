-- Сотрудник «Учёта» — запись общего списка портала core.employees (portal/employees.py link_apps): один человек
-- на весь портал. Свои поля «Учёта» (подразделение, отдел, кабинет) остаются здесь.
alter table person add column if not exists employee_id bigint references core.employees(id) on delete set null;
create index if not exists person_employee_idx on person (employee_id);
