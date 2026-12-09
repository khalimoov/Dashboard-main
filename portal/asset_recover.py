"""Вернуть из резервной копии справочники «Athena», стёртые по ошибке, и их ссылки в записях
(python manage.py asset-recover <архив.zip> [--apply]).

Что случилось: справочники «Учёта» (категории, подкатегории, типы, модели, характеристики) сохраняются целиком,
и до 25.11.2026 сервер удалял всё, чего не было в присланном. Вкладка, открытая до того, как коллега завёл новые
типы и модели, при сохранении стирала их, а у записей тип и модель обнулялись (ссылки ON DELETE SET NULL).
С тех пор удаляется только то, что пользователь видел и сам убрал (asset_app.sync_table, known).

Что делает: достаёт из копии (it-portal.dump внутри архива) таблицы справочников и записей «Учёта», затем
  * возвращает строки справочников, которых сейчас нет (есть — не трогает: их могли с тех пор поправить);
  * записям, у которых сейчас тип или модель пусты, а в копии были, — возвращает их и пишет об этом в историю.
Без --apply только показывает, что вернётся (всё делается в транзакции и откатывается).
"""
import os
import re
import subprocess
import tempfile
import zipfile

from . import importer

# порядок важен: сначала то, на что ссылаются следующие
DICTS = ("category", "subcategory", "item_type", "model", "model_scope", "spec")
TABLES = DICTS + ("item",)
COPY_RE = re.compile(r"^COPY asset\.(\w+) \(([^)]*)\) FROM stdin;\n(.*?)^\\\.\n", re.S | re.M)
WHO = "восстановление из копии"


def _connect(params):
    import psycopg
    return psycopg.connect(host=params["host"], port=params["port"], dbname=params["database"],
                           user=params["user"], password=params["password"] or "", autocommit=False)


def _blocks(cfg, archive, pg_bin=None):
    """{таблица: (столбцы, данные COPY)} из копии."""
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(archive) as z:
            if "it-portal.dump" not in z.namelist():
                raise RuntimeError(f"{archive}: в архиве нет it-portal.dump")
            dump = z.extract("it-portal.dump", tmp)
        sql = os.path.join(tmp, "asset.sql")
        args = [importer.find_pg_tool("pg_restore", pg_bin), "--data-only", "--no-owner", "-n", "asset", "-f", sql]
        for t in TABLES:
            args += ["-t", t]
        r = subprocess.run(args + [dump], env=importer._env(cfg.database), capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"pg_restore: {r.stderr.strip()}")
        with open(sql, encoding="utf-8") as f:
            text = f.read()
    return {m.group(1): (m.group(2), m.group(3)) for m in COPY_RE.finditer(text)}


