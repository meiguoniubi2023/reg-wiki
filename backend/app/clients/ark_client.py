from __future__ import annotations

import asyncio
import json
import os
import re
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

import httpx

from app.clients.proxy_auth import refresh_windows_proxy_auth
from app.core.config import settings
from app.core.exceptions import ModelGatewayError
from app.core.logging import logger
from app.core.secret_vault import resolve_outbound_proxy_config

_HTTP_POOL_LIMITS = httpx.Limits(
    max_connections=100,
    max_keepalive_connections=30,
    keepalive_expiry=60.0,
)

# Short backoff retries for transient corporate proxy 407 / stale keep-alive tunnel resets
_PROXY_RETRY_DELAYS = (0.6, 1.5)
_PROXY_407_FRIENDLY_MSG = (
    "服务端出网代理认证暂时失效 (HTTP 407 Proxy Authentication Required)："
    "智能检索服务当前无法通过公司代理访问外部模型，请稍后重试，或联系系统管理员在部署服务器上检查/刷新公司代理认证状态。"
)
_PROXY_EXPLICIT_407_MSG = (
    "显式出向代理账号或密码鉴权失败 (HTTP 407 Proxy Authentication Required)："
    "请管理员在部署机器运行 ops\\manage.bat 选择 [1] 检查或更新公共代理账号与密码。"
)


def _current_proxy_cfg() -> Dict[str, Any]:
    return resolve_outbound_proxy_config(settings.outbound_proxy_url)


def _build_async_http_client(timeout: float) -> Tuple[httpx.AsyncClient, str]:
    cfg = _current_proxy_cfg()
    kwargs: Dict[str, Any] = {
        "timeout": timeout,
        "limits": _HTTP_POOL_LIMITS,
        "trust_env": cfg["trust_env"],
    }
    if cfg["proxy_url_with_auth"]:
        kwargs["proxy"] = cfg["proxy_url_with_auth"]
    return httpx.AsyncClient(**kwargs), str(cfg["signature"])


def _redacted_proxy_summary() -> str:
    """Return host:port summary of configured proxies without EVER logging credentials."""
    cfg = _current_proxy_cfg()
    if cfg["enabled"] and cfg["redacted_summary"]:
        return f"OUTBOUND_PROXY_URL={cfg['redacted_summary']}"
    parts: List[str] = []
    for key in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        raw = (os.environ.get(key) or "").strip()
        if not raw:
            continue
        try:
            u = urlsplit(raw if "://" in raw else f"http://{raw}")
            host = u.hostname or ""
            port = f":{u.port}" if u.port else ""
            if host:
                parts.append(f"{key}={u.scheme}://{host}{port}")
        except Exception:
            parts.append(f"{key}=<configured>")
    return ", ".join(parts) if parts else "system/direct"


def _is_proxy_407_error(exc: BaseException) -> bool:
    msg = str(exc).lower()
    if isinstance(exc, httpx.ProxyError) and ("407" in msg or "authentication" in msg):
        return True
    return "407" in msg and "proxy" in msg


def _is_retryable_transport_error(exc: BaseException) -> bool:
    return isinstance(exc, (httpx.ProxyError, httpx.ConnectError, httpx.RemoteProtocolError))


def _sanitize_error_text(text: str) -> str:
    """Strip any accidental http(s)://user:pass@ credentials from exception messages."""
    return re.sub(r"([a-zA-Z][a-zA-Z0-9+.-]*://)([^/\s@]+)@", r"\1***@", text)


def _payload_utf8_bytes(payload: Dict[str, Any]) -> int:
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _get_payload_user_text(payload: Dict[str, Any]) -> Optional[str]:
    if "messages" in payload and isinstance(payload["messages"], list) and payload["messages"]:
        last = payload["messages"][-1]
        if isinstance(last, dict) and isinstance(last.get("content"), str):
            return last["content"]
    if "input" in payload and isinstance(payload["input"], list) and payload["input"]:
        first = payload["input"][0]
        if isinstance(first, dict) and isinstance(first.get("content"), list) and first["content"]:
            c0 = first["content"][0]
            if isinstance(c0, dict) and isinstance(c0.get("text"), str):
                return c0["text"]
    return None


