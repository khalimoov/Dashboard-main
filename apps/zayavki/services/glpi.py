"""GLPI (REST API apirest.php, GLPI 10): заявка Mercury → заявка в GLPI, её статус — обратно.

Как устроено:
  * в «Настройках» Mercury — адрес GLPI и App-Token (GLPI → Настройка → Общие → API → клиент API; там же
    разрешить адрес сервера портала). App-Token хранится зашифрованным (portal/vault.py, ключ data/vault.key);
  * у каждого сотрудника ИТ — свой личный ключ API (GLPI → «Мои настройки» → «Ключи удалённого доступа»):
    заявка в GLPI создаётся от его имени, как если бы он завёл её сам. Ключ вводится один раз в окне создания
    заявки и хранится зашифрованным в users.glpi_token;
  * инициатор запроса в GLPI — тот, кто создаёт заявку (как при ручном заведении), и сотрудник(и) из заявки,
    найденные в GLPI по логину AD (persons.login): письма GLPI идут им. Сам GLPI инициатора заявке из API не ставит;
  * выбранные файлы заявки (скан, копии паспортов…) загружаются в GLPI документами, привязанными к заявке;
  * статус: фоновый поток раз в POLL_MINUTES минут спрашивает GLPI об открытых заявках (одна сессия на
    сотрудника, по запросу на заявку — нагрузка на GLPI ничтожная), карточка заявки — при открытии.
    Решена / закрыта в GLPI — заявка Mercury «Готова к исполнению» становится «Исполнена».

Сеть: сервер портала обращается к GLPI напрямую (без прокси — GLPI во внутренней сети).
"""
import html
import json
import mimetypes
import ssl
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from urllib.parse import quote, urlencode

from portal import vault

from . import requests as reqs, settings

STATUS = {1: "Новая", 2: "В работе", 3: "Запланирована", 4: "Ожидает", 5: "Решена", 6: "Закрыта"}
SOLVED = (5, 6)
POLL_MINUTES = 5          # открытые заявки — раз в столько минут
VIEW_REFRESH_SECONDS = 60  # карточка заявки спрашивает GLPI сама, если статус старше
TIMEOUT = 20
VIEW_TIMEOUT = 5
KEY_URL, KEY_APP, KEY_VERIFY, KEY_CA = "glpi_url", "glpi_app_token", "glpi_verify", "glpi_ca"
# номера категории и местоположения в GLPI — на случай, если профилю сотрудника не разрешено читать их списки
KEY_CAT_ID, KEY_LOC_ID = "glpi_category_id", "glpi_location_id"
CERT_HINT = ("сертификат GLPI выдан внутренним центром сертификации (CORP), а сервер портала его не знает: "
             "вставьте сертификаты центра в «Сертификаты ЦС» (Mercury → Настройки → GLPI) или снимите «проверять сертификат»")
TICKET_REQUEST = 2        # тип заявки GLPI: 1 — инцидент, 2 — запрос
# что выбрано в окне сразу (так заводят заявки вручную); человек может поменять
DEFAULT_CATEGORY = "Заявки подразделений"
DEFAULT_LOCATION = "Главный офис"


class GlpiError(Exception):
    def __init__(self, text, code=""):
        super().__init__(text)
        self.code = code  # ERROR_… из ответа GLPI


# ---------------------------------------------------------------- настройки

def _data_dir(cfg):
    return cfg.site.data_dir  # ключ шифрования — общий для портала (data/vault.key)


def conf(db, cfg):
    """{url, app_token, verify, ready} — подключение из настроек; app_token расшифрован (или '' — не задан)."""
    url = settings.get(db, KEY_URL).strip().rstrip("/")
    enc = settings.get(db, KEY_APP)
    app = ""
    if enc:
        try:
            app = vault.decrypt(_data_dir(cfg), bytes.fromhex(enc))
        except (ValueError, vault.VaultError):
            app = ""
    return dict(url=url, app_token=app, has_app=bool(enc), verify=settings.get(db, KEY_VERIFY, "1") != "0",
                ca=settings.get(db, KEY_CA), cat_id=settings.get(db, KEY_CAT_ID), loc_id=settings.get(db, KEY_LOC_ID),
                ready=bool(url))


