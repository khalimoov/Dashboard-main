#!/bin/sh
# Откат портала на предыдущий образ (it-portal:previous). База и данные НЕ трогаются.
#     sh rollback.sh
# Предыдущий образ запоминают deploy.sh и install.sh перед каждой новой версией. Неудачный образ остаётся
# под тегом it-portal:failed — посмотреть, что с ним не так.
#
# База: новые версии только добавляют таблицы и колонки, старый код с ними работает. Если же после неудачной
# версии испорчены сами данные — восстановление из копии, сделанной перед выкатыванием, вручную
# (README, «Восстановление»; копия — самый свежий .zip в папке backup). Автоматически базу не откатываем:
# пропало бы всё, что ввели после копии.
set -e
SELF=$(cd "$(dirname "$0")" && pwd)
docker info >/dev/null 2>&1 || { echo "Нет доступа к Docker (запустите от root или пользователем из группы docker)"; exit 1; }
. "$SELF/find-dest.sh"
cd "$DEST"

docker image inspect it-portal:previous >/dev/null 2>&1 || {
  echo "Предыдущего образа (it-portal:previous) нет — откатываться не на что."
  echo "  Можно поставить прежний офлайн-пакет: update.sh из его архива."
  exit 1
}
CUR=$(docker image inspect -f '{{.Id}}' it-portal:latest 2>/dev/null || true)
PREV=$(docker image inspect -f '{{.Id}}' it-portal:previous)
if [ "$CUR" = "$PREV" ]; then
  echo "Портал уже работает на предыдущем образе — перезапускаю его."
else
  [ -n "$CUR" ] && docker tag it-portal:latest it-portal:failed
  docker tag it-portal:previous it-portal:latest
  echo "Образ портала: предыдущий (${PREV#sha256:}) — неудачный сохранён как it-portal:failed"
fi

docker compose up -d db
docker compose up -d --no-deps --force-recreate app

mkdir -p "$DATA_DIR"
if sh "$SELF/healthcheck.sh"; then
  echo "$(date '+%Y-%m-%d %H:%M:%S')  ROLLBACK  ok  ${PREV#sha256:}" >> "$DATA_DIR/deploy.log"
  echo "Откат выполнен, портал работает."
else
  echo "$(date '+%Y-%m-%d %H:%M:%S')  ROLLBACK  FAIL  ${PREV#sha256:}" >> "$DATA_DIR/deploy.log"
  echo "[!] Портал не поднялся и на предыдущем образе — дело не в новой версии (база? диск? .env?)."
  exit 1
fi