def recover(cfg, archive, apply=False, pg_bin=None, log=print, con=None):
    blocks = _blocks(cfg, archive, pg_bin)
    missing = [t for t in TABLES if t not in blocks]
    if missing:
        raise RuntimeError("в копии нет таблиц «Учёта»: " + ", ".join(missing))
    own = con is None  # con — для проверки: чужое подключение не фиксируем и не закрываем
    con = con or _connect(cfg.database)
    try:
        with con.cursor() as cur:
            for t in TABLES:
                cols, data = blocks[t]
                cur.execute(f"CREATE TEMP TABLE r_{t} (LIKE asset.{t} INCLUDING DEFAULTS) ON COMMIT DROP")
                with cur.copy(f"COPY r_{t} ({cols}) FROM STDIN") as cp:
                    cp.write(data)
            # справочники: только то, чего сейчас нет. Если с тех пор такое же завели заново (то же название там же)
            # — не дублируем, а записи направляем на новое (idmap: id из копии -> id в базе)
            idmap, back = {}, {}
            refs = dict(category_id="category", subcategory_id="subcategory", type_id="item_type", model_id="model")
            twin_keys = dict(category=("registry_id",), subcategory=("registry_id", "category_id"),
                             item_type=("registry_id", "category_id", "subcategory_id"), model=("registry_id",),
                             model_scope=("model_id", "registry_id", "category_id", "subcategory_id"),
                             spec=("subcategory_id", "type_id"))
            for t in DICTS:
                cur.execute(f"SELECT r.* FROM r_{t} r WHERE NOT EXISTS (SELECT 1 FROM asset.{t} x WHERE x.id = r.id)")
                cols = [d.name for d in cur.description]
                back[t] = 0
                for row in cur.fetchall():
                    rec = dict(zip(cols, row))
                    for c, ref in refs.items():  # ссылки — на то, что есть в базе (с учётом замен); нет — пусто
                        if c in rec and rec[c]:
                            v = idmap.get(rec[c], rec[c])
                            cur.execute(f"SELECT 1 FROM asset.{ref} WHERE id = %s", (v,))
                            rec[c] = v if cur.fetchone() else None
                    if "registry_id" in rec and rec["registry_id"]:
                        cur.execute("SELECT 1 FROM asset.registry WHERE id = %s", (rec["registry_id"],))
                        if not cur.fetchone():
                            continue  # раздела уже нет
                    if t == "model_scope" and not rec.get("model_id"):
                        continue
                    if t == "spec" and not (rec.get("subcategory_id") or rec.get("type_id")):
                        continue
                    keys = twin_keys[t]
                    where = " AND ".join(f"{k} IS NOT DISTINCT FROM %s" for k in keys)
                    args = [rec.get(k) for k in keys]
                    if "name" in rec:
                        where += " AND lower(btrim(name)) = lower(btrim(%s))"
                        args.append(rec["name"])
                    cur.execute(f"SELECT id FROM asset.{t} WHERE {where} LIMIT 1", args)
                    twin = cur.fetchone()
                    if twin:
                        idmap[rec["id"]] = twin[0]
                        continue
                    sets = [c for c in refs if c in rec]
                    if sets:
                        cur.execute(f"UPDATE r_{t} SET " + ", ".join(f"{c} = %s" for c in sets) + " WHERE id = %s",
                                    [rec[c] for c in sets] + [rec["id"]])
                    cur.execute(f"INSERT INTO asset.{t} SELECT * FROM r_{t} WHERE id = %s", (rec["id"],))
                    back[t] += 1
            for old, new in idmap.items():  # записи из копии — на заведённое заново
                cur.execute("UPDATE r_item SET type_id = %s WHERE type_id = %s", (new, old))
                cur.execute("UPDATE r_item SET model_id = %s WHERE model_id = %s", (new, old))
            # записи: тип и модель, которые сейчас пусты, а в копии были и снова существуют
            cur.execute("""
                SELECT i.id, i.inv, r.type_id, r.model_id, t.name AS type_name, m.name AS model_name
                  FROM asset.item i JOIN r_item r ON r.id = i.id
                  LEFT JOIN asset.item_type t ON t.id = r.type_id AND i.type_id IS NULL
                  LEFT JOIN asset.model m ON m.id = r.model_id AND i.model_id IS NULL
                 WHERE t.id IS NOT NULL OR m.id IS NOT NULL""")
            fixes = cur.fetchall()
            for iid, inv, type_id, model_id, type_name, model_name in fixes:
                parts = []
                if type_name:
                    cur.execute("UPDATE asset.item SET type_id = %s WHERE id = %s AND type_id IS NULL", (type_id, iid))
                    parts.append(f"тип «{type_name}»")
                if model_name:
                    cur.execute("UPDATE asset.item SET model_id = %s WHERE id = %s AND model_id IS NULL", (model_id, iid))
                    parts.append(f"модель «{model_name}»")
                cur.execute("INSERT INTO asset.item_history (item_id, d, t, who) VALUES (%s, to_char(now(), 'DD.MM.YYYY'), %s, %s)",
                            (iid, "Восстановлено из резервной копии: " + ", ".join(parts), WHO))
            cur.execute("SELECT count(*) FROM asset.item WHERE type_id IS NULL")
            still = cur.fetchone()[0]
        names = dict(category="категорий", subcategory="подкатегорий", item_type="типов", model="моделей",
                     model_scope="областей моделей", spec="характеристик")
        log(f"Копия: {os.path.basename(archive)}")
        log("Справочники вернутся: " + ", ".join(f"{names[t]} {n}" for t, n in back.items()))
        if idmap:
            log(f"Уже заведены заново под тем же названием — не дублируются, записи пойдут на новые: {len(idmap)}")
        log(f"Записей, которым вернётся тип и/или модель: {len(fixes)}")
        for iid, inv, _t, _m, tn, mn in fixes[:30]:
            log(f"  {inv or iid}: " + ", ".join(x for x in (tn and 'тип ' + tn, mn and 'модель ' + mn) if x))
        if len(fixes) > 30:
            log(f"  … и ещё {len(fixes) - 30}")
        log(f"Записей без типа после этого останется: {still}"
            + (" — их тип в этой копии тоже пуст (заведены позже копии или тип стёрт раньше): попробуйте более "
               "раннюю копию или укажите тип вручную" if still else ""))
        if not own:
            return dict(back=back, fixes=len(fixes), still=still, idmap=len(idmap))
        if apply:
            con.commit()
            log("Готово: изменения записаны.")
        else:
            con.rollback()
            log("Это проверка — ничего не записано. Чтобы записать, добавьте --apply")
    finally:
        if own:
            con.close()
