"""Word-бланк -> PDF для просмотра в браузере.

Конвертирует то, что есть на сервере:
  * Microsoft Word (Windows) — точь-в-точь как в Word. Word держится запущенным в отдельном потоке:
    первый запуск ~10–15 с, дальше документ — доли секунды. Через PDF_IDLE_MIN минут простоя Word закрывается.
  * LibreOffice (Linux, или Windows без Word) — soffice --headless --convert-to pdf.
Перед конвертацией документ обезвреживается (services/docx_safe.py: макросы, внешние ссылки, поля),
а сам Word работает с выключенными макросами. Готовые PDF кешируются по содержимому документа.
"""
import atexit
import glob
import hashlib
import importlib.util
import io
import os
import queue
import shutil
import signal
import subprocess
import sys
import threading
import uuid
import zipfile

from . import docx_safe

PDF_IDLE_MIN = 30
TIMEOUT = 120
CACHE_KEEP = 300
WD_FORMAT_PDF = 17
MSO_SECURITY_FORCE_DISABLE = 3  # макросы не выполняются ни в каком документе (по умолчанию при автоматизации — все)
# LibreOffice: самый строгий уровень безопасности макросов и запрет их выполнения в его профиле программы
LO_LOCKDOWN = ('<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
               '<prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item>\n'
               '<item oor:path="/org.openoffice.Office.Common/Security/Scripting">'
               '<prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop></item>\n')
LO_EMPTY = ('<?xml version="1.0" encoding="UTF-8"?>\n<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
            'xmlns:xs="http://www.w3.org/2001/XMLSchema" xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">\n'
            '</oor:items>\n')


class PdfError(Exception):
    pass


def _has_word():
    if sys.platform != "win32":
        return False
    try:
        import winreg
        winreg.CloseKey(winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"Word.Application\CLSID"))
    except OSError:
        return False
    return importlib.util.find_spec("comtypes") is not None


def _find_soffice():
    for name in ("soffice", "libreoffice"):
        if shutil.which(name):
            return shutil.which(name)
    for p in (r"C:\Program Files\LibreOffice\program\soffice.exe",
              r"C:\Program Files (x86)\LibreOffice\program\soffice.exe", "/usr/bin/soffice", "/opt/libreoffice*/program/soffice"):
        hits = glob.glob(p)
        if hits:
            return hits[0]
    return None


def _process_info(pid):
    """(имя exe, время запуска в секундах Unix) процесса Windows или (None, None)."""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.windll.kernel32
    h = k32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None, None
    try:
        buf, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        name = os.path.basename(buf.value) if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)) else None
        t = [wintypes.FILETIME() for _ in range(4)]
        if not k32.GetProcessTimes(h, *[ctypes.byref(x) for x in t]):
            return name, None
        ft = (t[0].dwHighDateTime << 32) | t[0].dwLowDateTime
        return name, ft / 1e7 - 11644473600
    finally:
        k32.CloseHandle(h)


class _Word:
    """Один экземпляр Word в своём потоке (COM-объекты нельзя передавать между потоками)."""

    def __init__(self, pid_file):
        self.jobs = queue.Queue()
        self.lock = threading.Lock()
        self.thread = None
        self.pid_file = pid_file

    def kill_leftover(self):
        """Word, оставшийся от прошлого запуска (окно программы закрыли — закрыть Word она не успела).
        Только тот, чей номер процесса программа сама записала, и только если это всё ещё он."""
        try:
            with open(self.pid_file) as f:
                pid = int(f.read().strip())
            written = os.path.getmtime(self.pid_file)
        except (OSError, ValueError):
            return
        name, started = _process_info(pid)
        if name and name.lower() == "winword.exe" and started and started <= written + 5:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass
        self._forget_pid()

    def _forget_pid(self):
        try:
            os.remove(self.pid_file)
        except OSError:
            pass

    def _remember_pid(self, w):
        import ctypes
        from ctypes import wintypes
        tag = "zayavki-pdf-" + uuid.uuid4().hex[:8]  # по заголовку находим окно Word, а по окну — процесс
        try:
            w.Caption = tag
            hwnd = ctypes.windll.user32.FindWindowW("OpusApp", tag)
            pid = wintypes.DWORD()
            if hwnd and ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) and pid.value:
                os.makedirs(os.path.dirname(self.pid_file), exist_ok=True)
                with open(self.pid_file, "w") as f:
                    f.write(str(pid.value))
        except Exception:
            pass

    def _ensure_thread(self):
        with self.lock:
            if not self.thread or not self.thread.is_alive():
                self.thread = threading.Thread(target=self._run, name="word-pdf", daemon=True)
                self.thread.start()
                atexit.register(self.stop)

    def stop(self):
        """Закрыть Word при выходе из программы (иначе WINWORD.EXE останется висеть)."""
        if self.thread and self.thread.is_alive():
            self.jobs.put("stop")
            self.thread.join(15)

    def warm(self):
        self._ensure_thread()
        self.jobs.put(None)

    def convert(self, src, dst):
        self._ensure_thread()
        done, box = threading.Event(), {}
        self.jobs.put((src, dst, done, box))
        if not done.wait(TIMEOUT):
            # Word завис (окно, которое на сервере некому закрыть) — закрываем его, иначе ждали бы и все следующие
            box["abandoned"] = True
            self.kill_leftover()
            raise PdfError("Word не ответил вовремя")
        if "error" in box:
            raise PdfError(box["error"])

    def _start(self):
        import comtypes.client
        w = comtypes.client.CreateObject("Word.Application")
        w.Visible = False
        w.DisplayAlerts = 0
        w.AutomationSecurity = MSO_SECURITY_FORCE_DISABLE
        self._remember_pid(w)
        return w

    def _quit(self, w):
        try:
            w.Quit(0)
        except Exception:
            pass
        self._forget_pid()

    def _run(self):
        import comtypes
        comtypes.CoInitialize()
        word = None
        try:
            while True:
                try:
                    job = self.jobs.get(timeout=PDF_IDLE_MIN * 60)
                except queue.Empty:
                    if word is not None:
                        self._quit(word)
                        word = None
                    continue
                if job == "stop":
                    break
                if job is None:  # прогрев
                    try:
                        word = word or self._start()
                    except Exception:
                        word = None
                    continue
                src, dst, done, box = job
                for attempt in (1, 2):  # Word могли закрыть вручную — один раз перезапускаем
                    try:
                        word = word or self._start()
                        # без запроса преобразования, только чтение, не в «последние файлы»; пароль-заглушка:
                        # документ под паролем даёт ошибку, а не окно ввода пароля, которое некому закрыть
                        doc = word.Documents.Open(src, False, True, False, "-", "-")
                        try:
                            doc.ExportAsFixedFormat(dst, WD_FORMAT_PDF)
                        finally:
                            doc.Close(0)
                        break
                    except Exception as e:
                        if word is not None:
                            self._quit(word)
                        word = None
                        if attempt == 2 or box.get("abandoned"):  # зависший документ второй раз не открываем
                            box["error"] = f"Word не смог сделать PDF: {e}"
                            break
                done.set()
        finally:
            if word is not None:
                self._quit(word)
            comtypes.CoUninitialize()


