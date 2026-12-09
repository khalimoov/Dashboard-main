#!/usr/bin/env python3
"""IT-Portal: копия резервных копий на ВТОРОМ сервере. Ставит deploy/offsite/setup.sh, запускает таймер
it-portal-offsite.timer каждую ночь (после ночной копии на основном сервере).

Второй сервер САМ забирает папку копий с основного (rsync по SSH, только чтение) — у основного сервера нет никакого
доступа сюда. Попади на основной сервер вирус-шифровальщик или злоумышленник — копии здесь он не удалит и не испортит.

Что делает за раз:
  1. rsync всей папки копий (архивы *.zip + хранилище store/) — только новое. Ничего не удаляет; если на основном
     изменился уже сохранённый файл (так выглядит шифровальщик), старая версия не затирается, а уезжает
     в changed/<время>/ — и это видно в отчёте;
  2. проверка: новые архивы читаются (CRC), и все файлы, которые упоминают копии, есть в store/;
  3. хранение своё, дольше, чем на основном: все копии за `days` дней + последняя копия каждого месяца
     за `months` месяцев; ненужные файлы хранилища убираются (если хоть одна копия не читается — ничего не удаляем);
     старые версии из changed/ — через `changed_days` дней;
  4. отчёт — на основной сервер (ssh … report), его видно в портале: «Администрирование → Обслуживание».

Настройки — /etc/it-portal-offsite.conf. Вручную: sudo -u it-portal-offsite itportal-offsite
Только стандартная библиотека Python 3.8+.
"""
import configparser
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import zipfile
from datetime import date, datetime, timedelta

CONF = os.environ.get("ITPORTAL_OFFSITE_CONF", "/etc/it-portal-offsite.conf")
PREFIX = "it-portal-"
STORE = "store"
MANIFEST = "store.json"
CHANGED = "changed"
STATE = ".offsite-state.json"   # какие архивы уже проверены, какие удалены нами (чтобы rsync не забирал их снова)
REMOVED = ".removed"            # список для rsync --exclude-from
REPORT = "offsite-last.json"


def load_conf(path=CONF):
    ini = configparser.ConfigParser()
    ini.read(path, encoding="utf-8")
    g = lambda k, d="": ini.get("offsite", k, fallback=d).strip()
    return dict(source=g("source"), dir=g("dir", "/srv/it-portal-offsite"), key=g("key"),
                days=max(int(g("days", "30") or 30), 15), months=int(g("months", "12") or 12),
                changed_days=int(g("changed_days", "90") or 90))


# ---------------------------------------------------------------- 1. забор

def ssh_cmd(conf):
    cmd = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=20",
           "-o", "ServerAliveInterval=30"]
    if conf["key"]:
        cmd += ["-i", conf["key"]]
    return cmd


def pull(conf, stamp):
    """rsync с основного сервера. -> (ok, текст ошибки)."""
    dest = conf["dir"]
    cmd = ["rsync", "-a", "--no-owner", "--no-group", "--chmod=D750,F640",
           "--backup", f"--backup-dir={CHANGED}/{stamp}",       # изменившийся файл не затирается, а уезжает сюда
           "--exclude=*.part", "--exclude=.*.part",
           f"--exclude=/{CHANGED}/", f"--exclude=/{STATE}", f"--exclude=/{REMOVED}", f"--exclude=/{REPORT}",
           f"--exclude-from={os.path.join(dest, REMOVED)}",
           "-e", " ".join(ssh_cmd(conf)), conf["source"] + ":./", dest.rstrip("/") + "/"]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode not in (0, 24):  # 24 — файл исчез посреди передачи (копия как раз чистилась) — не беда
        return False, f"rsync (код {r.returncode}): {(r.stderr or r.stdout).strip()[-600:]}"
    return True, ""


# ---------------------------------------------------------------- 2. проверка

def zips(dest):
    return sorted(n for n in os.listdir(dest) if n.startswith(PREFIX) and n.endswith(".zip"))


def zip_day(name):
    try:
        return datetime.strptime(name[len(PREFIX):len(PREFIX) + 8], "%Y%m%d").date()
    except ValueError:
        return None


