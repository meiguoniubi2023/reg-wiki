from __future__ import annotations

import asyncio
import json
import re
from typing import Any, AsyncIterator, Dict, List, Optional

import httpx

from app.core.config import settings
from app.core.exceptions import ModelGatewayError

_HTTP_POOL_LIMITS = httpx.Limits(
    max_connections=100,
    max_keepalive_connections=30,
    keepalive_expiry=60.0,
)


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

    def _get_http_client(self) -> httpx.AsyncClient:
        cur_loop = asyncio.get_running_loop()
        if (
            self._http_client is not None
            and not self._http_client.is_closed
            and self._http_loop is cur_loop
        ):
            return self._http_client
        self._http_client = httpx.AsyncClient(timeout=180.0, limits=_HTTP_POOL_LIMITS)
        self._http_loop = cur_loop
        return self._http_client

    async def aclose(self) -> None:
        client = self._http_client
        loop = self._http_loop
        self._http_client = None
        self._http_loop = None
        if client is not None and not client.is_closed:
            try:
                if loop is None or loop is asyncio.get_running_loop():
                    await client.aclose()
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
            payload: Dict[str, Any] = {
                "model": settings.llm_model,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
                "temperature": temperature,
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

        client = self._get_http_client()
        resp = await client.post(url, headers=headers, json=payload)
        if resp.status_code == 400 and "thinking" in payload:
            payload.pop("thinking", None)
            payload["max_output_tokens"] = max(max_tokens, 16384)
            resp = await client.post(url, headers=headers, json=payload)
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

        client = self._get_http_client()
        for attempt in range(2):
            async with client.stream("POST", url, headers=headers, json=payload) as resp:
                if resp.status_code == 400 and "thinking" in payload and attempt == 0:
                    await resp.aread()
                    payload.pop("thinking", None)
                    payload["max_output_tokens"] = max(max_tokens, 16384)
                    continue
                if resp.status_code != 200:
                    err_body = (await resp.aread()).decode("utf-8", errors="replace")
                    raise ModelGatewayError(f"HTTP {resp.status_code}: {err_body[:320]}")

                emitted = False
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
                temperature=0.0,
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

    def _get_http_client(self) -> httpx.AsyncClient:
        cur_loop = asyncio.get_running_loop()
        if (
            self._http_client is not None
            and not self._http_client.is_closed
            and self._http_loop is cur_loop
        ):
            return self._http_client
        self._http_client = httpx.AsyncClient(timeout=45.0, limits=_HTTP_POOL_LIMITS)
        self._http_loop = cur_loop
        return self._http_client

    async def aclose(self) -> None:
        client = self._http_client
        loop = self._http_loop
        self._http_client = None
        self._http_loop = None
        if client is not None and not client.is_closed:
            try:
                if loop is None or loop is asyncio.get_running_loop():
                    await client.aclose()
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

        client = self._get_http_client()
        r = await client.post(url, headers=headers, json=payload)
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
