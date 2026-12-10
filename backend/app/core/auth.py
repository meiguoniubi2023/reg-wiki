from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from typing import Optional

from fastapi import Header

from app.core.exceptions import UnauthorizedError

ADMIN_TOKEN_TTL_SECONDS = 24 * 3600


def get_configured_admin_password() -> str:
    """
    Read admin password strictly from Windows DPAPI secret vault or OS env (never stored in code or .env).
    DPAPI vault takes priority over OS env so password rotations via ops/manage.bat [1] take effect
    immediately without being shadowed by stale inherited Windows process environment blocks.
    """
    from app.core.secret_vault import get_secret

    return (get_secret("admin_password") or os.environ.get("ADMIN_PASSWORD") or "").strip()


def is_admin_auth_enabled() -> bool:
    return bool(get_configured_admin_password())


def _signing_key(password: str) -> bytes:
    return hashlib.sha256(f"regwiki-admin-signing-v1:{password}".encode("utf-8")).digest()


def issue_admin_token(password: str, ttl_seconds: int = ADMIN_TOKEN_TTL_SECONDS) -> str:
    exp = int(time.time()) + ttl_seconds
    nonce = secrets.token_hex(12)
    payload = f"{exp}.{nonce}"
    sig = hmac.new(_signing_key(password), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_admin_password(candidate: str) -> bool:
    expected = get_configured_admin_password()
    if not expected:
        return True
    return hmac.compare_digest(candidate.strip().encode("utf-8"), expected.encode("utf-8"))


def verify_admin_token(token: Optional[str]) -> bool:
    expected = get_configured_admin_password()
    if not expected:
        return True
    if not token:
        return False
    parts = token.strip().split(".")
    if len(parts) != 3:
        return False
    exp_s, nonce, sig = parts
    if not exp_s.isdigit() or not nonce or not sig:
        return False
    if int(exp_s) < int(time.time()):
        return False
    payload = f"{exp_s}.{nonce}"
    expected_sig = hmac.new(_signing_key(expected), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected_sig)


def require_admin(x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token")) -> None:
    """FastAPI dependency protecting admin write & sensitive config endpoints."""
    if not is_admin_auth_enabled():
        return
    if not verify_admin_token(x_admin_token):
        raise UnauthorizedError("管理后台已开启口令保护，请先验证管理员口令")
