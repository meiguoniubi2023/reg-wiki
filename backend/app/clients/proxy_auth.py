from __future__ import annotations

import asyncio
import ctypes
import os
import threading
import time
from ctypes import wintypes
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlsplit

from app.core.logging import logger

WINHTTP_ACCESS_TYPE_DEFAULT_PROXY = 0
WINHTTP_ACCESS_TYPE_NAMED_PROXY = 3
WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY = 4

WINHTTP_FLAG_SECURE = 0x00800000
WINHTTP_OPTION_AUTOLOGON_POLICY = 77
WINHTTP_AUTOLOGON_SECURITY_LEVEL_LOW = 0

WINHTTP_QUERY_STATUS_CODE = 19
WINHTTP_QUERY_FLAG_NUMBER = 0x20000000

_WINHTTP_INIT_LOCK = threading.Lock()
_WINHTTP_READY = False

# In-process single-flight dedup per event loop + short cooldown after a fresh success
_REFRESH_LOCK = threading.Lock()
_LAST_OK_AT: Dict[str, float] = {}
_INFLIGHT_TASKS: Dict[Tuple[int, str], asyncio.Task] = {}


def is_winhttp_available() -> bool:
    return os.name == "nt" and hasattr(ctypes, "windll")


def _init_winhttp() -> Any:
    global _WINHTTP_READY
    if not is_winhttp_available():
        raise RuntimeError("WinHTTP 仅适用于 Windows 操作系统。")

    winhttp = ctypes.windll.winhttp
    if not _WINHTTP_READY:
        with _WINHTTP_INIT_LOCK:
            if not _WINHTTP_READY:
                HINTERNET = ctypes.c_void_p

                winhttp.WinHttpOpen.argtypes = [
                    wintypes.LPCWSTR,
                    wintypes.DWORD,
                    wintypes.LPCWSTR,
                    wintypes.LPCWSTR,
                    wintypes.DWORD,
                ]
                winhttp.WinHttpOpen.restype = HINTERNET

                winhttp.WinHttpConnect.argtypes = [
                    HINTERNET,
                    wintypes.LPCWSTR,
                    wintypes.WORD,
                    wintypes.DWORD,
                ]
                winhttp.WinHttpConnect.restype = HINTERNET

                winhttp.WinHttpOpenRequest.argtypes = [
                    HINTERNET,
                    wintypes.LPCWSTR,
                    wintypes.LPCWSTR,
                    wintypes.LPCWSTR,
                    wintypes.LPCWSTR,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                ]
                winhttp.WinHttpOpenRequest.restype = HINTERNET

                winhttp.WinHttpSetTimeouts.argtypes = [
                    HINTERNET,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                    ctypes.c_int,
                ]
                winhttp.WinHttpSetTimeouts.restype = wintypes.BOOL

                winhttp.WinHttpSetOption.argtypes = [
                    HINTERNET,
                    wintypes.DWORD,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                ]
                winhttp.WinHttpSetOption.restype = wintypes.BOOL

                winhttp.WinHttpSendRequest.argtypes = [
                    HINTERNET,
                    wintypes.LPCWSTR,
                    wintypes.DWORD,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                    wintypes.DWORD,
                    ctypes.c_size_t,
                ]
                winhttp.WinHttpSendRequest.restype = wintypes.BOOL

                winhttp.WinHttpReceiveResponse.argtypes = [
                    HINTERNET,
                    ctypes.c_void_p,
                ]
                winhttp.WinHttpReceiveResponse.restype = wintypes.BOOL

                winhttp.WinHttpQueryHeaders.argtypes = [
                    HINTERNET,
                    wintypes.DWORD,
                    wintypes.LPCWSTR,
                    ctypes.c_void_p,
                    ctypes.POINTER(wintypes.DWORD),
                    ctypes.POINTER(wintypes.DWORD),
                ]
                winhttp.WinHttpQueryHeaders.restype = wintypes.BOOL

                winhttp.WinHttpCloseHandle.argtypes = [HINTERNET]
                winhttp.WinHttpCloseHandle.restype = wintypes.BOOL

                _WINHTTP_READY = True
    return winhttp


def _parse_probe_target(target_url: str) -> Optional[Tuple[str, int, bool]]:
    raw = (target_url or "").strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = f"https://{raw}"
    parsed = urlsplit(raw)
    host = (parsed.hostname or "").strip()
    if not host:
        return None
    is_https = (parsed.scheme or "https").lower() == "https"
    port = parsed.port or (443 if is_https else 80)
    return host, int(port), is_https