def _set_payload_user_text(payload: Dict[str, Any], new_text: str) -> None:
    if "messages" in payload and isinstance(payload["messages"], list) and payload["messages"]:
        payload["messages"][-1]["content"] = new_text
    elif "input" in payload and isinstance(payload["input"], list) and payload["input"]:
        payload["input"][0]["content"][0]["text"] = new_text


def _enforce_outbound_payload_limit(
    payload: Dict[str, Any],
    *,
    max_kb: Optional[int] = None,
) -> Tuple[Dict[str, Any], int, bool]:
    """
    Final gateway safety rail: measure exact UTF-8 JSON body size and middle-truncate
    user_prompt if it exceeds OUTBOUND_MAX_PAYLOAD_KB, preserving opening context AND
    closing citation whitelist/instructions so corporate proxy caps are never breached.
    """
    limit_kb = int(settings.outbound_max_payload_kb if max_kb is None else max_kb)
    orig_bytes = _payload_utf8_bytes(payload)
    if limit_kb <= 0 or orig_bytes <= limit_kb * 1024:
        logger.info(
            "LLM outbound payload: %.1f KB (limit=%s KB)",
            orig_bytes / 1024.0,
            limit_kb if limit_kb > 0 else "unlimited",
        )
        return payload, orig_bytes, False

    limit_bytes = limit_kb * 1024
    user_text = _get_payload_user_text(payload)
    if not user_text:
        logger.warning(
            "LLM outbound payload %.1f KB exceeds %d KB limit (no user_text slot to trim)",
            orig_bytes / 1024.0,
            limit_kb,
        )
        return payload, orig_bytes, False

    # Deep-copy minimal mutated container so caller references are clean
    trimmed = json.loads(json.dumps(payload, ensure_ascii=False))
    notice = "\n\n...[外发请求体触发企业代理字节护栏，中部冗长原文已自动安全截断，已保留核心开头与文末引用白名单]...\n\n"
    _set_payload_user_text(trimmed, notice)
    overhead_bytes = _payload_utf8_bytes(trimmed)
    avail_bytes = max(256, limit_bytes - overhead_bytes)

    # Binary search maximum character count (head 65% + tail 35%) that fits within limit_bytes
    lo, hi = 0, len(user_text)
    best_text = notice
    while lo <= hi:
        mid = (lo + hi) // 2
        head_n = int(mid * 0.65)
        tail_n = max(0, mid - head_n)
        cand = (user_text[:head_n] + notice + (user_text[-tail_n:] if tail_n > 0 else "")) if mid > 0 else notice
        _set_payload_user_text(trimmed, cand)
        cur_bytes = _payload_utf8_bytes(trimmed)
        if cur_bytes <= limit_bytes:
            best_text = cand
            lo = mid + 1
        else:
            hi = mid - 1

    _set_payload_user_text(trimmed, best_text)
    final_bytes = _payload_utf8_bytes(trimmed)
    logger.warning(
        "LLM outbound payload truncated by guardrail: %.1f KB -> %.1f KB (limit=%d KB, avail_budget=%.1f KB)",
        orig_bytes / 1024.0,
        final_bytes / 1024.0,
        limit_kb,
        avail_bytes / 1024.0,
    )
    return trimmed, final_bytes, True