class Converter:
    def __init__(self, data_dir, mode="auto"):
        self.cache = os.path.join(data_dir, "pdf_cache")
        self.tmp = os.path.join(self.cache, "tmp")
        self.word = self.soffice = None
        self.lock = threading.Lock()
        mode = (mode or "auto").lower()
        if mode in ("auto", "word") and _has_word():
            self.word = _Word(os.path.join(self.cache, "word.pid"))
        elif mode in ("auto", "libreoffice"):
            self.soffice = _find_soffice()
        self.name = "Microsoft Word" if self.word else "LibreOffice" if self.soffice else ""

    @property
    def available(self):
        return bool(self.name)

    def warm(self):
        """При запуске сервера: убрать Word от прошлого запуска и заранее открыть новый."""
        if self.word:
            self.word.kill_leftover()
            self.word.warm()

    @staticmethod
    def _key(docx):
        """Хеш содержимого (а не zip-файла: в нём время записи меняется при каждой сборке)."""
        h = hashlib.sha256()
        with zipfile.ZipFile(io.BytesIO(docx)) as z:
            for n in sorted(z.namelist()):
                h.update(n.encode())
                h.update(z.read(n))
        return h.hexdigest()

    def to_pdf(self, docx):
        if not self.available:
            raise PdfError("На сервере нет Microsoft Word или LibreOffice — PDF сделать нечем")
        try:
            docx = docx_safe.clean(docx)
        except docx_safe.UnsafeDocx as e:
            raise PdfError(str(e)) from e
        os.makedirs(self.tmp, exist_ok=True)
        cached = os.path.join(self.cache, self._key(docx) + ".pdf")
        if os.path.exists(cached):
            os.utime(cached)  # свежие остаются в кеше дольше
            with open(cached, "rb") as f:
                return f.read()
        base = os.path.join(self.tmp, uuid.uuid4().hex)
        src, dst = base + ".docx", base + ".pdf"
        with open(src, "wb") as f:
            f.write(docx)
        try:
            if self.word:
                self.word.convert(src, dst)
            else:
                self._soffice(src)
            if not os.path.exists(dst):
                raise PdfError("PDF не получился")
            os.replace(dst, cached)
        finally:
            for p in (src, dst):
                try:
                    os.remove(p)
                except OSError:  # нет файла или его ещё держит зависший Word
                    pass
        self._prune()
        with open(cached, "rb") as f:
            return f.read()

    def _lo_lockdown(self, profile_dir):
        path = os.path.join(profile_dir, "user", "registrymodifications.xcu")
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except OSError:
            text = LO_EMPTY
        if "DisableMacrosExecution" in text:
            return
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace("</oor:items>", LO_LOCKDOWN + "</oor:items>"))

    def _soffice(self, src):
        profile_dir = os.path.abspath(os.path.join(self.cache, "lo-profile"))
        profile = "file:///" + profile_dir.replace("\\", "/").lstrip("/")
        with self.lock:  # один профиль LibreOffice — по одному документу за раз
            self._lo_lockdown(profile_dir)
            try:
                r = subprocess.run([self.soffice, "--headless", "--norestore", f"-env:UserInstallation={profile}",
                                    "--convert-to", "pdf", "--outdir", self.tmp, src],
                                   capture_output=True, timeout=TIMEOUT)
            except subprocess.TimeoutExpired as e:
                raise PdfError("LibreOffice не ответил вовремя") from e
        if r.returncode:
            raise PdfError("LibreOffice не смог сделать PDF: " + r.stderr.decode("utf-8", "replace")[-300:])

    def _prune(self):
        files = sorted(glob.glob(os.path.join(self.cache, "*.pdf")), key=os.path.getmtime)
        for p in files[:-CACHE_KEEP]:
            try:
                os.remove(p)
            except OSError:
                pass
