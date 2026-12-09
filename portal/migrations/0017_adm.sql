-- «Учётки AD» (portal/adm.py, views/adm.py): управление учётными записями домена из портала.
-- Права — галочки в карточке пользователя (views/admin.py ADM_RIGHTS); администратору портала можно всё и так.
ALTER TABLE users
    ADD COLUMN adm_view boolean NOT NULL DEFAULT false,      -- видит раздел: поиск, карточки, журнал
    ADD COLUMN adm_password boolean NOT NULL DEFAULT false,  -- сбрасывает пароль, снимает блокировку
    ADD COLUMN adm_enable boolean NOT NULL DEFAULT false,    -- отключает и включает учётки и компьютеры
    ADD COLUMN adm_move boolean NOT NULL DEFAULT false;      -- переводит в другой отдел (OU), правит отдел и должность

-- Что сделано при отключении учётки — чтобы «Включить» вернуло как было: папку, группы, компьютеры, заметку.
CREATE TABLE adm_disabled (
    guid        text PRIMARY KEY,                  -- objectGUID учётки (DN меняется при переносе)
    login       text NOT NULL DEFAULT '',
    name        text NOT NULL DEFAULT '',
    ou_before   text NOT NULL DEFAULT '',          -- папка, где учётка лежала до отключения
    groups      jsonb NOT NULL DEFAULT '[]',       -- DN групп, из которых убрали
    pcs         jsonb NOT NULL DEFAULT '[]',       -- objectGUID компьютеров, которые отключили вместе с ней
    info_before text,                              -- «Заметки» (info) до отключения; NULL — не трогали
    reason      text NOT NULL DEFAULT '',
    disabled_by text NOT NULL DEFAULT '',
    disabled_at timestamptz NOT NULL DEFAULT now()
);
