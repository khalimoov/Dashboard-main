-- Фото канала (ставит администратор портала). JPEG 256×256 — пересохраняет сервер (portal/profile.py avatar_jpeg).
-- photo_v — номер фото: меняется с каждым новым, браузер берёт /chat/photo/<id>?v=<photo_v> (0 — фото нет, «#» на цвете).
ALTER TABLE convs ADD COLUMN photo_v integer NOT NULL DEFAULT 0;

CREATE TABLE conv_photos (
    conv_id    bigint PRIMARY KEY REFERENCES convs(id) ON DELETE CASCADE,
    data       bytea NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now()
);