def manifest(path):
    with zipfile.ZipFile(path) as z:
        if MANIFEST not in z.namelist():
            return {}  # копия старого вида: файлы внутри самого архива
        return json.loads(z.read(MANIFEST).decode("utf-8"))["files"]


def verify(dest, state):
    """Новые архивы — целиком (CRC), у всех — есть ли в store/ упомянутые файлы.
    -> (битые архивы, нет в хранилище [kind/имя], манифесты {архив: manifest})."""
    bad, missing, mans = [], set(), {}
    checked = set(state.get("checked", []))
    for n in zips(dest):
        p = os.path.join(dest, n)
        try:
            if n not in checked:
                with zipfile.ZipFile(p) as z:
                    if z.testzip() is not None:
                        raise zipfile.BadZipFile("CRC")
                checked.add(n)
            mans[n] = manifest(p)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            bad.append(n)
            continue
        for kind, names in mans[n].items():
            for rel in names:
                if not os.path.exists(os.path.join(dest, STORE, kind, *rel.split("/"))):
                    missing.add(f"{kind}/{rel}")
    state["checked"] = sorted(c for c in checked if os.path.exists(os.path.join(dest, c)))
    return bad, sorted(missing), mans


# ---------------------------------------------------------------- 3. хранение

def keep_set(names, days, months, today=None):
    """Какие архивы оставить: всё за days дней + последний архив каждого месяца за months месяцев; самый новый — всегда."""
    today = today or date.today()
    keep = set(names[-1:])
    by_month = {}
    for n in names:
        d = zip_day(n)
        if d is None:
            keep.add(n)  # непонятное имя — не трогаем
            continue
        if (today - d).days < days:
            keep.add(n)
        by_month[(d.year, d.month)] = n  # names отсортированы: в конце окажется последний за месяц
    first = (today.year * 12 + today.month - 1) - (months - 1)
    for (y, m), n in by_month.items():
        if y * 12 + m - 1 >= first:
            keep.add(n)
    return keep


def rotate(dest, conf, state, bad):
    """Удалить архивы сверх срока; запомнить их, чтобы rsync не забрал их с основного снова. -> удалённые."""
    names = zips(dest)
    keep = keep_set(names, conf["days"], conf["months"]) | set(bad)  # битый не удаляем: пусть человек посмотрит
    gone = [n for n in names if n not in keep]
    for n in gone:
        os.remove(os.path.join(dest, n))
    removed = dict(state.get("removed", {}))
    for n in gone:
        removed[n] = date.today().isoformat()
    cut = (date.today() - timedelta(days=400)).isoformat()  # на основном столько не живут
    state["removed"] = {n: d for n, d in removed.items() if d >= cut}
    with open(os.path.join(dest, REMOVED), "w", encoding="utf-8") as f:
        f.writelines(f"/{n}\n" for n in sorted(state["removed"]))
    return gone


def prune(dest, mans, bad):
    """Убрать из store/ файлы, которые не упоминает ни один оставшийся архив. Есть нечитаемый архив — ничего."""
    store = os.path.join(dest, STORE)
    if bad or not os.path.isdir(store):
        return 0
    need = {}
    for n in zips(dest):
        for kind, names in mans.get(n, {}).items():
            need.setdefault(kind, set()).update(names)
    removed = 0
    for kind in os.listdir(store):
        root = os.path.join(store, kind)
        if not os.path.isdir(root):
            continue
        for d, _dirs, names in os.walk(root, topdown=False):
            for x in names:
                p = os.path.join(d, x)
                if os.path.relpath(p, root).replace(os.sep, "/") not in need.get(kind, ()):
                    os.remove(p)
                    removed += 1
            if d != root and not os.listdir(d):
                os.rmdir(d)
    return removed


def changed_files(dest, stamp):
    """Сколько уже сохранённых файлов изменилось на основном за этот раз (их старые версии — в changed/<stamp>)."""
    root = os.path.join(dest, CHANGED, stamp)
    out = []
    for d, _dirs, names in os.walk(root):
        out += [os.path.relpath(os.path.join(d, x), root).replace(os.sep, "/") for x in names]
    if not out and os.path.isdir(root):
        shutil.rmtree(root, ignore_errors=True)
    return sorted(out)


