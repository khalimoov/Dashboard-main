-- Безопасность входа:
-- must_change_password — пароль задан не самим человеком (admin/admin при установке, выдан или сброшен
--   администратором): пока не сменит, программа пускает только на страницу смены пароля;
-- session_version — номер «поколения» сессий: растёт при смене пароля, его сбросе и отключении пользователя,
--   и все прежние сессии (в т.ч. украденная cookie) перестают действовать.
ALTER TABLE users ADD COLUMN must_change_password boolean NOT NULL DEFAULT false;
ALTER TABLE users ADD COLUMN session_version integer NOT NULL DEFAULT 0;