def _resolve_env_proxy_hostport(is_https: bool) -> str:
    """Return host:port from HTTPS_PROXY/HTTP_PROXY when set without embedded credentials."""
    keys = (
        ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")
        if is_https
        else ("HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy")
    )
    for key in keys:
        raw = (os.environ.get(key) or "").strip()
        if not raw:
            continue
        parsed = urlsplit(raw if "://" in raw else f"http://{raw}")
        if parsed.username or parsed.password:
            # Explicit Basic credentials in env proxy: let httpx handle Basic auth directly,
            # while WinHTTP still probes via system automatic proxy.
            return ""
        if parsed.hostname:
            return f"{parsed.hostname}:{parsed.port}" if parsed.port else parsed.hostname
    return ""


def refresh_windows_proxy_auth_sync(target_url: str, timeout_ms: int = 5000) -> Dict[str, Any]:
    """
    Use Windows native WinHTTP with WINHTTP_AUTOLOGON_SECURITY_LEVEL_LOW to complete
    Kerberos / Negotiate / NTLM proxy authentication using the current domain user's
    Windows LSA credentials (ZERO stored passwords, ZERO third-party dependencies).

    Sending a lightweight HEAD / probe establishes the CONNECT tunnel through the
    corporate proxy and refreshes the proxy's IP-session auth cache even when the PC
    is unattended / screen-locked. Any non-407 HTTP status code (including 401/404/405)
    proves the proxy accepted authentication and reached the remote endpoint.
    """
    if not is_winhttp_available():
        return {"ok": False, "skipped": True, "status_code": 0, "proxy_mode": "non_windows", "detail": "非 Windows 环境"}

    target = _parse_probe_target(target_url)
    if not target:
        return {"ok": False, "skipped": True, "status_code": 0, "proxy_mode": "invalid_url", "detail": "目标模型地址为空或非法"}

    host, port, is_https = target
    env_proxy = _resolve_env_proxy_hostport(is_https)

    h_session = None
    h_connect = None
    h_request = None
    try:
        winhttp = _init_winhttp()
        if env_proxy:
            proxy_mode = f"named_proxy({env_proxy})"
            h_session = winhttp.WinHttpOpen(
                "RegWiki-ProxyKeepAlive/1.0",
                WINHTTP_ACCESS_TYPE_NAMED_PROXY,
                env_proxy,
                "<local>",
                0,
            )
        else:
            proxy_mode = "automatic_proxy"
            h_session = winhttp.WinHttpOpen(
                "RegWiki-ProxyKeepAlive/1.0",
                WINHTTP_ACCESS_TYPE_AUTOMATIC_PROXY,
                None,
                None,
                0,
            )
            if not h_session:
                proxy_mode = "default_proxy"
                h_session = winhttp.WinHttpOpen(
                    "RegWiki-ProxyKeepAlive/1.0",
                    WINHTTP_ACCESS_TYPE_DEFAULT_PROXY,
                    None,
                    None,
                    0,
                )

        if not h_session:
            err = ctypes.GetLastError()
            return {"ok": False, "skipped": False, "status_code": 0, "proxy_mode": proxy_mode, "detail": f"WinHttpOpen 失败 (Win32 {err})"}

        winhttp.WinHttpSetTimeouts(h_session, timeout_ms, timeout_ms, timeout_ms, timeout_ms)

        h_connect = winhttp.WinHttpConnect(h_session, host, port, 0)
        if not h_connect:
            err = ctypes.GetLastError()
            return {"ok": False, "skipped": False, "status_code": 0, "proxy_mode": proxy_mode, "detail": f"WinHttpConnect 失败 (Win32 {err})"}

        flags = WINHTTP_FLAG_SECURE if is_https else 0
        h_request = winhttp.WinHttpOpenRequest(h_connect, "HEAD", "/", None, None, None, flags)
        if not h_request:
            err = ctypes.GetLastError()
            return {"ok": False, "skipped": False, "status_code": 0, "proxy_mode": proxy_mode, "detail": f"WinHttpOpenRequest 失败 (Win32 {err})"}

        # Allow Windows WinHTTP to automatically respond to proxy 407 NTLM/Kerberos challenges
        policy = wintypes.DWORD(WINHTTP_AUTOLOGON_SECURITY_LEVEL_LOW)
        winhttp.WinHttpSetOption(
            h_request,
            WINHTTP_OPTION_AUTOLOGON_POLICY,
            ctypes.byref(policy),
            ctypes.sizeof(policy),
        )

        sent = winhttp.WinHttpSendRequest(h_request, None, 0, None, 0, 0, 0)
        if not sent:
            err = ctypes.GetLastError()
            return {"ok": False, "skipped": False, "status_code": 0, "proxy_mode": proxy_mode, "detail": f"WinHttpSendRequest 失败 (Win32 {err})"}

        recvd = winhttp.WinHttpReceiveResponse(h_request, None)
        if not recvd:
            err = ctypes.GetLastError()
            return {"ok": False, "skipped": False, "status_code": 0, "proxy_mode": proxy_mode, "detail": f"WinHttpReceiveResponse 失败 (Win32 {err})"}

        status_code = wintypes.DWORD(0)
        buf_size = wintypes.DWORD(ctypes.sizeof(status_code))
        idx = wintypes.DWORD(0)
        queried = winhttp.WinHttpQueryHeaders(
            h_request,
            WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER,
            None,
            ctypes.byref(status_code),
            ctypes.byref(buf_size),
            ctypes.byref(idx),
        )
        code = int(status_code.value) if queried else 0
        if code == 407:
            return {
                "ok": False,
                "skipped": False,
                "status_code": 407,
                "proxy_mode": proxy_mode,
                "detail": "WinHTTP 自动域认证后代理仍返回 407（可能运行在 SYSTEM 账号下，或公司代理需网页表单验证）",
            }
        if code > 0:
            return {
                "ok": True,
                "skipped": False,
                "status_code": code,
                "proxy_mode": proxy_mode,
                "detail": f"代理已放行并续期认证 (HTTP {code})",
            }
        return {"ok": False, "skipped": False, "status_code": 0, "proxy_mode": proxy_mode, "detail": "未读取到 HTTP 状态码"}
    except Exception as exc:
        return {"ok": False, "skipped": False, "status_code": 0, "proxy_mode": "error", "detail": str(exc)}
    finally:
        if is_winhttp_available():
            try:
                winhttp = ctypes.windll.winhttp
                if h_request:
                    winhttp.WinHttpCloseHandle(h_request)
                if h_connect:
                    winhttp.WinHttpCloseHandle(h_connect)
                if h_session:
                    winhttp.WinHttpCloseHandle(h_session)
            except Exception:
                pass


