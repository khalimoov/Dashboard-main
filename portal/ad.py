"""Active Directory в портале: одно подключение на всё, у каждого учреждения — своя папка (OU) и отбор, загрузка
сотрудников сразу в оба приложения, расписание и журнал.

Общие настройки — core.settings (ключи ad_*), настройки учреждения — core.org_settings. Приложения берут их
отсюда (zayavki_cfg / asset_cfg) и раскладывают сотрудников своим кодом — в каждом сотрудники выглядят как раньше.
"""
import json
import threading
import time
import traceback
from datetime import datetime, timedelta

from . import apps, ldap

DEFAULTS = dict(
    ad_server="",              # контроллер(ы) домена через запятую
    ad_port="",                # пусто — 389 / 636 для LDAPS
    ad_tls="none",             # none | ldaps | starttls
    ad_user="",                # служебная учётка: DOMAIN\user или user@domain
    ad_password="",
    ad_root="",                # корень домена: DC=ngmk,DC=uz — там ищутся учётки для входа
    ad_timeout="10",           # секунд на подключение
    ad_fio_attr="description",  # «Заявки»: где Ф.И.О. — description | displayName | cn | parts
    ad_disabled_removed="1",   # «Заявки»: отключённая учётка = сотрудник уволен
    ad_interval="60",          # минут между автозагрузками; 0 — только вручную
    ad_last_try="",
)
ORG_DEFAULTS = dict(
    ad_base="",                # папка учреждения: OU=ГМЗ-6,DC=ngmk,DC=uz
    ad_exclude_ous="",         # «Заявки»: папки, из которых не загружать — по одной в строке
    ad_exclude_logins="",      # «Заявки»: логины, которые не загружать — по одной в строке
    asset_ou="",               # «Учёт ИТ»: своя папка, если отличается от общей (название или DN)
    asset_subtree="1",         # «Учёт ИТ»: вместе с вложенными папками
    asset_mark_attr="employeeType",  # «Учёт ИТ»: берутся только учётки с этим признаком…
    asset_mark_value="ok",           # …и этим значением
    asset_skip_disabled="1",   # «Учёт ИТ»: отключённые учётки не загружать
)
FIO_ATTRS = {"description": "Описание (description)", "displayName": "Отображаемое имя (displayName)",
             "cn": "Полное имя (cn)", "parts": "Фамилия + Имя + Отчество (sn, givenName, middleName)"}
TLS_MODES = ldap.TLS_MODES

_lock = threading.Lock()


# ---------- настройки ----------

def get_settings(db):
    cfg = dict(DEFAULTS)
    for r in db.all("SELECT key, value FROM settings WHERE starts_with(key, 'ad_')"):
        cfg[r["key"]] = r["value"]
    if not cfg["ad_root"].strip():  # корень домена — из папки любого учреждения
        for r in db.all("SELECT value FROM org_settings WHERE key = 'ad_base' AND value <> ''"):
            cfg["ad_root"] = ldap.dc_root(r["value"])
            if cfg["ad_root"]:
                break
    return cfg


def put_setting(db, key, value):
    db.run("INSERT INTO settings(key, value) VALUES(:k, :v) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
           k=key, v=str(value))


def save_settings(db, cfg):
    with db.tx():
        for k, v in cfg.items():
            if k in DEFAULTS and k != "ad_last_try":
                put_setting(db, k, v)


def get_org(db, org_id):
    cfg = dict(ORG_DEFAULTS)
    for r in db.all("SELECT key, value FROM org_settings WHERE org_id = :o", o=org_id):
        if r["key"] in cfg:
            cfg[r["key"]] = r["value"]
    return cfg


def put_org(db, org_id, key, value):
    db.run("INSERT INTO org_settings(org_id, key, value) VALUES(:o, :k, :v) "
           "ON CONFLICT (org_id, key) DO UPDATE SET value = EXCLUDED.value", o=org_id, k=key, v=str(value))


