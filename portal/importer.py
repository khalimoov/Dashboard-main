"""Перенос данных из прежних программ в IT-Portal.

1. restore_schema: база «Заявок» (zayavki) и база «Учёта» (asset_it) копируются целиком в схемы zayavki и asset
   новой базы: pg_dump старой -> psql в новую (в схему public) -> public переименовывается в нужную схему.
   Старые базы только читаются.
2. merge: после запуска миграций (run.build) — общие пользователи, учреждения и настройки AD:
   - учреждения связываются по названию (orgs.reconcile);
   - пользователи «Заявок» и «Учёта» объединяются по логину; пароль — из «Заявок», пароль из «Учёта» тоже
     подходит (password_hash_alt), после входа остаётся один;
   - подключение к AD — из «Заявок» (если там пусто — из «Учёта»), папки и исключения учреждений — оттуда же,
     признак отбора для «Учёта» — из «Учёта».
"""
import json
import os
import shutil
import subprocess
import tempfile

from . import ad, ldap
from .apps import norm


class ImportError_(RuntimeError):
    pass


# ------------------------------------------------------------------ откуда брать подключение

def read_env_file(path):
    """server/.env «Athena»: PGHOST, PGPORT, PGDATABASE, PGUSER, PGPASSWORD."""
    out = {}
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip()
    return dict(host=out.get("PGHOST", "localhost"), port=int(out.get("PGPORT", "5432") or 5432),
                database=out.get("PGDATABASE", "asset_it"), user=out.get("PGUSER", "asset_it"),
                password=out.get("PGPASSWORD", ""))


def read_zayavki_config(path):
    """config.ini «Mercury»: раздел [database]."""
    import configparser
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(path, encoding="utf-8")
    g = lambda k, d="": ini.get("database", k, fallback=d)  # noqa: E731
    return dict(host=g("host", "127.0.0.1"), port=int(g("port", "5432") or 5432), database=g("name", "zayavki"),
                user=g("user", "zayavki"), password=g("password"))


def parse_dsn(text):
    """host=... port=... dbname=... user=... password=..."""
    parts = dict(p.split("=", 1) for p in text.split() if "=" in p)
    return dict(host=parts.get("host", "localhost"), port=int(parts.get("port", "5432")),
                database=parts.get("dbname") or parts.get("database", ""), user=parts.get("user", ""),
                password=parts.get("password", ""))


# ------------------------------------------------------------------ pg_dump -> схема

def find_pg_tool(name, pg_bin=None):
    exe = name + (".exe" if os.name == "nt" else "")
    if pg_bin:
        p = os.path.join(pg_bin, exe)
        if os.path.exists(p):
            return p
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":  # PostgreSQL для Windows кладёт утилиты сюда, в PATH их обычно нет
        base = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "PostgreSQL")
        if os.path.isdir(base):
            for ver in sorted(os.listdir(base), key=lambda v: int(v) if v.isdigit() else 0, reverse=True):
                p = os.path.join(base, ver, "bin", exe)
                if os.path.exists(p):
                    return p
    raise ImportError_(f"Не найдена утилита {name} (PostgreSQL). Укажите папку: --pg-bin \"C:\\Program Files\\PostgreSQL\\18\\bin\"")


def _env(params):
    e = dict(os.environ)
    e.update(PGHOST=str(params["host"]), PGPORT=str(params["port"]), PGDATABASE=params["database"],
             PGUSER=params["user"], PGPASSWORD=params["password"] or "", PGCLIENTENCODING="UTF8")
    return e


def schema_has_data(db, schema, table):
    return bool(db.value("SELECT to_regclass(:t) IS NOT NULL", t=f"{schema}.{table}")) and \
        bool(db.value(f"SELECT EXISTS (SELECT 1 FROM {schema}.{table})"))


