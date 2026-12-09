"""Версия портала IT-Portal — одна на весь портал и все его разделы (Mercury, Athena, TO DO…).

Номер — в файле VERSION в корне проекта (только он; «1.0.0»). Его же берёт сборка пакета
(deploy/docker/build-offline.sh): пакет называется it-portal-docker-offline-V<номер>.tar.gz.
Новая сборка для сервера — новый номер в VERSION."""
from pathlib import Path

_FILE = Path(__file__).resolve().parent.parent / "VERSION"


def _read():
    try:
        return _FILE.read_text(encoding="utf-8").strip().lstrip("vV") or "0.0.0"
    except OSError:
        return "0.0.0"


NUMBER = _read()          # «1.0.0»
LABEL = "V" + NUMBER      # «V1.0.0» — так показываем
