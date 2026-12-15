"""Revocable web sessions, browser request protection and login budgets."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import sqlite3
import time
from functools import lru_cache

from fastapi import HTTPException, Request, Response

from . import db, security
from .config import FRONTEND_ORIGINS, TOKEN_EXPIRE_HOURS

COOKIE = "indicator_session"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
SESSION_SECONDS = TOKEN_EXPIRE_HOURS * 3600
ACCOUNT_ATTEMPTS = 5
SOURCE_ATTEMPTS = 120


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def credentials(request: Request) -> tuple[str, str]:
    authorization = request.headers.get("authorization")
    if authorization is not None:
        scheme, _, token = authorization.partition(" ")
        return (token if scheme.lower() == "bearer" else ""), "api"
    return request.cookies.get(COOKIE, ""), "browser"


def require_browser_origin(request: Request) -> None:
    if security.production():
        origins = security.browser_origins()
    else:
        origins = {*FRONTEND_ORIGINS, f"{request.url.scheme}://{request.url.netloc}"}
    if request.headers.get("x-report-browser") != "1" or request.headers.get("origin") not in origins:
        raise HTTPException(403, "浏览器请求来源未通过校验")


def lookup(conn, token: str, channel: str):
    user_id = security.decode_access_token(token) if token else None
    if user_id is None:
        return None
    return conn.execute("""SELECT s.token_hash,u.id,u.role,u.status,u.must_change_password
        FROM web_sessions s JOIN users u ON u.id=s.user_id
        WHERE s.token_hash=? AND s.user_id=? AND s.channel=? AND s.expires_at>?""",
        (_hash(token), user_id, channel, int(time.time()))).fetchone()


def live(conn, token_hash: str, user_id: int) -> bool:
    return conn.execute("SELECT 1 FROM web_sessions WHERE token_hash=? AND user_id=? AND expires_at>?",
                        (token_hash, user_id, int(time.time()))).fetchone() is not None


def issue(conn, user_id: int, channel: str) -> str:
    now = int(time.time())
    token = security.create_access_token(user_id)
    conn.execute("DELETE FROM web_sessions WHERE expires_at<=?", (now,))
    conn.execute("INSERT INTO web_sessions VALUES(?,?,?,?)",
                 (_hash(token), user_id, channel, now + SESSION_SECONDS))
    return token


def set_browser_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, path="/api",
                        secure=security.production(), httponly=True, samesite="strict")


def clear_browser_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/api", secure=security.production(),
                           httponly=True, samesite="strict")


@lru_cache(maxsize=1)
def _dummy_password_hash() -> str:
    return security.hash_password(secrets.token_urlsafe(32))


def verifies(row, password: str) -> bool:
    password_hash = row["password_hash"] if row else _dummy_password_hash()
    valid = security.verify_password(password, password_hash)
    return bool(row and row["status"] == "active" and valid)


def _budget_key(kind: str, value: str) -> str:
    return hmac.digest(security.signing_key().encode(), f"{kind}\0{value}".encode(), "sha256").hex()


def start_login(request: Request, username: str) -> str:
    """Reserve an account and source attempt atomically before password verification."""
    now = int(time.time())
    account = _budget_key("account", username.strip().casefold())
    source = _budget_key("source", request.client.host if request.client else "")
    blocked = 0
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for key in (account, source):
            row = conn.execute("SELECT blocked_until FROM auth_login_budgets WHERE subject=? AND expires_at>?",
                               (key, now)).fetchone()
            if row:
                blocked = max(blocked, row["blocked_until"] - now)
        if blocked == 0:
            conn.execute("DELETE FROM auth_login_budgets WHERE expires_at<=?", (now,))
            for key, threshold in ((account, ACCOUNT_ATTEMPTS), (source, SOURCE_ATTEMPTS)):
                row = conn.execute("SELECT attempts,expires_at FROM auth_login_budgets WHERE subject=?",
                                   (key,)).fetchone()
                attempts, expires = (row["attempts"] + 1, row["expires_at"]) if row else (1, now + 900)
                delay = min(30 * (2 ** min(attempts - threshold, 5)), 900) if attempts >= threshold else 0
                until = now + delay
                conn.execute("""INSERT INTO auth_login_budgets VALUES(?,?,?,?)
                    ON CONFLICT(subject) DO UPDATE SET attempts=excluded.attempts,expires_at=excluded.expires_at,
                    blocked_until=excluded.blocked_until""", (key, attempts, max(expires,until), until))
    if blocked:
        raise HTTPException(429, "登录尝试过多，请稍后重试", headers={"Retry-After": str(blocked)})
    return account


def reset_account_budget(conn, subject: str) -> None:
    conn.execute("DELETE FROM auth_login_budgets WHERE subject=?", (subject,))


def rotate_stored_secrets() -> int:
    with db.connection() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = conn.execute("SELECT id,encrypted_api_key FROM ai_configs").fetchall()
        updates = []
        for row in rows:
            rotated = security.rotate_encrypted_secret(row["encrypted_api_key"])
            if rotated != row["encrypted_api_key"]:
                updates.append((rotated, row["id"]))
        conn.executemany("UPDATE ai_configs SET encrypted_api_key=? WHERE id=?", updates)
        changed = len(updates)
        for table, identifier in (("admin_totp","user_id"), ("admin_totp_pending","token_hash")):
            rows = conn.execute(f"SELECT {identifier},encrypted_secret FROM {table}").fetchall()
            for row in rows:
                rotated = security.rotate_encrypted_secret(row["encrypted_secret"])
                if rotated != row["encrypted_secret"]:
                    conn.execute(f"UPDATE {table} SET encrypted_secret=? WHERE {identifier}=?",
                                 (rotated,row[identifier]))
                    changed += 1
        return changed