def check_ca(pem):
    """Сертификаты ЦС (PEM) читаются? '' — да, иначе текст ошибки."""
    if not pem.strip():
        return ""
    try:
        ssl.create_default_context().load_verify_locations(cadata=pem)
        return ""
    except (ssl.SSLError, ValueError) as e:
        return f"сертификаты ЦС не читаются ({e}) — нужен текст PEM: -----BEGIN CERTIFICATE----- …"


def save_conf(db, cfg, url, app_token, verify, ca=None, cat_id=None, loc_id=None):
    """app_token=None — оставить прежний, '' — убрать; ca=None — оставить прежние сертификаты ЦС."""
    for key, v in ((KEY_CAT_ID, cat_id), (KEY_LOC_ID, loc_id)):
        if v is not None:
            v = "".join(ch for ch in str(v) if ch.isdigit())
            settings.put(db, key, v)
    if ca is not None:
        settings.put(db, KEY_CA, ca.strip().replace(chr(13), ""))
    url = (url or "").strip().rstrip("/")
    if url.endswith("/apirest.php"):
        url = url[:-len("/apirest.php")]
    if url and not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    settings.put(db, KEY_URL, url)
    settings.put(db, KEY_VERIFY, "1" if verify else "0")
    if app_token is not None:
        settings.put(db, KEY_APP, vault.encrypt(_data_dir(cfg), app_token.strip()).hex() if app_token.strip() else "")


def user_token(db, cfg, user_id):
    blob = db.value("SELECT glpi_token FROM users WHERE id = :u", u=user_id)
    if not blob:
        return ""
    try:
        return vault.decrypt(_data_dir(cfg), blob)
    except vault.VaultError:
        return ""


def save_user_token(db, cfg, user_id, token):
    token = (token or "").strip()
    db.run("UPDATE users SET glpi_token = :t WHERE id = :u", u=user_id,
           t=vault.encrypt(_data_dir(cfg), token) if token else None)


def ticket_url(c, tid):
    return f"{c['url']}/front/ticket.form.php?id={int(tid)}"


# ---------------------------------------------------------------- REST API

def _error(code, body):
    """GLPI отвечает ошибкой как ["ERROR_…", "текст"] -> (ERROR_…, текст)."""
    try:
        d = json.loads(body)
        if isinstance(d, list) and d:
            return str(d[0]), str(d[-1] if len(d) > 1 else d[0])
        if isinstance(d, dict) and d.get("message"):
            return "", str(d["message"])
    except (ValueError, TypeError):
        pass
    return "", f"HTTP {code}"


