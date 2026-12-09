-- «Ссылки»: учётные записи (логин + пароль) внутри ссылок — кто что может с ними делать. Галочки в карточке пользователя
-- (views/admin.py); администратору портала можно всё и так. Добавлять, изменять или удалять без просмотра нельзя —
-- просмотр ставится сам. Сами учётные записи — в схеме links (portal/links_migrations/0003_accounts.sql).
ALTER TABLE users
    ADD COLUMN links_acc_view boolean NOT NULL DEFAULT false,
    ADD COLUMN links_acc_add boolean NOT NULL DEFAULT false,
    ADD COLUMN links_acc_edit boolean NOT NULL DEFAULT false,
    ADD COLUMN links_acc_delete boolean NOT NULL DEFAULT false;
