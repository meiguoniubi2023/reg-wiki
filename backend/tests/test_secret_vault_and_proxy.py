from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import httpx
import pytest

from app.clients import ark_client
from app.core import auth, secret_vault
from app.core.config import Settings, settings
from app.core.exceptions import ModelGatewayError


pytestmark = pytest.mark.skipif(
    not secret_vault.is_dpapi_available(),
    reason="Windows DPAPI tests require Windows OS",
)


@pytest.fixture(autouse=True)
def _isolate_secret_vault(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    vault_path = tmp_path / ".secrets" / "secrets.dpapi"
    monkeypatch.setenv("REGWIKI_SECRETS_FILE", str(vault_path))
    for k in (
        "ARK_API_KEY",
        "LLM_API_KEY",
        "EMBEDDING_API_KEY",
        "ADMIN_PASSWORD",
        "REGWIKI_PROXY_USER",
        "REGWIKI_PROXY_PASSWORD",
    ):
        monkeypatch.delenv(k, raising=False)
    secret_vault.clear_secret_vault_cache()
    yield vault_path
    secret_vault.clear_secret_vault_cache()


def test_dpapi_roundtrip_and_zero_plaintext_on_disk(_isolate_secret_vault: Path):
    vault_path = _isolate_secret_vault
    secret_vault.save_secrets_dpapi(
        {
            "ark_api_key": "ark-demo-key-998877",
            "admin_password": "Admin!@#2026_Secure",
            "proxy_user": "corp\\svc_regwiki",
            "proxy_password": "P@ss#w%rd:123&!/+=",
        },
        scope="LocalMachine",
        path=vault_path,
    )

    assert vault_path.exists()
    raw_disk = vault_path.read_text(encoding="utf-8")
    # Raw file on disk must NEVER contain any plaintext secret value
    for forbidden in (
        "ark-demo-key-998877",
        "Admin!@#2026_Secure",
        "svc_regwiki",
        "P@ss#w%rd:123&!/+=",
    ):
        assert forbidden not in raw_disk

    assert secret_vault.get_vault_configured_keys(vault_path) == [
        "admin_password",
        "ark_api_key",
        "proxy_password",
        "proxy_user",
    ]
    assert secret_vault.get_secret("ark_api_key") == "ark-demo-key-998877"
    assert secret_vault.get_secret("admin_password") == "Admin!@#2026_Secure"
    assert secret_vault.get_secret("proxy_user") == "corp\\svc_regwiki"
    assert secret_vault.get_secret("proxy_password") == "P@ss#w%rd:123&!/+="

    # Deleting a key via None cleanly removes it while keeping others
    secret_vault.save_secrets_dpapi({"admin_password": None}, scope="LocalMachine", path=vault_path)
    assert secret_vault.get_secret("admin_password") == ""
    assert secret_vault.get_secret("ark_api_key") == "ark-demo-key-998877"
    assert "admin_password" not in secret_vault.get_vault_configured_keys(vault_path)


def test_powershell_dotnet_to_python_dpapi_interop(_isolate_secret_vault: Path):
    """Verify .NET ProtectedData written by ops/set_secrets.ps1 decrypts cleanly in Python crypt32.dll."""
    vault_path = _isolate_secret_vault
    ps_script = f"""
Add-Type -AssemblyName System.Security
$entropy = [System.Text.Encoding]::UTF8.GetBytes("regwiki-secret-vault-v1")
$map = [ordered]@{{
    ark_api_key    = "ark-ps-interop-5566"
    proxy_user     = "CORP\\pub_gateway_01"
    proxy_password = "P@ss#w%rd:123&!/+="
}}
$plainJson = ConvertTo-Json -InputObject $map -Compress -Depth 4
$cipher = [System.Security.Cryptography.ProtectedData]::Protect(
    [System.Text.Encoding]::UTF8.GetBytes($plainJson),
    $entropy,
    [System.Security.Cryptography.DataProtectionScope]::LocalMachine
)
$keys = New-Object System.Collections.ArrayList
foreach ($k in $map.Keys) {{ [void]$keys.Add([string]$k) }}
$envObj = [ordered]@{{
    version         = 1
    scope           = "LocalMachine"
    configured_keys = $keys
    updated_at      = "2026-12-10 23:00:00"
    cipher_b64      = [Convert]::ToBase64String($cipher)
}}
$dir = Split-Path -Parent '{str(vault_path)}'
New-Item -ItemType Directory -Path $dir -Force | Out-Null
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText('{str(vault_path)}', (ConvertTo-Json -InputObject $envObj -Depth 4), $utf8NoBom)
"""
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, f"PowerShell interop failed: {proc.stderr}"

    secret_vault.clear_secret_vault_cache()
    loaded = secret_vault.load_all_secrets(vault_path)
    assert loaded["ark_api_key"] == "ark-ps-interop-5566"
    assert loaded["proxy_user"] == "CORP\\pub_gateway_01"
    assert loaded["proxy_password"] == "P@ss#w%rd:123&!/+="
    assert set(secret_vault.get_vault_configured_keys(vault_path)) == {
        "ark_api_key",
        "proxy_user",
        "proxy_password",
    }


def test_config_and_auth_fallback_priority(
    _isolate_secret_vault: Path, monkeypatch: pytest.MonkeyPatch
):
    vault_path = _isolate_secret_vault
    secret_vault.save_secrets_dpapi(
        {
            "ark_api_key": "dpapi-ark-key",
            "admin_password": "dpapi-admin-password",
        },
        scope="LocalMachine",
        path=vault_path,
    )

    # DPAPI vault takes priority even when stale OS env vars exist (e.g. inherited by long-running supervisor)
    monkeypatch.setenv("ARK_API_KEY", "stale-env-key")
    monkeypatch.setenv("ADMIN_PASSWORD", "stale-env-admin")
    s_dpapi = Settings(_env_file=None)
    assert s_dpapi.resolved_llm_api_key == "dpapi-ark-key"
    assert s_dpapi.resolved_embedding_api_key == "dpapi-ark-key"
    assert "DPAPI" in s_dpapi.llm_key_source
    assert auth.get_configured_admin_password() == "dpapi-admin-password"
    assert auth.verify_admin_password("dpapi-admin-password") is True
    assert auth.verify_admin_password("stale-env-admin") is False

    # Removing keys from DPAPI cleanly falls back to OS env vars
    secret_vault.save_secrets_dpapi(
        {"ark_api_key": None, "admin_password": None},
        scope="LocalMachine",
        path=vault_path,
    )
    s_env = Settings(_env_file=None)
    assert s_env.resolved_llm_api_key == "stale-env-key"
    assert s_env.llm_key_source == "ENV: ARK_API_KEY"
    assert auth.get_configured_admin_password() == "stale-env-admin"


def test_resolve_outbound_proxy_config_encoding_and_redaction(_isolate_secret_vault: Path):
    # Empty -> follow system env (trust_env=True)
    default_cfg = secret_vault.resolve_outbound_proxy_config("")
    assert default_cfg["enabled"] is False
    assert default_cfg["trust_env"] is True
    assert default_cfg["has_explicit_auth"] is False
    assert default_cfg["proxy_url_with_auth"] == ""

    # Explicit host:port + DPAPI credentials with special characters
    secret_vault.save_secrets_dpapi(
        {
            "proxy_user": "corp\\pub_user@eu",
            "proxy_password": "P@ss#w%rd:123&!",
        },
        scope="LocalMachine",
        path=_isolate_secret_vault,
    )
    cfg = secret_vault.resolve_outbound_proxy_config("http://proxy.corp.local:8080")
    assert cfg["enabled"] is True
    assert cfg["trust_env"] is True
    assert cfg["has_explicit_auth"] is True
    assert cfg["redacted_summary"] == "http://proxy.corp.local:8080 (basic_auth=yes)"
    # Verify special characters are URL-encoded and credentials NEVER appear in redacted summary
    assert "P%40ss%23w%25rd%3A123%26%21" in cfg["proxy_url_with_auth"]
    assert "pub_user" not in cfg["redacted_summary"]
    assert "P@ss" not in cfg["redacted_summary"]
    # Verify httpx accepts the constructed proxy URL cleanly
    parsed = httpx.URL(cfg["proxy_url_with_auth"])
    assert parsed.host == "proxy.corp.local"
    assert parsed.port == 8080

    # Rotating proxy_password changes pool signature
    old_sig = cfg["signature"]
    secret_vault.save_secrets_dpapi(
        {"proxy_password": "NewPassword_2026!"},
        scope="LocalMachine",
        path=_isolate_secret_vault,
    )
    cfg2 = secret_vault.resolve_outbound_proxy_config("http://proxy.corp.local:8080")
    assert cfg2["signature"] != old_sig


def test_ark_client_explicit_proxy_redaction_and_407_handling(
    _isolate_secret_vault: Path, monkeypatch: pytest.MonkeyPatch
):
    secret_vault.save_secrets_dpapi(
        {
            "ark_api_key": "ark-live-key",
            "proxy_user": "pub_secret_user",
            "proxy_password": "SuperSecret@Password#99",
        },
        scope="LocalMachine",
        path=_isolate_secret_vault,
    )
    monkeypatch.setattr(settings, "outbound_proxy_url", "http://proxy.corp.local:8080")
    # Even if conflicting OS HTTP_PROXY / HTTPS_PROXY env vars exist, explicit proxy= overrides them
    monkeypatch.setenv("HTTPS_PROXY", "http://wrong-env-proxy.invalid:9999")
    monkeypatch.setenv("HTTP_PROXY", "http://wrong-env-proxy.invalid:9999")

    async def _check_client():
        client, sig = ark_client._build_async_http_client(timeout=15.0)
        try:
            assert client._trust_env is True
            assert len(sig) == 16
            # Verify httpx mounts ONLY the explicit OUTBOUND_PROXY_URL (never wrong-env-proxy.invalid)
            proxy_map = client._get_proxy_map(
                ark_client._current_proxy_cfg()["proxy_url_with_auth"],
                allow_env_proxies=True,
            )
            assert list(proxy_map.keys()) == ["all://"]
            assert proxy_map["all://"].url.host == "proxy.corp.local"
            assert proxy_map["all://"].url.port == 8080
        finally:
            await client.aclose()

    asyncio.run(_check_client())

    summary = ark_client._redacted_proxy_summary()
    assert "http://proxy.corp.local:8080 (basic_auth=yes)" in summary
    assert "pub_secret_user" not in summary
    assert "SuperSecret" not in summary

    # Even if an exception message embeds raw proxy auth URL, _format_transport_error redacts it
    leaky_proxy_exc = httpx.ProxyError(
        "Tunnel failed via http://pub_secret_user:SuperSecret%40Password%2399@proxy.corp.local:8080"
    )
    formatted_proxy = str(ark_client._format_transport_error(leaky_proxy_exc))
    assert "pub_secret_user" not in formatted_proxy
    assert "SuperSecret" not in formatted_proxy

    leaky_conn_exc = httpx.ConnectError(
        "Connect failed via http://pub_secret_user:SuperSecret%40Password%2399@proxy.corp.local:8080"
    )
    formatted_conn = str(ark_client._format_transport_error(leaky_conn_exc))
    assert "pub_secret_user" not in formatted_conn
    assert "SuperSecret" not in formatted_conn
    assert "http://***@proxy.corp.local:8080" in formatted_conn

    # Explicit 407 skips WinHTTP NTLM refresh and returns actionable explicit-proxy 407 error
    monkeypatch.setattr(settings, "llm_base_url", "https://example.invalid/api/v3")
    monkeypatch.setattr(settings, "llm_model", "demo-model")

    async def _check_407():
        class _FakeClient:
            is_closed = False

            async def post(self, *args, **kwargs):
                raise httpx.ProxyError("407 Proxy Authentication Required")

            async def aclose(self):
                self.is_closed = True

        llm = ark_client.LLMClient()
        with patch.object(llm, "_acquire_client", return_value=_FakeClient()):
            with patch.object(ark_client, "refresh_windows_proxy_auth") as mock_refresh:
                with pytest.raises(ModelGatewayError) as exc_info:
                    await llm.chat_text("sys", "ping", max_tokens=16)
                mock_refresh.assert_not_called()
                assert "显式出向代理账号或密码鉴权失败" in str(exc_info.value)
                assert "[1]" in str(exc_info.value)

    asyncio.run(_check_407())


def test_probe_outbound_payload_tiers_detects_single_and_cumulative_caps(
    _isolate_secret_vault: Path, monkeypatch: pytest.MonkeyPatch
):
    import json

    secret_vault.save_secrets_dpapi(
        {
            "ark_api_key": "ark-probe-secret-key",
            "proxy_user": "pub_probe_user",
            "proxy_password": "ProbeSecret!@#Password",
        },
        scope="LocalMachine",
        path=_isolate_secret_vault,
    )
    monkeypatch.setenv("LLM_BASE_URL", "https://example.invalid/api/v3")
    monkeypatch.setenv("LLM_MODEL", "demo-model")
    monkeypatch.setenv("OUTBOUND_PROXY_URL", "http://proxy.corp.local:8080")

    # Scenario 1: Corporate basic permission blocks single POST > 64 KB with HTTP 403
    class _SingleCapClient:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, url, headers=None, json=None):
            raw = __import__("json").dumps(json, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            status = 403 if len(raw) > 64 * 1024 else 200
            return httpx.Response(status, request=httpx.Request("POST", url))

    with patch.object(httpx, "Client", _SingleCapClient):
        rep1 = secret_vault.probe_outbound_payload_tiers(
            tiers_kb=(2, 20, 65, 140, 300),
            cumulative_rounds=10,
            cumulative_kb=140,
        )
    assert rep1["ok"] is False
    assert rep1["max_passed_kb"] == 20
    assert [r["ok"] for r in rep1["tiers"]] == [True, True, False, False, False]
    assert rep1["cumulative"]["skipped"] is True
    assert "65 KB" in rep1["verdict"]
    # Report must NEVER leak API key or proxy credentials
    dumped1 = json.dumps(rep1, ensure_ascii=False)
    assert "ark-probe-secret-key" not in dumped1
    assert "pub_probe_user" not in dumped1
    assert "ProbeSecret" not in dumped1

    # Scenario 2: Single shots pass up to 300 KB, but keep-alive tunnel drops after 1 MB cumulative
    class _TunnelCapClient:
        def __init__(self, **kwargs):
            self.sent_bytes = 0

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def post(self, url, headers=None, json=None):
            raw = __import__("json").dumps(json, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            self.sent_bytes += len(raw)
            if self.sent_bytes > 1024 * 1024:
                raise httpx.ProxyError("Tunnel byte limit exceeded")
            return httpx.Response(200, request=httpx.Request("POST", url))

    with patch.object(httpx, "Client", _TunnelCapClient):
        rep2 = secret_vault.probe_outbound_payload_tiers(
            tiers_kb=(2, 20, 65, 140, 300),
            cumulative_rounds=10,
            cumulative_kb=140,
        )
    assert rep2["ok"] is False
    assert all(r["ok"] for r in rep2["tiers"])
    assert rep2["cumulative"]["skipped"] is False
    assert rep2["cumulative"]["ok"] is False
    assert rep2["cumulative"]["failed_at_round"] == 8
    assert "累计" in rep2["verdict"]


def test_outbound_payload_byte_guardrail_preserves_head_and_whitelist():
    import json

    head_marker = "用户提问：进口商有哪些核心合规义务？"
    whitelist_marker = "【本次允许引用的精确 [[资料标题]] 白名单】\n- [[欧盟PPWR包装法规解读]]"
    huge_middle = "这是一段用于测试外发字节硬护栏的超长法规正文内容。" * 25000  # ~1.8 MB UTF-8
    prompt = f"{head_marker}\n\n{huge_middle}\n\n{whitelist_marker}"

    llm = ark_client.LLMClient()
    payload = llm._build_payload(
        "https://example.invalid/api/v3/responses",
        "你是企业法规助手。",
        prompt,
        0.1,
        2048,
        stream=False,
    )
    assert ark_client._payload_utf8_bytes(payload) > 1_200_000

    # Enforce default 850 KB guardrail
    trimmed_850, bytes_850, did_trim = ark_client._enforce_outbound_payload_limit(payload, max_kb=850)
    assert did_trim is True
    assert bytes_850 <= 850 * 1024
    # Must serialize as valid UTF-8 JSON and preserve both opening question AND closing whitelist
    encoded = json.dumps(trimmed_850, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    assert len(encoded) == bytes_850
    out_text = ark_client._get_payload_user_text(trimmed_850) or ""
    assert head_marker in out_text
    assert whitelist_marker in out_text

    # Also verify tight 64 KB cap (e.g. strict basic-permission proxy)
    trimmed_64, bytes_64, did_trim_64 = ark_client._enforce_outbound_payload_limit(payload, max_kb=64)
    assert did_trim_64 is True
    assert bytes_64 <= 64 * 1024
    out_text_64 = ark_client._get_payload_user_text(trimmed_64) or ""
    assert head_marker in out_text_64
    assert whitelist_marker in out_text_64


def test_query_service_first_block_oversized_evidence_and_wiki_truncation(tmp_path: Path):
    from app.services import query_service
    from app.services.init_service import init_vault

    estimate_tokens = query_service.estimate_tokens

    vault_root = tmp_path / "vault"
    init_vault(vault_root)

    # Create an abnormally huge 300 KB wiki page (e.g., manual paste)
    huge_wiki_text = "欧盟包装法规合规条款详细说明与义务分析。" * 6000
    wiki_rel = "wiki/concepts/huge-manual-page.md"
    wiki_file = vault_root / wiki_rel
    wiki_file.write_text(
        "---\n"
        "title: 超大测试法规百科\n"
        "type: concept\n"
        "status: active\n"
        "---\n\n"
        f"{huge_wiki_text}\n",
        encoding="utf-8",
    )

    huge_raw_block = "=== 原始台账精准定位 ===\n| 编号 | 说明 |\n|---|---|\n| ROW-1 | " + ("极长单元格义务描述" * 4000) + " |"
    fake_drilldown = {
        "anchors": {"clauses": [], "code_ids": []},
        "hits": [],
        "evidence_blocks": [huge_raw_block],
        "evidence_items": [{"kind": "passage", "text": huge_raw_block}],
    }
    fake_candidate = {
        "path": wiki_rel,
        "title": "超大测试法规百科",
        "category": "concepts",
        "status": "active",
        "contested": False,
        "sources": [],
    }
    fake_rewrite = {
        "normalized_intent": "进口商义务",
        "search_queries": ["进口商义务"],
        "selected_titles": [],
        "fast_path": True,
    }

    with patch.object(query_service, "drilldown_raw_sources", return_value=fake_drilldown):
        ctx = query_service._drilldown_and_pack_context_sync(
            vault_root=vault_root,
            question="进口商义务有哪些？",
            rewrite_info=fake_rewrite,
            candidates=[fake_candidate],
            budget=4000,
            t_prep_start=0.0,
            rewrite_ms=0.0,
            search_ms=0.0,
        )
    # Neither oversized first raw block nor oversized first wiki page may blow past budget
    assert ctx["used_tokens"] <= 4800
    assert estimate_tokens(ctx["user_prompt"]) <= 5400
    assert "自动安全截断" in ctx["user_prompt"]


def test_read_write_error_friendly_diagnostics_and_tiers_cli_parser(
    _isolate_secret_vault: Path, monkeypatch: pytest.MonkeyPatch
):
    # 1) Custom --tiers parsing handles valid lists, duplicates, invalid tokens, and fallback
    assert secret_vault._parse_probe_tiers_arg("2, 20, 65, 100, 140, 260, 300") == (2, 20, 65, 100, 140, 260, 300)
    assert secret_vault._parse_probe_tiers_arg("100,bad,100,-5,99999,200") == (100, 200)
    assert secret_vault._parse_probe_tiers_arg("") == (2, 20, 65, 140, 300)

    # 2) ReadError / WriteError emits actionable Chinese ModelGatewayError with KB size, zero retries & zero leaks
    secret_vault.save_secrets_dpapi(
        {
            "ark_api_key": "ark-diag-key",
            "proxy_user": "diag_secret_user",
            "proxy_password": "DiagSecret@Password!99",
        },
        scope="LocalMachine",
        path=_isolate_secret_vault,
    )
    monkeypatch.setattr(settings, "outbound_proxy_url", "http://proxy.corp.local:8080")
    monkeypatch.setattr(settings, "llm_base_url", "https://example.invalid/api/v3")
    monkeypatch.setattr(settings, "llm_model", "demo-model")

    calls = {"count": 0}

    class _ResetClient:
        is_closed = False

        async def post(self, *args, **kwargs):
            calls["count"] += 1
            raise httpx.ReadError("Connection reset by peer")

        async def aclose(self):
            self.is_closed = True

    async def _run():
        llm = ark_client.LLMClient()
        with patch.object(llm, "_acquire_client", return_value=_ResetClient()):
            with pytest.raises(ModelGatewayError) as exc_info:
                await llm.chat_text("sys", "合规条款测试内容" * 500, max_tokens=16)
            return str(exc_info.value)

    msg = asyncio.run(_run())
    assert calls["count"] == 1  # No retry/evasion loop on proxy reset
    assert "ReadError" in msg
    assert "KB" in msg
    assert "OUTBOUND_MAX_PAYLOAD_KB" in msg
    assert "diag_secret_user" not in msg
    assert "DiagSecret" not in msg


