#!/bin/sh
# Проверка, что портал поднялся: страница входа отвечает изнутри контейнера app (на сервере может не быть curl,
# а прокси в окружении — мешать). Код выхода 0 — работает, 1 — нет (и на экран — журнал и состояние контейнеров).
#     sh healthcheck.sh
#     TIMEOUT=60 sh healthcheck.sh       сколько секунд ждать (по умолчанию 180: миграции при старте бывают долгими)
# Используется в deploy.sh и rollback.sh; можно запускать и вручную.
set -e
SELF=$(cd "$(dirname "$0")" && pwd)
. "$SELF/find-dest.sh"
cd "$DEST"
TIMEOUT=${TIMEOUT:-180}

# любой ответ веб-сервера ниже 500 (в том числе переадресация) — портал жив
probe() {
  docker compose exec -T app python - <<'EOF' >/dev/null 2>&1
import os, sys, urllib.request as u, urllib.error as e
class NoRedirect(u.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
op = u.build_opener(u.ProxyHandler({}), NoRedirect)
try:
    op.open("http://127.0.0.1:%s/login" % os.environ.get("IT_PORT", "8100"), timeout=3)
except e.HTTPError as x:
    sys.exit(0 if x.code < 500 else 1)
EOF
}

restarts() {
  c=$(docker compose ps -q app 2>/dev/null | head -n 1)
  [ -n "$c" ] && docker inspect -f '{{.RestartCount}}' "$c" 2>/dev/null || echo 0
}

start=$(date +%s)
r0=$(restarts)
printf "Проверка портала (до %s с)" "$TIMEOUT"
while :; do
  if probe; then
    echo " — отвечает"
    exit 0
  fi
  now=$(date +%s)
  # контейнер падает и перезапускается — ждать дальше нет смысла
  if [ $(( $(restarts) - r0 )) -ge 3 ]; then
    echo; echo "Портал падает при запуске (перезапускался 3 раза)."
    break
  fi
  if [ $((now - start)) -ge "$TIMEOUT" ]; then
    echo; echo "Портал не ответил за $TIMEOUT с."
    break
  fi
  printf "."
  sleep 2
done

echo "--- последние строки журнала портала:"
docker compose logs --tail 40 app 2>&1 || true
echo "--- контейнеры:"
docker compose ps 2>&1 || true
exit 1
