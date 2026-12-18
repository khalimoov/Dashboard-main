# Установка

- [Требования](#требования)
- [Docker](#docker) — рекомендуемый способ
- [Сервер без интернета](#сервер-без-интернета) — офлайн-пакет
- [Linux без Docker](#linux-без-docker)
- [Первые шаги после установки](#первые-шаги-после-установки)
- [Обновление](#обновление)

## Требования

| | |
|---|---|
| ОС | Linux (Ubuntu 22.04 / 24.04, Debian 12) — для сервера; Windows — для проверки и разработки |
| Docker | Docker Engine с плагином `docker compose` (для установки в Docker) |
| Порты | `8100` — сайт, `8101` — доставка сообщений чата (за обратным прокси наружу открывается только он) |

Без Docker: Python 3.11+, PostgreSQL (проверено на 18), по желанию LibreOffice (PDF бланков) и Tesseract (распознавание накладных).

## Docker

Портал и PostgreSQL — два контейнера. Портал работает в сети хоста: так опрос сети видит настоящие адреса,
а AD доступен напрямую.

```sh
git clone <адрес репозитория> it-portal && cd it-portal
sh deploy/docker/build-base.sh                      # базовый образ: системные программы и библиотеки Python
docker build -f deploy/docker/Dockerfile -t it-portal:latest .
docker pull postgres:18

cd deploy/docker
cp .env.example .env
```

В `.env` впишите `PGPASSWORD` (пароль базы, например `openssl rand -hex 16`), при необходимости — порты,
папку данных `DATA_DIR` и часовой пояс `TZ`. Затем:

```sh
docker compose up -d
docker compose logs -f app      # дождитесь строки «адрес: http://…:8100»
```

Базовый образ (`it-portal-base:N`, номер — в строке `FROM` файла `deploy/docker/Dockerfile`) нужен интернет и
собирается редко: когда меняется `requirements.lock` или список системных программ в `Dockerfile.base`.
Образ самого портала собирается поверх него за секунды и интернета не требует. Через прокси:
`PROXY=http://прокси:3128 sh deploy/docker/build-base.sh`.

Где что лежит:

| | |
|---|---|
| том `it-portal_pgdata` | база PostgreSQL |
| `$DATA_DIR/data` | ключи (`secret.key`, `vault.key`), файлы чата, журналы |
| `$DATA_DIR/backup` | резервные копии и хранилище файлов `store/` |
| `deploy/docker/.env` | пароль базы — не выкладывайте и не пересылайте |

Ночная резервная копия — строкой в cron (пример — `/etc/cron.d/it-portal-backup`):

```
30 2 * * * root cd /путь/к/it-portal/deploy/docker && docker compose exec -T app python manage.py backup
```

Повседневные команды (из `deploy/docker`):

```sh
docker compose ps                                   # состояние
docker compose logs -f app                          # журнал портала
docker compose restart app                          # перезапуск
docker compose exec app python manage.py backup     # копия вручную
docker compose exec app python manage.py create-admin admin --password   # забыли пароль
docker compose down -v                              # удалить вместе с базой — безвозвратно
```

## Сервер без интернета

На машине с Docker и интернетом соберите пакет: образы портала и PostgreSQL плюс скрипты установки.

```sh
sh deploy/docker/build-offline.sh                    # через прокси: PROXY=http://прокси:3128 sh …
# -> dist/it-portal-docker-offline-V<версия>.tar.gz
```

Перенесите архив на сервер (Docker там уже должен быть) и установите:

```sh
sudo mkdir -p /opt/it-portal
sudo tar -xzf it-portal-docker-offline-*.tar.gz -C /opt/it-portal
cd /opt/it-portal/it-portal-docker-offline
sudo sh install.sh
```

`install.sh` загрузит образы, создаст `.env` со случайным паролем базы, папки `/opt/it-portal/{data,backup,import}`,
поднимет контейнеры и ночную копию (cron, 02:30), в конце напишет адрес. Повторный запуск безопасен: `.env`,
база и данные остаются.

В пакете также:

| | |
|---|---|
| `update.sh` | обновление: резервная копия, новые образы, перезапуск; `.env` и данные не трогает |
| `deploy.sh` | выкатить уже загруженный образ: `sh deploy.sh it-portal:<тег>` — копия, смена образа, проверка, при неудаче откат |
| `rollback.sh` | вернуть предыдущий образ портала (`it-portal:previous`); база и данные не трогаются |
| `healthcheck.sh` | проверить, что портал поднялся (код выхода 0 — работает) |
| `reset.sh` | полная очистка сервера для установки с нуля — **удаляет и данные**, спрашивает подтверждение |

Брандмауэр, если включён: `sudo ufw allow 8100,8101/tcp`.

## Linux без Docker

```sh
sudo bash deploy/install.sh
```

Скрипт ставит PostgreSQL, nginx, Python, LibreOffice и Tesseract, копирует программу в `/opt/it-portal`,
заводит базу `it_portal` и `config.ini`, службу systemd `it-portal`, nginx на 80-м порту и ночную копию
(`it-portal-backup.timer`).

```sh
journalctl -u it-portal -f          # журнал
systemctl restart it-portal         # перезапуск
```

Для HTTPS см. [configuration.md](configuration.md#https).

## Первые шаги после установки

1. Войдите как `admin` / `admin` — портал попросит задать свой пароль.
2. **Администрирование → Учреждения** — заведите учреждение (организацию, филиал). Раздел «Учёт» появляется в меню,
   как только есть первое учреждение.
3. **Администрирование → Active Directory** — подключение к домену (по желанию), затем загрузка пользователей.
4. **Администрирование → Пользователи** — откройте нужным людям разделы на карточке пользователя.
5. Убедитесь, что ночная копия делается: **Администрирование → Обслуживание**.

## Обновление

Таблицы базы обновляются сами при запуске новой версии — отдельной команды не нужно. Перед обновлением сделайте
резервную копию.

| Способ установки | Обновление |
|---|---|
| Docker из исходников | `git pull`, `sh deploy/docker/build-base.sh` (если сменился номер базового образа), `docker build -f deploy/docker/Dockerfile -t it-portal:latest .`, `docker compose up -d` |
| Офлайн-пакет | распаковать новый пакет во временную папку и запустить из неё `sh update.sh` |
| Linux без Docker | заменить файлы в `/opt/it-portal` (кроме `config.ini`, `data/`, `backup/`), `systemctl restart it-portal` |

`reset.sh` для обновления не используйте — он удаляет всё вместе с данными.
