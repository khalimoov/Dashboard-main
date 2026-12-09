#!/usr/bin/env bash
# Установка IT-Portal на Linux-сервер (Ubuntu 22.04 / 24.04, Debian 12). Запускать из распакованной папки it-portal:
#     sudo bash deploy/install.sh
# Что делает (повторный запуск безопасен — существующие config.ini, база и данные не трогаются):
#   1. ставит PostgreSQL, nginx, Python, LibreOffice (PDF бланков), Tesseract (распознавание накладных);
#   2. копирует программу в /opt/it-portal, заводит системного пользователя itportal и окружение Python;
#   3. заводит в PostgreSQL пользователя и базу it_portal, пишет config.ini (host 127.0.0.1, за nginx);
#   4. заводит каждому приложению своего пользователя базы (manage.py setup-roles), накатывает таблицы;
#   5. ставит службу it-portal (systemd), ночную резервную копию (it-portal-backup.timer) и nginx на 80-м порту
#      (HTTPS — см. README, раздел «HTTPS»).
set -euo pipefail

APP_DIR=/opt/it-portal
SRC_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DB_NAME=it_portal
DB_USER=it_portal

[ "$(id -u)" = 0 ] || { echo "Запустите через sudo"; exit 1; }

echo "== 1. Пакеты"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q python3 python3-venv python3-pip postgresql nginx rsync iputils-ping \
    libreoffice-writer-nogui fonts-dejavu fonts-liberation tesseract-ocr tesseract-ocr-rus

echo "== 2. Программа -> $APP_DIR"
id itportal >/dev/null 2>&1 || useradd --system --home "$APP_DIR" --shell /usr/sbin/nologin itportal
mkdir -p "$APP_DIR"
if [ "$SRC_DIR" != "$APP_DIR" ]; then
  rsync -a --delete --exclude config.ini --exclude data/ --exclude backup/ --exclude .venv/ --exclude __pycache__/ \
        "$SRC_DIR"/ "$APP_DIR"/
fi
mkdir -p "$APP_DIR/data" "$APP_DIR/backup"
[ -d "$APP_DIR/.venv" ] || python3 -m venv "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install -q --upgrade pip
"$APP_DIR/.venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

echo "== 3. База PostgreSQL"
systemctl enable --now postgresql
if [ ! -f "$APP_DIR/config.ini" ]; then
  DB_PASS="$(head -c 24 /dev/urandom | base64 | tr -dc 'A-Za-z0-9' | head -c 24)"
  if sudo -u postgres psql -tAc "SELECT 1 FROM pg_roles WHERE rolname='$DB_USER'" | grep -q 1; then
    sudo -u postgres psql -qc "ALTER ROLE $DB_USER WITH LOGIN PASSWORD '$DB_PASS'"
  else
    sudo -u postgres psql -qc "CREATE ROLE $DB_USER WITH LOGIN PASSWORD '$DB_PASS'"
  fi
  sudo -u postgres psql -tAc "SELECT 1 FROM pg_database WHERE datname='$DB_NAME'" | grep -q 1 || \
    sudo -u postgres psql -qc "CREATE DATABASE $DB_NAME OWNER $DB_USER ENCODING 'UTF8' TEMPLATE template0"
  sed -e "s/^password =.*/password = $DB_PASS/" -e "s/^host = 0.0.0.0/host = 127.0.0.1/" \
      -e "s/^proxies = 0/proxies = 1/" -e "s/^pdf = auto/pdf = libreoffice/" \
      "$APP_DIR/config.example.ini" > "$APP_DIR/config.ini"
  echo "   config.ini создан (пароль базы — в нём)"
else
  echo "   config.ini уже есть — не трогаю"
fi
chown -R itportal:itportal "$APP_DIR"
chmod 600 "$APP_DIR/config.ini"
chmod 750 "$APP_DIR/backup"   # группа itportal: второй сервер забирает копии (deploy/offsite/allow.sh)

echo "== 4. Пользователи приложений в базе и таблицы"
# setup-roles — до миграций (новому приложению — схема и пользователь) и после (права на новые таблицы);
# повторный запуск безопасен. Под root входит в PostgreSQL как postgres без пароля
"$APP_DIR/.venv/bin/python" "$APP_DIR/manage.py" setup-roles
sudo -u itportal "$APP_DIR/.venv/bin/python" "$APP_DIR/manage.py" migrate
"$APP_DIR/.venv/bin/python" "$APP_DIR/manage.py" setup-roles
chown itportal:itportal "$APP_DIR/config.ini"

echo "== 5. Служба, резервные копии и nginx"
cp "$APP_DIR/deploy/it-portal.service" /etc/systemd/system/it-portal.service
cp "$APP_DIR/deploy/it-portal-backup.service" /etc/systemd/system/it-portal-backup.service
cp "$APP_DIR/deploy/it-portal-backup.timer" /etc/systemd/system/it-portal-backup.timer
systemctl daemon-reload
systemctl enable it-portal
systemctl restart it-portal
systemctl enable --now it-portal-backup.timer
if [ ! -e /etc/nginx/sites-available/it-portal ]; then
  cp "$APP_DIR/deploy/nginx-http.conf" /etc/nginx/sites-available/it-portal
  ln -sf /etc/nginx/sites-available/it-portal /etc/nginx/sites-enabled/it-portal
  rm -f /etc/nginx/sites-enabled/default
fi
nginx -t && systemctl reload nginx

# Брандмауэр: снаружи нужен только nginx (80/443). Программа (порт [app] port) и доставка чата
# ([chat] events_port, 8101) слушают 127.0.0.1 — до них доходят только через nginx, открывать их не нужно.
# Выключенный брандмауэр не включаем (чтобы не отрезать себе SSH) — только добавляем правило, если он работает.
if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow 80/tcp >/dev/null && ufw allow 443/tcp >/dev/null && echo "   ufw: открыты 80 и 443 (nginx)"
elif command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --state >/dev/null 2>&1; then
  firewall-cmd -q --permanent --add-service=http --add-service=https && firewall-cmd -q --reload \
    && echo "   firewalld: открыты http и https (nginx)"
else
  echo "   брандмауэр выключен — правила не нужны"
fi

IP="$(hostname -I | awk '{print $1}')"
echo
echo "Готово. Откройте http://$IP/ — вход admin / admin (сразу попросит сменить пароль)."
echo "Перенос данных из прежних программ — README, раздел «Перенос данных»."
echo "Журнал: journalctl -u it-portal -f. Резервные копии — каждую ночь в $APP_DIR/backup (systemctl list-timers it-portal-backup)."
echo "ВАЖНО: сохраните отдельно от копий файл $APP_DIR/data/vault.key (появится с первой скрытой заметкой «Ссылок»)."