async def refresh_windows_proxy_auth(
    target_url: str,
    *,
    force: bool = False,
    cooldown_seconds: float = 3.0,
    timeout_ms: int = 5000,
) -> Dict[str, Any]:
    """
    Async single-flight wrapper for Windows WinHTTP proxy auth refresh.
    Deduplicates concurrent 407 bursts so only 1 WinHTTP probe runs at a time per target host.
    """
    target = _parse_probe_target(target_url)
    if not target:
        return {"ok": False, "skipped": True, "status_code": 0, "proxy_mode": "invalid_url", "detail": "目标地址无效"}

    host_key = f"{target[0]}:{target[1]}"
    now = time.monotonic()
    if not force:
        with _REFRESH_LOCK:
            last_ok = _LAST_OK_AT.get(host_key, 0.0)
            if last_ok and (now - last_ok) < cooldown_seconds:
                return {
                    "ok": True,
                    "skipped": True,
                    "status_code": 0,
                    "proxy_mode": "cooldown_reuse",
                    "detail": "刚刚已完成代理认证续期，复用本次结果",
                }

    loop = asyncio.get_running_loop()
    task_key = (id(loop), host_key)
    with _REFRESH_LOCK:
        existing = _INFLIGHT_TASKS.get(task_key)
        if existing is None or existing.done():
            existing = loop.create_task(
                asyncio.to_thread(refresh_windows_proxy_auth_sync, target_url, timeout_ms)
            )
            _INFLIGHT_TASKS[task_key] = existing

    try:
        res = await existing
        if res.get("ok") and not res.get("skipped"):
            with _REFRESH_LOCK:
                _LAST_OK_AT[host_key] = time.monotonic()
            logger.info(
                "Windows WinHTTP proxy auth refresh succeeded | target=%s | mode=%s | status=%s",
                host_key,
                res.get("proxy_mode"),
                res.get("status_code"),
            )
        elif not res.get("skipped"):
            logger.warning(
                "Windows WinHTTP proxy auth refresh did not pass | target=%s | mode=%s | detail=%s",
                host_key,
                res.get("proxy_mode"),
                res.get("detail"),
            )
        return res
    finally:
        with _REFRESH_LOCK:
            if _INFLIGHT_TASKS.get(task_key) is existing:
                _INFLIGHT_TASKS.pop(task_key, None)


def reset_proxy_auth_runtime_state() -> None:
    """Reset cooldown/inflight trackers (used by tests)."""
    with _REFRESH_LOCK:
        _LAST_OK_AT.clear()
        _INFLIGHT_TASKS.clear()
