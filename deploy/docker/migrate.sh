#!/bin/sh
# Перенос данных в IT-Portal на сервере (Docker):
#   1) всё, кроме «Учёта», — из резервной копии портала с компьютера (manage.py backup):
#      положите в /opt/it-portal/import/  it-portal-ГГГГММДД-ЧЧММСС.zip, папку store/ и (если есть) vault.key;
#   2) «Athena» — из базы старого «Учёта» в Docker (берётся прямо из его контейнера, старая база только читается)
#      и его архив накладных /opt/asset-it/documents (портал смотрит в ту же папку).
#
#     sudo sh migrate.sh                       всё сразу
#     sudo sh migrate.sh --map-org "Основное=Филиал-1"
#                                              если учреждение в старом «Учёте» названо иначе, чем в «Заявках»
#     ASSET_DB=<имя контейнера> sudo sh migrate.sh
#                                              база старого «Учёта» — этот контейнер (обычно находится сам:
#                                              контейнер PostgreSQL с базой asset_it)
#
# ВНИМАНИЕ: база портала на сервере заменяется целиком. Повторять можно — каждый раз с самой свежей копией.
set -e
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "Запустите через sudo: sudo sh migrate.sh"; exit 1; }
[ -f .env ] || { echo "Сначала установка: sudo sh install.sh"; exit 1; }
set -a; . ./.env; set +a
DATA_DIR=${DATA_DIR:-/opt/it-portal}
IMP="$DATA_DIR/import"
STAMP=$(date +%Y%m%d-%H%M%S)

ZIP=$(ls -1 "$IMP"/it-portal-*.zip 2>/dev/null | sort | tail -1)
[ -n "$ZIP" ] || { echo "Нет копии портала: положите it-portal-….zip и папку store/ в $IMP"; exit 1; }
[ -d "$IMP/store" ] || { echo "Нет папки $IMP/store (хранилище файлов копии) — скопируйте её рядом с архивом"; exit 1; }
# база старого «Учёта»: контейнер PostgreSQL с POSTGRES_DB=asset_it (папка его docker-compose не важна — её могли
# перезаписать, распаковав пакет портала туда же)
if [ -z "$ASSET_DB" ]; then
  for c in $(docker ps -a --format '{{.Names}}'); do
    if docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$c" 2>/dev/null | grep -qx 'POSTGRES_DB=asset_it'; then
      ASSET_DB=$c; break
    fi
  done
fi
[ -n "$ASSET_DB" ] || { echo "Не нашёл базу старого «Учёта» (контейнер PostgreSQL с базой asset_it). Список: docker ps -a. Укажите: ASSET_DB=<имя> sudo sh migrate.sh"; exit 1; }
if [ "$(docker inspect -f '{{.State.Running}}' "$ASSET_DB")" != "true" ]; then
  echo "База старого «Учёта» ($ASSET_DB) остановлена — запускаю только её"
  docker start "$ASSET_DB" >/dev/null
  i=0; until docker exec "$ASSET_DB" pg_isready -h 127.0.0.1 -U asset_it -d asset_it >/dev/null 2>&1; do
    i=$((i + 1)); [ "$i" -ge 60 ] && { echo "База $ASSET_DB не поднялась: docker logs $ASSET_DB"; exit 1; }; sleep 2; done
fi
ZIPN=$(basename "$ZIP")
echo "Копия портала: $ZIPN"
echo "Старый «Учёт»: контейнер базы $ASSET_DB"
printf "База портала на сервере будет заменена. Продолжить? [y/N] "
read -r ok
case "$ok" in y|Y|yes|д|Д|да) ;; *) echo "Отменено"; exit 1 ;; esac

echo "== 1. Старый «Учёт»: копия базы (только чтение)"
docker exec "$ASSET_DB" pg_dump -U asset_it -F c asset_it > "$IMP/asset_it-full-$STAMP.dump"
docker exec "$ASSET_DB" pg_dump -U asset_it --schema=public --no-owner --no-privileges \
    --format=plain --encoding=UTF8 asset_it > "$IMP/asset_it.sql"
echo "   полная копия на всякий случай: $IMP/asset_it-full-$STAMP.dump"

echo "== 2. Портал остановлен, база создаётся заново"
docker compose stop app
docker compose exec -T db psql -q -U it_portal -d postgres -c "DROP DATABASE IF EXISTS it_portal WITH (FORCE)" \
    -c "CREATE DATABASE it_portal"

RUN="docker compose run --rm --no-deps -T app"
echo "== 3. База из копии портала"
$RUN python -c "import zipfile; zipfile.ZipFile('/import/$ZIPN').extract('it-portal.dump', '/import')"
# --no-owner/--no-acl: на компьютере у приложений могли быть свои пользователи базы, здесь все работают под одним
$RUN sh -c 'PGPASSWORD="$IT_DB_PASSWORD" pg_restore -h "$IT_DB_HOST" -p "$IT_DB_PORT" -U "$IT_DB_USER" -d "$IT_DB_NAME" \
    --no-owner --no-acl /import/it-portal.dump' || echo "   (pg_restore сообщил о предупреждениях — выше; обычно это права пользователей, их здесь нет)"
rm -f "$IMP/it-portal.dump"

echo "== 4. Сканы, вложения, файлы чата — из хранилища копии"
$RUN python manage.py restore-files "/import/$ZIPN" --store /import/store

echo "== 5. «Athena» — из старой базы"
$RUN python manage.py import --asset-dump /import/asset_it.sql --replace "$@"

if [ -f "$IMP/vault.key" ]; then
  cp "$IMP/vault.key" "$DATA_DIR/data/vault.key" && chmod 600 "$DATA_DIR/data/vault.key"
  echo "== 6. vault.key (скрытые заметки «Ссылок») — на месте"
else
  echo "== 6. vault.key не найден в $IMP — скрытые заметки «Ссылок» не прочитать, пока его не положить в $DATA_DIR/data/"
fi

echo "== 7. Запуск портала"
docker compose up -d app
echo
echo "Готово. Откройте http://$(hostname -I 2>/dev/null | awk '{print $1}'):${PORT:-8100} и войдите своим логином."
echo "Сверьте в «Учёте» количество техники и накладных со старым сайтом (он работает дальше на своём порту)."
