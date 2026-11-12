"""Пароли: новые — werkzeug (как в «Заявках ИТ»); при проверке понимаем и формат «Учёта ИТ»
(scrypt$<соль hex>$<ключ hex>) — пароли, перенесённые из него, продолжают действовать."""
import hashlib
import secrets

from werkzeug.security import check_password_hash, generate_password_hash

MIN_LENGTH = 8
_DUMMY = generate_password_hash("-")  # одинаковое время ответа, есть такой логин или нет


def make(password):
    return generate_password_hash(password)


def _check_asset(password, stored):
    try:
        algo, salt_hex, key_hex = stored.split("$")
        if algo != "scrypt":
            return False
        key = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt_hex), n=2 ** 14, r=8, p=1, dklen=32)
        return secrets.compare_digest(key.hex(), key_hex)
    except (ValueError, TypeError):
        return False


def check(password, stored):
    stored = stored or ""
    if not stored or not password:
        check_password_hash(_DUMMY, password or "-")
        return False
    if stored.startswith("scrypt$"):
        return _check_asset(password, stored)
    try:
        return check_password_hash(stored, password)
    except (ValueError, TypeError):
        return False


def dummy_check(password):
    check_password_hash(_DUMMY, password or "-")


def weak_reason(password, login=""):
    """Почему пароль не годится, или пустая строка."""
    if len(password or "") < MIN_LENGTH:
        return f"Пароль слишком короткий — нужно не меньше {MIN_LENGTH} символов"
    if login and password.lower() == login.lower():
        return "Пароль не должен совпадать с логином"
    return ""
