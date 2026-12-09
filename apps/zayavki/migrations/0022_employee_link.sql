-- Сотрудник «Заявок» — запись общего списка портала core.employees (portal/employees.py link_apps): один человек
-- на весь портал. Свои поля «Заявок» (паспорт, подразделение для бланков, состояние в AD) остаются здесь.
ALTER TABLE persons ADD COLUMN IF NOT EXISTS employee_id bigint REFERENCES core.employees(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS persons_employee ON persons (employee_id);
