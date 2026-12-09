"""Текущее учреждение — одно на весь портал (cookie itportal_org, номер учреждения портала core.orgs.id).

Переключили учреждение в шапке «TO DO», «Mercury» или «Athena» — раздел пишет его сюда (put), и любой другой
раздел при следующем открытии берёт его первым (app_id), а свою прежнюю память — только если этого учреждения у него
нет. Номера учреждений в разделах свои: core.orgs.zayavki_org_id / asset_org_id. Cookie подделывается тривиально —
каждый раздел всё равно проверяет, открыто ли учреждение человеку.
"""
import time

COOKIE = "itportal_org"
MAX_AGE = 365 * 24 * 3600
COLS = {"zayavki": "zayavki_org_id", "asset": "asset_org_id"}
_cache = {"at": 0.0, "rows": []}
TTL = 60


def _rows():
    if time.monotonic() - _cache["at"] > TTL:
        from . import sso
        with sso._state["pool"].connection() as db:
            _cache["rows"] = db.all("SELECT id, zayavki_org_id, asset_org_id FROM orgs")
        _cache["at"] = time.monotonic()
    return _cache["rows"]


def core_id(request):
    """Учреждение портала из cookie или None."""
    v = (request.cookies.get(COOKIE) or "").strip()
    return int(v) if v.isdigit() else None


def app_id(request, app):
    """То же учреждение в номерах раздела (app: 'zayavki' | 'asset'; 'tasks' — номер портала) или None."""
    cid = core_id(request)
    if cid is None:
        return None
    if app == "tasks":
        return cid
    try:
        r = next((r for r in _rows() if r["id"] == cid), None)
    except Exception:  # noqa: BLE001 — нет связи с базой портала: остаётся память раздела
        return None
    return r[COLS[app]] if r else None


def core_of(app, app_org_id):
    """Учреждение раздела -> учреждение портала (или None)."""
    if app == "tasks":
        return app_org_id
    try:
        r = next((r for r in _rows() if r[COLS[app]] is not None and str(r[COLS[app]]) == str(app_org_id)), None)
    except Exception:  # noqa: BLE001
        return None
    return r["id"] if r else None


def put(resp, core_org_id):
    """Запомнить выбор для всех разделов (cookie на весь сайт)."""
    if core_org_id:
        resp.set_cookie(COOKIE, str(int(core_org_id)), max_age=MAX_AGE, path="/", samesite="Lax", httponly=True)
    return resp
