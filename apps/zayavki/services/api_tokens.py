"""Ключи доступа к API: выдаёт администратор, программа передаёт ключ в заголовке Authorization: Bearer <ключ>."""
import hashlib
import secrets

PREFIX = "zk_"


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create(db, name, user_id):
    """Новый ключ. Возвращает сам ключ — в базе остаётся только его хеш, второй раз его не показать."""
    token = PREFIX + secrets.token_urlsafe(32)
    db.run("INSERT INTO api_tokens(name, token_hash, prefix, created_by) VALUES(:n, :h, :p, :u)",
           n=name, h=_hash(token), p=token[:len(PREFIX) + 6], u=user_id)
    return token


def check(db, token):
    """Действующий ключ или None; отмечает время последнего обращения."""
    if not token or not token.startswith(PREFIX):
        return None
    return db.one("UPDATE api_tokens SET last_used_at = now() WHERE token_hash = :h AND revoked_at IS NULL "
                  "RETURNING id, name", h=_hash(token))


def all_tokens(db):
    return db.all("SELECT t.*, u.name AS who FROM api_tokens t LEFT JOIN users u ON u.id = t.created_by "
                  "ORDER BY t.revoked_at IS NOT NULL, t.id DESC")


def revoke(db, tid):
    db.run("UPDATE api_tokens SET revoked_at = now() WHERE id = :id AND revoked_at IS NULL", id=tid)
