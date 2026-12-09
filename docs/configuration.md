# Настройка

- [config.ini и переменные окружения](#configini-и-переменные-окружения)
- [Active Directory](#active-directory)
- [Обратный прокси](#обратный-прокси)
- [HTTPS](#https)

## config.ini и переменные окружения

Настройки читаются из `config.ini` в папке программы (образец с пояснениями — `config.example.ini`;
`python manage.py setup-db` создаёт его сам). Любой параметр можно задать переменной окружения — она важнее файла.
В Docker всё задаётся через `.env` и `docker-compose.yml`.

| Раздел / параметр | Переменная | По умолчанию | Что |
|---|---|---|---|
| `[database] host, port, name, user, password` | `IT_DB_HOST` … `IT_DB_PASSWORD` | `127.0.0.1:5432`, `it_portal` | подключение к PostgreSQL |
| `[app] host` | `IT_HOST` | `0.0.0.0` | за прокси на той же машине — `127.0.0.1` |
| `[app] port` | `IT_PORT` | `8000` (в Docker — `8100`) | порт сайта |
| `[app] proxies` | `IT_PROXIES` | `0` (в Docker — `1`) | сколько обратных прокси перед порталом; им доверяются `X-Forwarded-*` |
| `[app] https` | `IT_HTTPS` | `0` | `1` — только HTTPS: cookie с флагом Secure, `http://` перенаправляется |
| `[app] data_dir` | `IT_DATA` | `data` | ключи, файлы чата, кеш PDF, журналы |
| `[app] threads` | `IT_THREADS` | `16` | потоков сервера |
| `[app] slow_page_ms`, `slow_sql_ms` | `IT_SLOW_PAGE_MS`, `IT_SLOW_SQL_MS` | `1000`, `300` | что считать медленным («Обслуживание») |
| `[backup] dir`, `keep` | `IT_BACKUP_DIR`, `IT_BACKUP_KEEP` | `backup`, `14` | папка копий и сколько хранить |
| `[backup] warn` | `IT_BACKUP_WARN` | `yes` | предупреждать, если копии давно не было |
| `[backup] offsite_report` | `IT_OFFSITE_REPORT` | | отчёт второго сервера ([backup.md](backup.md#копия-на-втором-сервере)) |
| `[zayavki] pdf` | `IT_PDF` | `auto` | PDF бланков: `word`, `libreoffice`, `off` |
| `[asset] docs_path` | `IT_ASSET_DOCS` | `data/asset-docs` | архив сканов накладных |
| `[asset] netscan` | `IT_NETSCAN` | `1` | опрос сети в фоне |
| `[chat] max_mb` | `IT_CHAT_MAX_MB` | `50` | размер файлов в одном сообщении |
| `[chat] files_days` | `IT_CHAT_FILES_DAYS` | `180` | сколько дней хранить файлы чата (`0` — всегда) |
| `[chat] events_port` | `IT_CHAT_EVENTS_PORT` | `8101` | порт доставки сообщений; `0` — без неё (опрос раз в 5 с) |
| `[chat] events_url` | `IT_CHAT_EVENTS_URL` | | адрес доставки для браузера, если он не угадывается сам |

После изменения `config.ini` перезапустите портал.

## Active Directory

Подключение настраивается в портале: **Администрирование → Active Directory** — сервер (LDAP/LDAPS), учётка для
чтения каталога, корень домена и папки (OU) каждого учреждения. Оттуда же — загрузка и синхронизация пользователей
(раз в час или кнопкой).

- Вход доменным паролем работает для пользователей с отметкой «AD» на карточке; локальные пароли остаются.
- Для раздела **AD** (создание учёток, сброс паролей, приём и увольнение) нужна учётка с правами на запись в нужные OU.
  Начните с тестовой OU.
- Athena берёт из AD подразделение (`division`), организацию (`company`), тип (`employeeType`), а также имена
  компьютеров — для заполнения карточек техники.

## Обратный прокси

Портал проверяет, что изменяющие запросы пришли с его же страницы (защита от CSRF). За прокси адрес в браузере
и адрес, который видит портал, различаются, поэтому порталу нужно сказать о прокси: `proxies = 1`
(`PROXIES=1` в `.env` Docker). Иначе вход отклоняется с сообщением «Запрос отклонён: он пришёл не со страницы сайта».

Доставка сообщений чата — долгое соединение на отдельном порту. За прокси пробросьте путь `/chat/events`
на порт `8101` без буферизации; образцы для nginx — `deploy/nginx-http.conf` и `deploy/nginx-https.conf`.

Nginx Proxy Manager: Proxy Host → Forward Hostname/IP — адрес сервера, Forward Port — `8100`; на вкладке Advanced:

```nginx
location /chat/events {
    proxy_pass http://АДРЕС_СЕРВЕРА:8101;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
    proxy_read_timeout 1h;
}
proxy_read_timeout 300s;
```

## HTTPS

Портал слушает HTTP, HTTPS делает прокси перед ним. С nginx на той же машине:

1. Сертификат — лучше от центра сертификации вашего домена (компьютеры домена доверяют ему сразу). Для проверки
   подойдёт самоподписанный:
   ```sh
   sudo mkdir -p /etc/ssl/it-portal
   sudo openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=portal.example.com" \
        -addext "subjectAltName=DNS:portal.example.com" \
        -keyout /etc/ssl/it-portal/it-portal.key -out /etc/ssl/it-portal/it-portal.crt
   ```
2. `deploy/nginx-https.conf` → `/etc/nginx/sites-available/it-portal`, поправьте `server_name` и пути к сертификату,
   `nginx -t && systemctl reload nginx`.
3. В `config.ini`: `host = 127.0.0.1`, `proxies = 1`, `https = 1`, затем `systemctl restart it-portal`.

Уведомления браузера о новых сообщениях чата работают только по HTTPS; по HTTP — звук и счётчик непрочитанного.
