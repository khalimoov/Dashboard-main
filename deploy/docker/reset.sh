#!/bin/sh
# Полная очистка сервера перед установкой IT-Portal с нуля: портал IT-Portal и старый «Athena» (asset-it) —
# контейнеры, базы (тома Docker), образы, папки с данными, ночная копия в cron. БЕЗВОЗВРАТНО.
# Резервные копии портала (/opt/it-portal/backup) не удаляются, а откладываются в /root/it-portal-old-backup-<дата>.
# Запуск:  sh reset.sh   — сначала покажет, что найдено, и удалит только после ввода слова УДАЛИТЬ.
cd "$(dirname "$0")"
[ "$(id -u)" = 0 ] || { echo "Запустите от root"; exit 1; }
command -v docker >/dev/null 2>&1 || { echo "Docker не найден"; exit 1; }

# --- что найдено
NG=$(docker ps -aq --filter label=com.docker.compose.project=it-portal)
OLD=""
for c in $(docker ps -aq); do
  img=$(docker inspect -f '{{.Config.Image}}' "$c")
  case "$img" in asset-it*) OLD="$OLD $c"; continue ;; esac
  docker inspect -f '{{range .Config.Env}}{{println .}}{{end}}' "$c" | grep -qx 'POSTGRES_DB=asset_it' && OLD="$OLD $c"
done
CONT=$(echo $NG $OLD | tr ' ' '\n' | sort -u | tr '\n' ' ')
VOLS=$(for c in $CONT; do docker inspect -f '{{range .Mounts}}{{if eq .Type "volume"}}{{.Name}}{{println}}{{end}}{{end}}' "$c"; done)
docker volume inspect it-portal_pgdata >/dev/null 2>&1 && VOLS="$VOLS
it-portal_pgdata"
VOLS=$(echo "$VOLS" | grep . | sort -u | tr '\n' ' ')
PROJ=$(for c in $CONT; do docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$c"; done | grep . | sort -u | tr '\n' ' ')
NETS=$(for p in $PROJ; do docker network ls --filter "label=com.docker.compose.project=$p" --format '{{.Name}}'; done | sort -u | tr '\n' ' ')
IMGS=$(docker images --format '{{.Repository}}:{{.Tag}}' | grep -E '^(it-portal|asset-it):' | tr '\n' ' ')
DIRS=""
for d in /opt/it-portal /opt/asset-it /opt/athena; do [ -e "$d" ] && DIRS="$DIRS $d"; done
CRON=$(grep -lE 'it-portal|asset-it|asset_it' /etc/cron.d/* 2>/dev/null | tr '\n' ' ')

echo "Будет БЕЗВОЗВРАТНО удалено:"
echo "  контейнеры:"; for c in $CONT; do echo "    $(docker inspect -f '{{.Name}}  ({{.Config.Image}})' "$c" | sed 's|^/||')"; done
[ -n "$CONT" ] || echo "    —"
echo "  тома (базы):  ${VOLS:-—}"
echo "  сети:         ${NETS:-—}"
echo "  образы:       ${IMGS:-—}   (+ postgres:16 и postgres:18, если больше никем не заняты)"
echo "  папки:        ${DIRS:-—}"
for d in $DIRS; do echo "    $d:"; ls -A "$d" 2>/dev/null | head -20 | sed 's/^/      /'; done
echo "  cron:         ${CRON:-—}"
[ -d /opt/it-portal/backup ] && echo "Резервные копии /opt/it-portal/backup — НЕ удаляются, будут отложены в /root/it-portal-old-backup-$(date +%Y%m%d)"
case " $DIRS " in *" $(pwd) "*|*" $(dirname "$(pwd)") "*)
  echo; echo "[!] Скрипт запущен из папки, которая будет удалена ($(pwd))."
  echo "    Распакуйте пакет в /tmp и запустите оттуда (УСТАНОВКА.txt, «Установка с нуля»)."; exit 1 ;;
esac
# в портале уже есть данные — напоминаем, что для новой версии удалять не нужно
DB=$(docker ps -q --filter label=com.docker.compose.project=it-portal --filter label=com.docker.compose.service=db | head -1)
if [ -n "$DB" ]; then
  N=$(docker exec "$DB" psql -U it_portal -d it_portal -tAc \
      "SELECT (SELECT count(*) FROM asset.item) + (SELECT count(*) FROM zayavki.requests) + (SELECT count(*) FROM core.users)" 2>/dev/null || true)
  if [ -n "$N" ] && [ "$N" -gt 1 ] 2>/dev/null; then
    echo
    echo "[!] В портале уже есть данные (записей учёта, заявок и пользователей: $N) — они будут УДАЛЕНЫ."
    echo "    Чтобы поставить новую версию и сохранить данные, удалять не нужно:  sh update.sh"
  fi
fi
echo
printf "Чтобы удалить, введите слово УДАЛИТЬ: "
read -r ans
[ "$ans" = "УДАЛИТЬ" ] || { echo "Отменено, ничего не удалено."; exit 1; }

# --- удаление
[ -n "$CONT" ] && docker rm -f $CONT >/dev/null && echo "контейнеры удалены"
[ -n "$VOLS" ] && docker volume rm $VOLS >/dev/null && echo "тома удалены"
[ -n "$NETS" ] && docker network rm $NETS >/dev/null 2>&1; true
[ -n "$IMGS" ] && docker rmi $IMGS >/dev/null 2>&1; true
docker rmi postgres:16 postgres:18 >/dev/null 2>&1 || true   # занятые другими контейнерами — останутся
if [ -d /opt/it-portal/backup ] && [ -n "$(ls -A /opt/it-portal/backup 2>/dev/null)" ]; then
  B=/root/it-portal-old-backup-$(date +%Y%m%d-%H%M%S)
  mv /opt/it-portal/backup "$B" && echo "резервные копии отложены в $B (удалите, когда не нужны: rm -rf $B)"
fi
for d in $DIRS; do rm -rf "$d"; done
[ -n "$DIRS" ] && echo "папки удалены"
[ -n "$CRON" ] && rm -f $CRON && echo "задания cron удалены"
echo
echo "Сервер очищен. Дальше — установка: PROXIES=1 sh install.sh (УСТАНОВКА.txt, «Установка с нуля»)."
