#!/bin/sh
# Установка / обновление IT-Portal в Docker без интернета. Запускать из распакованной папки пакета:
#     sudo sh install.sh
# Повторный запуск безопасен: .env, база и данные остаются; новые образы загружаются, контейнеры пересоздаются,
# схема базы доводится до актуальной при старте портала.
set -e
cd "$(dirname "$0")"
HERE=$(pwd)

[ "$(id -u)" = 0 ] || { echo "Запустите через sudo: sudo sh install.sh"; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "Docker не найден. Он уже стоит на сервере для старого «Учёта» — проверьте: docker --version"; exit 1; }
docker compose version >/dev/null 2>&1 || { echo "Нет плагина docker compose (docker compose version)"; exit 1; }

echo "== 1. Образы (images.tar — пара минут)"
# работающий сейчас образ — в it-portal:previous: если новая версия не поднимется, sh rollback.sh вернёт его
if docker image inspect it-portal:latest >/dev/null 2>&1; then
  docker tag it-portal:latest it-portal:previous && echo "   прежний образ сохранён как it-portal:previous"
fi
docker load -i images.tar

echo "== 2. Настройки (.env)"
# .env другой программы (напр. старого «Учёта», если пакет распакован в его папку) — в сторону: у него свой порт
# и свой пароль; портал заводит свой
if [ -f .env ] && ! grep -q '^EVENTS_PORT=' .env; then
  OLD=".env.before-it-portal-$(date +%Y%m%d-%H%M%S)"
  mv .env "$OLD"
  echo "   .env здесь был от другой программы — отложен в $OLD"
fi
if [ ! -f .env ]; then
  if docker volume inspect it-portal_pgdata >/dev/null 2>&1; then
    echo "   [!] База портала (том it-portal_pgdata) уже есть, а .env с её паролем — нет."
    echo "       Если портал ещё пустой (данные не переносили): sudo docker compose down -v  и снова sudo sh install.sh"
    echo "       Если данные уже есть — верните прежний .env."
    exit 1
  fi
  PASS=$(head -c 32 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 24)
  sed "s/^PGPASSWORD=.*/PGPASSWORD=$PASS/" .env.example > .env
  chmod 600 .env
  echo "   .env создан (пароль базы — в нём)"
  FRESH=1
else
  echo "   .env уже есть — не трогаю"
fi
# Обратный прокси (Nginx Proxy Manager): PROXIES=1 — всегда, если явно не задано PROXIES=0 sh install.sh
# (в .env прежних установок могло остаться PROXIES=0 — тогда через прокси вход отклоняется). HTTPS=1 — по желанию.
PROXIES=${PROXIES:-1}
for k in PROXIES HTTPS; do
  eval "v=\${$k:-}"
  [ -n "$v" ] || continue
  if grep -q "^$k=" .env; then sed -i "s/^$k=.*/$k=$v/" .env; else echo "$k=$v" >> .env; fi
  echo "   $k=$v записано в .env"
done
set -a; . ./.env; set +a
PORT=${PORT:-8100}; EVENTS_PORT=${EVENTS_PORT:-8101}; DB_PORT=${DB_PORT:-5433}
DATA_DIR=${DATA_DIR:-/opt/it-portal}
mkdir -p "$DATA_DIR/data" "$DATA_DIR/backup" "$DATA_DIR/import" "${ASSET_DOCS:-/opt/asset-it/documents}"
chmod 700 "$DATA_DIR/data" "$DATA_DIR/backup"

echo "== 3. Запуск"
# порты свободны? (свои контейнеры сначала останавливаем — при обновлении порты заняты ими же)
docker compose stop app >/dev/null 2>&1 || true
busy=""
for p in $PORT $EVENTS_PORT; do
  if ss -ltnH "sport = :$p" 2>/dev/null | grep -q .; then busy="$busy $p"; fi
done
if [ -n "$busy" ]; then
  echo "   [!] Заняты порты:$busy — их держит другая программа:"
  for p in $busy; do ss -ltnpH "sport = :$p" 2>/dev/null | sed 's/^/       /'; done
  echo "       Освободите их (напр. старый «Учёт»: docker stop <его контейнер>) или поменяйте PORT / EVENTS_PORT в .env"
  exit 1
fi
docker compose up -d --remove-orphans

echo "== 4. Ночная резервная копия (cron, 02:30)"
cat > /etc/cron.d/it-portal-backup <<EOF
# IT-Portal: ночная копия базы и новых файлов -> $DATA_DIR/backup (README, «Резервные копии»)
30 2 * * * root cd $HERE && docker compose exec -T app python manage.py backup >> $DATA_DIR/backup/backup.log 2>&1
EOF
chmod 644 /etc/cron.d/it-portal-backup

# ответ портала проверяем изнутри его контейнера: на сервере может не быть curl, а прокси в окружении — мешать
printf "   жду, пока портал ответит"
i=0
until docker compose exec -T app python -c "import os, urllib.request as u; u.build_opener(u.ProxyHandler({})).open('http://127.0.0.1:%s/login' % os.environ['IT_PORT'], timeout=3)" >/dev/null 2>&1; do
  i=$((i + 1)); printf "."
  if [ "$i" -ge 90 ]; then
    echo; echo "Портал не ответил за 3 минуты. Последние строки журнала:"
    docker compose logs --tail 30 app
    echo "--- подключение к базе изнутри портала:"
    docker compose run --rm --no-deps -T --entrypoint python app -c "import os, pg8000.native as pg; pg.Connection(user=os.environ['IT_DB_USER'], password=os.environ['IT_DB_PASSWORD'], host=os.environ['IT_DB_HOST'], port=int(os.environ['IT_DB_PORT']), database=os.environ['IT_DB_NAME'], timeout=5); print('база отвечает')" 2>&1 | tail -3
    echo "--- контейнеры и порт базы:"
    docker compose ps
    ss -ltnp 2>/dev/null | grep ":$DB_PORT " || echo "   порт базы $DB_PORT никто не слушает"
    exit 1
  fi
  sleep 2
done
echo

IP=$(hostname -I 2>/dev/null | awk '{print $1}')
echo
echo "Готово: http://${IP:-адрес-сервера}:$PORT"
if [ -n "$FRESH" ]; then  # первая установка; при обновлении (update.sh) .env уже был — это не пишем
  echo "  Новая пустая установка — вход admin / admin (портал попросит сменить пароль)."
  echo "  Перенос данных с компьютера и из старого «Учёта» — sudo sh migrate.sh (docs/installation.md)."
  echo "  Брандмауэр: откройте порты $PORT и $EVENTS_PORT (чат), напр. sudo ufw allow $PORT,$EVENTS_PORT/tcp"
fi
