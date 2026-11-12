"""Содержимое файлов — в PostgreSQL: сканы заявок (attachments -> attachment_data)
и файлы сотрудников (person_files -> person_file_data)."""
import os
import re

MAX_SIZE = 50 * 1024 * 1024  # на один файл: сканы и ключи — единицы МБ

# таблица с описанием файла -> таблица с содержимым, её ключ
STORES = {"attachments": ("attachment_data", "attachment_id"), "person_files": ("person_file_data", "file_id")}


class TooLarge(Exception):
    pass


def read_upload(f):
    """Содержимое загруженного файла (werkzeug FileStorage) или TooLarge."""
    data = f.read(MAX_SIZE + 1)
    if len(data) > MAX_SIZE:
        raise TooLarge(f.filename)
    return data


# Фото и сканы-картинки заявок уменьшаются при загрузке: лист A4 при ~210 dpi (2480 px по длинной стороне) — текст и
# подписи читаются, а фото с телефона весит в 5–10 раз меньше. PDF, PNG (снимки экрана) и прочее — как есть.
SHRINK_EXT = {".jpg", ".jpeg", ".jfif", ".bmp", ".tif", ".tiff", ".webp"}
SHRINK_SIDE = 2480
SHRINK_QUALITY = 85
SHRINK_MIN = 400 * 1024          # меньше — и так немного, не трогаем


def shrink_image(filename, data):
    """Картинку — в JPEG до SHRINK_SIDE по длинной стороне. -> (имя, данные, было ли уменьшено).
    Не картинка, маленькая или не стало меньше хотя бы на 20 % — возвращает как есть."""
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in SHRINK_EXT or len(data) < SHRINK_MIN:
        return filename, data, False
    import io

    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 80_000_000  # «бомба» из огромной картинки не развернётся в память
    try:
        im = Image.open(io.BytesIO(data))
        im.load()
        im = ImageOps.exif_transpose(im)  # фото с телефона — правильной стороной вверх
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.split()[-1])
            im = bg
        elif im.mode not in ("RGB", "L"):
            im = im.convert("RGB")
        im.thumbnail((SHRINK_SIDE, SHRINK_SIDE), Image.LANCZOS)
        out = io.BytesIO()
        im.save(out, "JPEG", quality=SHRINK_QUALITY, optimize=True, progressive=True)
    except Exception:  # noqa: BLE001 — битая или необычная картинка: сохраняем как прислали
        return filename, data, False
    small = out.getvalue()
    if len(small) > len(data) * 0.8:
        return filename, data, False
    base = os.path.splitext(filename)[0]
    return base + ".jpg", small, True


def save(db, owner, fid, data):
    table, key = STORES[owner]
    db.run(f"INSERT INTO {table}({key}, data) VALUES(:id, :d)", id=fid, d=data)


def load(db, owner, fid):
    """Содержимое файла или None, если его нет (старый файл не нашёлся на диске при переносе)."""
    table, key = STORES[owner]
    return db.value(f"SELECT data FROM {table} WHERE {key} = :id", id=fid)


def move_from_disk(db, upload_dir):
    """Файлы, загруженные до хранения в базе (data/uploads), — в базу; с диска стираются после записи.
    Возвращает (перенесено, [имена не найденных на диске])."""
    moved, missing = 0, []
    for owner, (table, key) in STORES.items():
        for r in db.all(f"SELECT id, filename, stored_name FROM {owner} WHERE stored_name IS NOT NULL"):
            path = os.path.join(upload_dir, r["stored_name"])
            try:
                with open(path, "rb") as f:
                    data = f.read()
            except OSError:
                missing.append(r["filename"])
                continue
            with db.tx():
                db.run(f"INSERT INTO {table}({key}, data) VALUES(:id, :d) ON CONFLICT DO NOTHING", id=r["id"], d=data)
                db.run(f"UPDATE {owner} SET stored_name = NULL, size = :n WHERE id = :id", n=len(data), id=r["id"])
            try:
                os.remove(path)
            except OSError:
                pass
            moved += 1
    return moved, missing


def _safe(name):
    return re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .") or "file"


def export(db, dest):
    """Выгрузить все файлы в папку: dest/<учреждение>/заявки/<id заявки>_<дата>/...,
    dest/<учреждение>/сотрудники/<Ф.И.О.>/... Возвращает число файлов."""
    n = 0
    rows = db.all("SELECT a.id, a.filename, r.id AS rid, r.doc_date, o.name AS org FROM attachments a "
                  "JOIN requests r ON r.id = a.request_id JOIN orgs o ON o.id = r.org_id ORDER BY a.id")
    targets = [("attachments", r["id"], os.path.join(_safe(r["org"]), "заявки", f"{r['rid']}_{r['doc_date']:%Y-%m-%d}"),
                r["filename"]) for r in rows]
    rows = db.all("SELECT f.id, f.filename, p.fio, p.id AS pid, o.name AS org FROM person_files f "
                  "JOIN persons p ON p.id = f.person_id JOIN orgs o ON o.id = p.org_id ORDER BY f.id")
    targets += [("person_files", r["id"], os.path.join(_safe(r["org"]), "сотрудники", f"{_safe(r['fio'])}_{r['pid']}"),
                 r["filename"]) for r in rows]
    for owner, fid, folder, filename in targets:
        data = load(db, owner, fid)
        if data is None:
            continue
        folder = os.path.join(dest, folder)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, _safe(filename))
        base, ext = os.path.splitext(path)
        i = 1
        while os.path.exists(path):  # одинаковые имена в одной папке
            path, i = f"{base} ({i}){ext}", i + 1
        with open(path, "wb") as f:
            f.write(data)
        n += 1
    return n
