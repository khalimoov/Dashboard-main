#!/bin/sh
# Запуск в контейнере: дождаться базы (контейнер db поднимается чуть дольше), затем — команда (по умолчанию портал).
# Подключение — переменные IT_DB_* (docker-compose.yml).
set -e
i=0
until python - <<'EOF' 2>/dev/null
import os, pg8000.native as pg
pg.Connection(user=os.environ.get("IT_DB_USER", "it_portal"), password=os.environ.get("IT_DB_PASSWORD", ""),
              host=os.environ.get("IT_DB_HOST", "127.0.0.1"), port=int(os.environ.get("IT_DB_PORT", "5432")),
              database=os.environ.get("IT_DB_NAME", "it_portal"), timeout=3).close()
EOF
do
  i=$((i + 1))
  [ "$i" -ge 60 ] && { echo "База PostgreSQL не отвечает 2 минуты — проверьте: docker compose ps, docker compose logs db"; exit 1; }
  sleep 2
done
exec "$@"
