"""Резервные копии IT-Portal (python manage.py backup; на сервере — каждую ночь, deploy/it-portal-backup.timer).

Папка копий ([backup] dir):
  it-portal-ГГГГММДД-ЧЧММСС.zip   ночная копия:
      it-portal.dump              вся база (все схемы) — pg_dump --format=custom, но БЕЗ содержимого файлов (см. store)
      store.json                какие файлы из хранилища относятся к этой копии
      data/secret.key, data/zayavki/secret.key   ключи подписи cookie
  store/                        хранилище файлов: каждый файл лежит ОДИН раз, сколько бы копий его ни упоминали
      zayavki-scan/<id>         сканы и файлы заявок             (zayavki.attachment_data)
      zayavki-person/<id>       файлы сотрудников «Заявок»       (zayavki.person_file_data)
      news/<id>.data|view|thumb вложения новостей                (core.news_file_data)
      chat-walls/<id>.data|thumb общие фоны чата                 (chat.wall_data)
      kb/<id>.data|view         картинки и файлы базы знаний     (kb.file_data)
      chat/<путь>               файлы чата                       (data/chat-files)
      asset-docs/<путь>         архив сканов накладных «Учёта»   ([asset] docs_path)

Зачем хранилище: сканы и файлы после загрузки не меняются. Если класть их в каждую ночную копию, при 14 копиях
каждый скан занимает место 14 раз (400 МБ сканов в год -> 5,6 ГБ копий за первый год, 28 ГБ за пятый). Теперь ночная
копия — только база (единицы МБ), а в хранилище за ночь дописываются лишь новые файлы.
Хранятся [backup] keep последних копий; файл из хранилища удаляется, когда его не упоминает ни одна оставшаяся копия.

Восстановление — README, «Резервные копии»: база — pg_restore из it-portal.dump, затем
python manage.py restore-files <архив.zip> — содержимое файлов из store обратно в базу и в data/ (restore_files).

Ключ скрытых заметок data/vault.key в копию НЕ кладётся: иначе тот, у кого окажется копия, прочитает и пароли.
Его сохраняют один раз отдельно (он не меняется) — см. README, «Резервные копии».
"""
import json
import os
import shutil
import subprocess
import zipfile
from datetime import datetime

from . import importer

STATUS_FILE = "backup-last.json"
PREFIX = "it-portal-"
STORE = "store"
MANIFEST = "store.json"

# Содержимое файлов в базе: (вид в хранилище, таблица с содержимым, ключ, столбцы, таблица-описание).
# В ночной дамп содержимое этих таблиц не входит (pg_dump --exclude-table-data) — оно в store/<вид>/.
DB_FILES = [
    ("zayavki-scan", "zayavki.attachment_data", "attachment_id", ["data"], "zayavki.attachments"),
    ("zayavki-person", "zayavki.person_file_data", "file_id", ["data"], "zayavki.person_files"),
    ("news", "core.news_file_data", "file_id", ["data", "view", "thumb"], "core.news_files"),
    ("chat-walls", "chat.wall_data", "wall_id", ["data", "thumb"], "chat.walls"),
    ("kb", "kb.file_data", "file_id", ["data", "view"], "kb.files"),
    ("tasks", "tasks.file_data", "file_id", ["data", "view"], "tasks.files"),
]


def _disk_files(cfg):
    """Файлы на диске: (вид в хранилище, папка, пропустить ли файл по имени)."""
    return [("chat", os.path.join(cfg.data_dir, "chat-files"), lambda n: n.endswith(".thumb.jpg")),  # значки — заново
            ("asset-docs", cfg.asset_docs, lambda n: False)]


def status_path(cfg):
    return os.path.join(cfg.data_dir, STATUS_FILE)


def last_status(cfg):
    """Итог последней копии: dict(at, ok, file, size, error, folder, …) или None — копий ещё не делали."""
    try:
        with open(status_path(cfg), encoding="utf-8") as f:
            st = json.load(f)
        st["at"] = datetime.fromisoformat(st["at"])
        return st
    except (OSError, ValueError, KeyError):
        return None


