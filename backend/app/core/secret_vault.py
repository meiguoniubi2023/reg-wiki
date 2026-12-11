from __future__ import annotations

import base64
import ctypes
from ctypes import wintypes
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import threading
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote, urlsplit

from app.core.logging import logger

BACKEND_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_SECRETS_FILE = BACKEND_ROOT / ".secrets" / "secrets.dpapi"

# Shared entropy bytes (must match ops/set_secrets.ps1 .NET ProtectedData entropy)
_DPAPI_ENTROPY = b"regwiki-secret-vault-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01
_CRYPTPROTECT_LOCAL_MACHINE = 0x04

_CACHE_LOCK = threading.Lock()
_CACHE_KEY: Tuple[str, int, int] = ("", -1, -1)
_CACHE_DATA: Dict[str, str] = {}

_WIN_LOCK = threading.Lock()
_WIN_READY = False


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [
        ("cbData", wintypes.DWORD),
        ("pbData", ctypes.POINTER(ctypes.c_char)),
    ]


def is_dpapi_available() -> bool:
    return os.name == "nt" and hasattr(ctypes, "windll")


def get_secrets_file_path() -> Path:
    override = (os.environ.get("REGWIKI_SECRETS_FILE") or "").strip()
    if override:
        return Path(override)
    return DEFAULT_SECRETS_FILE


def clear_secret_vault_cache() -> None:
    global _CACHE_KEY, _CACHE_DATA
    with _CACHE_LOCK:
        _CACHE_KEY = ("", -1, -1)
        _CACHE_DATA = {}


def _init_win_dpapi():
    global _WIN_READY
    if not is_dpapi_available():
        raise RuntimeError("Windows DPAPI 仅适用于 Windows 操作系统。")
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    if not _WIN_READY:
        with _WIN_LOCK:
            if not _WIN_READY:
                crypt32.CryptProtectData.argtypes = [
                    ctypes.POINTER(_DATA_BLOB),
                    wintypes.LPCWSTR,
                    ctypes.POINTER(_DATA_BLOB),
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                    ctypes.POINTER(_DATA_BLOB),
                ]
                crypt32.CryptProtectData.restype = wintypes.BOOL

                crypt32.CryptUnprotectData.argtypes = [
                    ctypes.POINTER(_DATA_BLOB),
                    ctypes.c_void_p,
                    ctypes.POINTER(_DATA_BLOB),
                    ctypes.c_void_p,
                    ctypes.c_void_p,
                    wintypes.DWORD,
                    ctypes.POINTER(_DATA_BLOB),
                ]
                crypt32.CryptUnprotectData.restype = wintypes.BOOL

                kernel32.LocalFree.argtypes = [ctypes.c_void_p]
                kernel32.LocalFree.restype = ctypes.c_void_p
                _WIN_READY = True
    return crypt32, kernel32


def _make_blob(raw: bytes) -> Tuple[_DATA_BLOB, Any]:
    buf = ctypes.create_string_buffer(raw, len(raw))
    blob = _DATA_BLOB(len(raw), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    return blob, buf


def dpapi_protect(plaintext: bytes, *, scope: str = "LocalMachine") -> bytes:
    """Encrypt bytes using Windows native DPAPI (interoperable with .NET ProtectedData)."""
    crypt32, kernel32 = _init_win_dpapi()
    in_blob, _in_buf = _make_blob(plaintext)
    ent_blob, _ent_buf = _make_blob(_DPAPI_ENTROPY)
    out_blob = _DATA_BLOB()

    flags = _CRYPTPROTECT_UI_FORBIDDEN
    if scope.strip().lower() == "localmachine":
        flags |= _CRYPTPROTECT_LOCAL_MACHINE

    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        "RegWiki Secret Vault",
        ctypes.byref(ent_blob),
        None,
        None,
        flags,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"CryptProtectData failed (Win32 {ctypes.GetLastError()})")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def dpapi_unprotect(ciphertext: bytes) -> bytes:
    """Decrypt bytes protected by Windows DPAPI (LocalMachine or CurrentUser scope)."""
    crypt32, kernel32 = _init_win_dpapi()
    in_blob, _in_buf = _make_blob(ciphertext)
    ent_blob, _ent_buf = _make_blob(_DPAPI_ENTROPY)
    out_blob = _DATA_BLOB()

    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        ctypes.byref(ent_blob),
        None,
        None,
        _CRYPTPROTECT_UI_FORBIDDEN,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(f"CryptUnprotectData failed (Win32 {ctypes.GetLastError()})")
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        if out_blob.pbData:
            kernel32.LocalFree(out_blob.pbData)


