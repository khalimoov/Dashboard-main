# IT-Portal — образ портала (портал + «Заявки ИТ» + «Учёт ИТ» + чат + база знаний), сервер waitress.
# База — отдельный контейнер PostgreSQL 18 (docker-compose.yml). Собирается из корня it-portal БЕЗ интернета:
#     docker build -f deploy/docker/Dockerfile -t it-portal:latest .
# Всё скачиваемое (apt, pip) — в базовом образе it-portal-base (Dockerfile.base). Новый номер базового образа —
# только когда меняется requirements.lock или список системных программ; собирается: sh deploy/docker/build-base.sh
FROM it-portal-base:1

WORKDIR /app

# базовый образ должен быть собран из того же requirements.lock, что лежит в коде
COPY requirements.lock /tmp/requirements.lock
RUN tr -d '\r' < /tmp/requirements.lock | grep -v -e '^#' -e '^[[:space:]]*$' \
      | cmp -s - /opt/it-portal-base/requirements.lock || { \
      echo "requirements.lock изменился, а базовый образ старый."; \
      echo "Поднимите номер в строке FROM it-portal-base:N и соберите его с интернетом: sh deploy/docker/build-base.sh"; \
      exit 1; } \
 && rm /tmp/requirements.lock

COPY . .
RUN chmod +x deploy/docker/entrypoint.sh \
 && mkdir -p /app/data /app/backup /import /opt/asset-it/documents

EXPOSE 8100 8101
ENTRYPOINT ["/app/deploy/docker/entrypoint.sh"]
CMD ["python", "-u", "run.py"]
