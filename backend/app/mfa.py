"""Administrator authenticator enrollment and one-time verification."""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import time

from fastapi import HTTPException

from .security import decrypt_secret, encrypt_secret


def totp(secret: str, counter: int) -> str:
    digest = hmac.digest(base64.b32decode(secret), counter.to_bytes(8, "big"), "sha1")
    offset = digest[-1] & 15
    value = int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff
    return f"{value % 1_000_000:06d}"


def _counter(secret: str, supplied: str) -> int | None:
    if not re.fullmatch(r"[0-9]{6}", supplied):
        return None
    now = int(time.time()) // 30
    return next((counter for counter in (now, now - 1, now + 1)
                 if hmac.compare_digest(totp(secret, counter), supplied)), None)


def _code_hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def enabled(conn, user_id: int) -> bool:
    return conn.execute("SELECT 1 FROM admin_totp WHERE user_id=?", (user_id,)).fetchone() is not None


def verify(conn, user_id: int, supplied: str | None) -> None:
    """Verify and consume a factor within the caller's write transaction."""
    row = conn.execute("SELECT encrypted_secret,last_counter FROM admin_totp WHERE user_id=?", (user_id,)).fetchone()
    if row is None:
        return
    if not supplied:
        raise HTTPException(428, {"code": "mfa_required", "message": "请输入验证码或一次性恢复码"})
    supplied = supplied.strip().upper()
    counter = _counter(decrypt_secret(row["encrypted_secret"]), supplied)
    if counter is not None and conn.execute("""UPDATE admin_totp SET last_counter=?
        WHERE user_id=? AND last_counter<?""", (counter,user_id,counter)).rowcount:
        return
    if re.fullmatch(r"[0-9A-F]{20}", supplied) and conn.execute(
        "DELETE FROM admin_recovery_codes WHERE user_id=? AND code_hash=?", (user_id,_code_hash(supplied)),
    ).rowcount:
        return
    raise HTTPException(422, "验证码或恢复码无效、过期或已使用")


def begin(conn, user_id: int, token_hash: str, factor: str | None) -> str:
    verify(conn, user_id, factor)
    secret = base64.b32encode(secrets.token_bytes(20)).decode()
    conn.execute("""INSERT INTO admin_totp_pending VALUES(?,?,?) ON CONFLICT(token_hash) DO UPDATE SET
        encrypted_secret=excluded.encrypted_secret,expires_at=excluded.expires_at""",
        (token_hash,encrypt_secret(secret),int(time.time())+600))
    return secret


def confirm(conn, user_id: int, token_hash: str, code: str) -> list[str]:
    pending = conn.execute("SELECT encrypted_secret FROM admin_totp_pending WHERE token_hash=? AND expires_at>?",
                           (token_hash,int(time.time()))).fetchone()
    if not pending:
        raise HTTPException(409, "绑定请求已过期，请重新开始")
    counter = _counter(decrypt_secret(pending["encrypted_secret"]), code.strip())
    if counter is None:
        raise HTTPException(422, "验证器验证码不正确")
    conn.execute("""INSERT INTO admin_totp VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET
        encrypted_secret=excluded.encrypted_secret,last_counter=excluded.last_counter""",
        (user_id,pending["encrypted_secret"],counter))
    recovery = [secrets.token_hex(10).upper() for _ in range(8)]
    conn.execute("DELETE FROM admin_recovery_codes WHERE user_id=?", (user_id,))
    conn.executemany("INSERT INTO admin_recovery_codes VALUES(?,?)",
                     ((user_id,_code_hash(value)) for value in recovery))
    conn.execute("DELETE FROM admin_totp_pending WHERE token_hash=?", (token_hash,))
    conn.execute("DELETE FROM web_sessions WHERE user_id=? AND token_hash<>?", (user_id,token_hash))
    conn.execute("DELETE FROM feedback_mini_sessions WHERE user_id=?", (user_id,))
    return recovery
