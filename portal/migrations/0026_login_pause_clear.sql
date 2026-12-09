-- Пауза входа после серии неверных паролей (views/auth.py): администратор может снять её досрочно — неудачные попытки
-- в окне паузы помечаются cleared и больше не считаются (сами записи журнала остаются).
ALTER TABLE login_log ADD COLUMN IF NOT EXISTS cleared boolean NOT NULL DEFAULT false;
