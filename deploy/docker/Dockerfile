# IT-Portal — образ портала (портал + «Заявки ИТ» + «Учёт ИТ» + чат + база знаний), сервер waitress.
# База — отдельный контейнер PostgreSQL 18 (docker-compose.yml). Собирается из корня it-portal:
#     docker build -f deploy/docker/Dockerfile -t it-portal:latest .
FROM python:3.13-slim

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    LANG=C.UTF-8 \
    TZ=Asia/Tashkent

# postgresql-client-18 (из репозитория PostgreSQL) — pg_dump/pg_restore той же версии, что и база: ночные копии
#   (manage.py backup) и перенос данных (manage.py import);
# libreoffice-writer-nogui + шрифты — PDF бланков «Заявок» (Liberation — метрики Times New Roman / Arial);
# tesseract-ocr — распознавание накладных «Учёта» (словари rus/eng лежат в apps/asset/server/tessdata);
# iputils-ping, iproute2 (ip neigh — MAC), samba-common-bin (nmblookup — имя ПК) — опрос сети в «IP-адресах».
# ключ репозитория PostgreSQL (pgdg.asc, https://www.postgresql.org/media/keys/ACCC4CF8.asc) — в пакете, без скачивания
COPY deploy/docker/pgdg.asc /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc
RUN echo 'Acquire::Retries "8";' > /etc/apt/apt.conf.d/80-retries \
 && . /etc/os-release \
 && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] http://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" \
      > /etc/apt/sources.list.d/pgdg.list \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      postgresql-client-18 \
      libreoffice-writer-nogui fonts-liberation fonts-dejavu-core fonts-crosextra-carlito fonts-crosextra-caladea \
      tesseract-ocr iputils-ping iproute2 samba-common-bin tzdata curl \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# библиотеки — отдельным слоем: при правке кода они не пересобираются
COPY requirements.txt requirements.txt
RUN pip install -r requirements.txt

COPY . .
RUN chmod +x deploy/docker/entrypoint.sh \
 && mkdir -p /app/data /app/backup /import /opt/asset-it/documents

EXPOSE 8100 8101
ENTRYPOINT ["/app/deploy/docker/entrypoint.sh"]
CMD ["python", "-u", "run.py"]
