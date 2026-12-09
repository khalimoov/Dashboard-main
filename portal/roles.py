"""Свой пользователь базы у каждого приложения (python manage.py setup-roles).

Зачем: ошибка или взлом одного приложения не должны портить данные другого. Каждое приложение подключается своим
пользователем, он владеет только своей схемой и пишет только в неё; в чужие схемы — ровно то, что перечислено
в GRANTS (пользователи и учреждения портала, история приложений для журналов портала).

    <admin>_core     портал            схема core
    <admin>_zayavki  «Mercury»       схема zayavki
    <admin>_asset    «Athena»         схема asset
    <admin>_links    «Ссылки»          схема links
    <admin>_chat     чат               схема chat
    <admin>_kb       база знаний       схема kb
    <admin>_tasks    «Задачи»          схема tasks

<admin> — общий пользователь из config.ini ([database] user, обычно it_portal). Он остаётся «хозяином»: состоит во всех
ролях приложений и читает всё — им делаются резервные копии, перенос данных и обслуживание; сами приложения
под ним больше не работают.

Новое приложение: схема — в portal.config.SCHEMAS, что ему нужно из чужих схем — в GRANTS, затем
python manage.py setup-roles ещё раз (повторный запуск безопасен).
"""

# что приложению можно в чужих схемах: схема-приложение -> [(права, таблица)]
GRANTS = {
    "zayavki": [
        ("SELECT, REFERENCES", "core.users"),          # профиль «Заявок» ссылается на пользователя портала
        ("SELECT", "core.orgs"),
        ("SELECT", "core.settings"),                   # подключение к AD
        ("SELECT, INSERT, UPDATE", "core.org_settings"),  # папки и исключения AD учреждений
        ("SELECT, INSERT, REFERENCES", "core.employees"),  # общий список сотрудников (portal/employees.py link_apps)
    ],
    "asset": [
        ("SELECT, REFERENCES", "core.users"),
        ("SELECT", "core.orgs"),
        ("SELECT, INSERT, REFERENCES", "core.employees"),
    ],
    "links": [],
    "kb": [],
    # «Задачи»: исполнители и учреждения — портала; ПК и инв. номера заявок — записи «Athena»,
    # ремонт меняет их статус и пишет строку в их историю (portal/tasks/host.py)
    "tasks": [
        ("SELECT (id), REFERENCES (id)", "core.users"),
        ("SELECT (id), REFERENCES (id)", "core.orgs"),
        ("SELECT, INSERT, UPDATE, REFERENCES", "core.employees"),  # «Для кого», за кем техника; без AD — вручную
        ("SELECT", "asset.item"), ("SELECT", "asset.item_type"), ("SELECT", "asset.category"),
        ("SELECT", "asset.registry"), ("SELECT", "asset.model"), ("SELECT", "asset.person"),
        ("SELECT", "asset.department"), ("SELECT", "asset.place"), ("SELECT", "asset.spec"),
        ("SELECT (id, core_user_id, role_id, is_master, active)", "asset.staff"),
        ("UPDATE (status, status_date, status_note, master_id, updated_at, updated_by_name)", "asset.item"),
        ("INSERT", "asset.item_history"), ("UPDATE", "asset.item_history_id_seq"),
    ],  # авторов и правщиков (core.users) портал берёт сам — по id, без чтения чужой схемы
    # чат ссылается на пользователей портала; ФИО, фото и статус берёт сам портал (core), чату они не нужны —
    # только id и «активен» (канал «для всех»), без паролей
    "chat": [
        ("SELECT (id, active, deleted_at), REFERENCES (id)", "core.users"),
    ],
    # «Журналы» портала показывают историю приложений (portal/audit.py) — только чтение
    "core": [
        ("SELECT", "zayavki.history"), ("SELECT", "zayavki.request_employees"), ("SELECT", "zayavki.users"),
        ("SELECT", "zayavki.requests"), ("SELECT", "zayavki.orgs"), ("SELECT", "zayavki.categories"),
        ("SELECT", "asset.item_history"), ("SELECT", "asset.item"), ("SELECT", "asset.item_type"),
        ("SELECT", "asset.registry"), ("SELECT", "asset.org"), ("SELECT", "asset.deletion"),
    ],
}


