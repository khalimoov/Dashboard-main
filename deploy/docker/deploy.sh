#!/bin/sh
# Выкатить уже собранный образ портала на установленный IT-Portal (это делает CI после сборки; можно и вручную):
#     sh deploy/docker/deploy.sh it-portal:<тег>
# Шаги: 1) резервная копия базы и файлов (не получилась — ничего не меняем); 2) текущий образ запоминается как
# it-portal:previous; 3) новый становится it-portal:latest, контейнер портала пересоздаётся (база не трогается,
# таблицы доводятся до новой версии при старте); 4) проверка healthcheck.sh; не поднялся — rollback.sh.
# Каждое выкатывание — строка в <DATA_DIR>/deploy.log.
set -e
SELF=$(cd "$(dirname "$0")" && pwd)
NEW=$1
[ -n "$NEW" ] || { echo "Какой образ выкатить?  sh deploy.sh it-portal:<тег>"; exit 1; }
docker info >/dev/null 2>&1 || { echo "Нет доступа к Docker (запустите от root или пользователем из группы docker)"; exit 1; }
docker image inspect "$NEW" >/dev/null 2>&1 || { echo "Образа $NEW нет — сначала соберите его"; exit 1; }
. "$SELF/find-dest.sh"
cd "$DEST"
mkdir -p "$DATA_DIR"
NEW_ID=$(docker image inspect -f '{{.Id}}' "$NEW")
CUR_ID=$(docker image inspect -f '{{.Id}}' it-portal:latest 2>/dev/null || true)
log() { echo "$(date '+%Y-%m-%d %H:%M:%S')  DEPLOY  $1  $NEW  ${NEW_ID#sha256:}" >> "$DATA_DIR/deploy.log"; }

echo "Выкатывание $NEW в $DEST"

echo "== 1. Резервная копия"
docker compose up -d db
if docker compose ps --status running --services 2>/dev/null | grep -qx app; then
  docker compose exec -T app python manage.py backup || { log "NO-BACKUP"; echo "[!] Копия не сделана — выкатывание отменено, ничего не изменено."; exit 1; }
else
  # портал лежит — копию делает временный контейнер того же (текущего) образа
  docker compose run --rm --no-deps -T app python manage.py backup || { log "NO-BACKUP"; echo "[!] Копия не сделана — выкатывание отменено, ничего не изменено."; exit 1; }
fi

echo "== 2. Новый образ"
if [ "$CUR_ID" = "$NEW_ID" ]; then
  echo "   этот образ уже стоит — только перезапуск"
else
  [ -n "$CUR_ID" ] && docker tag it-portal:latest it-portal:previous && echo "   прежний сохранён как it-portal:previous"
  docker tag "$NEW" it-portal:latest
fi
docker compose up -d --no-deps --force-recreate app

echo "== 3. Проверка"
if sh "$SELF/healthcheck.sh"; then
  log "ok"
  # старые сборки из CI (теги — номера коммитов) больше не нужны: previous/failed/latest/V* и базовый образ остаются
  for t in $(docker images it-portal --format '{{.Tag}}' | grep -E '^[0-9a-f]{7,40}$' || true); do
    [ "it-portal:$t" = "$NEW" ] || docker rmi "it-portal:$t" >/dev/null 2>&1 || true
  done
  docker image prune -f >/dev/null 2>&1 || true
  echo "Готово: портал работает на $NEW"
  exit 0
fi

log "FAIL"
echo "== 4. Новая версия не поднялась — откат"
if [ "$CUR_ID" != "$NEW_ID" ] && [ -n "$CUR_ID" ]; then
  sh "$SELF/rollback.sh" || true
else
  echo "   откатываться не на что (это и был прежний образ)"
fi
exit 1