def offsite_status(cfg):
    """Отчёт второго сервера, который забирает копии (deploy/offsite/itportal-offsite.py; оставляет его через
    itportal-pull-gate). -> dict(at, ok, error, zips, store_files, store_size, changed, missing, free, …) или None —
    забор не настроен."""
    try:
        with open(cfg.offsite_report, encoding="utf-8") as f:
            st = json.load(f)
        st["at"] = datetime.fromisoformat(st["at"])
        return st
    except (OSError, ValueError, KeyError, TypeError):
        return None


OFFSITE_MASS_CHANGE = 20  # столько уже сохранённых файлов изменилось за раз — похоже на шифровальщик


def offsite_alert(cfg):
    """Текст предупреждения администратору или None. Не настроен забор — молчим (видно в «Обслуживании»)."""
    st = offsite_status(cfg)
    if not st:
        return None
    if (datetime.now() - st["at"]).total_seconds() > 36 * 3600:
        return f"Второй сервер не забирал резервные копии с {st['at'].strftime('%d.%m.%Y')}"
    if not st.get("ok"):
        return "Второй сервер: забор резервных копий не удался"
    if st.get("changed", 0) >= OFFSITE_MASS_CHANGE:
        return f"На сервере изменились {st['changed']} уже сохранённых файлов копий — проверьте (шифровальщик?)"
    return None


