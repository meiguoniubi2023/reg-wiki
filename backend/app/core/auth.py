from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time
from typing import Dict, Optional, Tuple

from fastapi import Header

from app.core.exceptions import UnauthorizedError

ADMIN_TOKEN_TTL_SECONDS = 24 * 3600
ADMIN_HANDOFF_TTL_SECONDS = 60
ADMIN_HANDOFF_MAX_PENDING = 64

_handoff_lock = threading.Lock()
_handoff_store: Dict[str, Tuple[float, str, str]] = {}
_handoff_consumed: Dict[str, float] = {}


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


def _password_fingerprint(password: str) -> str:
    return hashlib.sha256(f"regwiki-admin-fp-v1:{password}".encode("utf-8")).hexdigest()


def _prune_expired_handoffs_locked(now: float) -> None:
    expired = [code for code, (exp, _fp, _ul) in _handoff_store.items() if exp < now]
    for code in expired:
        _handoff_store.pop(code, None)
    expired_consumed = [h for h, exp in _handoff_consumed.items() if exp < now]
    for h in expired_consumed:
        _handoff_consumed.pop(h, None)


def _handoff_digest(code: str) -> str:
    return hashlib.sha256(f"regwiki-handoff-status-v1:{code}".encode("utf-8")).hexdigest()


def issue_admin_handoff_code(
    user_label: str = "",
    ttl_seconds: int = ADMIN_HANDOFF_TTL_SECONDS,
) -> str:
    """Issue a short-lived, single-use handoff code bound to password fingerprint and operator user_label."""
    expected = get_configured_admin_password()
    now = time.time()
    code = secrets.token_urlsafe(24)
    fp = _password_fingerprint(expected)
    clean_user = str(user_label or "").strip()[:64]
    with _handoff_lock:
        _prune_expired_handoffs_locked(now)
        while len(_handoff_store) >= ADMIN_HANDOFF_MAX_PENDING:
            oldest_key = next(iter(_handoff_store))
            _handoff_store.pop(oldest_key, None)
        _handoff_store[code] = (now + max(1, int(ttl_seconds)), fp, clean_user)
    return code


def consume_admin_handoff_code(code: Optional[str]) -> Tuple[bool, str]:
    """Atomically validate and burn a single-use handoff code, returning (valid, user_label)."""
    raw = (code or "").strip()
    if not raw:
        return False, ""
    expected = get_configured_admin_password()
    now = time.time()
    with _handoff_lock:
        _prune_expired_handoffs_locked(now)
        entry = _handoff_store.pop(raw, None)
    if entry is None:
        return (not bool(expected)), ""
    exp, fp, user_label = entry
    if exp < now:
        return (not bool(expected)), ""
    if not expected:
        with _handoff_lock:
            _handoff_consumed[_handoff_digest(raw)] = now + ADMIN_HANDOFF_TTL_SECONDS
        return True, user_label
    if not hmac.compare_digest(fp, _password_fingerprint(expected)):
        return False, ""
    with _handoff_lock:
        while len(_handoff_consumed) >= ADMIN_HANDOFF_MAX_PENDING:
            oldest = next(iter(_handoff_consumed))
            _handoff_consumed.pop(oldest, None)
        _handoff_consumed[_handoff_digest(raw)] = now + ADMIN_HANDOFF_TTL_SECONDS
    return True, user_label


def is_admin_handoff_consumed(code: Optional[str]) -> bool:
    """Return True if a recently issued handoff code has already been exchanged by the standalone tab."""
    raw = (code or "").strip()
    if not raw:
        return False
    now = time.time()
    digest = _handoff_digest(raw)
    with _handoff_lock:
        _prune_expired_handoffs_locked(now)
        exp = _handoff_consumed.get(digest)
        return bool(exp is not None and exp >= now)


def clear_admin_handoff_codes() -> None:
    with _handoff_lock:
        _handoff_store.clear()
        _handoff_consumed.clear()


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
