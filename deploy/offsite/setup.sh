#!/usr/bin/env bash
# IT-Portal: ВТОРОЙ сервер, который каждую ночь сам забирает резервные копии с основного. Запускать на втором сервере
# (Ubuntu 22.04 / 24.04, Debian 12) из папки deploy/offsite (скопируйте её туда):
#     sudo bash setup.sh 10.0.0.10
# Что делает (повторный запуск безопасен — ключ, настройки и копии не трогаются):
#   1. ставит rsync, ssh, python3;
#   2. заводит системного пользователя it-portal-offsite и SSH-ключ для забора;
#   3. папка копий /srv/it-portal-offsite (только этот пользователь), настройки /etc/it-portal-offsite.conf;
#   4. программа /usr/local/bin/itportal-offsite, служба и таймер it-portal-offsite (каждую ночь в 04:30);
#   5. печатает команду, которую нужно выполнить на ОСНОВНОМ сервере (разрешить этому ключу забирать копии).
set -euo pipefail

MAIN="${1:-}"
[ -n "$MAIN" ] || { echo "Укажите адрес основного сервера: sudo bash setup.sh 10.0.0.10"; exit 1; }
[ "$(id -u)" = 0 ] || { echo "Запустите через sudo"; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
USER_=it-portal-offsite
HOME_=/var/lib/it-portal-offsite
DEST=/srv/it-portal-offsite
CONF=/etc/it-portal-offsite.conf

echo "== 1. Пакеты"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -y -q rsync openssh-client python3

echo "== 2. Пользователь $USER_ и ключ"
id "$USER_" >/dev/null 2>&1 || useradd --system --home "$HOME_" --create-home --shell /usr/sbin/nologin "$USER_"
install -d -o "$USER_" -g "$USER_" -m 700 "$HOME_" "$HOME_/.ssh"
[ -f "$HOME_/.ssh/id_ed25519" ] || sudo -u "$USER_" ssh-keygen -q -t ed25519 -N "" -C "it-portal-offsite@$(hostname)" \
    -f "$HOME_/.ssh/id_ed25519"

echo "== 3. Папка копий и настройки"
install -d -o "$USER_" -g "$USER_" -m 700 "$DEST"
if [ ! -f "$CONF" ]; then
  cat > "$CONF" <<EOF
[offsite]
; откуда забирать: пользователь@основной сервер (доступ — только чтение папки копий, deploy/offsite/allow.sh)
source = itportal-pull@$MAIN
; куда
dir = $DEST
key = $HOME_/.ssh/id_ed25519
; сколько хранить: все копии за days дней (не меньше 15) + последнюю копию каждого месяца за months месяцев
days = 30
months = 12
; старые версии файлов, изменившихся на основном сервере (changed/), — сколько дней держать
changed_days = 90
EOF
  echo "   $CONF создан"
else
  echo "   $CONF уже есть — не трогаю"
fi

echo "== 4. Программа, служба и таймер"
install -m 755 "$HERE/itportal-offsite.py" /usr/local/bin/itportal-offsite
install -m 644 "$HERE/it-portal-offsite.service" /etc/systemd/system/it-portal-offsite.service
install -m 644 "$HERE/it-portal-offsite.timer" /etc/systemd/system/it-portal-offsite.timer
systemctl daemon-reload
systemctl enable --now it-portal-offsite.timer

ME="$(hostname -I | awk '{print $1}')"
echo
echo "Готово. Теперь на ОСНОВНОМ сервере ($MAIN) из папки /opt/it-portal выполните одной строкой:"
echo
echo "  sudo bash deploy/offsite/allow.sh $ME '$(cat "$HOME_/.ssh/id_ed25519.pub")'"
echo
echo "Потом здесь проверьте забор сразу, не дожидаясь ночи:"
echo "  sudo systemctl start it-portal-offsite && journalctl -u it-portal-offsite -n 20 --no-pager"
echo "Копии — в $DEST, итог виден в портале: «Администрирование → Обслуживание»."
