-- Общие фоны чата: добавляет и убирает только главный администратор портала (users.is_owner), выбирает каждый сам
-- в окне «Фон чата» (выбор хранится в браузере, как и раньше). Картинку сервер пересохраняет: до 2560 px,
-- JPEG (PNG — если есть прозрачность); thumb — значок 320 px для окна выбора.
-- Содержимое — отдельно (wall_data): в резервную копию оно попадает один раз, в хранилище store/ (portal/backup.py).
CREATE TABLE walls (
    id         bigserial PRIMARY KEY,
    mime       text NOT NULL,
    w          integer NOT NULL,
    h          integer NOT NULL,
    size       integer NOT NULL,
    added_by   bigint,                     -- core.users(id); без внешнего ключа: связи между схемами — только у портала
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE wall_data (
    wall_id bigint PRIMARY KEY REFERENCES walls(id) ON DELETE CASCADE,
    data    bytea NOT NULL,
    thumb   bytea
);