class Session:
    """Сессия API от имени сотрудника: with Session(c, token) as s: s.get(...). Закрывается сама."""

    def __init__(self, c, token, timeout=TIMEOUT):
        if not c["url"]:
            raise GlpiError("GLPI не настроен: адрес не указан (Mercury → Настройки → GLPI)")
        if not token:
            raise GlpiError("Нет личного ключа API GLPI")
        self.c, self.token, self.timeout, self.session = c, token, timeout, None
        if not c["verify"]:
            self.ctx = ssl._create_unverified_context()  # noqa: S323 — проверка отключена в настройках
        else:
            self.ctx = ssl.create_default_context()
            if (c.get("ca") or "").strip():  # внутренний центр сертификации (CORP) — к системным
                try:
                    self.ctx.load_verify_locations(cadata=c["ca"])
                except (ssl.SSLError, ValueError):
                    pass  # испорченный текст — save_conf его не пустит; проверка просто не пройдёт
        # GLPI во внутренней сети: системный прокси (на сервере его может и не быть) не нужен
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}),
                                                  urllib.request.HTTPSHandler(context=self.ctx))

    def _call(self, method, path, body=None, ctype="application/json", auth=None):
        url = self.c["url"] + "/apirest.php/" + path.lstrip("/")
        h = {"Accept": "application/json"}
        if self.c["app_token"]:
            h["App-Token"] = self.c["app_token"]
        if auth:
            h["Authorization"] = auth
        elif self.session:
            h["Session-Token"] = self.session
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode("utf-8")
            h["Content-Type"] = ctype
        rq = urllib.request.Request(url, data=data, headers=h, method=method)
        try:
            with self.opener.open(rq, timeout=self.timeout) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            err, text = _error(e.code, e.read().decode("utf-8", "replace"))
            if err.startswith("ERROR_APP_TOKEN") or "app_token" in text.lower():
                text = "GLPI не принял App-Token портала (Mercury → Настройки → GLPI): " + text
            elif e.code == 401 and auth:
                text = "GLPI не принял ваш ключ API: " + text
            raise GlpiError(text, err) from None
        except ssl.SSLCertVerificationError:
            raise GlpiError(CERT_HINT) from None
        except (urllib.error.URLError, OSError) as e:
            if isinstance(getattr(e, "reason", None), ssl.SSLCertVerificationError):
                raise GlpiError(CERT_HINT) from None
            raise GlpiError(f"Нет связи с GLPI ({self.c['url']}): {getattr(e, 'reason', e)}") from None
        try:
            return json.loads(raw.decode("utf-8")) if raw else None
        except ValueError:
            raise GlpiError("GLPI ответил не JSON — проверьте адрес (нужен адрес самого GLPI)") from None

    def __enter__(self):
        d = self._call("GET", "initSession", auth="user_token " + self.token)
        self.session = (d or {}).get("session_token")
        if not self.session:
            raise GlpiError("GLPI не открыл сессию")
        self._best_profile()
        return self

    def _best_profile(self):
        """Сессия API открывается в профиле по умолчанию — часто это Self-Service, которому не разрешено читать
        категории, местоположения и искать пользователей («У Вас нет прав…»). Если у человека есть профиль
        для работы с заявками (интерфейс central), переключаемся на него — только в этой сессии портала."""
        try:
            act = ((self._call("GET", "getActiveProfile") or {}).get("active_profile") or {})
            if act.get("interface") == "central":
                return
            mine = (self._call("GET", "getMyProfiles") or {}).get("myprofiles") or []
            central = [p for p in mine if p.get("interface") == "central"]
            if central:
                self._call("POST", "changeActiveProfile", {"profiles_id": int(central[0]["id"])})
        except GlpiError as e:
            print(f"[GLPI] профиль не переключён: {e}")

    def __exit__(self, *exc):
        try:
            self._call("GET", "killSession")
        except GlpiError:
            pass
        self.session = None

    def get(self, path, **params):
        return self._call("GET", path + ("?" + urlencode(params, doseq=True) if params else ""))

    def post(self, path, data):
        return self._call("POST", path, {"input": data})


def check_app(c):
    """Связь с GLPI и App-Token портала — без личного ключа: GLPI должен отказать именно из-за ключа пользователя."""
    s = Session(c, "-")
    try:
        s._call("GET", "initSession", auth="user_token -")
    except GlpiError as e:
        if e.code.startswith("ERROR_GLPI_LOGIN") or e.code == "ERROR_LOGIN_PARAMETERS_MISSING":
            return True
        raise
    return True


def whoami(s):
    """Чей ключ: {id, name} пользователя GLPI; id = None — GLPI его не сообщил."""
    ses = (s.get("getFullSession") or {}).get("session") or {}
    name = " ".join(x for x in (ses.get("glpirealname"), ses.get("glpifirstname")) if x) or ses.get("glpiname") or ""
    uid = str(ses.get("glpiID") or "")
    return dict(id=int(uid) if uid.isdigit() else None, name=name)


def check(c, token):
    """Проверка связи и ключа: имя пользователя GLPI."""
    with Session(c, token) as s:
        return whoami(s)["name"]


def _items(s, itemtype):
    out, start, step = [], 0, 500
    while True:
        try:
            part = s.get(itemtype + "/", range=f"{start}-{start + step - 1}", expand_dropdowns="false")
        except GlpiError as e:
            if "ERROR_RANGE_EXCEED_TOTAL" in str(e) or "range" in str(e).lower():
                break
            raise
        part = part or []
        out += part
        if len(part) < step:
            break
        start += step
    return out


