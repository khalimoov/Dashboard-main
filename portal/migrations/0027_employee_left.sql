-- Увольнение (portal/offboard.py): когда учётка сотрудника пропала из AD (или отключена, если «Отключённая = уволен»)
-- или его отметили уволенным вручную — left_at; по нему «TO DO» заводит заявку «Увольнение» (технику переоформить или
-- сдать на склад, заявка на удаление полномочий, учётка AD) и уведомляет тех, у кого есть «Учётки AD».
ALTER TABLE employees ADD COLUMN IF NOT EXISTS left_at timestamptz;
ALTER TABLE employees ADD COLUMN IF NOT EXISTS left_reason text NOT NULL DEFAULT '';
