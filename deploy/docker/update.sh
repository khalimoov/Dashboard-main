#!/bin/sh
# Обновление уже установленного IT-Portal новым пакетом. Данные остаются: база (том it-portal_pgdata), .env с её паролем,
# папки /opt/it-portal/{data,backup,import}. Ничего не удаляется.
#
#     mkdir -p /tmp/new && tar -xzf it-portal-docker-offline-<версия>.tar.gz -C /tmp/new
#     sh /tmp/new/it-portal-docker-offline/update.sh
#
# Портал может стоять прямо в /opt/it-portal или в /opt/it-portal/it-portal-docker-offline — папка находится сама.
# Что делает: находит установленный портал, делает резервную копию базы и файлов (как ночная), кладёт файлы
# нового пакета на место прежних (кроме .env) и запускает install.sh — он загрузит новый образ и перезапустит
# контейнеры; таблицы базы доводятся до новой версии сами при старте портала.
set -e
SRC=$(cd "$(dirname "$0")" && pwd)

[ "$(id -u)" = 0 ] || { echo "Запустите от root: sudo sh update.sh"; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "Docker не найден"; exit 1; }

# Где установлен портал (папка с .env и docker-compose.yml):
#   1) DEST=... если указали; 2) папка, из которой Docker запускал контейнеры портала; 3) эта же папка, если пакет
#   распакован прямо поверх установки; 4) /opt/it-portal/it-portal-docker-offline; 5) /opt/it-portal
if [ -z "$DEST" ]; then
  RUN=$(docker ps -a --filter label=com.docker.compose.project=it-portal \
          --format '{{.Label "com.docker.compose.project.working_dir"}}' 2>/dev/null | grep . | head -1)
  for d in "$RUN" "$SRC" /opt/it-portal/it-portal-docker-offline /opt/it-portal; do
    if [ -n "$d" ] && [ -f "$d/.env" ] && [ -f "$d/docker-compose.yml" ] && grep -q '^PGPASSWORD=.' "$d/.env"; then
      DEST=$d; break
    fi
  done
fi
if [ -z "$DEST" ] || [ ! -f "$DEST/.env" ]; then
  echo "Установленный портал не найден${DEST:+: нет $DEST/.env}"
  echo "  Искал: папку, из которой запущены контейнеры портала, $SRC, /opt/it-portal/it-portal-docker-offline, /opt/it-portal."
  echo "  Портал стоит в другой папке (там, где лежит .env) — укажите её:  DEST=/путь/к/папке sh update.sh"
  echo "  Первая установка — не обновление:  sh install.sh  (docs/installation.md)"
  exit 1
fi
DEST=$(cd "$DEST" && pwd)
[ -f "$SRC/images.tar" ] || { echo "В $SRC нет images.tar — распакуйте пакет целиком"; exit 1; }

OLD=$(cat "$DEST/VERSION" 2>/dev/null || echo "?")
NEW=$(cat "$SRC/VERSION" 2>/dev/null || echo "?")
echo "Обновление IT-Portal: $OLD -> $NEW"
echo "  установлен в: $DEST"
echo "  база, .env и данные остаются"
echo

echo "== 1. Резервная копия перед обновлением"
cd "$DEST"
BK=$(sed -n 's/^DATA_DIR=//p' .env | tail -1); BK=${BK:-/opt/it-portal}/backup
if docker compose ps --status running --services 2>/dev/null | grep -qx app; then
  if docker compose exec -T app python manage.py backup; then
    echo "   копия сделана: $(ls -t "$BK"/*.zip 2>/dev/null | head -1)"
  else
    echo "   [!] Копию сделать не удалось."
    printf "   Продолжить обновление без копии? Введите ДА: "
    read ans
    [ "$ans" = "ДА" ] || { echo "Отменено, ничего не изменено."; exit 1; }
  fi
else
  echo "   портал сейчас не запущен — копию не делаю (последняя ночная лежит в $BK)"
fi

echo "== 2. Файлы нового пакета (кроме .env)"
if [ "$SRC" != "$DEST" ]; then
  for f in images.tar docker-compose.yml .env.example install.sh update.sh migrate.sh reset.sh \
           deploy.sh rollback.sh healthcheck.sh find-dest.sh installation.md VERSION; do
    [ -e "$SRC/$f" ] && cp -f "$SRC/$f" "$DEST/$f"
  done
  chmod +x "$DEST"/*.sh
  echo "   скопированы в $DEST"
else
  echo "   пакет уже распакован на место"
fi

echo "== 3. Установка поверх (install.sh)"
sh "$DEST/install.sh"

echo
echo "Обновлено: $OLD -> $NEW. Данные на месте."
[ "$SRC" != "$DEST" ] && echo "Временную папку можно удалить:  rm -rf $(dirname "$SRC")"
exit 0
