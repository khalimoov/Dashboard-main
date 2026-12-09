-- Одна загрузка из AD на весь портал: у сотрудника запоминается признак учётки (employeeType и т. п., настройка
-- учреждения) — разделы, которым нужны только люди с признаком («Учёт ИТ»), берут их отсюда; почта — для карточки.
ALTER TABLE employees ADD COLUMN IF NOT EXISTS email  text NOT NULL DEFAULT '';
ALTER TABLE employees ADD COLUMN IF NOT EXISTS mark   text NOT NULL DEFAULT '';      -- значение признака из AD
ALTER TABLE employees ADD COLUMN IF NOT EXISTS marked boolean NOT NULL DEFAULT false; -- совпало со значением учреждения