def clean_changed(dest, keep_days):
    root = os.path.join(dest, CHANGED)
    if not os.path.isdir(root):
        return
    cut = (datetime.now() - timedelta(days=keep_days)).strftime("%Y%m%d-%H%M%S")
    for n in os.listdir(root):
        if n < cut:
            shutil.rmtree(os.path.join(root, n), ignore_errors=True)


def tree_stats(path):
    n = size = 0
    for d, _dirs, names in os.walk(path):
        for x in names:
            n += 1
            size += os.path.getsize(os.path.join(d, x))
    return n, size


# ---------------------------------------------------------------- 4. отчёт

def send_report(conf, rep):
    """Отчёт — на основной сервер: там его читает портал. Ключ разрешает только это и забор копий."""
    try:
        r = subprocess.run(ssh_cmd(conf) + [conf["source"], "report"], input=json.dumps(rep, ensure_ascii=False),
                           capture_output=True, text=True, timeout=60)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def run(conf, transfer=pull, report=send_report, log=print):
    dest = conf["dir"]
    os.makedirs(dest, exist_ok=True)
    started = time.time()
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    sp = os.path.join(dest, STATE)
    try:
        with open(sp, encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        state = {}
    if not os.path.exists(os.path.join(dest, REMOVED)):
        open(os.path.join(dest, REMOVED), "w").close()
    before = tree_stats(os.path.join(dest, STORE))
    zips_before = set(zips(dest))
    ok, error = transfer(conf, stamp)
    changed = changed_files(dest, stamp)
    bad, missing, mans = verify(dest, state)
    gone = rotate(dest, conf, state, bad) if ok else []
    pruned = prune(dest, mans, bad) if ok else 0
    clean_changed(dest, conf["changed_days"])
    with open(sp + ".part", "w", encoding="utf-8") as f:
        json.dump(state, f)
    os.replace(sp + ".part", sp)
    after = tree_stats(os.path.join(dest, STORE))
    names = zips(dest)
    du = shutil.disk_usage(dest)
    if ok and bad:
        ok, error = False, f"не читаются архивы: {', '.join(bad[:5])}"
    elif ok and missing:
        ok, error = False, f"в хранилище нет {len(missing)} файлов, которые упоминают копии"
    rep = dict(at=datetime.now().isoformat(timespec="seconds"), ok=ok, error=error,
               host=socket.gethostname(), dir=dest, seconds=round(time.time() - started),
               zips=len(names), newest=names[-1] if names else "", oldest=names[0] if names else "",
               new_zips=len(set(names) - zips_before), removed_zips=len(gone),
               store_files=after[0], store_size=after[1],
               new_files=max(after[0] - before[0] + pruned, 0), new_bytes=max(after[1] - before[1], 0),
               missing=len(missing), missing_list=missing[:20], bad=bad[:20],
               changed=len(changed), changed_list=changed[:20], changed_dir=f"{CHANGED}/{stamp}" if changed else "",
               free=du.free, total=du.total, days=conf["days"], months=conf["months"])
    with open(os.path.join(dest, REPORT), "w", encoding="utf-8") as f:
        json.dump(rep, f, ensure_ascii=False, indent=1)
    sent = report(conf, rep)
    log(("Готово" if ok else "ОШИБКА: " + error)
        + f". Копий: {len(names)}, хранилище: {after[0]} файлов, {after[1] / 1048576:.1f} МБ"
        + (f"; ИЗМЕНИЛИСЬ уже сохранённые файлы: {len(changed)} (старые версии — {rep['changed_dir']})" if changed else "")
        + ("" if sent else "; отчёт на основной сервер не ушёл"))
    return rep


def main():
    conf = load_conf()
    if not conf["source"]:
        sys.exit(f"Не указан source в {CONF}")
    rep = run(conf)
    sys.exit(0 if rep["ok"] else 1)


if __name__ == "__main__":
    main()
