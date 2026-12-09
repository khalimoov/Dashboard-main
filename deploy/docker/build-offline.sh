#!/bin/sh
# Сборка офлайн-пакета IT-Portal для сервера без интернета: образ портала + PostgreSQL 18 в одном images.tar,
# рядом compose, установщик, перенос данных и инструкция. Запускать там, где есть Docker и интернет (WSL), из корня:
#     sh deploy/docker/build-offline.sh
#     PROXY=http://127.0.0.1:3128 sh deploy/docker/build-offline.sh     интернет через прокси (apt и pip при сборке)
# Базовые образы python:3.13-slim и postgres:18 должны быть в Docker (docker pull или docker load).
# Версия пакета — версия портала из файла VERSION в корне (одна на весь портал, portal/version.py): «1.0.0» -> V1.0.0.
# Новая сборка для сервера — сначала новый номер в VERSION.
# Результат: dist/it-portal-docker-offline/ и dist/it-portal-docker-offline-V<номер>.tar.gz
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
HERE="$ROOT/deploy/docker"
OUT="$ROOT/dist/it-portal-docker-offline"
NUM=$(tr -d ' \r\n' < "$ROOT/VERSION" 2>/dev/null | sed 's/^[vV]//')
[ -n "$NUM" ] || { echo "Нет номера версии в $ROOT/VERSION"; exit 1; }
VER="V$NUM"
BUILT=$(date +%Y.%m.%d-%H%M)

command -v docker >/dev/null 2>&1 || { echo "Docker не найден"; exit 1; }
for img in python:3.13-slim postgres:18; do
  docker image inspect "$img" >/dev/null 2>&1 || docker pull "$img"
done

echo "== 1/3 образ it-portal:$VER"
set --
if [ -n "$PROXY" ]; then
  set -- --build-arg "http_proxy=$PROXY" --build-arg "https_proxy=$PROXY" \
         --build-arg "HTTP_PROXY=$PROXY" --build-arg "HTTPS_PROXY=$PROXY"
fi
docker build "$@" -f "$HERE/Dockerfile" -t it-portal:latest -t "it-portal:$VER" "$ROOT"

echo "== 2/3 images.tar (несколько минут)"
rm -rf "$OUT"; mkdir -p "$OUT"
docker save -o "$OUT/images.tar" it-portal:latest postgres:18
cp "$HERE/docker-compose.yml" "$HERE/.env.example" "$HERE/install.sh" "$HERE/update.sh" "$HERE/migrate.sh" "$HERE/reset.sh" "$ROOT/docs/installation.md" "$OUT/"
chmod +x "$OUT"/*.sh
echo "$VER (собран $BUILT)" > "$OUT/VERSION"

echo "== 3/3 архив"
( cd "$ROOT/dist" && tar -czf "it-portal-docker-offline-$VER.tar.gz" it-portal-docker-offline )
echo
echo "Готово: dist/it-portal-docker-offline-$VER.tar.gz ($(du -h "$ROOT/dist/it-portal-docker-offline-$VER.tar.gz" | cut -f1))"
