-- «Ссылки»: скрытая заметка к ссылке (логины, пароли…) — видит только администратор портала.
-- Хранится зашифрованной (portal/vault.py, ключ — data/vault.key).
ALTER TABLE links ADD COLUMN secret bytea;
