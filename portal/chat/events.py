"""Доставка чата: маленький асинхронный сервер (asyncio) — держит открытые окна чата и говорит им «есть новое».

Зачем отдельно: основной сервер (waitress) отвечает и сразу освобождает поток, а окно чата ждёт новостей часами.
Здесь ждущее окно — это просто запись в памяти, а не занятый поток: тысячи окон не мешают порталу.

    браузер  --GET /chat/events (cookie входа)-->  этот сервер  --LISTEN it_portal_chat-->  PostgreSQL
    портал сохранил сообщение -> NOTIFY it_portal_chat {"c": переписка} -> участникам: event: chat
    окно получает событие и спрашивает у портала, что изменилось (/chat/api/sync) — права проверяет портал

Ещё он знает, кто сейчас с открытым порталом (зелёная точка): presence.

Программа уведомлений для Windows (portal/tools/notify, portal/views/notify.py) ждёт здесь же, но не потоком, а «долгим
запросом»: GET /chat/events/wait с ключом компьютера (Authorization: Bearer) — ответ приходит, как только у человека
появилось новое, или через WAIT секунд «ничего». Готовый ответ антивирусы и прокси не задерживают (поток — могут).
В «в сети» программа не считается — это про открытый портал.

Запуск: сам вместе с порталом (run.py, поток со своим циклом asyncio) или отдельно — python -m portal.chat.events
([chat] events_inline = no). Порт — [chat] events_port (8101). За nginx адрес /chat/events проксируется сюда
(deploy/nginx-*.conf); без nginx браузер ходит на тот же адрес сайта, но порт events_port.
"""
import asyncio
import json
import logging
import threading
import time
from http.cookies import SimpleCookie
from urllib.parse import urlsplit

PATH = "/chat/events"
PING = 15           # с: event: ping — чтобы прокси не закрыл «молчащее» соединение, а окно видело, что доставка жива
PAD = b": " + b" " * 2048 + b"\n\n"  # 2 КБ пустого комментария в начале — проталкивает поток через буферизующие прокси
RECHECK = 300       # с: заново проверить вход (вышел, отключили — окно закрывается)
GRACE = 10          # с: перезагрузка страницы — ещё не «не в сети»
MAX_PER_USER = 12
MAX_TOTAL = 3000
WAIT = 25           # с: сколько программа уведомлений ждёт «есть новое» в одном запросе
MAX_DEVICES = 2000

log = logging.getLogger("it-portal.chat")
_started = {}