def _format_transport_error(exc: BaseException, *, payload_bytes: Optional[int] = None) -> ModelGatewayError:
    if _is_proxy_407_error(exc):
        msg = _PROXY_EXPLICIT_407_MSG if _current_proxy_cfg().get("has_explicit_auth") else _PROXY_407_FRIENDLY_MSG
        return ModelGatewayError(msg)
    if isinstance(exc, httpx.ProxyError):
        return ModelGatewayError(f"服务端出网代理连接异常（proxy={_redacted_proxy_summary()}）：请联系系统管理员检查部署服务器的代理状态")
    if isinstance(exc, (httpx.ReadError, httpx.WriteError)):
        size_hint = f"，本次请求体 {payload_bytes / 1024.0:.1f} KB" if payload_bytes else ""
        return ModelGatewayError(
            f"模型网关连接被网络或企业代理中断（{type(exc).__name__}{size_hint}，proxy={_redacted_proxy_summary()}）："
            "可能触发了企业代理单次或累计上行体积限制，请核查 backend/.env 中的 OUTBOUND_MAX_PAYLOAD_KB 或向 IT 申请对应模型域名/外发权限。"
        )
    return ModelGatewayError(f"模型网关网络连接异常：{_sanitize_error_text(str(exc))}")


def _extract_json_block(text: str) -> Any:
    """Robustly parse JSON from an LLM response (handles ```json fences or trailing commas)."""
    cleaned = text.strip()

    def _try_parse(s: str) -> Optional[Any]:
        try:
            return json.loads(s)
        except json.JSONDecodeError:
            fixed = re.sub(r",\s*([}\]])", r"\1", s)
            try:
                return json.loads(fixed)
            except json.JSONDecodeError:
                return None

    for candidate in [cleaned]:
        parsed = _try_parse(candidate)
        if parsed is not None:
            return parsed

    fence_match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", cleaned)
    if fence_match:
        parsed = _try_parse(fence_match.group(1).strip())
        if parsed is not None:
            return parsed

    for open_ch, close_ch in [("{", "}"), ("[", "]")]:
        start = cleaned.find(open_ch)
        end = cleaned.rfind(close_ch)
        if start != -1 and end != -1 and end > start:
            parsed = _try_parse(cleaned[start : end + 1])
            if parsed is not None:
                return parsed

    raise ModelGatewayError(f"无法解析模型返回的 JSON 内容（长度 {len(cleaned)}）：{cleaned[:300]}")


def _extract_responses_text(data: Dict[str, Any]) -> str:
    """Extract assistant text from Volcengine Ark / OpenAI Responses API JSON."""
    if isinstance(data.get("output_text"), str) and data["output_text"].strip():
        return data["output_text"].strip()

    texts: List[str] = []
    output = data.get("output")
    if isinstance(output, list):
        for item in output:
            if not isinstance(item, dict):
                continue
            if item.get("type") == "message":
                for part in item.get("content") or []:
                    if isinstance(part, dict) and part.get("type") in ("output_text", "text"):
                        t = part.get("text")
                        if isinstance(t, str) and t:
                            texts.append(t)
            elif item.get("type") == "output_text" and isinstance(item.get("text"), str):
                texts.append(item["text"])

    if texts:
        return "\n".join(texts).strip()

    choices = data.get("choices")
    if isinstance(choices, list) and choices:
        msg = choices[0].get("message") or {}
        content = msg.get("content")
        if isinstance(content, str):
            return content.strip()

    return ""