def _safe_items(s, itemtype):
    """Список из GLPI; профилю без права его читать (Self-Service) — пустой, окно всё равно открывается."""
    try:
        return _items(s, itemtype)
    except GlpiError as e:
        print(f"[GLPI] {itemtype}: {e}")
        return []


def form_lists(s):
    """Категории (для запросов) и местоположения — для выбора в окне."""
    cats = [dict(id=c["id"], name=c.get("completename") or c.get("name") or str(c["id"]))
            for c in _safe_items(s, "ITILCategory") if c.get("is_request", 1)]
    places = [dict(id=x["id"], name=x.get("completename") or x.get("name") or str(x["id"]))
              for x in _safe_items(s, "Location")]
    return sorted(cats, key=lambda x: x["name"].lower()), sorted(places, key=lambda x: x["name"].lower())


def pick(items, name):
    """id пункта с таким названием (полным или последним звеном «A > B > Название»), без учёта регистра; None — нет."""
    want = (name or "").strip().lower()
    for x in items:
        full = x["name"].strip().lower()
        if full == want or full.rsplit(">", 1)[-1].strip() == want:
            return x["id"]
    return None


def find_users(s, logins):
    """{логин (в нижнем регистре): {id, name}} — пользователи GLPI с такими логинами."""
    out = {}
    for login in {(x or "").strip().lower() for x in logins if (x or "").strip()}:
        try:
            d = s.get("search/User", **{
                "criteria[0][field]": 1, "criteria[0][searchtype]": "contains", "criteria[0][value]": f"^{login}$",
                "forcedisplay[0]": 2, "forcedisplay[1]": 1, "forcedisplay[2]": 34, "forcedisplay[3]": 9}) or {}
        except GlpiError as e:  # искать пользователей профилю не разрешено — инициатором будет только создающий
            print(f"[GLPI] поиск пользователя {login}: {e}")
            continue
        for row in d.get("data") or []:
            if str(row.get("1", "")).lower() == login:
                name = " ".join(str(row.get(k) or "") for k in ("34", "9")).strip() or str(row.get("1"))
                out[login] = dict(id=int(row["2"]), name=name)
                break
    return out


def create_ticket(s, title, content, category, location, requesters):
    """Заявка GLPI: тип «Запрос», без наблюдателей и назначений — их ставят в GLPI, как при ручном заведении."""
    data = dict(name=title, content=content, type=TICKET_REQUEST)
    if category:
        data["itilcategories_id"] = int(category)
    if location:
        data["locations_id"] = int(location)
    if requesters:
        data["_users_id_requester"] = [int(x) for x in requesters]
    d = s.post("Ticket", data) or {}
    if not d.get("id"):
        raise GlpiError("GLPI не вернул номер заявки")
    return int(d["id"])


def upload(s, ticket_id, filename, data):
    """Файл — документом GLPI, привязанным к заявке."""
    boundary = "----itportal" + uuid.uuid4().hex
    manifest = json.dumps({"input": {"name": filename, "_filename": [filename], "itemtype": "Ticket",
                                     "items_id": int(ticket_id)}}, ensure_ascii=False)
    mime = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    fn = quote(filename)
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"uploadManifest\"\r\n"
            f"Content-Type: application/json\r\n\r\n{manifest}\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"filename[0]\"; filename=\"{fn}\"; "
            f"filename*=UTF-8''{fn}\r\nContent-Type: {mime}\r\n\r\n").encode("utf-8") + bytes(data) + \
        f"\r\n--{boundary}--\r\n".encode("utf-8")
    s._call("POST", "Document", body, ctype="multipart/form-data; boundary=" + boundary)


def ticket_status(s, tid):
    d = s.get(f"Ticket/{int(tid)}") or {}
    st = d.get("status")
    return int(st) if st else None


# ---------------------------------------------------------------- отвязка: удалить в GLPI, если там ничего не делали

# что сотрудники GLPI могли сделать с заявкой — подчинённые записи заявки (API: Ticket/<id>/<тип>)
WORK_ITEMS = (("ITILFollowup", "комментарии"), ("TicketTask", "задачи"), ("ITILSolution", "решение"),
              ("TicketValidation", "согласование"))
