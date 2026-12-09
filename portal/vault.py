"""Шифрование скрытых заметок «Ссылок» (логины, пароли — то, что видит только администратор портала).

В базе заметка лежит зашифрованной: утечка базы или её резервной копии не выдаёт пароли. Ключ — отдельный файл
data/vault.key (создаётся сам при первой заметке). Без этого файла заметки не прочитать: переносите и сохраняйте
его вместе с папкой data/.

Шифр — из стандартной библиотеки Python (сервер без интернета, лишних пакетов не ставим): поток ключа —
HMAC-SHA256(ключ шифрования, nonce ‖ номер блока), к нему XOR текста (режим счётчика на PRF), затем
HMAC-SHA256(ключ подписи, всё зашифрованное) — подмена или порча данных обнаруживается.
Формат: b"v1" ‖ nonce(16) ‖ шифртекст ‖ подпись(32).
"""
import hashlib
import hmac
import os
import secrets

KEY_FILE = "vault.key"
VERSION = b"v1"
NONCE = 16
TAG = 32


class VaultError(ValueError):
    pass


def _master(data_dir, create):
    path = os.path.join(data_dir, KEY_FILE)
    if not os.path.exists(path):
        if not create:
            raise VaultError(f"Нет ключа {path} — заметки не прочитать. Верните файл из резервной копии папки data")
        os.makedirs(data_dir, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # читает только владелец (на Linux)
        with os.fdopen(fd, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        try:
            key = bytes.fromhex(f.read().strip())
        except ValueError:
            key = b""
    if len(key) != 32:
        raise VaultError(f"Файл ключа {path} повреждён")
    return key


def _keys(data_dir, create=False):
    m = _master(data_dir, create)
    return hmac.new(m, b"it-portal links enc", hashlib.sha256).digest(), hmac.new(m, b"it-portal links mac", hashlib.sha256).digest()


def _stream(key, nonce, n):
    out = bytearray()
    block = 0
    while len(out) < n:
        out += hmac.new(key, nonce + block.to_bytes(8, "big"), hashlib.sha256).digest()
        block += 1
    return bytes(out[:n])


def encrypt(data_dir, text):
    enc, mac = _keys(data_dir, create=True)
    raw = text.encode("utf-8")
    nonce = secrets.token_bytes(NONCE)
    body = VERSION + nonce + bytes(a ^ b for a, b in zip(raw, _stream(enc, nonce, len(raw))))
    return body + hmac.new(mac, body, hashlib.sha256).digest()


def decrypt(data_dir, blob):
    blob = bytes(blob)
    if len(blob) < len(VERSION) + NONCE + TAG or not blob.startswith(VERSION):
        raise VaultError("Заметка повреждена")
    enc, mac = _keys(data_dir)
    body, tag = blob[:-TAG], blob[-TAG:]
    if not hmac.compare_digest(tag, hmac.new(mac, body, hashlib.sha256).digest()):
        raise VaultError("Заметка не сходится с ключом data/vault.key — ключ другой или данные испорчены")
    nonce, ct = body[len(VERSION):len(VERSION) + NONCE], body[len(VERSION) + NONCE:]
    return bytes(a ^ b for a, b in zip(ct, _stream(enc, nonce, len(ct)))).decode("utf-8")
