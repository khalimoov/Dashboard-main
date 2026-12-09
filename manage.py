"""Обслуживание IT-Portal.

    python manage.py setup-db
        завести в PostgreSQL пользователя и базу it_portal (спросит пароль суперпользователя postgres)
        и записать подключение в config.ini — один раз при установке

    python manage.py migrate
        создать / обновить таблицы всех схем (делается и при каждом запуске run.py)

    python manage.py import --zayavki-config C:\\Projects\\zayavki\\config.ini --asset-env "C:\\Projects\\Asset IT\\server\\.env"
    python manage.py import --zayavki "host=127.0.0.1 dbname=zayavki user=zayavki password=..." \\
                            --asset "host=127.0.0.1 dbname=asset_it user=asset_it password=..."
        перенести данные прежних программ (старые базы только читаются). Схемы zayavki и asset новой базы
        заменяются целиком — только пока в них нет своих данных (или с --replace).

    python manage.py create-admin LOGIN [--name "Фамилия И.О."]
        завести администратора портала или сделать им существующего (свой пароль спросит)

    python manage.py backup [ПАПКА]
        резервная копия (папка — [backup] dir): база и ключи cookie — в .zip, сканы и файлы (заявки, новости, чат,
        накладные) — в хранилище store/ рядом, каждый файл один раз; старые копии сверх [backup] keep удаляются.
        На сервере запускается каждую ночь (it-portal-backup.timer)

    python manage.py restore-files АРХИВ.zip [--store ПАПКА]
        после pg_restore базы из этой копии: сканы и файлы из хранилища — обратно в базу и в data/ (README)

    python manage.py setup-roles
        свой пользователь базы у каждого приложения: пишет только в свою схему (спросит пароль postgres)
"""
import argparse
import getpass
import os
import sys

import run  # пути к пакетам и сборка сайта


def _cfg():
    from portal.config import Config
    return Config()


def cmd_setup_db(args):
    """Завести в PostgreSQL пользователя и базу (нужен пароль суперпользователя — он нигде не сохраняется)
    и вписать подключение в config.ini."""
    import configparser
    import re
    import secrets

    import pg8000.native
    from portal.config import ROOT_DIR
    path = os.path.join(ROOT_DIR, "config.ini")
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(path, encoding="utf-8")
    if not ini.has_section("database"):
        ini.add_section("database")
    host = args.host or ini.get("database", "host", fallback="127.0.0.1")
    port = int(args.port or ini.get("database", "port", fallback="5432"))
    name = args.db or ini.get("database", "name", fallback="it_portal")
    user = args.user or ini.get("database", "user", fallback="it_portal")
    if not (re.fullmatch(r"[a-z_][a-z0-9_]*", name) and re.fullmatch(r"[a-z_][a-z0-9_]*", user)):
        sys.exit("Имя базы и пользователя — строчная латиница, цифры и подчёркивание")
    supass = os.environ.get("PGSUPERPASS") or getpass.getpass(f"Пароль суперпользователя PostgreSQL «{args.superuser}»: ")
    su = pg8000.native.Connection(user=args.superuser, password=supass, host=host, port=port, database="postgres")
    password = ini.get("database", "password", fallback="") or secrets.token_urlsafe(18)
    lit = lambda v: "'" + v.replace("'", "''") + "'"  # noqa: E731
    if su.run("SELECT 1 FROM pg_roles WHERE rolname = :u", u=user):
        su.run(f"ALTER ROLE {user} WITH LOGIN PASSWORD {lit(password)}")
        print(f"Пользователь {user} уже был — пароль обновлён")
    else:
        su.run(f"CREATE ROLE {user} WITH LOGIN PASSWORD {lit(password)}")
        print(f"Создан пользователь {user}")
    if su.run("SELECT 1 FROM pg_database WHERE datname = :d", d=name):
        print(f"База {name} уже есть")
    else:
        su.run(f"CREATE DATABASE {name} OWNER {user} ENCODING 'UTF8' TEMPLATE template0")
        print(f"Создана база {name}")
    su.close()
    for k, v in (("host", host), ("port", str(port)), ("name", name), ("user", user), ("password", password)):
        ini.set("database", k, v)
    with open(path, "w", encoding="utf-8") as f:
        ini.write(f)
    print(f"Подключение записано в {path}. Дальше: python manage.py import … (перенос данных) или python run.py")