def restore_schema(db, target, source, schema, pg_bin=None, log=print, dump_file=None):
    """Скопировать схему public базы source в схему schema базы target (db — подключение к target).
    dump_file — готовая копия схемы public старой базы (pg_dump --schema=public --format=plain): так переносят базу,
    до которой отсюда не достучаться (напр. старый «Учёт» в своём контейнере Docker), — source тогда не нужен."""
    if db.value("SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'v', 'S')"):
        raise ImportError_("В схеме public новой базы уже есть таблицы — перенос делается в пустую public")
    psql = find_pg_tool("psql", pg_bin)
    if dump_file and not os.path.isfile(dump_file):
        raise ImportError_(f"Нет файла {dump_file}")
    with tempfile.TemporaryDirectory() as tmp:
        dump = dump_file or os.path.join(tmp, f"{schema}.sql")
        if dump_file:
            log(f"  {schema}: копия из файла {dump_file}…")
        else:
            log(f"  {schema}: копия базы {source['database']} ({source['host']}:{source['port']})…")
            r = subprocess.run([find_pg_tool("pg_dump", pg_bin), "--schema=public", "--no-owner", "--no-privileges",
                                "--format=plain", "--encoding=UTF8", f"--file={dump}"], env=_env(source),
                               capture_output=True, text=True)
            if r.returncode:
                raise ImportError_(f"pg_dump {source['database']}: {r.stderr.strip()}")
        db.run(f"DROP SCHEMA IF EXISTS {schema} CASCADE")
        r = subprocess.run([psql, "--quiet", "--no-psqlrc", "--set=ON_ERROR_STOP=0", f"--file={dump}"],
                           env=_env(target), capture_output=True, text=True, encoding="utf-8", errors="replace")
        errors = [x for x in (r.stderr or "").splitlines() if "ERROR" in x and "already exists" not in x]
        if errors:
            log("    предупреждения psql:\n      " + "\n      ".join(errors[:10]))
    db.run(f"ALTER SCHEMA public RENAME TO {schema}")
    db.run("CREATE SCHEMA public")
    n = db.value("SELECT count(*) FROM pg_tables WHERE schemaname = :s", s=schema)
    log(f"  {schema}: перенесено таблиц — {n}")


# ------------------------------------------------------------------ пользователи и настройки

