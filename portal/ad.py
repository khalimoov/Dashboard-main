"""Active Directory в портале: одно подключение на всё, у каждого учреждения — своя папка (OU) и отбор, загрузка
сотрудников в общий список портала (core.employees) и в приложения, расписание и журнал.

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
    ad_root="",                # корень домена: DC=corp,DC=local — там ищутся учётки для входа
    ad_timeout="10",           # секунд на подключение
    ad_fio_attr="description",  # где Ф.И.О. — description | displayName | cn | parts (одно на весь портал)
    ad_disabled_removed="1",   # «Заявки»: отключённая учётка = сотрудник уволен
    ad_interval="60",          # минут между автозагрузками; 0 — только вручную
    ad_last_try="",
)
ORG_DEFAULTS = dict(
    ad_base="",                # папка учреждения: OU=Филиал-1,DC=corp,DC=local
    ad_exclude_ous="",         # папки, из которых не загружать — по одной в строке (для всех разделов)
    ad_exclude_logins="",      # логины, которые не загружать — по одной в строке (для всех разделов)
    ad_extra_logins="",        # логины вне папки, которые загружать в это учреждение — по одной в строке
    ad_extra_ous="",           # ещё папки (DN), из которых загружать в это учреждение — по одной в строке
    asset_mark_attr="employeeType",  # признак учётки AD (имя атрибута)…
    asset_mark_value="ok",           # …и его значение: задан — во все разделы только учётки с ним, пуст — все
    # прежние настройки «Учёта» (своя папка, вложенные, без отключённых) больше не используются: одна папка
    # учреждения со всеми вложенными, отключённых «Учёт» не берёт
    asset_ou="",
    asset_subtree="1",
    asset_skip_disabled="1",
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
    cfg["ad_root"] = ldap.norm_dn(cfg["ad_root"])  # «DC=corp, DC=local» — пробелы ldap3 не принимает
    if not cfg["ad_root"]:  # корень домена — из папки любого учреждения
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
    return norm_org(cfg)


def norm_org(cfg):
    """Адреса папок учреждения — без лишних пробелов (см. ldap.norm_dn)."""
    for k in ("ad_base", "asset_ou"):
        if k in cfg:
            cfg[k] = ldap.norm_dn(cfg[k])
    for k in ("ad_exclude_ous", "ad_extra_ous"):
        if k in cfg:
            cfg[k] = "\n".join(ldap.norm_dn(x) for x in lines(cfg[k]))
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
OWN_KEYS = ("ad_base", "asset_ou", "ad_exclude_ous", "ad_extra_logins", "ad_extra_ous")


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
               ad_exclude_logins=org_cfg.get("ad_exclude_logins", ""),
               ad_extra_logins=org_cfg.get("ad_extra_logins", ""), ad_extra_ous=org_cfg.get("ad_extra_ous", ""),
               ad_mark_attr=(org_cfg.get("asset_mark_attr") or "").strip(),
               ad_mark_value=(org_cfg.get("asset_mark_value") or "").strip(),
               ad_mark_only="1" if org_cfg.get("asset_mark_attr", "").strip() and org_cfg.get("asset_mark_value", "").strip()
               else "0")
    return out


def org_records(cfg, orgs, o, guid=""):
    """Одно правило для всех разделов: учётки папки учреждения o без исключённых папок и логинов, а если у
    учреждения задан признак — только с ним; папка другого учреждения внутри этой — её люди достаются ему.
    Внутри zs.shared_fetch() папка читается из AD один раз на весь портал.
    guid — только эта учётка. -> (записи, настройки zayavki_cfg)"""
    from zayavki.services import ad_sync as zs
    base = o["ad"]["ad_base"].strip()
    bases = [x["ad"]["ad_base"].strip() for x in orgs if x["ad"]["ad_base"].strip()]
    inner = [b for b in bases if b.lower() != base.lower() and zs.is_under(b, base)]
    zcfg = zayavki_cfg(cfg, o["ad"])
    return [r for r in zs.fetch(zcfg, guid) if not zs.excluded(zcfg, r["dn"], r["login"])
            and not any(zs.is_under(r["dn"], b) for b in inner)], zcfg


def asset_cfg(cfg, org_cfg):
    """Настройки в том виде, в каком их ждёт загрузка «Athena» (adsync.merge_config)."""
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
        from zayavki.services import ad_sync as zs
        with zs.shared_fetch():  # папка учреждения читается из AD один раз — общий список и «Заявки» берут один ответ
            one_ok, text = employees_sync(db, cfg, orgs, force)
            ok = ok and one_ok
            parts.append(("Сотрудники учреждений", text))
            for app in apps.all_apps():
                try:
                    one_ok, text = app.ad_sync(cfg, orgs, user, force)
                except Exception as e:  # noqa: BLE001 — сбой одного приложения не должен остановить другое
                    traceback.print_exc()
                    one_ok, text = False, f"ошибка: {e}"
                ok = ok and one_ok
                parts.append((app.title, text))
        from . import employees
        employees.link_apps()  # новые сотрудники «Заявок» и «Учёта» — в общий список
        summary = " | ".join(f"{t}: {s}" for t, s in parts)
        db.run("INSERT INTO ad_sync_log(user_id, ok, summary, details) VALUES(:u, :ok, :s, CAST(:d AS jsonb))",
               u=user["id"] if user else None, ok=ok, s=summary,
               d=json.dumps(dict(parts=parts), ensure_ascii=False))
        return dict(ok=ok, summary=summary, parts=parts)
    finally:
        _lock.release()


ONE_WAIT = 20  # секунд ждать, пока закончится общая загрузка, прежде чем загрузить одну учётку


def sync_one(db, guid):
    """Одна учётка — сразу во все разделы, не дожидаясь расписания: её только что завели или исправили в «AD»
    (views/adm.py). Отбор тот же, что у общей загрузки (org_records), остальных сотрудников не трогает.
    -> dict(ok, loaded, text); loaded = False — под правила загрузки учётка не подходит."""
    if not guid:  # пустой — это уже «вся папка» (org_records)
        return dict(ok=False, loaded=False, text="AD не вернул идентификатор учётки — в разделах появится по расписанию")
    if not _lock.acquire(timeout=ONE_WAIT):
        return dict(ok=False, loaded=False, text="сейчас идёт общая загрузка из AD — в разделах появится со следующей")
    try:
        cfg = get_settings(db)
        orgs = [dict(o, ad=get_org(db, o["id"])) for o in db.all("SELECT * FROM orgs ORDER BY sort, name")]
        from zayavki.services import ad_sync as zs
        from . import employees
        for o in orgs:
            if not o["ad"]["ad_base"].strip():
                continue
            found, zcfg = org_records(cfg, orgs, o, guid)
            if not found:
                continue
            rec = found[0]
            rec["marked"] = zs.has_mark(zcfg, rec)
            employees.sync(db, o["id"], [rec], disabled_left=cfg.get("ad_disabled_removed", "1") == "1", partial=True)
            done, bad = [], []
            for app in apps.all_apps():
                fn = getattr(app, "ad_sync_one", None)
                if not fn:
                    continue
                try:
                    if fn(cfg, o, rec):
                        done.append(app.title)
                except Exception as e:  # noqa: BLE001 — сбой одного раздела не мешает остальным
                    traceback.print_exc()
                    bad.append(f"{app.title}: {e}")
            employees.link_apps()
            text = f"{o['name']}: загружено в " + ", ".join(["список сотрудников"] + done)
            if bad:
                text += "; не вышло — " + "; ".join(bad) + " (повторится по расписанию)"
            return dict(ok=not bad, loaded=True, text=text)
        return dict(ok=False, loaded=False, text="в Athena и Mercury не загружено: не выбрано учреждение "
                                                 "или папка учётки не входит в загрузку")
    finally:
        _lock.release()


def employees_sync(db, cfg, orgs, force=False):
    """«Сотрудники учреждений» (core.employees, portal/employees.py) — по тому же правилу, что и разделы
    (org_records). -> (ok, итог)"""
    from zayavki.services import ad_sync as zs
    from . import employees
    parts, ok = [], True
    for o in orgs:
        if not o["ad"]["ad_base"].strip():
            continue
        try:
            found, zcfg = org_records(cfg, orgs, o)
            for r in found:
                r["marked"] = zs.has_mark(zcfg, r)
            res = employees.sync(db, o["id"], found, force=force, disabled_left=cfg.get("ad_disabled_removed", "1") == "1")
            parts.append(employees.summary(o["name"], res)
                         + (f" (признак {zcfg['ad_mark_attr']} = {zcfg['ad_mark_value']})" if zcfg["ad_mark_only"] == "1" else ""))
            ok = ok and not res["blocked"]
        except Exception as e:  # noqa: BLE001 — сбой одного учреждения не останавливает остальные
            ok = False
            parts.append(f"{o['name']}: {e}")
    return ok, "; ".join(parts) or "ни у одного учреждения не указана папка AD"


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
