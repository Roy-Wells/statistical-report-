from __future__ import annotations

import base64
import hashlib
import os
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from cryptography.fernet import Fernet, InvalidToken

from .config import APP_SECRET, TOKEN_EXPIRE_HOURS


password_hasher = PasswordHasher()
_development_signing_key = secrets.token_urlsafe(48)


def production() -> bool:
    return os.getenv("APP_ENV") == "production"


def browser_origins() -> tuple[str, ...]:
    return tuple(origin.strip() for origin in os.getenv("APP_WEB_ORIGIN", "").split(",") if origin.strip())


def validate_security_config() -> None:
    if not production():
        return
    signing = os.getenv("APP_SIGNING_KEY", "")
    encryption = os.getenv("APP_ENCRYPTION_KEY", "")
    if len(signing.encode()) < 32 or signing == APP_SECRET or not encryption or signing == encryption:
        raise RuntimeError("生产环境须分别配置 APP_SIGNING_KEY 和 APP_ENCRYPTION_KEY")
    try:
        _encryption_primary()
        _encryption_readers()
    except (ValueError, TypeError):
        raise RuntimeError("生产环境加密密钥格式错误") from None
    origins = browser_origins()
    if not origins:
        raise RuntimeError("APP_WEB_ORIGIN 须为正式 HTTPS 站点来源")
    for origin in origins:
        web = urlsplit(origin)
        if web.scheme != "https" or not web.hostname or web.username or web.password or web.path or web.query or web.fragment:
            raise RuntimeError("APP_WEB_ORIGIN 须为正式 HTTPS 站点来源")


def signing_key() -> str:
    return os.getenv("APP_SIGNING_KEY") or _development_signing_key


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except (VerificationError, ValueError):
        return False


def create_access_token(user_id: int) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=TOKEN_EXPIRE_HOURS)).timestamp()),
        "jti": secrets.token_urlsafe(24),
    }
    return jwt.encode(payload, signing_key(), algorithm="HS256")


def decode_access_token(token: str) -> int | None:
    try:
        payload = jwt.decode(token, signing_key(), algorithms=["HS256"],
                             options={"require": ["sub", "iat", "exp", "jti"]})
        return int(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        return None


def _legacy_fernet(secret: str) -> Fernet:
    key = hashlib.sha256(secret.encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _encryption_primary() -> Fernet:
    key = os.getenv("APP_ENCRYPTION_KEY")
    return Fernet(key) if key else _legacy_fernet(APP_SECRET)


def _encryption_readers() -> list[Fernet]:
    keys = [Fernet(key.strip()) for key in os.getenv("APP_PREVIOUS_ENCRYPTION_KEYS", "").split(",") if key.strip()]
    legacy = os.getenv("APP_LEGACY_ENCRYPTION_SECRET") or (None if production() else APP_SECRET)
    if legacy:
        keys.append(_legacy_fernet(legacy))
    return keys


def encrypt_secret(value: str) -> str:
    return _encryption_primary().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt_secret(value: str) -> str:
    encoded = value.encode("ascii")
    for reader in [_encryption_primary(), *_encryption_readers()]:
        try:
            return reader.decrypt(encoded).decode("utf-8")
        except InvalidToken:
            continue
    raise InvalidToken


def rotate_encrypted_secret(value: str) -> str:
    try:
        _encryption_primary().decrypt(value.encode("ascii"))
    except InvalidToken:
        return encrypt_secret(decrypt_secret(value))
    return value