def merge(db, log=print):
    """Общие пользователи и настройки AD из перенесённых схем (после миграций и orgs.reconcile)."""
    org_by_z = {r["zayavki_org_id"]: r["id"] for r in db.all("SELECT id, zayavki_org_id FROM orgs "
                                                              "WHERE zayavki_org_id IS NOT NULL")}
    org_by_a = {r["asset_org_id"]: r["id"] for r in db.all("SELECT id, asset_org_id FROM orgs "
                                                            "WHERE asset_org_id IS NOT NULL")}
    people = {}
    for u in db.all("SELECT * FROM zayavki.users WHERE deleted_at IS NULL AND core_user_id IS NULL ORDER BY id"):
        people.setdefault(u["login"].lower(), {})["z"] = u
    for s in db.all("SELECT s.*, COALESCE(r.perms, '[]'::jsonb) AS rperms FROM asset.staff s "
                    "LEFT JOIN asset.role r ON r.id = s.role_id "
                    "WHERE s.login IS NOT NULL AND s.login <> '' AND s.core_user_id IS NULL ORDER BY s.id"):
        people.setdefault(ldap.login_key(s["login"]) if s["auth"] == "ad" else s["login"].lower(), {})["a"] = s
    added = linked = 0
    for key, p in people.items():
        z, a = p.get("z"), p.get("a")
        login = z["login"] if z else (ldap.login_key(a["login"]) if a["auth"] == "ad" else a["login"])
        src = z["source"] if z else ("ad" if a["auth"] == "ad" else "local")
        name = (z["name"] if z else "") or (a["full_name"] if a else "") or login
        h = (z["password_hash"] if z and src == "local" else "") or ""
        h_alt = (a["pass_hash"] or "") if a and src == "local" else ""
        if not h:
            h, h_alt = h_alt, ""
        perms = a["rperms"] if a else []
        if isinstance(perms, str):
            perms = json.loads(perms)
        is_admin = bool(z and z["role"] == "admin" and z["all_orgs"]) or ("admin" in (perms or []))
        org = (org_by_z.get(z["org_id"]) if z else None) or (org_by_a.get(a["org_id"]) if a else None)
        active = bool((z and z["active"]) or (a and a["active"]))
        existing = db.one("SELECT * FROM users WHERE lower(login) = lower(:l) AND deleted_at IS NULL", l=login)
        if existing:
            uid = existing["id"]
            if not existing["last_login_at"] and h:  # заведён при установке и ещё не входил — пароль из переноса
                db.run("UPDATE users SET password_hash = :h, password_hash_alt = :h2, source = :s, name = :n, "
                       "must_change_password = false, is_admin = is_admin OR :adm WHERE id = :id",
                       h=h, h2=h_alt if h_alt != h else "", s=src, n=name, adm=is_admin, id=uid)
        else:
            uid = db.insert("INSERT INTO users(login, name, source, password_hash, password_hash_alt, "
                            "must_change_password, is_admin, org_id, active) "
                            "VALUES(:l, :n, :s, :h, :h2, :m, :adm, :o, :act) RETURNING id",
                            l=login, n=name, s=src, h=h, h2=h_alt if h_alt != h else "",
                            m=bool(z and z["must_change_password"]) if src == "local" else False,
                            adm=is_admin, o=org, act=active)
            added += 1
        if z:
            db.run("UPDATE zayavki.users SET core_user_id = :c WHERE id = :id", c=uid, id=z["id"])
            linked += 1
        if a:
            db.run("UPDATE asset.staff SET core_user_id = :c, login = :l WHERE id = :id", c=uid, l=login, id=a["id"])
            linked += 1
    log(f"  пользователи: новых в портале — {added}, связано профилей приложений — {linked}")
    if not db.value("SELECT count(*) FROM users WHERE is_admin AND active AND deleted_at IS NULL"):
        log("  [ВНИМАНИЕ] среди перенесённых нет администратора портала — назначьте: python manage.py create-admin")

    # ---- подключение к AD
    have = {r["key"] for r in db.all("SELECT key FROM settings WHERE starts_with(key, 'ad_') AND value <> ''")}
    zs = {r["key"]: r["value"] for r in db.all("SELECT key, value FROM zayavki.settings WHERE starts_with(key, 'ad_')")}
    al = db.value("SELECT value::text FROM asset.setting WHERE key = 'ldap'")
    al = json.loads(al) if al else {}
    conn = {k: zs.get(k, "") for k in ad.DEFAULTS if k not in ("ad_last_try", "ad_root", "ad_timeout")}
    if not (conn.get("ad_server") or "").strip() and al.get("server"):
        conn.update(ad_server=al.get("server", ""), ad_port=str(al.get("port") or ""),
                    ad_tls={"ldaps": "ldaps", "starttls": "starttls"}.get(al.get("mode"), "none"),
                    ad_user=al.get("user", ""), ad_password=al.get("password", ""))
    if al.get("baseDn"):
        conn["ad_root"] = ldap.dc_root(al["baseDn"])
    put = 0
    for k, v in conn.items():
        if k not in have and str(v or "").strip():
            ad.put_setting(db, k, v)
            put += 1
    # ---- папки учреждений
    for o in db.all("SELECT * FROM orgs"):
        cur = ad.get_org(db, o["id"])
        new = {}
        if o["zayavki_org_id"]:
            for r in db.all("SELECT key, value FROM zayavki.org_settings WHERE org_id = :z AND key IN "
                            "('ad_base', 'ad_exclude_ous', 'ad_exclude_logins')", z=o["zayavki_org_id"]):
                if r["value"] and not cur.get(r["key"]):
                    new[r["key"]] = r["value"]
        if o["asset_org_id"]:
            v = db.value("SELECT value::text FROM asset.org_setting WHERE org_id = :a AND key = 'ldap'",
                         a=o["asset_org_id"])
            load = json.loads(v) if v else {}
            if load:
                ou = (load.get("ou") or load.get("baseDn") or "").strip()
                base = new.get("ad_base") or cur.get("ad_base") or ""
                if ou and norm(ou) != norm(base):
                    if not base and "=" in ou:
                        new["ad_base"] = ou  # у «Заявок» папки нет — общей становится папка «Учёта»
                    else:
                        new["asset_ou"] = ou
                new.update(asset_mark_attr=load.get("markAttr") or "employeeType",
                           asset_mark_value=load.get("markValue") or "ok",
                           asset_subtree="1" if load.get("subtree", True) else "0",
                           asset_skip_disabled="1" if load.get("skipDisabled", True) else "0")
        for k, v in new.items():
            ad.put_org(db, o["id"], k, v)
            put += 1
    log(f"  настройки AD: перенесено значений — {put}")