def cmd_migrate(args):
    run.build(_cfg(), background=False)
    print("База в актуальном состоянии")


def cmd_import(args):
    from portal import db as pdb, importer
    cfg = _cfg()
    z = (importer.parse_dsn(args.zayavki) if args.zayavki else
         importer.read_zayavki_config(args.zayavki_config) if args.zayavki_config else None)
    a = (importer.parse_dsn(args.asset) if args.asset else
         importer.read_env_file(args.asset_env) if args.asset_env else
         dict(dump=os.path.abspath(args.asset_dump)) if args.asset_dump else None)
    if not z and not a:
        sys.exit("Укажите, откуда переносить: --zayavki-config / --zayavki и (или) --asset-env / --asset / --asset-dump")
    pool = pdb.Pool(cfg.database, schema="core")
    with pool.connection() as db:
        pdb.migrate(db)
        for params, schema, table in ((z, "zayavki", "requests"), (a, "asset", "item")):
            if not params:
                continue
            if importer.schema_has_data(db, schema, table) and not args.replace:
                sys.exit(f"В схеме {schema} уже есть данные. Перенести заново, заменив их: --replace")
            # профили пользователей приложения ссылаются на core.users — при замене схемы связи пропадают
            importer.restore_schema(db, cfg.database, params, schema, pg_bin=args.pg_bin, dump_file=params.get("dump"))
        # одно и то же учреждение в программах названо по-разному: «Учёт» — «Основное», «Заявки» — «Филиал-1»
        for m in args.map_org or []:
            old, _, new = m.partition("=")
            for schema, table in (("asset", "org"), ("zayavki", "orgs")):
                if db.value("SELECT to_regclass(:t) IS NOT NULL", t=f"{schema}.{table}"):
                    n = db.run(f"UPDATE {schema}.{table} SET name = :new WHERE name = :old", new=new.strip(),
                               old=old.strip())
                    if n and table == "orgs":
                        db.run("UPDATE zayavki.orgs SET name_key = lower(name) WHERE name = :new", new=new.strip())
                    if n:
                        print(f"  {schema}: учреждение «{old.strip()}» -> «{new.strip()}»")
    print("Миграции и учреждения…")
    run.build(cfg, background=False, first_admin=False)
    with pool.connection() as db:
        importer.merge(db)
        run.ensure_admin(db)  # только если пользователей не оказалось вовсе
    print("Готово. Запустите: python run.py")


def cmd_create_admin(args):
    from portal import db as pdb, passwords
    cfg = _cfg()
    run.build(cfg, background=False)
    pool = pdb.Pool(cfg.database, schema="core")
    with pool.connection() as db:
        u = db.one("SELECT * FROM users WHERE lower(login) = lower(:l) AND deleted_at IS NULL", l=args.login)
        if u:
            db.run("UPDATE users SET is_admin = true, active = true WHERE id = :id", id=u["id"])
            print(f"«{u['login']}» — администратор портала")
            if u["source"] == "ad" or not args.password:
                return
        pw = getpass.getpass("Пароль (не меньше 8 символов): ")
        if passwords.weak_reason(pw, args.login):
            sys.exit(passwords.weak_reason(pw, args.login))
        if u:
            db.run("UPDATE users SET password_hash = :h, password_hash_alt = '', must_change_password = false "
                   "WHERE id = :id", h=passwords.make(pw), id=u["id"])
        else:
            org = db.value("SELECT id FROM orgs ORDER BY sort, id LIMIT 1")
            db.run("INSERT INTO users(login, name, source, password_hash, is_admin, org_id) "
                   "VALUES(:l, :n, 'local', :h, true, :o)", l=args.login, n=args.name or args.login,
                   h=passwords.make(pw), o=org)
        print(f"Готово: «{args.login}» — администратор портала. Доступ к приложениям выдайте себе в «Пользователях»")