CREATE_GRACE = 300  # с; правки автора заявки в первые минуты — это сам портал (файлы, правила GLPI), не работа
_MISSING = ("ERROR_ITEM_NOT_FOUND", "ERROR_NOT_FOUND", "ERROR_RESOURCE_NOT_FOUND_NOR_COMMONDBTM")


def _when(v):
    try:
        return time.mktime(time.strptime(str(v)[:19], "%Y-%m-%d %H:%M:%S"))
    except (TypeError, ValueError):
        return None


def _who_id(user_name):
    """«Иванов Иван (15)» -> 15; автоматические действия GLPI (без номера) -> None."""
    s = str(user_name or "").strip()
    if s.endswith(")") and "(" in s:
        n = s[s.rindex("(") + 1:-1]
        if n.isdigit():
            return int(n)
    return None


def _who_name(user_name):
    s = str(user_name or "").strip()
    return s[:s.rindex("(")].strip() if _who_id(s) is not None else s


def activity(s, tid, linked=False):
    """Что сделано с заявкой в GLPI: {gone: её нет / в корзине, status, actions: [«что — кто»…]}.
    Пустой actions — с заявкой ничего не делали, её можно удалить без вопросов."""
    try:
        t = s.get(f"Ticket/{int(tid)}") or {}
    except GlpiError as e:
        if e.code in _MISSING or "not found" in str(e).lower():
            return dict(gone=True, status=None, actions=[])
        raise
    if int(t.get("is_deleted") or 0):
        return dict(gone=True, status=t.get("status"), actions=[])
    st = int(t.get("status") or 0) or None
    author, born = int(t.get("users_id_recipient") or 0), _when(t.get("date_creation") or t.get("date"))
    actions = []
    if linked:
        actions.append("заявку завели в GLPI вручную, к порталу её только привязали")
    if st in SOLVED:
        actions.append(f"статус «{STATUS[st]}»")
    for itemtype, label in WORK_ITEMS:
        try:
            rows = s.get(f"Ticket/{int(tid)}/{itemtype}", expand_dropdowns="true") or []
        except GlpiError as e:
            if e.code in _MISSING:
                continue
            actions.append(f"{label}: не удалось проверить ({e})")
            continue
        if isinstance(rows, list) and rows:
            who = sorted({str(r.get("users_id") or "").strip() for r in rows if isinstance(r, dict)} - {"", "0"})
            actions.append(f"{label}: {len(rows)}" + (f" ({', '.join(who)})" if who else ""))
    # история заявки: правки других сотрудников (назначили, сменили статус, исправили текст…)
    try:
        log = s.get(f"Ticket/{int(tid)}/Log", range="0-999") or []
    except GlpiError as e:
        log = None
        if st and st != 1:
            actions.append(f"статус «{STATUS.get(st, st)}»")
        actions.append(f"история заявки GLPI не читается ({e}) — проверьте её в GLPI сами")
    if log:
        people = {}
        for x in log if isinstance(log, list) else []:
            uid = _who_id(x.get("user_name"))
            if uid is None:
                continue  # автоматическое действие GLPI
            if uid == author:
                when = _when(x.get("date_mod"))
                if not when or not born or when - born <= CREATE_GRACE or x.get("itemtype_link") == "Document":
                    continue
            people.setdefault(_who_name(x.get("user_name")), 0)
            people[_who_name(x.get("user_name"))] += 1
        if people:
            actions.append("изменения в заявке: " + ", ".join(f"{n} ({k})" for n, k in people.items()))
    return dict(gone=False, status=st, actions=actions)


def delete_ticket(s, tid):
    """Заявку — в корзину GLPI (оттуда её можно восстановить)."""
    d = s._call("DELETE", f"Ticket/{int(tid)}")
    # GLPI отвечает [{"<id>": true|false, "message": "…"}] (или пусто — 204)
    for x in d if isinstance(d, list) else [d] if isinstance(d, dict) else []:
        if isinstance(x, dict) and any(v is False for k, v in x.items() if k != "message"):
            raise GlpiError("GLPI не удалил заявку: " + (str(x.get("message") or "") or "нет права удалять заявки"))