def save_org(db, org_id, cfg):
    with db.tx():
        for k, v in cfg.items():
            if k in ORG_DEFAULTS:
                put_org(db, org_id, k, v)
        put_org(db, org_id, "ad_saved_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))


# своё у каждого учреждения — в новое из последнего сохранённого не переносится
OWN_KEYS = ("ad_base", "asset_ou", "ad_exclude_ous")


def org_form(db, org_id):
    """Настройки учреждения для формы -> (cfg, откуда взяты). Учреждение, которое ещё не сохраняли, начинает не
    с нуля, а с последнего сохранённого (кроме папки и исключений — они у каждого свои)."""
    cfg = get_org(db, org_id)
    if db.value("SELECT 1 FROM org_settings WHERE org_id = :o LIMIT 1", o=org_id):
        return cfg, None
    last = db.one("SELECT s.org_id, o.name FROM org_settings s JOIN orgs o ON o.id = s.org_id "
                  "WHERE s.key = 'ad_saved_at' AND s.org_id <> :o ORDER BY s.value DESC LIMIT 1", o=org_id)
    if not last:
        return cfg, None
    src = get_org(db, last["org_id"])
    cfg.update({k: v for k, v in src.items() if k not in OWN_KEYS})
    return cfg, last["name"]


def base_taken(db, org_id, base):
    """Папка уже отдана другому учреждению (одна папка у двух — сотрудники перетекали бы туда-сюда)."""
    if not base.strip():
        return None
    for r in db.all("SELECT s.value, o.name FROM org_settings s JOIN orgs o ON o.id = s.org_id "
                    "WHERE s.key = 'ad_base' AND s.org_id <> :o AND s.value <> ''", o=org_id):
        if r["value"].replace(" ", "").lower() == base.replace(" ", "").lower():
            return r["name"]
    return None


def lines(text):
    return [x.strip() for x in str(text or "").splitlines() if x.strip()]


# ---------- настройки для приложений ----------

def zayavki_cfg(cfg, org_cfg):
    """Настройки в том виде, в каком их ждёт загрузка «Заявок» (zayavki.services.ad_sync)."""
    out = {k: cfg.get(k, "") for k in DEFAULTS}
    out.update(ad_base=org_cfg.get("ad_base", ""), ad_exclude_ous=org_cfg.get("ad_exclude_ous", ""),
               ad_exclude_logins=org_cfg.get("ad_exclude_logins", ""))
    return out


def asset_cfg(cfg, org_cfg):
    """Настройки в том виде, в каком их ждёт загрузка «Учёта ИТ» (adsync.merge_config)."""
    hosts = [h for h in (cfg.get("ad_server") or "").replace(";", ",").replace(" ", ",").split(",") if h]
    timeout = int(cfg.get("ad_timeout") or 10) * 1000
    return {
        "enabled": bool(hosts), "server": hosts[0] if hosts else "", "port": int(cfg.get("ad_port") or 0),
        "mode": {"ldaps": "ldaps", "starttls": "starttls"}.get(cfg.get("ad_tls"), "plain"),
        "baseDn": cfg.get("ad_root") or ldap.dc_root(org_cfg.get("ad_base", "")), "userBase": "",
        "user": cfg.get("ad_user", ""), "password": cfg.get("ad_password", ""),
        "connectTimeout": timeout, "opTimeout": max(timeout, 30000),
        "ou": (org_cfg.get("asset_ou") or "").strip() or org_cfg.get("ad_base", ""),
        "subtree": org_cfg.get("asset_subtree", "1") == "1",
        "markAttr": org_cfg.get("asset_mark_attr") or "employeeType",
        "markValue": org_cfg.get("asset_mark_value") or "ok",
        "skipDisabled": org_cfg.get("asset_skip_disabled", "1") == "1",
    }


# ---------- загрузка сотрудников ----------

def run_sync(db, user=None, force=False):
    """Загрузить сотрудников из AD во все приложения. Возвращает dict(ok, summary, parts=[(приложение, итог)])."""
    if not _lock.acquire(blocking=False):
        return dict(ok=False, summary="Загрузка из AD уже идёт", parts=[])
    try:
        put_setting(db, "ad_last_try", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        cfg = get_settings(db)
        org_rows = db.all("SELECT * FROM orgs ORDER BY sort, name")
        orgs = [dict(o, ad=get_org(db, o["id"])) for o in org_rows]
        parts, ok = [], True
        if not cfg["ad_server"].strip():
            return dict(ok=False, summary="Подключение к AD не настроено", parts=[])
        if not any(o["ad"]["ad_base"].strip() for o in orgs):
            return dict(ok=False, summary="Ни у одного учреждения не указана папка AD", parts=[])
        for app in apps.all_apps():
            try:
                one_ok, text = app.ad_sync(cfg, orgs, user, force)
            except Exception as e:  # noqa: BLE001 — сбой одного приложения не должен остановить другое
                traceback.print_exc()
                one_ok, text = False, f"ошибка: {e}"
            ok = ok and one_ok
            parts.append((app.title, text))
        summary = " | ".join(f"{t}: {s}" for t, s in parts)
        db.run("INSERT INTO ad_sync_log(user_id, ok, summary, details) VALUES(:u, :ok, :s, CAST(:d AS jsonb))",
               u=user["id"] if user else None, ok=ok, s=summary,
               d=json.dumps(dict(parts=parts), ensure_ascii=False))
        return dict(ok=ok, summary=summary, parts=parts)
    finally:
        _lock.release()


def log(db, limit=15):
    return db.all("SELECT l.*, u.name AS who FROM ad_sync_log l LEFT JOIN users u ON u.id = l.user_id "
                  "ORDER BY l.id DESC LIMIT :n", n=limit)


RETRY_MIN = 5          # загрузка не удалась (мигнула сеть) — повторить через 5 минут, а не через ad_interval
RETRY_TIMES = 2        # столько быстрых повторов подряд; дальше — обычный интервал (сеть лежит долго)
ALERT_ACK = "ui_ad_alert_ack"  # id сбоя, который администратор уже видел (плашка на главном экране)


def _fails_in_row(db):
    """Сколько последних загрузок подряд не удались."""
    return db.value("SELECT count(*) FROM ad_sync_log WHERE NOT ok AND id > "
                    "coalesce((SELECT max(id) FROM ad_sync_log WHERE ok), 0)") or 0


def _due(cfg, fails=0):
    try:
        iv = int(cfg["ad_interval"] or 0)
    except ValueError:
        return False
    if iv <= 0 or not cfg["ad_server"]:
        return False
    try:
        last = datetime.strptime(cfg["ad_last_try"], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return True
    wait = min(iv, RETRY_MIN) if 0 < fails <= RETRY_TIMES else iv
    return datetime.now() - last >= timedelta(minutes=wait)


def alert_needed(db):
    """Плашка «Ошибка загрузки из AD»: последние загрузки не удались, и администратор этого ещё не видел
    (не открывал страницу AD и не скрыл плашку). Новый сбой после удачной загрузки — плашка снова."""
    start = db.value("SELECT min(id) FROM ad_sync_log WHERE NOT ok AND id > "
                     "coalesce((SELECT max(id) FROM ad_sync_log WHERE ok), 0)")
    if not start:
        return False
    ack = db.value("SELECT value FROM settings WHERE key = :k", k=ALERT_ACK) or ""
    return not (ack.isdigit() and int(ack) >= start)


def ack_alert(db):
    """Администратор увидел сбой (открыл страницу AD или нажал × на плашке)."""
    last = db.value("SELECT max(id) FROM ad_sync_log WHERE NOT ok")
    if last:
        put_setting(db, ALERT_ACK, last)


def start_scheduler(pool):
    """Фоновая загрузка раз в ad_interval минут."""
    def loop():
        while True:
            time.sleep(60)
            try:
                with pool.connection() as db:
                    if _due(get_settings(db), _fails_in_row(db)):
                        run_sync(db)
            except Exception:  # noqa: BLE001 — фоновый поток не должен падать (например, база недоступна)
                traceback.print_exc()

    threading.Thread(target=loop, name="ad-sync", daemon=True).start()