class LLMClient:
    """
    Native Volcengine Ark Responses API client (https://ark.cn-beijing.volces.com/api/v3/responses),
    also compatible with OpenAI /chat/completions endpoints when configured.
    """

    def __init__(self) -> None:
        self._http_client: Optional[httpx.AsyncClient] = None
        self._http_loop: Optional[asyncio.AbstractEventLoop] = None
        self._http_proxy_sig: str = ""
        self._inflight: Dict[int, int] = {}
        self._retired_clients: Dict[int, httpx.AsyncClient] = {}

    def _get_http_client(self) -> httpx.AsyncClient:
        cur_loop = asyncio.get_running_loop()
        cur_sig = str(_current_proxy_cfg()["signature"])
        if (
            self._http_client is not None
            and not self._http_client.is_closed
            and self._http_loop is cur_loop
            and self._http_proxy_sig == cur_sig
        ):
            return self._http_client
        self._http_client, self._http_proxy_sig = _build_async_http_client(timeout=180.0)
        self._http_loop = cur_loop
        return self._http_client

    def _acquire_client(self) -> httpx.AsyncClient:
        client = self._get_http_client()
        cid = id(client)
        self._inflight[cid] = self._inflight.get(cid, 0) + 1
        return client

    async def _release_client(self, client: httpx.AsyncClient) -> None:
        cid = id(client)
        left = self._inflight.get(cid, 0) - 1
        if left > 0:
            self._inflight[cid] = left
            return
        self._inflight.pop(cid, None)
        retired = self._retired_clients.pop(cid, None)
        if retired is not None and not retired.is_closed:
            try:
                await retired.aclose()
            except Exception:
                pass

    async def _retire_http_client(self, client: httpx.AsyncClient) -> None:
        """Detach a suspect HTTP pool so retries get a fresh proxy transport without killing sibling streams."""
        cid = id(client)
        if self._http_client is client:
            self._http_client = None
            self._http_loop = None
        if self._inflight.get(cid, 0) <= 0:
            self._retired_clients.pop(cid, None)
            if not client.is_closed:
                try:
                    await client.aclose()
                except Exception:
                    pass
        else:
            self._retired_clients[cid] = client

    async def aclose(self) -> None:
        client = self._http_client
        loop = self._http_loop
        self._http_client = None
        self._http_loop = None
        to_close = list(self._retired_clients.values())
        self._retired_clients.clear()
        self._inflight.clear()
        if client is not None:
            to_close.append(client)
        for c in to_close:
            if not c.is_closed:
                try:
                    if loop is None or loop is asyncio.get_running_loop():
                        await c.aclose()
                except Exception:
                    pass

    def _endpoint_url(self) -> str:
        url = settings.llm_base_url.strip().rstrip("/")
        if not url:
            raise ModelGatewayError("未配置对话模型接口地址 (LLM_BASE_URL)，请先在 backend/.env 或后台「系统与模型配置」中设置。")
        if not settings.llm_model.strip():
            raise ModelGatewayError("未配置对话模型标识 (LLM_MODEL)，请先在 backend/.env 或后台「系统与模型配置」中设置。")
        if url.endswith("/responses") or url.endswith("/chat/completions"):
            return url
        return f"{url}/responses"

    def _build_payload(
        self,
        url: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        max_tokens: int,
        stream: bool = False,
    ) -> Dict[str, Any]:
        if url.endswith("/chat/completions"):
            safe_temp = float(temperature)
            if "bigmodel.cn" in url.lower():
                safe_temp = max(0.01, min(safe_temp, 0.99))
            payload: Dict[str, Any] = {
                "model": settings.llm_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": safe_temp,
                "max_tokens": max_tokens,
            }
        else:
            payload = {
                "model": settings.llm_model,
                "instructions": system_prompt,
                "input": [
                    {
                        "role": "user",
                        "content": [{"type": "input_text", "text": user_prompt}],
                    }
                ],
                "temperature": temperature,
                "max_output_tokens": max(max_tokens, 12288),
                "thinking": {"type": "disabled"},
            }
        if stream:
            payload["stream"] = True
        return payload

    async def chat_text(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> str:
        api_key = settings.resolved_llm_api_key
        if not api_key:
            raise ModelGatewayError("未检测到系统环境变量 ARK_API_KEY（或 LLM_API_KEY），请确认已在系统环境变量中配置。")

        url = self._endpoint_url()
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = self._build_payload(url, system_prompt, user_prompt, temperature, max_tokens, stream=False)
        payload, _payload_bytes, _ = _enforce_outbound_payload_limit(payload)

        resp: Optional[httpx.Response] = None
        for attempt in range(len(_PROXY_RETRY_DELAYS) + 1):
            client = self._acquire_client()
            retry_exc: Optional[BaseException] = None
            retry_407 = False
            try:
                resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code == 400 and "thinking" in payload:
                    payload.pop("thinking", None)
                    payload["max_output_tokens"] = max(max_tokens, 16384)
                    resp = await client.post(url, headers=headers, json=payload)
                if resp.status_code == 407:
                    retry_407 = True
            except Exception as exc:
                if _is_retryable_transport_error(exc):
                    retry_exc = exc
                elif isinstance(exc, (httpx.ReadError, httpx.WriteError)):
                    logger.warning(
                        "LLM gateway connection reset (%s, payload=%.1f KB, proxy=%s)",
                        type(exc).__name__,
                        _payload_bytes / 1024.0,
                        _redacted_proxy_summary(),
                    )
                    raise _format_transport_error(exc, payload_bytes=_payload_bytes) from exc
                else:
                    raise
            finally:
                await self._release_client(client)

            if retry_407 or retry_exc is not None:
                if attempt < len(_PROXY_RETRY_DELAYS):
                    delay = _PROXY_RETRY_DELAYS[attempt]
                    reason = "HTTP 407" if retry_407 else f"{type(retry_exc).__name__}: {retry_exc}"
                    logger.warning(
                        "LLM gateway transient proxy/network error (%s) [proxy=%s], resetting HTTP pool and retrying (%s/%s) in %.1fs",
                        reason,
                        _redacted_proxy_summary(),
                        attempt + 1,
                        len(_PROXY_RETRY_DELAYS),
                        delay,
                    )
                    await self._retire_http_client(client)
                    if (retry_407 or (retry_exc is not None and isinstance(retry_exc, httpx.ProxyError))) and not _current_proxy_cfg().get("has_explicit_auth"):
                        await refresh_windows_proxy_auth(url)
                    await asyncio.sleep(delay)
                    continue
                if retry_407:
                    msg = _PROXY_EXPLICIT_407_MSG if _current_proxy_cfg().get("has_explicit_auth") else _PROXY_407_FRIENDLY_MSG
                    raise ModelGatewayError(msg)
                assert retry_exc is not None
                raise _format_transport_error(retry_exc) from retry_exc
            break

        assert resp is not None
        if resp.status_code != 200:
            raise ModelGatewayError(f"HTTP {resp.status_code}: {resp.text[:320]}")
        data = resp.json()

        text = _extract_responses_text(data)
        if not text:
            raise ModelGatewayError(f"模型返回内容为空：{str(data)[:260]}")
        return text

    async def chat_text_stream(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 2048,
    ) -> AsyncIterator[str]:
        """Native SSE streaming for Volcengine Ark Responses API & OpenAI Chat Completions."""
        api_key = settings.resolved_llm_api_key
        if not api_key:
            raise ModelGatewayError("未检测到系统环境变量 ARK_API_KEY（或 LLM_API_KEY），请确认已在系统环境变量中配置。")

        url = self._endpoint_url()
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }
        payload = self._build_payload(url, system_prompt, user_prompt, temperature, max_tokens, stream=True)
        payload, _payload_bytes, _ = _enforce_outbound_payload_limit(payload)

        emitted = False
        thinking_stripped = False
        for attempt in range(len(_PROXY_RETRY_DELAYS) + 1):
            client = self._acquire_client()
            retry_exc: Optional[BaseException] = None
            retry_407 = False
            try:
                for _compat_try in range(2):
                    async with client.stream("POST", url, headers=headers, json=payload) as resp:
                        if resp.status_code == 400 and "thinking" in payload and not thinking_stripped:
                            await resp.aread()
                            payload.pop("thinking", None)
                            payload["max_output_tokens"] = max(max_tokens, 16384)
                            thinking_stripped = True
                            continue
                        if resp.status_code == 407:
                            await resp.aread()
                            retry_407 = True
                            break
                        if resp.status_code != 200:
                            err_body = (await resp.aread()).decode("utf-8", errors="replace")
                            raise ModelGatewayError(f"HTTP {resp.status_code}: {err_body[:320]}")

                        async for raw_line in resp.aiter_lines():
                            line = raw_line.strip()
                            if not line or not line.startswith("data:"):
                                continue
                            data_str = line[5:].strip()
                            if not data_str or data_str == "[DONE]":
                                continue
                            try:
                                evt = json.loads(data_str)
                            except json.JSONDecodeError:
                                continue

                            delta_txt = ""
                            evt_type = evt.get("type") or ""
                            # 1) Volcengine Ark / OpenAI Responses API delta
                            if evt_type == "response.output_text.delta" and isinstance(evt.get("delta"), str):
                                delta_txt = evt["delta"]
                            # 2) OpenAI /chat/completions delta
                            elif isinstance(evt.get("choices"), list) and evt["choices"]:
                                delta_obj = evt["choices"][0].get("delta") or {}
                                if isinstance(delta_obj.get("content"), str):
                                    delta_txt = delta_obj["content"]
                            # 3) Fallback completed event if no deltas were streamed
                            elif evt_type == "response.completed" and not emitted:
                                full = _extract_responses_text(evt.get("response") or {})
                                if full:
                                    delta_txt = full

                            if delta_txt:
                                emitted = True
                                yield delta_txt
                        return
            except Exception as exc:
                if _is_retryable_transport_error(exc):
                    if not emitted:
                        retry_exc = exc
                    else:
                        # Stream already emitted visible text — NEVER retry to avoid duplicated output
                        raise _format_transport_error(exc, payload_bytes=_payload_bytes) from exc
                elif isinstance(exc, (httpx.ReadError, httpx.WriteError)):
                    logger.warning(
                        "LLM stream connection reset (%s, payload=%.1f KB, proxy=%s)",
                        type(exc).__name__,
                        _payload_bytes / 1024.0,
                        _redacted_proxy_summary(),
                    )
                    raise _format_transport_error(exc, payload_bytes=_payload_bytes) from exc
                else:
                    raise
            finally:
                await self._release_client(client)

            if retry_407 or retry_exc is not None:
                if not emitted and attempt < len(_PROXY_RETRY_DELAYS):
                    delay = _PROXY_RETRY_DELAYS[attempt]
                    reason = "HTTP 407" if retry_407 else f"{type(retry_exc).__name__}: {retry_exc}"
                    logger.warning(
                        "LLM stream transient proxy/network error (%s) [proxy=%s], resetting HTTP pool and retrying (%s/%s) in %.1fs",
                        reason,
                        _redacted_proxy_summary(),
                        attempt + 1,
                        len(_PROXY_RETRY_DELAYS),
                        delay,
                    )
                    await self._retire_http_client(client)
                    if (retry_407 or (retry_exc is not None and isinstance(retry_exc, httpx.ProxyError))) and not _current_proxy_cfg().get("has_explicit_auth"):
                        await refresh_windows_proxy_auth(url)
                    await asyncio.sleep(delay)
                    continue
                if retry_407:
                    msg = _PROXY_EXPLICIT_407_MSG if _current_proxy_cfg().get("has_explicit_auth") else _PROXY_407_FRIENDLY_MSG
                    raise ModelGatewayError(msg)
                assert retry_exc is not None
                raise _format_transport_error(retry_exc) from retry_exc
            return

    async def chat_json(
        self,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.1,
        max_tokens: int = 8192,
    ) -> Any:
        json_guard = (
            system_prompt.rstrip()
            + "\n\n【强制格式】你必须只返回一个严格合法的 JSON 对象，不要包含任何额外的解释文字。"
        )
        raw = await self.chat_text(
            system_prompt=json_guard,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
        )
        return _extract_json_block(raw)

    async def test_connection(self) -> Dict[str, Any]:
        if not settings.resolved_llm_api_key:
            return {"ok": False, "model": settings.llm_model, "message": "未检测到系统环境变量 ARK_API_KEY"}
        try:
            reply = await self.chat_text(
                system_prompt="You are a connectivity checker.",
                user_prompt="请只回复 OK",
                temperature=0.01,
                max_tokens=64,
            )
            return {
                "ok": True,
                "model": settings.llm_model,
                "url": self._endpoint_url(),
                "message": f"连通正常（{settings.llm_key_source}）：{reply[:40]}",
            }
        except Exception as e:
            return {
                "ok": False,
                "model": settings.llm_model,
                "url": self._endpoint_url(),
                "message": f"调用失败：{e}",
            }