def content_html(text):
    """Описание заявки GLPI 10 — HTML: абзацы и переносы строк из обычного текста."""
    paras = [p for p in (text or "").replace("\r\n", "\n").split("\n\n")]
    return "".join("<p>" + html.escape(p).replace("\n", "<br>") + "</p>" for p in paras if p.strip())


# ---------------------------------------------------------------- статус заявки

def apply_status(db, r, st, user_id=None):
    """Статус GLPI st у заявки r (строка requests): запомнить, записать в историю, если изменился;
    решена / закрыта — заявка «Готова к исполнению» становится «Исполнена»."""
    db.run("UPDATE requests SET glpi_status = :s, glpi_checked_at = now() WHERE id = :id", s=st, id=r["id"])
    if st and st != r["glpi_status"]:
        reqs.log(db, r["id"], user_id, f"GLPI № {r['glpi_id']}: {STATUS.get(st, st)}")
    if st in SOLVED and r["status"] == "ready":
        db.run("UPDATE requests SET status = 'done', updated_at = now() WHERE id = :id", id=r["id"])
        reqs.log(db, r["id"], user_id, f"Статус: Заявка исполнена (в GLPI {STATUS[st].lower()})")


def _poll_token(db, cfg, by):
    """Ключ для вопроса о заявке: того, кто её создал, а если его ключа нет — любого сотрудника с ключом."""
    tok = user_token(db, cfg, by) if by else ""
    if tok:
        return tok
    for u in db.all("SELECT id FROM users WHERE glpi_token IS NOT NULL AND active AND deleted_at IS NULL ORDER BY id"):
        tok = user_token(db, cfg, u["id"])
        if tok:
            return tok
    return ""


def refresh_one(db, cfg, rid):
    """Карточка заявки: спросить GLPI, если статус давно не обновлялся. Ошибки не мешают открыть карточку."""
    r = db.one("SELECT id, status, glpi_id, glpi_status, glpi_by FROM requests WHERE id = :id AND glpi_id IS NOT NULL "
               "AND (glpi_checked_at IS NULL OR glpi_checked_at < now() - make_interval(secs => :s))",
               id=rid, s=VIEW_REFRESH_SECONDS)
    if not r:
        return
    c = conf(db, cfg)
    tok = _poll_token(db, cfg, r["glpi_by"])
    if not c["ready"] or not tok:
        return
    try:
        with Session(c, tok, timeout=VIEW_TIMEOUT) as s:
            st = ticket_status(s, r["glpi_id"])
    except GlpiError:
        db.run("UPDATE requests SET glpi_checked_at = now() WHERE id = :id", id=rid)
        return
    apply_status(db, r, st)


def poll(db, cfg):
    """Все открытые заявки GLPI, о которых давно не спрашивали, — по сессии на сотрудника."""
    rows = db.all("SELECT id, status, glpi_id, glpi_status, glpi_by FROM requests WHERE glpi_id IS NOT NULL "
                  "AND (glpi_status IS NULL OR glpi_status NOT IN (5, 6) OR status = 'ready') "
                  "AND (glpi_checked_at IS NULL OR glpi_checked_at < now() - make_interval(mins => :m)) "
                  "ORDER BY glpi_checked_at NULLS FIRST LIMIT 500", m=POLL_MINUTES)
    if not rows:
        return
    c = conf(db, cfg)
    if not c["ready"]:
        return
    by_token = {}
    for r in rows:
        tok = _poll_token(db, cfg, r["glpi_by"])
        if tok:
            by_token.setdefault(tok, []).append(r)
    for tok, items in by_token.items():
        try:
            with Session(c, tok) as s:
                for r in items:
                    try:
                        st = ticket_status(s, r["glpi_id"])
                    except GlpiError:  # заявку удалили в GLPI или нет прав её видеть
                        st = r["glpi_status"]
                    with db.tx():
                        apply_status(db, r, st)
        except GlpiError as e:
            print(f"[GLPI] статус заявок не обновлён: {e}")


def start_poller(pool, cfg):
    def loop():
        while True:
            time.sleep(60)
            try:
                with pool.connection() as db:
                    poll(db, cfg)
            except Exception:  # noqa: BLE001 — фоновый поток не должен падать
                traceback.print_exc()

    threading.Thread(target=loop, name="glpi-status", daemon=True).start()
