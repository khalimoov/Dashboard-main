"""Настройки, которые меняются из интерфейса (подключение к AD, подписант заявок на удаление)."""


def get(db, key, default=""):
    v = db.value("SELECT value FROM settings WHERE key = :k", k=key)
    return default if v is None else v


def get_many(db, defaults, prefix):
    out = dict(defaults)
    for r in db.all("SELECT key, value FROM settings WHERE starts_with(key, :p)", p=prefix):
        out[r["key"]] = r["value"]
    return out


def put(db, key, value):
    db.run("INSERT INTO settings(key, value) VALUES(:k, :v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
           k=key, v=str(value))