def role(admin, schema):
    return f"{admin}_{schema}"


def _lit(v):
    return "'" + str(v).replace("'", "''") + "'"


def sql(admin, database, schemas, passwords):
    """SQL для суперпользователя (выполняется через psql одной транзакцией). passwords — {схема: пароль}."""
    roles = [role(admin, s) for s in schemas]
    arr = "ARRAY[" + ", ".join(_lit(s) for s in schemas) + "]"
    # client_min_messages: без сообщений «уже есть, пропускаю» — видны только ошибки
    out = ["\\set ON_ERROR_STOP on", "SET client_min_messages = warning;", "BEGIN;"]
    for s in schemas:
        r = role(admin, s)
        out.append(f"""DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = {_lit(r)}) THEN
    ALTER ROLE {r} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {_lit(passwords[s])};
  ELSE
    CREATE ROLE {r} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE PASSWORD {_lit(passwords[s])};
  END IF;
END $$;""")
    # хозяин состоит во всех ролях: резервные копии, перенос данных, обслуживание
    out.append(f"GRANT {', '.join(roles)} TO {admin};")
    for s in schemas:
        out.append(f"CREATE SCHEMA IF NOT EXISTS {s};")
        out.append(f"ALTER SCHEMA {s} OWNER TO {role(admin, s)};")
    # всё внутри схемы — её приложению: таблицы (с их индексами и последовательностями), представления,
    # отдельные последовательности, функции, типы
    out.append(f"""DO $$
DECLARE r record;
BEGIN
  FOR r IN SELECT n.nspname, c.relname, c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = ANY({arr}) AND c.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
              AND NOT (c.relkind = 'S' AND EXISTS (SELECT 1 FROM pg_depend d WHERE d.classid = 'pg_class'::regclass
                       AND d.objid = c.oid AND d.deptype IN ('a', 'i')))
  LOOP
    EXECUTE format('ALTER %s %I.%I OWNER TO %I',
      CASE r.relkind WHEN 'S' THEN 'SEQUENCE' WHEN 'v' THEN 'VIEW' WHEN 'm' THEN 'MATERIALIZED VIEW'
                     WHEN 'f' THEN 'FOREIGN TABLE' ELSE 'TABLE' END,
      r.nspname, r.relname, {_lit(admin + '_')} || r.nspname);
  END LOOP;
  FOR r IN SELECT p.oid::regprocedure AS f, n.nspname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
            WHERE n.nspname = ANY({arr}) AND p.prokind IN ('f', 'p')
  LOOP
    EXECUTE format('ALTER ROUTINE %s OWNER TO %I', r.f, {_lit(admin + '_')} || r.nspname);
  END LOOP;
  FOR r IN SELECT t.oid::regtype AS t, t.typtype, n.nspname FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
            WHERE n.nspname = ANY({arr}) AND t.typtype IN ('e', 'd', 'c')
              AND (t.typrelid = 0 OR (SELECT relkind FROM pg_class WHERE oid = t.typrelid) = 'c')
  LOOP
    EXECUTE format('ALTER %s %s OWNER TO %I', CASE r.typtype WHEN 'd' THEN 'DOMAIN' ELSE 'TYPE' END, r.t,
                   {_lit(admin + '_')} || r.nspname);
  END LOOP;
END $$;""")
    out.append(f"REVOKE ALL ON SCHEMA {', '.join(schemas)} FROM PUBLIC;")
    out.append(f"REVOKE CREATE ON DATABASE {database} FROM PUBLIC;")
    out.append(f"GRANT CONNECT, TEMPORARY ON DATABASE {database} TO {', '.join(roles)};")
    for s, items in GRANTS.items():
        if s not in schemas:
            continue
        for privs, table in items:
            other = table.split(".")[0]
            if other in schemas:
                out.append(f"GRANT USAGE ON SCHEMA {other} TO {role(admin, s)};")
                # таблицы ещё нет (чистая установка до миграций) — права выдаст следующий запуск setup-roles
                out.append(f"DO $$ BEGIN IF to_regclass({_lit(table)}) IS NOT NULL THEN "
                           f"EXECUTE {_lit(f'GRANT {privs} ON {table} TO {role(admin, s)}')}; END IF; END $$;")
    out.append("COMMIT;")
    return "\n".join(out) + "\n"