def _save_status(cfg, **st):
    st["at"] = datetime.now().isoformat(timespec="seconds")
    os.makedirs(cfg.data_dir, exist_ok=True)
    with open(status_path(cfg), "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False)


def _write(path, data):
    """Записать файл целиком или никак: недописанный (сбой посреди копии) не примут за готовый."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def _name(key, col, cols):
    return str(key) if cols == ["data"] else f"{key}.{col}"


# ---------------------------------------------------------------- копия

def _export_db(db, store):
    """Новые файлы из базы — в хранилище (что уже есть — не трогаем: файлы не меняются).
    -> ({вид: [имена]}, сколько новых, сколько байт)."""
    manifest, new, nbytes = {}, 0, 0
    for kind, table, key, cols, _parent in DB_FILES:
        manifest[kind] = []
        if not db.value("SELECT to_regclass(:t) IS NOT NULL", t=table):
            continue
        folder = os.path.join(store, kind)
        have = set(os.listdir(folder)) if os.path.isdir(folder) else set()
        has = ", ".join(f"{c} IS NOT NULL AS h_{c}" for c in cols)
        for r in db.all(f"SELECT {key} AS id, {has} FROM {table} ORDER BY {key}"):
            for c in cols:
                if not r[f"h_{c}"]:
                    continue
                name = _name(r["id"], c, cols)
                manifest[kind].append(name)
                if name in have:
                    continue
                data = bytes(db.value(f"SELECT {c} FROM {table} WHERE {key} = :id", id=r["id"]))  # по одному: память
                _write(os.path.join(folder, name), data)
                new, nbytes = new + 1, nbytes + len(data)
    return manifest, new, nbytes


def _export_disk(cfg, store):
    """Файлы с диска (чат, накладные) — в хранилище: новые и изменившиеся. -> ({вид: [пути]}, новых, байт)."""
    manifest, new, nbytes = {}, 0, 0
    for kind, root, skip in _disk_files(cfg):
        manifest[kind] = []
        if not root or not os.path.isdir(root):
            continue
        for d, _dirs, names in os.walk(root):
            for n in names:
                if skip(n) or n.endswith(".part"):
                    continue
                src = os.path.join(d, n)
                rel = os.path.relpath(src, root).replace(os.sep, "/")
                dst = os.path.join(store, kind, *rel.split("/"))
                manifest[kind].append(rel)
                st = os.stat(src)
                if os.path.exists(dst):
                    dt = os.stat(dst)
                    if dt.st_size == st.st_size and dt.st_mtime >= st.st_mtime:
                        continue
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(src, dst + ".part")
                os.replace(dst + ".part", dst)
                new, nbytes = new + 1, nbytes + st.st_size
    return manifest, new, nbytes


def make(cfg, folder=None, pg_bin=None, log=print):
    """Сделать копию. Возвращает путь к архиву; при ошибке — RuntimeError (итог записан в backup-last.json)."""
    from . import db as pdb
    folder = folder or cfg.backup_dir
    try:
        os.makedirs(folder, exist_ok=True)
        store = os.path.join(folder, STORE)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")  # с секундами: две копии за минуту не затрут друг друга
        out = os.path.join(folder, f"{PREFIX}{stamp}.zip")
        tmp_dump = os.path.join(folder, f".{PREFIX}{stamp}.dump.part")
        tmp_zip = out + ".part"
        env = importer._env(cfg.database)  # общий пользователь базы: читает все схемы
        # сначала база (без содержимого файлов), потом файлы: всё, что упомянуто в дампе, окажется и в хранилище
        exclude = [f"--exclude-table-data={t}" for _k, t, _key, _c, _p in DB_FILES]
        r = subprocess.run([importer.find_pg_tool("pg_dump", pg_bin), "--format=custom", f"--file={tmp_dump}", *exclude],
                           env=env, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"pg_dump: {r.stderr.strip()}")
        # копия читается — проверяем сразу, а не в день, когда она понадобится
        r = subprocess.run([importer.find_pg_tool("pg_restore", pg_bin), "--list", tmp_dump],
                           env=env, capture_output=True, text=True)
        if r.returncode:
            raise RuntimeError(f"pg_restore --list: копия не читается: {r.stderr.strip()}")
        pool = pdb.Pool(cfg.database, schema="core", size=1, app_name="it-portal backup")
        with pool.connection() as db:
            manifest, new_db, bytes_db = _export_db(db, store)
        disk, new_disk, bytes_disk = _export_disk(cfg, store)
        manifest.update(disk)
        with zipfile.ZipFile(tmp_zip, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(tmp_dump, "it-portal.dump")
            z.writestr(MANIFEST, json.dumps(dict(made=stamp, store=STORE, files=manifest), ensure_ascii=False))
            for rel in ("secret.key", os.path.join("zayavki", "secret.key")):
                p = os.path.join(cfg.data_dir, rel)
                if os.path.exists(p):
                    z.write(p, "data/" + rel.replace(os.sep, "/"))
        os.remove(tmp_dump)
        os.replace(tmp_zip, out)  # готовый архив появляется целиком — недописанный не примут за копию
        removed = rotate(folder, cfg.backup_keep)
        pruned = prune(folder)
        n_files, store_size = store_stats(folder)
        size = os.path.getsize(out)
        _save_status(cfg, ok=True, file=out, size=size, folder=folder, error="", files=sum(len(v) for v in manifest.values()),
                     new_files=new_db + new_disk, new_bytes=bytes_db + bytes_disk, store_files=n_files, store_size=store_size)
        log(f"Резервная копия: {out} ({size / 1048576:.1f} МБ); хранилище файлов: {n_files} шт., "
            f"{store_size / 1048576:.1f} МБ, новых за раз: {new_db + new_disk} ({(bytes_db + bytes_disk) / 1048576:.1f} МБ)"
            + (f"; удалены старые копии: {len(removed)}" if removed else "")
            + (f"; из хранилища убрано ненужных файлов: {pruned}" if pruned else ""))
        return out
    except Exception as e:  # noqa: BLE001 — любой сбой записываем, чтобы его увидели в портале
        for p in (locals().get("tmp_dump"), locals().get("tmp_zip")):
            if p and os.path.exists(p):
                os.remove(p)
        _save_status(cfg, ok=False, file="", size=0, folder=folder, error=str(e)[:500])
        raise RuntimeError(str(e)) from e


def rotate(folder, keep):
    """Оставить keep последних архивов, остальные удалить. -> список удалённых."""
    names = sorted(n for n in os.listdir(folder) if n.startswith(PREFIX) and n.endswith(".zip"))
    old = names[:-keep] if keep > 0 else []
    for n in old:
        os.remove(os.path.join(folder, n))
    return old


def _manifest(path):
    with zipfile.ZipFile(path) as z:
        if MANIFEST not in z.namelist():
            return None  # копия старого вида: файлы внутри самого архива
        return json.loads(z.read(MANIFEST).decode("utf-8"))["files"]


def prune(folder):
    """Убрать из хранилища файлы, которые не упоминает ни одна оставшаяся копия. Не прочиталась хоть одна копия —
    ничего не удаляем (лучше лишний файл, чем пропавший). -> сколько удалено."""
    store = os.path.join(folder, STORE)
    if not os.path.isdir(store):
        return 0
    need = {}
    for n in os.listdir(folder):
        if n.startswith(PREFIX) and n.endswith(".zip"):
            try:
                m = _manifest(os.path.join(folder, n))
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                return 0
            for kind, names in (m or {}).items():
                need.setdefault(kind, set()).update(names)
    removed = 0
    for kind in os.listdir(store):
        root = os.path.join(store, kind)
        if not os.path.isdir(root):
            continue
        for d, _dirs, names in os.walk(root, topdown=False):
            for n in names:
                p = os.path.join(d, n)
                rel = os.path.relpath(p, root).replace(os.sep, "/")
                if rel not in need.get(kind, ()):
                    os.remove(p)
                    removed += 1
            if d != root and not os.listdir(d):
                os.rmdir(d)
    return removed


def store_stats(folder):
    """(сколько файлов в хранилище, сколько байт)."""
    n = size = 0
    for d, _dirs, names in os.walk(os.path.join(folder, STORE)):
        for x in names:
            n += 1
            size += os.path.getsize(os.path.join(d, x))
    return n, size


# ---------------------------------------------------------------- восстановление файлов

def restore_files(cfg, zip_path, store=None, log=print, db=None):
    """После pg_restore базы из этой копии: содержимое файлов из хранилища — обратно в базу, файлы чата и накладных —
    в data/, ключи cookie — в data/ (если их там нет). Что уже на месте — не трогает; повторять можно.
    -> dict(db=вернули в базу, disk=на диск, missing=[чего нет в хранилище])."""
    from . import db as pdb
    store = store or os.path.join(os.path.dirname(os.path.abspath(zip_path)), STORE)
    with zipfile.ZipFile(zip_path) as z:
        if MANIFEST not in z.namelist():
            raise RuntimeError("Это копия старого вида: файлы лежат внутри архива — распакуйте их вручную (README)")
        manifest = json.loads(z.read(MANIFEST).decode("utf-8"))["files"]
        for n in z.namelist():  # ключи cookie — только если их нет (не затираем ключи работающей установки)
            if n.startswith("data/") and n.endswith(".key"):
                p = os.path.join(cfg.data_dir, *n[5:].split("/"))
                if not os.path.exists(p):
                    _write(p, z.read(n))
    done_db = done_disk = 0
    missing = []
    from contextlib import nullcontext
    ctx = nullcontext(db) if db is not None else \
        pdb.Pool(cfg.database, schema="core", size=1, app_name="it-portal restore").connection()
    with ctx as db:
        for kind, table, key, cols, parent in DB_FILES:
            names = manifest.get(kind, [])
            if not names or not db.value("SELECT to_regclass(:t) IS NOT NULL", t=table):
                continue
            ids = sorted({int(n.split(".")[0]) for n in names})
            have = {r["k"] for r in db.all(f"SELECT {key} AS k FROM {table}")}
            alive = {r["id"] for r in db.all(f"SELECT id FROM {parent}")}
            for i in ids:
                if i in have or i not in alive:
                    continue
                vals, ok = {}, True
                for c in cols:
                    p = os.path.join(store, kind, _name(i, c, cols))
                    if os.path.exists(p):
                        with open(p, "rb") as f:
                            vals[c] = f.read()
                    elif c == "data":
                        missing.append(f"{kind}/{_name(i, c, cols)}")
                        ok = False
                    else:
                        vals[c] = None
                if not ok:
                    continue
                db.run(f"INSERT INTO {table}({key}, {', '.join(cols)}) VALUES(:k, {', '.join(':' + c for c in cols)}) "
                       f"ON CONFLICT DO NOTHING", k=i, **vals)
                done_db += 1
    for kind, root, _skip in _disk_files(cfg):
        for rel in manifest.get(kind, []):
            src = os.path.join(store, kind, *rel.split("/"))
            dst = os.path.join(root, *rel.split("/"))
            if os.path.exists(dst):
                continue
            if not os.path.exists(src):
                missing.append(f"{kind}/{rel}")
                continue
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            done_disk += 1
    log(f"Восстановлено: в базу — {done_db} файлов, на диск — {done_disk}"
        + (f"; НЕТ в хранилище: {len(missing)} (первые: {', '.join(missing[:5])})" if missing else ""))
    return dict(db=done_db, disk=done_disk, missing=missing)