def cmd_set_owner(args):
    """Сделать главным администратором портала другого (например, если прежний уходит)."""
    from portal import db as pdb
    cfg = _cfg()
    run.build(cfg, background=False)
    pool = pdb.Pool(cfg.database, schema="core")
    with pool.connection() as db:
        u = db.one("SELECT * FROM users WHERE lower(login) = lower(:l) AND deleted_at IS NULL", l=args.login)
        if not u:
            sys.exit(f"Нет пользователя «{args.login}»")
        with db.tx():
            db.run("UPDATE users SET is_owner = false WHERE is_owner")
            db.run("UPDATE users SET is_owner = true, is_admin = true, active = true WHERE id = :id", id=u["id"])
        print(f"Готово: «{u['login']}» ({u['name']}) — главный администратор портала")


def _console_encoding():
    """Кодировка консоли для сообщений PostgreSQL: в консоли Windows обычно 866, иначе вместо русского — «кракозябры».
    Сам скрипт (portal/roles.py) — только латиница, поэтому кодировка ему не важна."""
    if os.name != "nt":
        return "UTF8"
    try:
        import ctypes
        cp = ctypes.windll.kernel32.GetConsoleOutputCP()
    except (AttributeError, OSError):
        cp = 0
    return {866: "WIN866", 1251: "WIN1251", 65001: "UTF8"}.get(cp, "UTF8")


def cmd_setup_roles(args):
    """Свой пользователь базы у каждого приложения (portal/roles.py). SQL выполняет psql от суперпользователя:
    на Linux под root — через sudo-вход postgres (пароль не нужен), иначе psql сам спросит пароль postgres.
    Всё — одной транзакцией: при ошибке ничего не меняется. Пароли новых пользователей пишутся в config.ini."""
    import configparser
    import secrets
    import subprocess

    from portal import importer, roles
    from portal.config import ROOT_DIR, SCHEMAS
    path = os.path.join(ROOT_DIR, "config.ini")
    ini = configparser.ConfigParser(interpolation=None)
    ini.read(path, encoding="utf-8")
    if not ini.has_section("database"):
        sys.exit("Нет раздела [database] в config.ini — сначала python manage.py setup-db")
    admin = ini.get("database", "user", fallback="it_portal")
    dbname = ini.get("database", "name", fallback="it_portal")
    host = ini.get("database", "host", fallback="127.0.0.1")
    port = ini.get("database", "port", fallback="5432")
    passwords = {s: ini.get("database", f"password_{s}", fallback="") or secrets.token_urlsafe(18) for s in SCHEMAS}
    script = roles.sql(admin, dbname, SCHEMAS, passwords)
    psql = importer.find_pg_tool("psql", args.pg_bin)
    env = dict(os.environ, PGCLIENTENCODING=_console_encoding())  # сообщения psql — читаемо в консоли
    if os.name != "nt" and os.geteuid() == 0 and not args.superuser_password:
        cmd = ["runuser", "-u", args.superuser, "--", psql, "-X", "-q", "-d", dbname]  # вход postgres без пароля
    else:
        cmd = [psql, "-X", "-q", "-h", host, "-p", str(port), "-U", args.superuser, "-d", dbname]
        if os.environ.get("PGSUPERPASS"):
            env["PGPASSWORD"] = os.environ["PGSUPERPASS"]
        else:
            print(f"psql спросит пароль суперпользователя PostgreSQL «{args.superuser}» (он нигде не сохраняется)")
    r = subprocess.run(cmd, input=script, text=True, encoding="utf-8", env=env)
    if r.returncode:
        sys.exit("[ОШИБКА] Пользователи приложений не заведены — в базе ничего не изменено")
    for s in SCHEMAS:
        ini.set("database", f"user_{s}", roles.role(admin, s))
        ini.set("database", f"password_{s}", passwords[s])
    with open(path, "w", encoding="utf-8") as f:
        ini.write(f)
    if os.name != "nt":
        os.chmod(path, 0o600)
    print("Готово: у каждого приложения свой пользователь базы — " +
          ", ".join(f"{s}: {roles.role(admin, s)}" for s in SCHEMAS))
    print(f"Пароли записаны в {path}. Перезапустите программу (на сервере: systemctl restart it-portal)")


def cmd_restore_files(args):
    from portal import backup
    cfg = _cfg()
    try:
        r = backup.restore_files(cfg, args.archive, args.store)
    except (RuntimeError, OSError) as e:
        sys.exit(f"[ОШИБКА] {e}")
    if r["missing"]:
        sys.exit(f"[ВНИМАНИЕ] Не нашлось в хранилище файлов: {len(r['missing'])} — остальное восстановлено")