class Hub:
    def __init__(self, cfg):
        self.cfg = cfg
        self.clients = {}       # user_id -> {asyncio.Queue}
        self.devices = {}       # user_id -> {asyncio.Queue} — ждущие программы уведомлений (/wait)
        self.n_devices = 0
        self.gone = {}          # user_id -> время ухода (presence с задержкой GRACE)
        self.total = 0
        self.core = self.chat = None
        self.core_lock = asyncio.Lock()
        self.chat_lock = asyncio.Lock()
        self.listening = False

    # ------------------------------------------------------------ база
    async def _connect(self, schema):
        import psycopg
        d = self.cfg.db_params(schema)
        return await psycopg.AsyncConnection.connect(
            host=d["host"], port=d["port"], dbname=d["database"], user=d["user"], password=d["password"] or None,
            application_name=f"it-portal chat-events {schema}", autocommit=True, connect_timeout=10)

    async def _query(self, which, sql, params):
        lock = self.core_lock if which == "core" else self.chat_lock
        async with lock:
            for attempt in (1, 2):
                con = getattr(self, which)
                try:
                    if con is None or con.closed:
                        con = await self._connect(which)
                        setattr(self, which, con)
                    cur = await con.execute(sql, params)
                    return await cur.fetchall()
                except Exception:  # noqa: BLE001 — разорвалось: одно переподключение
                    setattr(self, which, None)
                    if attempt == 2:
                        raise

    async def user_of(self, token):
        """Кто вошёл по cookie (как portal.sso.identity, без продления сессии) -> user_id или None."""
        from ..sso import _hash
        if not token or len(token) > 200:
            return None
        rows = await self._query("core", "SELECT s.user_id FROM core.sessions s JOIN core.users u ON u.id = s.user_id "
                                         "WHERE s.token_hash = %s AND s.expires_at > now() AND u.active "
                                         "AND u.deleted_at IS NULL AND NOT u.must_change_password", (_hash(token),))
        return rows[0][0] if rows else None

    async def device_of(self, token):
        """Чей компьютер по ключу программы уведомлений (core.notify_devices) -> user_id или None."""
        from ..sso import _hash
        if not token or len(token) > 200:
            return None
        rows = await self._query("core", "SELECT d.user_id FROM core.notify_devices d JOIN core.users u ON u.id = d.user_id "
                                         "WHERE d.token_hash = %s AND u.active AND u.deleted_at IS NULL", (_hash(token),))
        return rows[0][0] if rows else None

    async def members(self, cid):
        return [r[0] for r in await self._query("chat", "SELECT user_id FROM chat.members WHERE conv_id = %s", (cid,))]

    # ------------------------------------------------------------ рассылка
    def _send(self, uids, event, data):
        msg = f"event: {event}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n".encode()
        wake = event == "chat" and data.get("k") != "users"  # программам уведомлений — только про сообщения
        for u in uids:
            if wake:
                for q in list(self.devices.get(u, ())):
                    try:
                        q.put_nowait(1)
                    except asyncio.QueueFull:
                        pass
            for q in list(self.clients.get(u, ())):
                try:
                    q.put_nowait(msg)
                except asyncio.QueueFull:  # окно не успевает читать — пусть переподключится и спросит всё заново
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        pass
                    q.put_nowait(None)

    def broadcast(self, event, data):
        self._send(list(self.clients), event, data)

    async def on_notify(self, payload):
        try:
            p = json.loads(payload)
        except ValueError:
            return
        if "c" in p:
            self._send(await self.members(int(p["c"])), "chat", dict(c=int(p["c"])))
        elif "u" in p:
            self._send([int(u) for u in p["u"]], "chat", {})
        elif p.get("all"):
            self.broadcast("chat", dict(k=p.get("k", "users")))

    async def listen(self):
        """LISTEN it_portal_chat; оборвалось — переподключиться и попросить все окна обновиться (могли пропустить)."""
        from .store import CHANNEL
        delay = 1
        while True:
            try:
                con = await self._connect("chat")
                await con.execute(f"LISTEN {CHANNEL}")
                if self.listening is False and delay > 1:
                    self.broadcast("chat", dict(k="resync"))
                self.listening, delay = True, 1
                async for n in con.notifies():
                    try:
                        await self.on_notify(n.payload)
                    except Exception as e:  # noqa: BLE001 — одно событие не должно ронять доставку
                        log.warning("чат: событие не разослано: %s", e)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001
                if self.listening:
                    log.warning("чат: нет связи с базой (%s) — переподключаюсь", e)
                self.listening = False
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)

    async def presence_loop(self):
        """Ушедший больше GRACE секунд назад и не вернувшийся — «не в сети»."""
        while True:
            await asyncio.sleep(2)
            now = time.monotonic()
            for u, t in list(self.gone.items()):
                if now - t >= GRACE:
                    del self.gone[u]
                    if not self.clients.get(u):
                        self.broadcast("presence", dict(u=u, on=0))

    # ------------------------------------------------------------ HTTP
    async def handle(self, reader, writer):
        q = uid = None
        try:
            try:
                head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 15)
            except (asyncio.TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, ConnectionError):
                return
            lines = head.decode("latin-1").split("\r\n")
            parts = lines[0].split(" ")
            if len(parts) != 3:
                return
            method, target = parts[0], parts[1]
            headers = {}
            for line in lines[1:]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
            path = urlsplit(target).path
            cors = self._cors(headers)
            if cors is None:
                return await self._reply(writer, 403, "чужой сайт")
            if path == PATH + "/health" and method == "GET":
                return await self._reply(writer, 200, json.dumps(self.stats()), "application/json", cors)
            if method == "OPTIONS":
                return await self._reply(writer, 204, "", headers=cors)
            if path == PATH + "/wait" and method == "GET":
                return await self._wait(writer, headers)
            if path != PATH or method != "GET":
                return await self._reply(writer, 404, "нет такого адреса", headers=cors)
            token = self._cookie(headers)
            try:
                uid = await self.user_of(token)
            except Exception as e:  # noqa: BLE001
                log.warning("чат: не проверить вход: %s", e)
                return await self._reply(writer, 503, "база недоступна", headers=cors)
            if not uid:
                return await self._reply(writer, 401, "нужно войти", headers=cors)
            if self.total >= MAX_TOTAL or len(self.clients.get(uid, ())) >= MAX_PER_USER:
                uid = None
                return await self._reply(writer, 429, "слишком много окон", headers=cors)
            writer.write(("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream; charset=utf-8\r\n"
                          "Cache-Control: no-store\r\nX-Accel-Buffering: no\r\nConnection: keep-alive\r\n"
                          + "".join(f"{k}: {v}\r\n" for k, v in cors) + "\r\n").encode("latin-1"))
            q = asyncio.Queue(maxsize=200)
            first = not self.clients.get(uid) and uid not in self.gone
            self.clients.setdefault(uid, set()).add(q)
            self.gone.pop(uid, None)
            self.total += 1
            if first:
                self.broadcast("presence", dict(u=uid, on=1))
            hello = dict(online=sorted(set(self.clients) | set(self.gone)))
            writer.write(PAD + f"retry: 3000\nevent: hello\ndata: {json.dumps(hello)}\n\n".encode())
            await writer.drain()
            checked = time.monotonic()
            while True:
                try:
                    item = await asyncio.wait_for(q.get(), PING)
                except asyncio.TimeoutError:
                    item = b"event: ping\ndata: 1\n\n"  # не комментарий: комментарии до JS не доходят
                if item is None:
                    break
                writer.write(item)
                await asyncio.wait_for(writer.drain(), 20)
                if time.monotonic() - checked > RECHECK:
                    checked = time.monotonic()
                    if await self.user_of(token) != uid:
                        break
        except (ConnectionError, asyncio.TimeoutError, OSError):
            pass
        except Exception as e:  # noqa: BLE001
            log.warning("чат: ошибка соединения: %s", e)
        finally:
            if q is not None and uid:
                qs = self.clients.get(uid, set())
                qs.discard(q)
                self.total -= 1
                if not qs:
                    self.clients.pop(uid, None)
                    self.gone[uid] = time.monotonic()
            try:
                writer.close()
            except Exception:  # noqa: BLE001
                pass

    async def _wait(self, writer, headers):
        """Программа уведомлений: ждать «есть новое» до WAIT секунд и ответить готовым JSON."""
        auth = headers.get("authorization", "")
        token = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
        try:
            uid = await self.device_of(token)
        except Exception as e:  # noqa: BLE001
            log.warning("чат: не проверить ключ программы уведомлений: %s", e)
            return await self._reply(writer, 503, "база недоступна")
        if not uid:
            return await self._reply(writer, 401, "компьютер не подключён")
        if self.n_devices >= MAX_DEVICES or len(self.devices.get(uid, ())) >= MAX_PER_USER:
            return await self._reply(writer, 429, "слишком много ожиданий")
        q = asyncio.Queue(maxsize=8)
        self.devices.setdefault(uid, set()).add(q)
        self.n_devices += 1
        try:
            try:
                await asyncio.wait_for(q.get(), WAIT)
                body = '{"e":"chat"}'
            except asyncio.TimeoutError:
                body = '{"e":"none"}'
        finally:
            qs = self.devices.get(uid, set())
            qs.discard(q)
            if not qs:
                self.devices.pop(uid, None)
            self.n_devices -= 1
        return await self._reply(writer, 200, body, "application/json")

    @staticmethod
    def _cookie(headers):
        from ..sso import COOKIE
        c = SimpleCookie()
        try:
            c.load(headers.get("cookie", ""))
        except Exception:  # noqa: BLE001
            return None
        return c[COOKIE].value if COOKIE in c else None

    @staticmethod
    def _cors(headers):
        """Без nginx страница (порт сайта) и доставка (events_port) — разные «источники»: пускаем только страницы
        того же сервера (то же имя, другой порт). Чужой сайт -> None."""
        origin = headers.get("origin")
        if not origin:
            return []
        o = urlsplit(origin)
        host = urlsplit("//" + headers.get("host", "")).hostname
        if not o.hostname or not host or o.hostname.lower() != host.lower():
            return None
        return [("Access-Control-Allow-Origin", origin), ("Access-Control-Allow-Credentials", "true"),
                ("Vary", "Origin")]

    @staticmethod
    async def _reply(writer, code, text, ctype="text/plain; charset=utf-8", headers=()):
        reason = {200: "OK", 204: "No Content", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found",
                  429: "Too Many Requests", 503: "Service Unavailable"}.get(code, "Error")
        body = text.encode()
        writer.write((f"HTTP/1.1 {code} {reason}\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
                      "Cache-Control: no-store\r\nConnection: close\r\n"
                      + "".join(f"{k}: {v}\r\n" for k, v in headers) + "\r\n").encode("latin-1") + body)
        try:
            await asyncio.wait_for(writer.drain(), 5)
        except (asyncio.TimeoutError, ConnectionError, OSError):
            pass

    def stats(self):
        return dict(online=len(self.clients), connections=self.total, devices=self.n_devices, db=self.listening)


