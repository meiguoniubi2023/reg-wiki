from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import threading
import time
from typing import Dict, Optional, Tuple

from fastapi import Header

from app.core.config import settings
from app.core.exceptions import UnauthorizedError

ADMIN_TOKEN_TTL_SECONDS = 24 * 3600
ADMIN_HANDOFF_TTL_SECONDS = 60
ADMIN_HANDOFF_MAX_PENDING = 64
ADMIN_REVOKED_MAX_ENTRIES = 512

_handoff_lock = threading.Lock()
_handoff_store: Dict[str, Tuple[float, str, str]] = {}
_handoff_consumed: Dict[str, float] = {}

_revoked_lock = threading.Lock()
_revoked_cache_key: Tuple[str, int] = ("", -1)
_revoked_tokens: Dict[str, float] = {}


def get_configured_admin_password() -> str:
    """
    Read admin password strictly from Windows DPAPI secret vault or OS env (never stored in code or .env).
    DPAPI vault takes priority over OS env so password rotations via ops/manage.bat [1] take effect
    immediately without being shadowed by stale inherited Windows process environment blocks.
    """
    from app.core.secret_vault import get_secret

    return (get_secret("admin_password") or os.environ.get("ADMIN_PASSWORD") or "").strip()


def is_prod_mode() -> bool:
    return (settings.app_mode or "").strip().lower() == "prod"


def is_prod_password_missing() -> bool:
    return is_prod_mode() and not bool(get_configured_admin_password())


def is_admin_auth_enabled() -> bool:
    return bool(get_configured_admin_password()) or is_prod_mode()


def _token_digest(token: str) -> str:
    return hashlib.sha256(f"regwiki-revoked-v1:{token.strip()}".encode("utf-8")).hexdigest()


def _revoked_store_path() -> Path:
    return settings.vault_path / ".index" / "revoked_tokens.json"


def _sync_revoked_cache_locked(now: float) -> None:
    global _revoked_cache_key, _revoked_tokens
    store_file = _revoked_store_path()
    try:
        st = store_file.stat() if store_file.exists() else None
        key = (str(store_file), st.st_mtime_ns if st else -1)
        if key != _revoked_cache_key:
            loaded: Dict[str, float] = {}
            if st is not None:
                raw_data = json.loads(store_file.read_text(encoding="utf-8"))
                if isinstance(raw_data, dict):
                    for k, v in raw_data.items():
                        try:
                            exp_val = float(v)
                            if exp_val >= now:
                                loaded[str(k)] = exp_val
                        except (TypeError, ValueError):
                            continue
            _revoked_tokens = loaded
            _revoked_cache_key = key
    except Exception:
        pass
    expired = [k for k, exp_val in _revoked_tokens.items() if exp_val < now]
    for k in expired:
        _revoked_tokens.pop(k, None)


def _persist_revoked_locked() -> None:
    global _revoked_cache_key
    store_file = _revoked_store_path()
    try:
        store_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = store_file.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(_revoked_tokens, ensure_ascii=False), encoding="utf-8")
        tmp.replace(store_file)
        st = store_file.stat()
        _revoked_cache_key = (str(store_file), st.st_mtime_ns)
    except Exception:
        pass


def revoke_admin_token(token: Optional[str]) -> bool:
    """Revoke a specific admin session token on logout without affecting other active admin sessions."""
    raw = (token or "").strip()
    if not raw:
        return False
    parts = raw.split(".")
    if len(parts) != 3 or not parts[0].isdigit():
        return False
    exp_ts = float(int(parts[0]))
    now = time.time()
    if exp_ts < now:
        return False
    digest = _token_digest(raw)
    with _revoked_lock:
        _sync_revoked_cache_locked(now)
        while len(_revoked_tokens) >= ADMIN_REVOKED_MAX_ENTRIES:
            oldest = min(_revoked_tokens.items(), key=lambda kv: kv[1])[0]
            _revoked_tokens.pop(oldest, None)
        _revoked_tokens[digest] = exp_ts
        _persist_revoked_locked()
    return True


def is_admin_token_revoked(token: Optional[str]) -> bool:
    raw = (token or "").strip()
    if not raw:
        return False
    now = time.time()
    digest = _token_digest(raw)
    with _revoked_lock:
        _sync_revoked_cache_locked(now)
        exp_val = _revoked_tokens.get(digest)
        return bool(exp_val is not None and exp_val >= now)


def clear_revoked_admin_tokens() -> None:
    global _revoked_cache_key, _revoked_tokens
    with _revoked_lock:
        _revoked_tokens.clear()
        _revoked_cache_key = ("", -1)
        try:
            _revoked_store_path().unlink(missing_ok=True)
        except OSError:
            pass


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
        return not is_prod_mode()
    return hmac.compare_digest(candidate.strip().encode("utf-8"), expected.encode("utf-8"))


def verify_admin_token(token: Optional[str]) -> bool:
    expected = get_configured_admin_password()
    if not expected:
        return not is_prod_mode()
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
    if not hmac.compare_digest(sig, expected_sig):
        return False
    return not is_admin_token_revoked(token)


def require_admin(x_admin_token: Optional[str] = Header(default=None, alias="X-Admin-Token")) -> None:
    """FastAPI dependency protecting admin write & sensitive config endpoints."""
    if is_prod_password_missing():
        raise UnauthorizedError("生产模式未配置管理员口令，已禁用后台写入与敏感配置，请先运行 ops\\manage.bat [1] 设置管理员口令")
    if not is_admin_auth_enabled():
        return
    if not verify_admin_token(x_admin_token):
        raise UnauthorizedError("管理后台已开启口令保护，请先验证管理员口令")