class EmbeddingClient:
    """
    Native Volcengine Ark Multimodal Embeddings client:
    https://ark.cn-beijing.volces.com/api/v3/embeddings/multimodal
    """

    def __init__(self) -> None:
        self._http_client: Optional[httpx.AsyncClient] = None
        self._http_loop: Optional[asyncio.AbstractEventLoop] = None
        self._http_proxy_sig: str = ""
        self._inflight: Dict[int, int] = {}
        self._retired_clients: Dict[int, httpx.AsyncClient] = {}

    def _get_http_client(self) -> httpx.AsyncClient:
        cur_loop = asyncio.get_running_loop()
        cur_sig = str(_current_proxy_cfg()["signature"])
        if (
            self._http_client is not None
            and not self._http_client.is_closed
            and self._http_loop is cur_loop
            and self._http_proxy_sig == cur_sig
        ):
            return self._http_client
        self._http_client, self._http_proxy_sig = _build_async_http_client(timeout=45.0)
        self._http_loop = cur_loop
        return self._http_client

    def _acquire_client(self) -> httpx.AsyncClient:
        client = self._get_http_client()
        cid = id(client)
        self._inflight[cid] = self._inflight.get(cid, 0) + 1
        return client

    async def _release_client(self, client: httpx.AsyncClient) -> None:
        cid = id(client)
        left = self._inflight.get(cid, 0) - 1
        if left > 0:
            self._inflight[cid] = left
            return
        self._inflight.pop(cid, None)
        retired = self._retired_clients.pop(cid, None)
        if retired is not None and not retired.is_closed:
            try:
                await retired.aclose()
            except Exception:
                pass

    async def _retire_http_client(self, client: httpx.AsyncClient) -> None:
        cid = id(client)
        if self._http_client is client:
            self._http_client = None
            self._http_loop = None
        if self._inflight.get(cid, 0) <= 0:
            self._retired_clients.pop(cid, None)
            if not client.is_closed:
                try:
                    await client.aclose()
                except Exception:
                    pass
        else:
            self._retired_clients[cid] = client

    async def aclose(self) -> None:
        client = self._http_client
        loop = self._http_loop
        self._http_client = None
        self._http_loop = None
        to_close = list(self._retired_clients.values())
        self._retired_clients.clear()
        self._inflight.clear()
        if client is not None:
            to_close.append(client)
        for c in to_close:
            if not c.is_closed:
                try:
                    if loop is None or loop is asyncio.get_running_loop():
                        await c.aclose()
                except Exception:
                    pass

    def is_configured(self) -> bool:
        return bool(
            settings.resolved_embedding_api_key
            and settings.embedding_model.strip()
            and settings.embedding_base_url.strip()
        )

    def _endpoint_url(self) -> str:
        url = settings.embedding_base_url.strip().rstrip("/")
        if url.endswith("/embeddings/multimodal") or url.endswith("/embeddings"):
            return url
        return f"{url}/embeddings/multimodal"

    async def embed_text(self, text: str) -> Optional[List[float]]:
        api_key = settings.resolved_embedding_api_key
        if not (api_key and settings.embedding_model):
            return None

        clipped = text.strip()[:6000]
        if not clipped:
            return None

        url = self._endpoint_url()
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        if url.endswith("/embeddings/multimodal"):
            payload: Dict[str, Any] = {
                "model": settings.embedding_model,
                "input": [{"type": "text", "text": clipped}],
            }
        else:
            payload = {
                "model": settings.embedding_model,
                "input": clipped,
            }

        r: Optional[httpx.Response] = None
        for attempt in range(len(_PROXY_RETRY_DELAYS) + 1):
            client = self._acquire_client()
            retry_exc: Optional[BaseException] = None
            retry_407 = False
            try:
                r = await client.post(url, headers=headers, json=payload)
                if r.status_code == 407:
                    retry_407 = True
            except Exception as exc:
                if _is_retryable_transport_error(exc):
                    retry_exc = exc
                elif isinstance(exc, (httpx.ReadError, httpx.WriteError)):
                    emb_bytes = _payload_utf8_bytes(payload)
                    logger.warning(
                        "Embedding gateway connection reset (%s, payload=%.1f KB, proxy=%s)",
                        type(exc).__name__,
                        emb_bytes / 1024.0,
                        _redacted_proxy_summary(),
                    )
                    raise _format_transport_error(exc, payload_bytes=emb_bytes) from exc
                else:
                    raise
            finally:
                await self._release_client(client)

            if retry_407 or retry_exc is not None:
                if attempt < len(_PROXY_RETRY_DELAYS):
                    delay = _PROXY_RETRY_DELAYS[attempt]
                    reason = "HTTP 407" if retry_407 else f"{type(retry_exc).__name__}: {retry_exc}"
                    logger.warning(
                        "Embedding gateway transient proxy/network error (%s) [proxy=%s], resetting HTTP pool and retrying (%s/%s) in %.1fs",
                        reason,
                        _redacted_proxy_summary(),
                        attempt + 1,
                        len(_PROXY_RETRY_DELAYS),
                        delay,
                    )
                    await self._retire_http_client(client)
                    if (retry_407 or (retry_exc is not None and isinstance(retry_exc, httpx.ProxyError))) and not _current_proxy_cfg().get("has_explicit_auth"):
                        await refresh_windows_proxy_auth(url)
                    await asyncio.sleep(delay)
                    continue
                if retry_407:
                    msg = _PROXY_EXPLICIT_407_MSG if _current_proxy_cfg().get("has_explicit_auth") else _PROXY_407_FRIENDLY_MSG
                    raise ModelGatewayError(msg)
                assert retry_exc is not None
                raise _format_transport_error(retry_exc) from retry_exc
            break

        assert r is not None
        if r.status_code == 400 and len(clipped) > 1200:
            # Retry with shorter clips when an embedding model has a stricter token cap (e.g. 3072 / 512 tokens)
            for fallback_len in (2400, 900):
                if len(clipped) <= fallback_len:
                    continue
                shorter = clipped[:fallback_len]
                retry_payload: Dict[str, Any] = (
                    {"model": settings.embedding_model, "input": [{"type": "text", "text": shorter}]}
                    if url.endswith("/embeddings/multimodal")
                    else {"model": settings.embedding_model, "input": shorter}
                )
                client = self._acquire_client()
                try:
                    r = await client.post(url, headers=headers, json=retry_payload)
                finally:
                    await self._release_client(client)
                if r.status_code == 200:
                    break
        if r.status_code == 200:
            vec = self._extract_vector(r.json())
            if vec:
                return vec
        raise ModelGatewayError(f"HTTP {r.status_code}: {r.text[:260]}")

    @staticmethod
    def _extract_vector(data: Dict[str, Any]) -> Optional[List[float]]:
        d = data.get("data")
        if isinstance(d, dict) and isinstance(d.get("embedding"), list):
            return [float(x) for x in d["embedding"]]
        if isinstance(d, list) and d and isinstance(d[0], dict) and isinstance(d[0].get("embedding"), list):
            return [float(x) for x in d[0]["embedding"]]
        return None

    async def test_connection(self) -> Dict[str, Any]:
        if not self.is_configured():
            return {
                "ok": False,
                "model": settings.embedding_model,
                "url": self._endpoint_url(),
                "message": "未检测到系统环境变量 ARK_API_KEY（系统将自动降级为 BM25 + 2跳图检索）",
            }
        try:
            vec = await self.embed_text("企业法规知识库连通性测试")
            dim = len(vec) if vec else 0
            return {
                "ok": bool(vec),
                "model": settings.embedding_model,
                "url": self._endpoint_url(),
                "message": f"连通正常（{settings.embedding_key_source}），向量维度={dim}" if vec else "返回空向量",
            }
        except Exception as e:
            return {
                "ok": False,
                "model": settings.embedding_model,
                "url": self._endpoint_url(),
                "message": f"调用失败：{e}",
            }


llm_client = LLMClient()
embedding_client = EmbeddingClient()


async def close_shared_http_clients() -> None:
    await llm_client.aclose()
    await embedding_client.aclose()