async def serve(cfg, ready=None):
    hub = Hub(cfg)
    server = await asyncio.start_server(hub.handle, cfg.host or "0.0.0.0", cfg.chat_events_port, limit=16384)
    _started["hub"] = hub
    tasks = [asyncio.create_task(hub.listen()), asyncio.create_task(hub.presence_loop())]
    if ready:
        ready.set()
    try:
        async with server:
            await server.serve_forever()
    finally:
        for t in tasks:
            t.cancel()


def _loop():
    # psycopg на Windows работает только с SelectorEventLoop (ProactorEventLoop — по умолчанию — не подходит)
    return asyncio.SelectorEventLoop()


def start(cfg, log_=print):
    """Запустить доставку в отдельном потоке рядом с порталом (run.py). Порт занят — портал работает без неё
    (окна чата будут спрашивать сами раз в несколько секунд)."""
    if not cfg.chat_events_port or _started.get("thread"):
        return
    ready = threading.Event()
    err = {}

    def run():
        loop = _loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(serve(cfg, ready))
        except Exception as e:  # noqa: BLE001
            err["e"] = e
            ready.set()

    t = threading.Thread(target=run, name="chat-events", daemon=True)
    t.start()
    ready.wait(10)
    if err:
        log_(f"  [!] доставка чата не запущена (порт {cfg.chat_events_port}): {err['e']} — чат будет обновляться опросом")
    else:
        _started["thread"] = t


def main():
    import os
    import sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from portal.config import Config
    cfg = Config()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    print(f"Доставка чата IT-Portal: {cfg.host}:{cfg.chat_events_port}{PATH}")
    loop = _loop()
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(serve(cfg))
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