def load_all_secrets(path: Optional[Path] = None) -> Dict[str, str]:
    """Read and decrypt all secrets from backend/.secrets/secrets.dpapi (mtime-cached, never raises)."""
    global _CACHE_KEY, _CACHE_DATA
    target = path or get_secrets_file_path()
    if not target.exists() or not target.is_file():
        return {}
    if not is_dpapi_available():
        return {}

    try:
        st = target.stat()
        sig = (str(target.resolve()), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return {}

    with _CACHE_LOCK:
        if _CACHE_KEY == sig:
            return dict(_CACHE_DATA)

    try:
        envelope = json.loads(target.read_text(encoding="utf-8"))
        cipher_b64 = str(envelope.get("cipher_b64") or "").strip()
        if not cipher_b64:
            return {}
        plain_bytes = dpapi_unprotect(base64.b64decode(cipher_b64))
        raw_map = json.loads(plain_bytes.decode("utf-8"))
        if not isinstance(raw_map, dict):
            return {}
        cleaned = {str(k).strip().lower(): str(v).strip() for k, v in raw_map.items() if str(v or "").strip()}
    except Exception as exc:
        logger.warning("Failed to decrypt DPAPI secret vault (%s): %s", target.name, exc)
        return {}

    with _CACHE_LOCK:
        _CACHE_KEY = sig
        _CACHE_DATA = dict(cleaned)
    return cleaned


def get_secret(key_name: str, path: Optional[Path] = None) -> str:
    """Lookup a single secret key from the DPAPI vault (returns empty string if absent)."""
    k = (key_name or "").strip().lower()
    if not k:
        return ""
    return load_all_secrets(path=path).get(k, "")


def save_secrets_dpapi(
    updates: Dict[str, Optional[str]],
    *,
    scope: str = "LocalMachine",
    path: Optional[Path] = None,
) -> Path:
    """Merge secret updates and persist encrypted envelope to backend/.secrets/secrets.dpapi."""
    target = path or get_secrets_file_path()
    merged = load_all_secrets(path=target) if target.exists() else {}
    for k, v in updates.items():
        nk = str(k).strip().lower()
        if not nk:
            continue
        if v is None or not str(v).strip():
            merged.pop(nk, None)
        else:
            merged[nk] = str(v).strip()

    target.parent.mkdir(parents=True, exist_ok=True)
    plain_json = json.dumps(merged, ensure_ascii=False).encode("utf-8")
    cipher_bytes = dpapi_protect(plain_json, scope=scope)
    envelope = {
        "version": 1,
        "scope": "LocalMachine" if scope.strip().lower() == "localmachine" else "CurrentUser",
        "configured_keys": sorted(merged.keys()),
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "cipher_b64": base64.b64encode(cipher_bytes).decode("ascii"),
    }
    tmp_path = target.with_suffix(".dpapi.tmp")
    tmp_path.write_text(json.dumps(envelope, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, target)
    clear_secret_vault_cache()
    return target


def get_vault_configured_keys(path: Optional[Path] = None) -> List[str]:
    """Read non-sensitive metadata (only key names, never values) from secrets.dpapi."""
    target = path or get_secrets_file_path()
    if not target.exists():
        return []
    try:
        envelope = json.loads(target.read_text(encoding="utf-8"))
        keys = envelope.get("configured_keys") or []
        return [str(k).strip().lower() for k in keys if str(k).strip()]
    except Exception:
        return []


def resolve_outbound_proxy_config(raw_proxy_url: str = "") -> Dict[str, Any]:
    """
    Build RegWiki-private outbound proxy settings without touching machine-wide HTTPS_PROXY.

    Priority for credentials (never read from .env):
      1) OS env: REGWIKI_PROXY_USER / REGWIKI_PROXY_PASSWORD
      2) Windows DPAPI secret vault: proxy_user / proxy_password
    """
    cleaned = (raw_proxy_url or "").strip()
    if not cleaned:
        return {
            "enabled": False,
            "proxy_url_with_auth": "",
            "redacted_summary": "",
            "has_explicit_auth": False,
            "trust_env": True,
            "signature": "env:default",
        }

    url_for_parse = cleaned if "://" in cleaned else f"http://{cleaned}"
    parsed = urlsplit(url_for_parse)
    scheme = (parsed.scheme or "http").lower()
    host = (parsed.hostname or "").strip()
    if not host:
        return {
            "enabled": False,
            "proxy_url_with_auth": "",
            "redacted_summary": "",
            "has_explicit_auth": False,
            "trust_env": True,
            "signature": "env:default",
        }
    host_port = f"{host}:{parsed.port}" if parsed.port else host

    proxy_user = (get_secret("proxy_user") or os.environ.get("REGWIKI_PROXY_USER") or "").strip()
    proxy_pwd = (get_secret("proxy_password") or os.environ.get("REGWIKI_PROXY_PASSWORD") or "").strip()

    if proxy_user and proxy_pwd:
        enc_user = quote(proxy_user, safe="")
        enc_pwd = quote(proxy_pwd, safe="")
        full_url = f"{scheme}://{enc_user}:{enc_pwd}@{host_port}"
        redacted = f"{scheme}://{host_port} (basic_auth=yes)"
        has_auth = True
    else:
        full_url = f"{scheme}://{host_port}"
        redacted = f"{scheme}://{host_port}"
        has_auth = False

    # Hash full_url so HTTP pool can detect credential rotations without ever logging credentials.
    # Keep trust_env=True: in httpx >= 0.28, an explicit `proxy=...` ALWAYS overrides
    # HTTP_PROXY/HTTPS_PROXY/NO_PROXY env vars, while trust_env=True still preserves
    # corporate SSL_CERT_FILE / SSL_CERT_DIR CA trust if configured on the host.
    sig = hashlib.sha256(f"{full_url}|trust_env=True".encode("utf-8")).hexdigest()[:16]
    return {
        "enabled": True,
        "proxy_url_with_auth": full_url,
        "redacted_summary": redacted,
        "has_explicit_auth": has_auth,
        "trust_env": True,
        "signature": sig,
    }


def probe_outbound_proxy(timeout: float = 10.0) -> Dict[str, Any]:
    """
    Execute a 0-Token HTTP GET probe through the configured outbound proxy to LLM_BASE_URL.
    NEVER returns or logs proxy credentials.
    """
    import httpx
    from app.core.config import Settings

    clear_secret_vault_cache()
    fresh_settings = Settings()
    cfg = resolve_outbound_proxy_config(fresh_settings.outbound_proxy_url)
    target = (fresh_settings.llm_base_url or "https://ark.cn-beijing.volces.com/api/v3").strip().rstrip("/")
    summary = cfg["redacted_summary"] or "DIRECT"

    kwargs: Dict[str, Any] = {
        "timeout": timeout,
        "trust_env": cfg["trust_env"],
    }
    if cfg["proxy_url_with_auth"]:
        kwargs["proxy"] = cfg["proxy_url_with_auth"]

    result: Dict[str, Any] = {
        "proxy_summary": summary,
        "target_url": target,
        "http_status": None,
        "probe_result": "",
    }
    try:
        with httpx.Client(**kwargs) as client:
            resp = client.get(target)
            result["http_status"] = int(resp.status_code)
            result["probe_result"] = "PROXY_407" if resp.status_code == 407 else "OK"
    except httpx.ProxyError as exc:
        msg = str(exc)
        if "407" in msg or "authentication" in msg.lower():
            result["probe_result"] = "PROXY_407"
        else:
            result["probe_result"] = f"PROXY_ERROR:{type(exc).__name__}"
    except Exception as exc:
        result["probe_result"] = f"NET_ERROR:{type(exc).__name__}"
    return result


def _build_probe_llm_payload(url: str, model: str, target_bytes: int) -> Tuple[Dict[str, Any], int]:
    """Build a harmless, minimal-output JSON payload calibrated to approximately target_bytes UTF-8."""
    is_chat = url.endswith("/chat/completions")

    def _make(filler_len: int) -> Dict[str, Any]:
        unit = "test "
        filler = (unit * ((filler_len // len(unit)) + 1))[:filler_len]
        prompt = f"Reply OK. {filler}".strip()
        if is_chat:
            return {
                "model": model,
                "messages": [
                    {"role": "system", "content": "Reply with OK only."},
                    {"role": "user", "content": prompt},
                ],
                "temperature": 0.01,
                "max_tokens": 1,
            }
        return {
            "model": model,
            "instructions": "Reply with OK only.",
            "input": [{"role": "user", "content": [{"type": "input_text", "text": prompt}]}],
            "temperature": 0.0,
            "max_output_tokens": 16,
            "thinking": {"type": "disabled"},
        }

    base = _make(0)
    base_len = len(json.dumps(base, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    filler_len = max(0, target_bytes - base_len)
    payload = _make(filler_len)
    actual_bytes = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    return payload, actual_bytes


def probe_outbound_payload_tiers(
    tiers_kb: Tuple[int, ...] = (2, 20, 65, 140, 300),
    cumulative_rounds: int = 10,
    cumulative_kb: int = 140,
    timeout: float = 30.0,
) -> Dict[str, Any]:
    """
    Empirically test corporate proxy/DLP limits under current network permissions using
    harmless English filler ("test ") and minimal output tokens (max_tokens=1):
      1) Single-request UTF-8 JSON POST tiers (default: 2 / 20 / 65 / 140 / 300 KB)
      2) Cumulative keep-alive HTTPS tunnel test (default: 10 x 140 KB = ~1.4 MB)
    NEVER prints or returns API keys or proxy credentials.
    """
    import time
    import httpx
    from app.core.config import Settings

    clear_secret_vault_cache()
    fresh = Settings()
    api_key = fresh.resolved_llm_api_key
    base_url = (fresh.llm_base_url or "").strip().rstrip("/")
    model = (fresh.llm_model or "").strip()
    cfg = resolve_outbound_proxy_config(fresh.outbound_proxy_url)

    if not base_url or not model or not api_key:
        return {
            "ok": False,
            "error": "未检测到完整的 LLM_BASE_URL / LLM_MODEL / ARK_API_KEY 配置，无法执行阶梯实测。",
            "proxy_summary": cfg["redacted_summary"] or "DIRECT",
            "tiers": [],
            "cumulative": {"skipped": True, "reason": "missing_config"},
            "verdict": "配置不完整，请先配置模型地址、模型名与 API Key。",
        }

    url = (
        base_url
        if (base_url.endswith("/responses") or base_url.endswith("/chat/completions"))
        else f"{base_url}/responses"
    )
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    client_kwargs: Dict[str, Any] = {
        "timeout": timeout,
        "trust_env": cfg["trust_env"],
    }
    if cfg["proxy_url_with_auth"]:
        client_kwargs["proxy"] = cfg["proxy_url_with_auth"]

    def _send_once(client: httpx.Client, target_kb: int) -> Dict[str, Any]:
        payload, actual_bytes = _build_probe_llm_payload(url, model, target_kb * 1024)
        t0 = time.perf_counter()
        try:
            resp = client.post(url, headers=headers, json=payload)
            if resp.status_code == 400 and "thinking" in payload:
                payload.pop("thinking", None)
                actual_bytes = len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
                resp = client.post(url, headers=headers, json=payload)
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            ok = resp.status_code == 200
            err = "" if ok else f"HTTP {resp.status_code}"
            return {
                "target_kb": target_kb,
                "actual_bytes": actual_bytes,
                "ok": ok,
                "http_status": int(resp.status_code),
                "error": err,
                "elapsed_ms": ms,
            }
        except Exception as exc:
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            return {
                "target_kb": target_kb,
                "actual_bytes": actual_bytes,
                "ok": False,
                "http_status": None,
                "error": type(exc).__name__,
                "elapsed_ms": ms,
            }

    tier_results: List[Dict[str, Any]] = []
    for kb in tiers_kb:
        with httpx.Client(**client_kwargs) as client:
            tier_results.append(_send_once(client, int(kb)))

    # Cumulative single-tunnel test (reuses one keep-alive httpx.Client across all rounds)
    tier_140 = next((r for r in tier_results if r["target_kb"] == cumulative_kb), None)
    cumulative: Dict[str, Any]
    if cumulative_rounds <= 0:
        cumulative = {"skipped": True, "reason": "disabled"}
    elif tier_140 is not None and not tier_140["ok"]:
        cumulative = {
            "skipped": True,
            "reason": f"single_{cumulative_kb}kb_failed",
            "passed_rounds": 0,
            "total_rounds": cumulative_rounds,
            "cumulative_sent_bytes": 0,
        }
    else:
        passed_rounds = 0
        total_sent = 0
        failed_at = None
        fail_err = ""
        with httpx.Client(**client_kwargs) as shared_client:
            for idx in range(1, cumulative_rounds + 1):
                r = _send_once(shared_client, cumulative_kb)
                total_sent += int(r["actual_bytes"])
                if r["ok"]:
                    passed_rounds += 1
                else:
                    failed_at = idx
                    fail_err = r["error"]
                    break
        cumulative = {
            "skipped": False,
            "ok": passed_rounds == cumulative_rounds,
            "passed_rounds": passed_rounds,
            "total_rounds": cumulative_rounds,
            "cumulative_sent_bytes": total_sent,
            "failed_at_round": failed_at,
            "error": fail_err,
        }

    first_fail = next((r for r in tier_results if not r["ok"]), None)
    max_passed_kb = max((r["target_kb"] for r in tier_results if r["ok"]), default=0)
    if first_fail is None and (cumulative.get("ok") or cumulative.get("skipped")):
        verdict = (
            f"全部通过！单次最大实测 {max_passed_kb} KB 与同连接累计 "
            f"{round(cumulative.get('cumulative_sent_bytes', 0) / 1048576.0, 2)} MB 均返回 HTTP 200，"
            "当前外网权限完全覆盖 RegWiki 搜索与编译峰值（≤135 KB）。"
        )
    elif first_fail is None and not cumulative.get("ok"):
        verdict = (
            f"单次请求至 {max_passed_kb} KB 均通过，但同长连接连续发到第 {cumulative.get('failed_at_round')} 次"
            f"（累计约 {round(cumulative.get('cumulative_sent_bytes', 0) / 1048576.0, 2)} MB）被中断（{cumulative.get('error')}），"
            "说明代理存在单隧道/时段累计限制，建议向 IT 申请单个模型网关域名白名单。"
        )
    else:
        verdict = (
            f"单次请求在 {first_fail['target_kb']} KB 档位失败（{first_fail['error']}），"
            f"当前实测可稳定通过的最大档位为 {max_passed_kb} KB。"
            "建议在 backend/.env 将 OUTBOUND_MAX_PAYLOAD_KB 调低至通过档位以下，或向 IT 申请「外发 <1M」/模型域名白名单。"
        )

    return {
        "ok": first_fail is None and bool(cumulative.get("ok") or cumulative.get("skipped")),
        "proxy_summary": cfg["redacted_summary"] or "DIRECT",
        "target_url": url,
        "tiers": tier_results,
        "cumulative": cumulative,
        "max_passed_kb": max_passed_kb,
        "verdict": verdict,
    }


def _parse_probe_tiers_arg(raw: str, default: Tuple[int, ...] = (2, 20, 65, 140, 300)) -> Tuple[int, ...]:
    """Parse comma-separated positive KB tier integers such as '2,20,65,100,140,260,300'."""
    if not (raw or "").strip():
        return default
    parsed: List[int] = []
    for part in raw.split(","):
        s = part.strip()
        if not s:
            continue
        try:
            v = int(s)
        except ValueError:
            continue
        if 1 <= v <= 4096 and v not in parsed:
            parsed.append(v)
    return tuple(parsed) if parsed else default


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="RegWiki DPAPI Secret Vault & Outbound Proxy CLI")
    parser.add_argument("--probe-proxy", action="store_true", help="Run 0-Token HTTP GET proxy probe")
    parser.add_argument("--probe-payload-tiers", action="store_true", help="Run single-shot KB tier & cumulative tunnel probe")
    parser.add_argument("--tiers", type=str, default="", help="Comma-separated KB tiers, e.g. 2,20,65,100,140,260,300")
    parser.add_argument("--rounds", type=int, default=10, help="Cumulative keep-alive rounds (default: 10)")
    parser.add_argument("--cumulative-kb", type=int, default=140, help="Per-round KB for cumulative test (default: 140)")
    args = parser.parse_args()

    if args.probe_proxy:
        res = probe_outbound_proxy()
        print(f"PROXY_SUMMARY={res['proxy_summary']}")
        print(f"TARGET_URL={res['target_url']}")
        if res["http_status"] is not None:
            print(f"HTTP_STATUS={res['http_status']}")
        else:
            print(f"PROBE_RESULT={res['probe_result']}")
    elif args.probe_payload_tiers:
        tiers = _parse_probe_tiers_arg(args.tiers)
        rounds = max(0, int(args.rounds))
        cum_kb = max(1, int(args.cumulative_kb))
        report = probe_outbound_payload_tiers(
            tiers_kb=tiers,
            cumulative_rounds=rounds,
            cumulative_kb=cum_kb,
        )
        print("============================================================")
        print("  RegWiki 外网权限单次体积阶梯 + 累计隧道实测报告")
        print("============================================================")
        print(f"  代理网关 : {report.get('proxy_summary')}")
        print(f"  目标接口 : {report.get('target_url', '-')}")
        if report.get("error"):
            print(f"  [错误] {report['error']}")
            sys.exit(1)
        print("------------------------------------------------------------")
        print("  [1/2] 单次 JSON POST 体积阶梯实测 (max_tokens=1):")
        for row in report["tiers"]:
            tag = "PASS" if row["ok"] else "FAIL"
            detail = f"HTTP {row['http_status']}" if row["http_status"] is not None else row["error"]
            print(
                f"    - {row['target_kb']:>3} KB (实发 {row['actual_bytes']/1024:>6.1f} KB) : "
                f"[{tag}] {detail} ({row['elapsed_ms']} ms)"
            )
        print("------------------------------------------------------------")
        cum = report["cumulative"]
        est_mb = (rounds * cum_kb) / 1024.0
        print(f"  [2/2] 同长连接累计上行 {est_mb:.2f} MB 实测 ({rounds} x {cum_kb} KB):")
        if cum.get("skipped"):
            print(f"    - [SKIP] 跳过原因: {cum.get('reason')}")
        else:
            ctag = "PASS" if cum.get("ok") else "FAIL"
            mb = cum.get("cumulative_sent_bytes", 0) / 1048576.0
            extra = "" if cum.get("ok") else f" | 第 {cum.get('failed_at_round')} 次失败 ({cum.get('error')})"
            print(f"    - [{ctag}] 通过 {cum['passed_rounds']}/{cum['total_rounds']} 次 | 累计上行 {mb:.2f} MB{extra}")
        print("------------------------------------------------------------")
        print(f"  结论：{report['verdict']}")
        print("============================================================")


