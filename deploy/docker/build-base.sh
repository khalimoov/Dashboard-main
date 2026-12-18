#!/bin/sh
# Сборка базового образа IT-Portal (системные программы + Python-библиотеки). Нужен интернет — запускать там, где он
# есть (WSL на ПК администратора), из корня it-portal:
#     sh deploy/docker/build-base.sh
#     PROXY=http://172.17.0.1:3129 sh deploy/docker/build-base.sh     интернет через прокси (apt и pip)
#     FORCE=1 sh deploy/docker/build-base.sh                             пересобрать, даже если такой образ уже есть
# Интернет в WSL плохой — библиотеки можно скачать на другом компьютере (pip download, Linux x86_64, Python 3.13)
# и положить в deploy/docker/wheels/ на время сборки базового образа: тогда pip в интернет не ходит.
# Номер образа — из строки «FROM it-portal-base:N» в deploy/docker/Dockerfile.
# Когда собирать: поменялся requirements.lock или список системных программ в Dockerfile.base (тогда сначала +1 к N).
# Готовый образ уходит на сервер внутри офлайн-пакета (build-offline.sh кладёт его в images.tar).
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
HERE="$ROOT/deploy/docker"
BASE=$(sed -n 's/^FROM[[:space:]]\{1,\}\(it-portal-base:[^[:space:]]*\).*/\1/p' "$HERE/Dockerfile" | head -n 1)
[ -n "$BASE" ] || { echo "В deploy/docker/Dockerfile нет строки FROM it-portal-base:N"; exit 1; }

command -v docker >/dev/null 2>&1 || { echo "Docker не найден"; exit 1; }
if [ -z "$FORCE" ] && docker image inspect "$BASE" >/dev/null 2>&1; then
  echo "$BASE уже есть — пересобрать: FORCE=1 sh deploy/docker/build-base.sh"
  exit 0
fi
docker image inspect python:3.13-slim >/dev/null 2>&1 || docker pull python:3.13-slim

set --
if [ -n "$PROXY" ]; then
  set -- --build-arg "http_proxy=$PROXY" --build-arg "https_proxy=$PROXY" \
         --build-arg "HTTP_PROXY=$PROXY" --build-arg "HTTPS_PROXY=$PROXY"
fi
echo "== базовый образ $BASE (apt + pip — несколько минут)"
docker build "$@" -f "$HERE/Dockerfile.base" -t "$BASE" "$ROOT"
echo "Готово: $BASE"
