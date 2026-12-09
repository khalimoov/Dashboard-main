-- «Учётки AD»: право заводить новые учётки, компьютеры и папки (OU) — отдельная галочка у пользователя
-- (views/admin.py ADM_RIGHTS); администратору портала можно и так.
ALTER TABLE users ADD COLUMN adm_create boolean NOT NULL DEFAULT false;
