# Подключается из deploy.sh / rollback.sh / healthcheck.sh (". find-dest.sh"): находит папку установленного портала
# (там .env и docker-compose.yml) и кладёт её в DEST. Ожидает SELF — папку вызвавшего скрипта.
# Порядок: DEST=... если задан; папка, из которой Docker запускал контейнеры портала; SELF (скрипт лежит прямо
# в установке); /opt/it-portal/it-portal-docker-offline; /opt/it-portal.
if [ -z "$DEST" ]; then
  _run=$(docker ps -a --filter label=com.docker.compose.project=it-portal \
           --format '{{.Label "com.docker.compose.project.working_dir"}}' 2>/dev/null | grep . | head -n 1)
  for _d in "$_run" "$SELF" /opt/it-portal/it-portal-docker-offline /opt/it-portal; do
    if [ -n "$_d" ] && [ -f "$_d/.env" ] && [ -f "$_d/docker-compose.yml" ] && grep -q '^PGPASSWORD=.' "$_d/.env"; then
      DEST=$_d; break
    fi
  done
fi
if [ -z "$DEST" ] || [ ! -f "$DEST/.env" ] || [ ! -f "$DEST/docker-compose.yml" ]; then
  echo "Установленный портал не найден${DEST:+: нет $DEST/.env или docker-compose.yml}"
  echo "  Укажите папку установки (где лежит .env):  DEST=/opt/it-portal/it-portal-docker-offline sh $(basename "$0")"
  exit 1
fi
DEST=$(cd "$DEST" && pwd)
export DEST     # вложенные скрипты (healthcheck.sh, rollback.sh) не ищут заново
# папка данных портала (журнал выкатываний deploy.log и копии лежат там)
DATA_DIR=$(sed -n 's/^DATA_DIR=//p' "$DEST/.env" | tail -n 1)
DATA_DIR=${DATA_DIR:-/opt/it-portal}