def cmd_backup(args):
    from portal import backup
    cfg = _cfg()
    try:
        backup.make(cfg, args.folder, pg_bin=args.pg_bin)
    except RuntimeError as e:
        sys.exit(f"[ОШИБКА] Резервная копия не сделана: {e}")
    if os.path.exists(os.path.join(cfg.data_dir, "vault.key")):
        print("Напоминание: data/vault.key (ключ скрытых заметок «Ссылок») в копию не входит — "
              "храните его отдельно, см. README «Резервные копии»")


def cmd_asset_recover(args):
    from portal import asset_recover
    try:
        asset_recover.recover(_cfg(), args.archive, apply=args.apply, pg_bin=args.pg_bin)
    except (RuntimeError, OSError) as e:
        sys.exit(f"[ОШИБКА] {e}")


def main():
    ap = argparse.ArgumentParser(description="Обслуживание IT-Portal")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("setup-db", help="завести пользователя и базу PostgreSQL, записать config.ini")
    p.add_argument("--host")
    p.add_argument("--port")
    p.add_argument("--db")
    p.add_argument("--user")
    p.add_argument("--superuser", default="postgres")
    p.set_defaults(fn=cmd_setup_db)
    sub.add_parser("migrate").set_defaults(fn=cmd_migrate)
    p = sub.add_parser("import")
    p.add_argument("--zayavki", help="подключение к базе «Заявок»: host=… dbname=… user=… password=…")
    p.add_argument("--zayavki-config", help="config.ini «Mercury» — подключение из него")
    p.add_argument("--asset", help="подключение к базе «Athena»: host=… dbname=… user=… password=…")
    p.add_argument("--asset-env", help="server/.env «Athena» — подключение из него")
    p.add_argument("--asset-dump", help="готовая копия базы «Athena»: pg_dump --schema=public --format=plain "
                                        "--no-owner --no-privileges (напр. из его контейнера Docker)")
    p.add_argument("--replace", action="store_true", help="заменить уже перенесённые данные")
    p.add_argument("--map-org", action="append", metavar="СТАРОЕ=НОВОЕ",
                   help="переименовать учреждение при переносе, чтобы оно совпало с другим приложением "
                        "(напр. «Основное=Филиал-1»); можно несколько раз")
    p.add_argument("--pg-bin", help="папка с pg_dump и psql")
    p.set_defaults(fn=cmd_import)
    p = sub.add_parser("create-admin")
    p.add_argument("login")
    p.add_argument("--name")
    p.add_argument("--password", action="store_true", help="задать и пароль существующему")
    p.set_defaults(fn=cmd_create_admin)
    p = sub.add_parser("set-owner", help="передать роль главного администратора портала")
    p.add_argument("login")
    p.set_defaults(fn=cmd_set_owner)
    p = sub.add_parser("setup-roles", help="свой пользователь базы у каждого приложения")
    p.add_argument("--superuser", default="postgres")
    p.add_argument("--superuser-password", action="store_true",
                   help="на Linux под root — входить по паролю, а не через sudo-вход postgres")
    p.add_argument("--pg-bin", help="папка с psql")
    p.set_defaults(fn=cmd_setup_roles)
    p = sub.add_parser("backup")
    p.add_argument("folder", nargs="?", help="куда (по умолчанию — [backup] dir из config.ini)")
    p.add_argument("--pg-bin")
    p.set_defaults(fn=cmd_backup)
    p = sub.add_parser("asset-recover", help="«Athena»: вернуть из копии стёртые типы, модели, категории")
    p.add_argument("archive", help="архив копии it-portal-….zip (сделанный ДО того, как пропали)")
    p.add_argument("--apply", action="store_true", help="записать (без него — только показать, что вернётся)")
    p.add_argument("--pg-bin")
    p.set_defaults(fn=cmd_asset_recover)
    p = sub.add_parser("restore-files", help="после pg_restore: сканы и файлы из хранилища копий — обратно")
    p.add_argument("archive", help="архив копии it-portal-….zip")
    p.add_argument("--store", help="папка хранилища (по умолчанию — store рядом с архивом)")
    p.set_defaults(fn=cmd_restore_files)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
