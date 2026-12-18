"""Страница 404 — одна на весь портал: apps/asset/web/404.html (конверт с крылышками). Athena отдаёт её сама.

Показываем только тому, кто открыл адрес в браузере (Accept: text/html); запросам скриптов — прежний ответ."""
from pathlib import Path

from flask import make_response, request, send_file

_PAGE = Path(__file__).resolve().parent.parent / "apps" / "asset" / "web" / "404.html"


def page():
    """Ответ 404 со страницей или None — запрос не от браузера (или файла нет): отвечать как раньше."""
    if "text/html" not in request.headers.get("Accept", "") or not _PAGE.is_file():
        return None
    resp = make_response(send_file(_PAGE, conditional=False, max_age=0))
    resp.status_code = 404
    return resp
