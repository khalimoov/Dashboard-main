#!/usr/bin/env bash
# IT-Portal: ОСНОВНОЙ сервер — разрешить второму серверу забирать резервные копии. Команду с ключом печатает
# deploy/offsite/setup.sh на втором сервере; запускать из /opt/it-portal:
#     sudo bash deploy/offsite/allow.sh 10.0.0.20 'ssh-ed25519 AAAA… it-portal-offsite@…'
# Что делает (повторный запуск безопасен — ключ заменяется):
#   1. ставит SSH-сервер и rsync, если их нет;
#   2. заводит пользователя itportal-pull: он только ЧИТАЕТ папку копий (группа itportal, папка 750);
#   3. ключ второго сервера — только с его адреса и только для двух дел (itportal-pull-gate):
#      забрать копии (rrsync -ro — чтение, и только папка копий) и оставить отчёт, как прошёл забор
#      (/var/lib/itportal-pull/report.json — его показывает портал в «Обслуживании»).
#      Ни входа в консоль, ни записи, ни других папок этим ключом не получить.
set -euo pipefail

IP="${1:-}"
KEY="${2:-}"
[ -n "$IP" ] && [ -n "$KEY" ] || { echo "Использование: sudo bash deploy/offsite/allow.sh АДРЕС_ВТОРОГО_СЕРВЕРА 'ssh-ed25519 …'"; exit 1; }
case "$KEY" in ssh-ed25519\ *|ssh-rsa\ *|ecdsa-*) ;; *) echo "Это не открытый SSH-ключ: $KEY"; exit 1 ;; esac
[ "$(id -u)" = 0 ] || { echo "Запустите через sudo"; exit 1; }
APP_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
PULL=itportal-pull
PHOME=/var/lib/itportal-pull
GATE=/usr/local/bin/itportal-pull-gate

echo "== 1. SSH-сервер и rsync"
export DEBIAN_FRONTEND=noninteractive
command -v sshd >/dev/null 2>&1 && command -v rsync >/dev/null 2>&1 || { apt-get update -q; apt-get install -y -q openssh-server rsync; }
systemctl enable --now ssh 2>/dev/null || systemctl enable --now sshd

# rrsync — из пакета rsync: в Debian 12 / Ubuntu 24.04 — /usr/bin/rrsync, в старых — только в документации
RRSYNC="$(command -v rrsync || true)"
if [ -z "$RRSYNC" ]; then
  for f in /usr/share/doc/rsync/scripts/rrsync /usr/share/doc/rsync/scripts/rrsync.gz /usr/share/rsync/scripts/rrsync; do
    if [ -f "$f" ]; then
      case "$f" in *.gz) gunzip -c "$f" > /usr/local/bin/rrsync ;; *) cp "$f" /usr/local/bin/rrsync ;; esac
      chmod 755 /usr/local/bin/rrsync; RRSYNC=/usr/local/bin/rrsync; break
    fi
  done
fi
[ -n "$RRSYNC" ] || { echo "Не найден rrsync (входит в пакет rsync). Обновите rsync: apt-get install rsync"; exit 1; }

BACKUP_DIR="$(cd "$APP_DIR" && "$APP_DIR/.venv/bin/python" -c 'from portal.config import Config; print(Config().backup_dir)')"
echo "   папка копий: $BACKUP_DIR"

echo "== 2. Пользователь $PULL — только чтение копий"
id "$PULL" >/dev/null 2>&1 || useradd --system --home "$PHOME" --create-home --shell /bin/sh "$PULL"
usermod -aG itportal "$PULL"
usermod -p '*' "$PULL"                     # без пароля, но не «заблокирован» — вход только по ключу
install -d -o "$PULL" -g "$PULL" -m 755 "$PHOME"
mkdir -p "$BACKUP_DIR"
chown itportal:itportal "$BACKUP_DIR"
chmod 750 "$BACKUP_DIR"                       # группа itportal читает, остальные — нет
chmod -R g+rX,g-w "$BACKUP_DIR"

echo "== 3. Ключ второго сервера ($IP)"
cat > "$GATE" <<EOF
#!/bin/sh
# IT-Portal: что можно ключу второго сервера (deploy/offsite/allow.sh). Всё остальное — отказ.
case "\$SSH_ORIGINAL_COMMAND" in
  report)       # отчёт о заборе — его показывает портал; не больше 64 КБ
    umask 022
    head -c 65536 > "$PHOME/report.json.part" && mv -f "$PHOME/report.json.part" "$PHOME/report.json" ;;
  "rsync --server --sender "*)   # забрать копии: только чтение и только папка копий
    exec "$RRSYNC" -ro "$BACKUP_DIR/" ;;
  *)
    echo "IT-Portal: этим ключом можно только забирать резервные копии" >&2; exit 1 ;;
esac
EOF
chmod 755 "$GATE"
# authorized_keys принадлежит root: сам itportal-pull его не поменяет
install -d -o root -g root -m 755 "$PHOME/.ssh"
echo "from=\"$IP\",command=\"$GATE\",restrict $KEY" > "$PHOME/.ssh/authorized_keys"
chown root:root "$PHOME/.ssh/authorized_keys"
chmod 644 "$PHOME/.ssh/authorized_keys"

if command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow from "$IP" to any port 22 proto tcp >/dev/null && echo "   ufw: SSH открыт для $IP"
fi

echo
echo "Готово: $IP может забирать копии из $BACKUP_DIR (только чтение)."
echo "Проверьте на втором сервере: sudo systemctl start it-portal-offsite && journalctl -u it-portal-offsite -n 20 --no-pager"
echo "Итог забора — в портале: «Администрирование → Обслуживание»."
